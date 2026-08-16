"""Checks that the lock files still agree with pyproject.toml.

pyproject.toml declares what this project depends on, as ranges. The two
requirements files are a resolution of those ranges to exact versions, produced
by ``make lock``. Nothing enforces that the second follows the first, so adding
a dependency and forgetting to re-lock would leave a lock file that installs a
working-looking environment missing the new package — and the failure would land
on whoever next ran ``pip install -r requirements.txt``, not on whoever caused
it.

These tests do not resolve anything or reach the network. They read both files
and check they tell the same story.
"""

from __future__ import annotations

import tomllib
from pathlib import Path

import pytest
from packaging.requirements import Requirement
from packaging.version import Version

REPO_ROOT = Path(__file__).resolve().parents[2]
PYPROJECT = REPO_ROOT / "pyproject.toml"
RUNTIME_LOCK = REPO_ROOT / "requirements.txt"
DEV_LOCK = REPO_ROOT / "requirements-dev.txt"

# A marker environment for each platform the setup scripts support. uvloop has
# no Windows wheels, so a lock resolved without markers installs fine here and
# fails there; these let the tests below prove the markers are present.
WINDOWS = {
    "sys_platform": "win32",
    "platform_system": "Windows",
    "platform_machine": "AMD64",
    "platform_python_implementation": "CPython",
    "python_version": "3.11",
    "python_full_version": "3.11.9",
    "os_name": "nt",
    "implementation_name": "cpython",
    "implementation_version": "3.11.9",
    "platform_release": "10",
    "extra": "",
}
LINUX = dict(
    WINDOWS,
    sys_platform="linux",
    platform_system="Linux",
    platform_machine="x86_64",
    os_name="posix",
    platform_release="6.8.0",
)


def _declared(extra: str | None = None) -> list[Requirement]:
    """Return the dependencies pyproject declares, optionally for one extra."""
    project = tomllib.loads(PYPROJECT.read_text(encoding="utf-8"))["project"]
    if extra is None:
        return [Requirement(spec) for spec in project["dependencies"]]
    return [Requirement(spec) for spec in project["optional-dependencies"][extra]]


def _locked(path: Path) -> list[Requirement]:
    """Return the requirements a lock file pins, ignoring its comments."""
    requirements = []
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.split("#")[0].strip()
        if line:
            requirements.append(Requirement(line))
    return requirements


def _versions(path: Path) -> dict[str, Version]:
    """Map canonical name to pinned version for one lock file."""
    return {
        requirement.name.lower().replace("_", "-"): Version(
            str(requirement.specifier).removeprefix("==")
        )
        for requirement in _locked(path)
    }


@pytest.mark.parametrize("path", [RUNTIME_LOCK, DEV_LOCK], ids=["runtime", "dev"])
def test_the_lock_file_exists_and_is_not_empty(path: Path) -> None:
    assert path.is_file(), f"{path.name} is missing — run: make lock"
    assert _locked(path), f"{path.name} pins nothing"


@pytest.mark.parametrize("path", [RUNTIME_LOCK, DEV_LOCK], ids=["runtime", "dev"])
def test_every_line_is_pinned_to_one_version(path: Path) -> None:
    # A lock file with a range in it is not a lock file. Two people would get
    # different environments from the same commit and only one of them would
    # see the bug.
    for requirement in _locked(path):
        specifier = str(requirement.specifier)
        detail = specifier or "no version"
        assert specifier.startswith("=="), f"{requirement.name} is not pinned: {detail}"


@pytest.mark.parametrize(
    ("path", "extra"),
    [(RUNTIME_LOCK, None), (DEV_LOCK, None), (DEV_LOCK, "dev")],
    ids=["runtime-has-runtime", "dev-has-runtime", "dev-has-dev"],
)
def test_every_declared_dependency_is_locked(path: Path, extra: str | None) -> None:
    locked = _versions(path)
    for declared in _declared(extra):
        name = declared.name.lower().replace("_", "-")
        assert name in locked, (
            f"{declared.name} is in pyproject.toml but not {path.name} — run: make lock"
        )


@pytest.mark.parametrize(
    ("path", "extra"),
    [(RUNTIME_LOCK, None), (DEV_LOCK, None), (DEV_LOCK, "dev")],
    ids=["runtime-has-runtime", "dev-has-runtime", "dev-has-dev"],
)
def test_locked_versions_satisfy_the_declared_ranges(path: Path, extra: str | None) -> None:
    # Catches the subtler drift: the package is still there, but pyproject's
    # floor moved and the lock was never regenerated.
    locked = _versions(path)
    for declared in _declared(extra):
        name = declared.name.lower().replace("_", "-")
        pinned = locked[name]
        assert declared.specifier.contains(pinned, prereleases=True), (
            f"{declared.name} is pinned at {pinned} in {path.name}, "
            f"which is outside pyproject's {declared.specifier} — run: make lock"
        )


def test_the_dev_lock_is_a_superset_of_the_runtime_lock() -> None:
    runtime = _versions(RUNTIME_LOCK)
    dev = _versions(DEV_LOCK)
    missing = sorted(set(runtime) - set(dev))
    assert not missing, f"in requirements.txt but not requirements-dev.txt: {missing}"


def test_the_two_locks_agree_on_shared_versions() -> None:
    # Installing the dev lock must give the same application as the runtime one,
    # or the tests are exercising versions no one will run in anger.
    runtime = _versions(RUNTIME_LOCK)
    dev = _versions(DEV_LOCK)
    for name, version in runtime.items():
        assert dev[name] == version, f"{name}: {version} in runtime, {dev[name]} in dev"


@pytest.mark.parametrize("path", [RUNTIME_LOCK, DEV_LOCK], ids=["runtime", "dev"])
def test_the_lock_installs_on_windows_and_on_linux(path: Path) -> None:
    """The markers must actually resolve on both platforms the scripts support.

    uvloop is the one that matters: it has no Windows wheels, so a lock compiled
    on Linux without ``--universal`` pins it unconditionally and every Windows
    install dies on it.
    """

    def installs_on(environment: dict[str, str]) -> set[str]:
        # A requirement with no marker installs everywhere. The first version of
        # this helper only considered requirements that *had* a marker, so an
        # unmarked uvloop — the exact breakage this test is named for — passed.
        return {
            requirement.name
            for requirement in _locked(path)
            if requirement.marker is None or requirement.marker.evaluate(environment)
        }

    on_windows = installs_on(WINDOWS)
    on_linux = installs_on(LINUX)

    for installed, label in ((on_windows, "Windows"), (on_linux, "Linux")):
        assert "fastapi" in installed, f"{path.name} installs no fastapi on {label}"
        assert "nicegui" in installed, f"{path.name} installs no nicegui on {label}"

    assert "uvloop" not in on_windows, (
        "uvloop would be installed on Windows, where it has no wheels"
    )
    assert "uvloop" in on_linux, (
        "uvloop is how uvicorn goes fast on Linux — it should still be there"
    )

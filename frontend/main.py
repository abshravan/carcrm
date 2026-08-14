"""NiceGUI entrypoint.

Runs as its own process alongside the API. Keeping them separate means the UI
can be restarted, scaled or replaced without touching the backend.
"""

from __future__ import annotations

import logging

from nicegui import ui

from backend.core.logging import configure_logging
from frontend.config import get_frontend_settings
from frontend.pages import (
    customers,
    home,
    jobs,
    kiosk,
    login,
    reception,
    technician,
    track,
    vehicles,
    workshop,
)

logger = logging.getLogger(__name__)


def main() -> None:
    """Register pages and start the NiceGUI server."""
    settings = get_frontend_settings()
    configure_logging()

    home.register()
    login.register()
    customers.register()
    vehicles.register()
    kiosk.register()
    jobs.register()
    reception.register()
    workshop.register()
    technician.register()
    track.register()

    logger.info(
        "Starting UI on %s:%s → API %s", settings.host, settings.port, settings.api_base_url
    )
    ui.run(
        title=settings.title,
        host=settings.host,
        port=settings.port,
        reload=settings.reload,
        show=False,
        favicon="🔧",
        # Signs the session cookie backing app.storage.user, where the access
        # token is held. Without it, NiceGUI refuses to use user storage.
        storage_secret=settings.storage_secret.get_secret_value(),
    )


main()

"""Domain models.

Every model must be imported here. Alembic's ``env.py`` imports this package to
populate ``Base.metadata``; a model that is not imported is invisible to
autogenerate, which will then propose dropping its table.
"""

from backend.models.customer import Customer
from backend.models.job import Job, JobSource, JobStatus, VisitReason
from backend.models.job_assignment import JobAssignment
from backend.models.job_status_event import JobStatusEvent
from backend.models.kiosk_device import KioskDevice
from backend.models.refresh_token import RefreshToken
from backend.models.user import User, UserRole
from backend.models.vehicle import Vehicle

__all__ = [
    "Customer",
    "Job",
    "JobAssignment",
    "JobSource",
    "JobStatusEvent",
    "JobStatus",
    "KioskDevice",
    "RefreshToken",
    "User",
    "UserRole",
    "Vehicle",
    "VisitReason",
]

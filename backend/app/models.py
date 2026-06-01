"""SQLAlchemy models - backward compatible imports.

Imports from feature module for backward compatibility.
"""

from app.features.tasks.models import SyncTask, SyncLog

__all__ = ["SyncTask", "SyncLog"]

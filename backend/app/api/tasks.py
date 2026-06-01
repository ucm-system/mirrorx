"""REST API routes - backward compatible imports.

Imports from feature module for backward compatibility.
"""

from app.features.tasks.controller import router

__all__ = ["router"]

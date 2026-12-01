"""SQLAlchemy models for sync tasks and execution logs."""

from datetime import datetime, timezone

from sqlalchemy import Boolean, Column, DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.orm import relationship

from app.database import Base


def _utcnow():
    return datetime.now(timezone.utc)


class SyncTask(Base):
    """Represents a container image sync task."""

    __tablename__ = "sync_tasks"

    id = Column(Integer, primary_key=True, index=True, autoincrement=True)
    source_image = Column(String(500), nullable=False)
    target_image = Column(String(500), nullable=False)
    schedule = Column(String(100), nullable=True, default="")  # cron expression, empty for one-time
    task_type = Column(String(20), nullable=False, default="scheduled", index=True)  # scheduled / once
    status = Column(String(20), nullable=False, default="active", index=True)  # active / paused / completed
    src_tls_verify = Column(Boolean, nullable=False, default=True)
    dest_tls_verify = Column(Boolean, nullable=False, default=True)
    last_run_time = Column(DateTime, nullable=True)
    last_status = Column(String(20), nullable=True, default="")  # success / failed
    # Repo-sync fields (nullable for regular image tasks).
    source_repo = Column(String(500), nullable=True)  # e.g. quay.io/ascend or quay.io/ascend/vllm-ascend
    target_repo = Column(String(500), nullable=True)  # target prefix, e.g. registry.example.com/ascend
    repo_scope = Column(String(20), nullable=True)  # image (all tags) / namespace (all repos under it)
    tag_filter = Column(String(200), nullable=True)  # optional regex on tags
    parent_id = Column(Integer, nullable=True, index=True)  # child tasks of a repo-sync task
    created_at = Column(DateTime, nullable=False, default=_utcnow)
    updated_at = Column(DateTime, nullable=False, default=_utcnow, onupdate=_utcnow)

    logs = relationship("SyncLog", back_populates="task", cascade="all, delete-orphan")


class SyncLog(Base):
    """Stores execution history for a sync task."""

    __tablename__ = "sync_logs"

    id = Column(Integer, primary_key=True, index=True, autoincrement=True)
    task_id = Column(Integer, ForeignKey("sync_tasks.id"), nullable=False, index=True)
    started_at = Column(DateTime, nullable=False, default=_utcnow)
    finished_at = Column(DateTime, nullable=True)
    status = Column(String(20), nullable=False, default="running")  # running / success / failed
    output = Column(Text, nullable=True, default="")
    error = Column(Text, nullable=True, default="")

    task = relationship("SyncTask", back_populates="logs")
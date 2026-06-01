"""Tests for scheduler: cron validation, job management."""

import pytest
from unittest.mock import patch, MagicMock

from app.scheduler import (
    _validate_cron,
    get_cron_description,
    add_job,
    remove_job,
    resume_job,
)


class TestValidateCron:
    """Validate cron expression checking."""

    def test_valid_standard_cron(self):
        assert _validate_cron("0 2 * * *") is True

    def test_valid_every_30_min(self):
        assert _validate_cron("*/30 * * * *") is True

    def test_valid_complex(self):
        assert _validate_cron("0 9-17 * * 1-5") is True

    def test_invalid_too_few_fields(self):
        assert _validate_cron("* * *") is False

    def test_invalid_too_many_fields(self):
        assert _validate_cron("* * * * * * *") is False

    def test_invalid_characters(self):
        assert _validate_cron("abc def * * *") is False

    def test_empty_string(self):
        assert _validate_cron("") is False


class TestGetCronDescription:
    """Validate human-readable cron descriptions."""

    def test_returns_description(self):
        """Valid cron gets a human-readable description."""
        desc = get_cron_description("0 2 * * *")
        assert len(desc) > 0
        # cron-descriptor returns something like "At 02:00 AM"
        assert desc != "0 2 * * *"

    def test_fallback_on_invalid(self):
        """Invalid cron returns the original expression."""
        desc = get_cron_description("invalid")
        assert desc == "invalid"


class TestSchedulerJobManagement:
    """Validate add/remove/resume job operations."""

    @patch("app.scheduler.scheduler")
    def test_add_job(self, mock_scheduler):
        """add_job registers a new cron job."""
        mock_scheduler.get_job.return_value = None
        add_job(1, "0 2 * * *")
        mock_scheduler.add_job.assert_called_once()
        call_kwargs = mock_scheduler.add_job.call_args
        assert call_kwargs.kwargs["id"] == "sync_task_1"

    @patch("app.scheduler.scheduler")
    def test_remove_job(self, mock_scheduler):
        """remove_job removes an existing job."""
        mock_scheduler.get_job.return_value = MagicMock()
        remove_job(1)
        mock_scheduler.remove_job.assert_called_once_with("sync_task_1")

    @patch("app.scheduler.scheduler")
    def test_remove_nonexistent_job(self, mock_scheduler):
        """Removing a job that doesn't exist is a no-op."""
        mock_scheduler.get_job.return_value = None
        remove_job(999)
        mock_scheduler.remove_job.assert_not_called()

    @patch("app.scheduler.scheduler")
    def test_resume_job(self, mock_scheduler):
        """resume_job re-adds the job to scheduler."""
        mock_scheduler.get_job.return_value = None
        resume_job(1, "0 3 * * *")
        mock_scheduler.add_job.assert_called_once()

    @patch("app.scheduler.scheduler")
    def test_add_job_replaces_existing(self, mock_scheduler):
        """add_job removes existing job before adding new one."""
        mock_scheduler.get_job.return_value = MagicMock()
        add_job(1, "0 4 * * *")
        mock_scheduler.remove_job.assert_called_once_with("sync_task_1")
        mock_scheduler.add_job.assert_called_once()

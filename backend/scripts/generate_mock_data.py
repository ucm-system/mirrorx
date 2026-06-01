"""
Generate mock data for MirrorX to demonstrate pagination and statistics.

Creates diverse sync tasks with different statuses, types, and execution results.
Run this script in the backend directory with virtual environment activated.

Usage:
    cd backend
    call venv\Scripts\activate.bat  (Windows)
    python scripts/generate_mock_data.py
"""

import random
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

# Add backend to path
sys.path.insert(0, str(Path(__file__).parent.parent))

from app.database import SessionLocal, init_db
from app.models import SyncTask, SyncLog


# Mock image sources
IMAGE_SOURCES = [
    "docker.io/library/nginx:{}",
    "docker.io/library/redis:{}",
    "docker.io/library/postgres:{}",
    "docker.io/library/mongo:{}",
    "docker.io/library/mysql:{}",
    "docker.io/library/node:{}",
    "docker.io/library/python:{}",
    "docker.io/library/golang:{}",
    "docker.io/library/rust:{}",
    "docker.io/library/java:{}",
    "quay.io/prometheus/prometheus:{}",
    "quay.io/grafana/grafana:{}",
    "ghcr.io/github/super-linter:{}",
    "docker.io/bitnami/kafka:{}",
    "docker.io/elastic/elasticsearch:{}",
    "docker.io/library/ubuntu:{}",
    "docker.io/library/alpine:{}",
    "docker.io/library/busybox:{}",
    "docker.io/library/debian:{}",
    "docker.io/library/centos:{}",
]

# Tag versions
TAGS = [
    "latest",
    "stable",
    "alpine",
    "slim",
    "v1.0",
    "v2.0",
    "v3.0",
    "7-alpine",
    "14-alpine",
    "15-buster",
    "16-alpine",
    "17",
    "18",
    "19",
    "20",
    "2024.01",
    "2024.02",
    "2025.01",
]

# Target registry
TARGET_REGISTRY = "registry.dev.huawei.com/flash_stor"


def random_date(days_back=30):
    """Generate random datetime within last N days."""
    now = datetime.now(timezone.utc)
    random_days = random.randint(0, days_back)
    random_hours = random.randint(0, 23)
    random_minutes = random.randint(0, 59)
    return now - timedelta(days=random_days, hours=random_hours, minutes=random_minutes)


def generate_mock_tasks(num_tasks=150):
    """Generate mock sync tasks."""
    tasks = []

    for i in range(1, num_tasks + 1):
        # Random image
        source_template = random.choice(IMAGE_SOURCES)
        tag = random.choice(TAGS)
        source_image = source_template.format(tag)

        # Extract image name for target
        image_name = source_image.split("/")[-1]
        target_image = f"{TARGET_REGISTRY}/{image_name}"

        # Random task type (70% once, 30% scheduled)
        task_type = random.choices(["once", "scheduled"], weights=[70, 30])[0]

        # Random status distribution
        status_weights = {
            "active": 50,
            "paused": 20,
            "completed": 30,
        }
        status = random.choices(
            list(status_weights.keys()),
            weights=list(status_weights.values())
        )[0]

        # Schedule for scheduled tasks
        schedule = None
        if task_type == "scheduled":
            schedule_options = [
                "0 2 * * *",  # Daily at 2am
                "0 */6 * * *",  # Every 6 hours
                "0 9 * * 1-5",  # Weekdays at 9am
                "*/30 * * * *",  # Every 30 minutes
                "0 0 * * 0",  # Weekly on Sunday
            ]
            schedule = random.choice(schedule_options)

        # Last execution status (more realistic distribution)
        last_status_weights = {
            "success": 60,
            "failed": 15,
            "running": 5,
            None: 20,  # Never executed
        }
        last_status = random.choices(
            list(last_status_weights.keys()),
            weights=list(last_status_weights.values())
        )[0]

        # Last run time
        last_run_time = None
        if last_status is not None:
            last_run_time = random_date(15)

        # Created time (older than last run)
        created_at = random_date(30)
        if last_run_time and last_run_time < created_at:
            created_at = last_run_time - timedelta(days=random.randint(1, 5))

        task = SyncTask(
            source_image=source_image,
            target_image=target_image,
            schedule=schedule or "",
            task_type=task_type,
            status=status,
            src_tls_verify=False,
            dest_tls_verify=False,
            last_run_time=last_run_time,
            last_status=last_status or "",
            created_at=created_at,
            updated_at=created_at,
        )
        tasks.append(task)

    return tasks


def generate_mock_logs(tasks):
    """Generate mock execution logs for tasks."""
    logs = []

    for task in tasks:
        if not task.last_status or task.last_status == "":
            continue

        # Generate 1-5 logs per task
        num_logs = random.randint(1, 5)

        for i in range(num_logs):
            started_at = random_date(15)
            duration_minutes = random.randint(1, 10)
            finished_at = started_at + timedelta(minutes=duration_minutes)

            # Status matches task's last status for most recent log
            if i == 0:
                log_status = task.last_status
            else:
                log_status = random.choices(
                    ["success", "failed"],
                    weights=[70, 30]
                )[0]

            # Generate mock output
            output_lines = [
                "Starting sync operation...",
                f"Copying blob sha256:{random_hex(64)}",
                f"Copying config sha256:{random_hex(64)}",
                "Writing manifest",
                "Storing signatures",
                "Sync completed successfully!" if log_status == "success" else "",
            ]

            if log_status == "failed":
                output_lines.append(f"ERROR: Failed to sync - {random.choice(['connection refused', 'timeout', 'authentication failed', 'image not found'])}")

            output = "\n".join([line for line in output_lines if line])

            log = SyncLog(
                task_id=task.id,
                started_at=started_at,
                finished_at=finished_at if log_status != "running" else None,
                status=log_status,
                output=output,
                error="" if log_status == "success" else "Sync failed" if log_status == "failed" else "",
            )
            logs.append(log)

    return logs


def random_hex(length):
    """Generate random hex string."""
    return ''.join(random.choices('0123456789abcdef', k=length))


def main():
    """Generate and insert mock data."""
    print("=" * 60)
    print("MirrorX Mock Data Generator")
    print("=" * 60)
    print()

    # Initialize database
    print("[1/3] Initializing database...")
    init_db()

    # Create session
    db = SessionLocal()

    try:
        # Check existing data
        existing_count = db.query(SyncTask).count()
        if existing_count > 0:
            print(f"Database already has {existing_count} tasks.")
            print("Adding more mock data anyway...")
            # Auto-confirm for automated runs

        # Generate tasks
        print("[2/3] Generating 150 mock tasks...")
        tasks = generate_mock_tasks(150)

        # Insert tasks
        db.add_all(tasks)
        db.commit()

        # Refresh to get IDs
        for task in tasks:
            db.refresh(task)

        print(f"   Created {len(tasks)} tasks")

        # Generate logs
        print("[3/3] Generating execution logs...")
        logs = generate_mock_logs(tasks)

        # Insert logs
        db.add_all(logs)
        db.commit()

        print(f"   Created {len(logs)} execution logs")

        # Show statistics
        print()
        print("=" * 60)
        print("Mock Data Statistics")
        print("=" * 60)

        from sqlalchemy import func

        stats = db.query(
            SyncTask.status,
            func.count(SyncTask.id)
        ).group_by(SyncTask.status).all()

        print("\nTask Status Distribution:")
        for status, count in stats:
            print(f"   {status:12s}: {count:3d} tasks")

        type_stats = db.query(
            SyncTask.task_type,
            func.count(SyncTask.id)
        ).group_by(SyncTask.task_type).all()

        print("\nTask Type Distribution:")
        for task_type, count in type_stats:
            print(f"   {task_type:12s}: {count:3d} tasks")

        last_status_stats = db.query(
            SyncTask.last_status,
            func.count(SyncTask.id)
        ).filter(
            SyncTask.last_status != ""
        ).group_by(SyncTask.last_status).all()

        print("\nLast Execution Status:")
        for last_status, count in last_status_stats:
            print(f"   {last_status:12s}: {count:3d} tasks")

        total_tasks = db.query(SyncTask).count()
        total_logs = db.query(SyncLog).count()

        print(f"\nTotal: {total_tasks} tasks, {total_logs} logs")
        print()
        print("✓ Mock data generated successfully!")
        print()
        print("You can now test pagination at: http://localhost:3000")
        print("Stats will show:")
        print(f"   - Total: {total_tasks}")
        print(f"   - Active: ~{sum(c for s, c in stats if s == 'active')}")
        print(f"   - Success: ~{sum(c for s, c in last_status_stats if s == 'success')}")
        print(f"   - Failed: ~{sum(c for s, c in last_status_stats if s == 'failed')}")

    except Exception as e:
        print(f"\nERROR: {e}")
        db.rollback()
        raise
    finally:
        db.close()


if __name__ == "__main__":
    main()
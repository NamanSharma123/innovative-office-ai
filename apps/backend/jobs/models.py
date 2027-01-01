"""Job and recent-file state. Paths and job parameters are never returned by the API."""

from django.db import models


class JobState(models.TextChoices):
    QUEUED = "queued"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELLED = "cancelled"


ACTIVE_STATES = (JobState.QUEUED, JobState.RUNNING)


class Job(models.Model):
    id = models.CharField(primary_key=True, max_length=32)
    kind = models.CharField(max_length=64)
    state = models.CharField(max_length=10, choices=JobState.choices, default=JobState.QUEUED)
    cancel_requested = models.BooleanField(default=False)
    progress = models.PositiveSmallIntegerField(default=0)
    params = models.JSONField(default=dict)
    result = models.JSONField(null=True)
    error_code = models.CharField(max_length=64, blank=True, default="")
    idempotency_key = models.CharField(max_length=64, null=True, unique=True)
    created_at = models.DateTimeField()
    started_at = models.DateTimeField(null=True)
    finished_at = models.DateTimeField(null=True)

    class Meta:
        indexes = [
            # Dispatcher and queue-depth queries.
            models.Index(fields=["state", "created_at"], name="job_state_created"),
            # Newest-first listing and history pruning.
            models.Index(fields=["created_at"], name="job_created"),
        ]


class RecentFile(models.Model):
    path = models.TextField(unique=True)
    name = models.CharField(max_length=255)
    opened_at = models.DateTimeField()
    pinned = models.BooleanField(default=False, db_default=False)
    favorite = models.BooleanField(default=False, db_default=False)
    # When this application made the file, and when it last opened it. Empty if it never did.
    created_at = models.DateTimeField(null=True)
    last_opened_at = models.DateTimeField(null=True)

    class Meta:
        indexes = [models.Index(fields=["opened_at"], name="recent_opened")]

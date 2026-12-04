"""Exceptions shared by the worker runtime and its handlers.

Handlers signal *how* a job failed by the exception type they raise:

- ``RetryableJobError``: a transient problem (GPU busy, network blip). The command
  centre may automatically retry the job, up to its attempt limit.
- ``FatalJobError``: retrying will not help (bad parameters, unsupported request).
- ``JobCancelled``: the job was cancelled or its lease was lost; stop quietly.
"""

from __future__ import annotations


class WorkerError(Exception):
    """Base class for worker runtime errors."""


class JobError(WorkerError):
    """A job could not be completed."""

    code = "job_error"
    retryable = False

    def __init__(self, message: str, *, code: str | None = None) -> None:
        super().__init__(message)
        if code:
            self.code = code


class RetryableJobError(JobError):
    code = "transient_error"
    retryable = True


class FatalJobError(JobError):
    code = "fatal_error"
    retryable = False


class JobCancelled(WorkerError):
    """Raised inside a handler when the job must stop (cancelled, lease lost, timeout)."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


class TransportError(WorkerError):
    """The worker could not talk to the job source."""


class RequestRejected(TransportError):
    """The command centre understood the request and refused it (HTTP 4xx other than 409).

    Retrying the same request will not help: for example an output failed validation,
    or the worker token is wrong.
    """

    def __init__(self, message: str, status: int) -> None:
        super().__init__(message)
        self.status = status


class LeaseLostError(TransportError):
    """The command centre no longer recognises this worker's lease on the job.

    This happens when the lease expired and the job was re-queued, or the job was
    cancelled. The worker must stop and must not report a result.
    """


class ProtocolError(WorkerError):
    """A manifest or response did not match the expected protocol."""

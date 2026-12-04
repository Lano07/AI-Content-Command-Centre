"""HTTP transport: a local worker pulling jobs from the command centre API.

Uses only ``urllib`` so the worker has no dependencies. The worker token is
sent as a bearer token; the per-job lease token proves the job is assigned to
this worker. Neither is ever logged.
"""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

from accc_worker import PROTOCOL
from accc_worker.errors import LeaseLostError, ProtocolError, RequestRejected, TransportError
from accc_worker.protocol import InputRef, JobManifest
from accc_worker.transport import HeartbeatResult, UploadedOutput

LEASE_HEADER = "X-ACCC-Lease"


class HttpTransport:
    def __init__(
        self,
        server: str,
        token: str,
        *,
        timeout: float = 30.0,
        retries: int = 3,
        retry_delay: float = 1.0,
    ) -> None:
        parsed = urllib.parse.urlparse(server)
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            raise ValueError(f"server must be an http(s) URL, got {server!r}")
        if parsed.scheme == "http" and parsed.hostname not in {"127.0.0.1", "localhost", "::1"}:
            raise ValueError(
                "plain http is only allowed for localhost; use https for remote servers"
            )
        if not token:
            raise ValueError("worker token is empty")
        self.server = server.rstrip("/")
        self._token = token
        self.timeout = timeout
        self.retries = retries
        self.retry_delay = retry_delay

    # -- low-level -----------------------------------------------------------
    def _request(
        self,
        method: str,
        path: str,
        *,
        body: bytes | None = None,
        headers: dict[str, str] | None = None,
        lease: str | None = None,
        retry: bool = True,
    ) -> tuple[int, Any]:
        url = f"{self.server}{path}"
        all_headers = {"Authorization": f"Bearer {self._token}", "Accept": "application/json"}
        if lease:
            all_headers[LEASE_HEADER] = lease
        all_headers.update(headers or {})
        attempts = self.retries + 1 if retry else 1
        last_error: Exception | None = None
        for attempt in range(attempts):
            request = urllib.request.Request(  # noqa: S310 - scheme validated in __init__
                url, data=body, headers=all_headers, method=method
            )
            try:
                with urllib.request.urlopen(request, timeout=self.timeout) as response:  # noqa: S310
                    raw = response.read()
                    status = response.status
                    return status, (json.loads(raw) if raw else None)
            except urllib.error.HTTPError as error:
                raw = error.read()
                try:
                    payload = json.loads(raw) if raw else None
                except json.JSONDecodeError:
                    payload = {"detail": raw.decode("utf-8", "replace")[:500]}
                if error.code == 409:
                    raise LeaseLostError(_detail_message(payload)) from None
                if error.code >= 500 and attempt + 1 < attempts:
                    last_error = TransportError(f"{method} {path}: HTTP {error.code}")
                    time.sleep(self.retry_delay * (2**attempt))
                    continue
                message = f"{method} {path}: HTTP {error.code}: {_detail_message(payload)}"
                if 400 <= error.code < 500:
                    raise RequestRejected(message, error.code) from None
                raise TransportError(message) from None
            except (urllib.error.URLError, TimeoutError, ConnectionError) as error:
                last_error = TransportError(f"{method} {path}: {error}")
                if attempt + 1 < attempts:
                    time.sleep(self.retry_delay * (2**attempt))
                    continue
        raise last_error or TransportError(f"{method} {path} failed")

    def _json(self, method: str, path: str, payload: dict[str, Any], **kwargs: Any) -> Any:
        body = json.dumps(payload).encode("utf-8")
        _, data = self._request(
            method, path, body=body, headers={"Content-Type": "application/json"}, **kwargs
        )
        return data

    # -- Transport interface -------------------------------------------------
    def claim(self, worker_id: str, providers: list[str], engines: list[str]) -> JobManifest | None:
        body = json.dumps(
            {
                "worker_id": worker_id,
                "providers": providers,
                "engines": engines,
                "protocol": PROTOCOL,
            }
        ).encode("utf-8")
        status, data = self._request(
            "POST", "/api/worker/claim", body=body, headers={"Content-Type": "application/json"}
        )
        if status == 204 or not data:
            return None
        try:
            return JobManifest.from_dict(data)
        except ProtocolError:
            raise
        except Exception as error:  # pragma: no cover - defensive
            raise ProtocolError(f"invalid manifest: {error}") from error

    def heartbeat(
        self, job: JobManifest, phase: str, progress: float, message: str
    ) -> HeartbeatResult:
        data = self._json(
            "POST",
            f"/api/worker/jobs/{job.job_id}/heartbeat",
            {"phase": phase, "progress": progress, "message": message},
            lease=job.lease.token,
            retry=False,
        )
        return HeartbeatResult(
            lease_expires_at=str(data.get("lease_expires_at", "")),
            cancel_requested=bool(data.get("cancel_requested", False)),
        )

    def download_input(self, job: JobManifest, item: InputRef, destination: Path) -> None:
        """Stream one input file to ``destination`` (the runner checks size and sha256)."""
        url = (
            f"{self.server}/api/worker/jobs/{job.job_id}/inputs/{urllib.parse.quote(item.asset_id)}"
        )
        headers = {"Authorization": f"Bearer {self._token}", LEASE_HEADER: job.lease.token}
        partial = destination.with_name(destination.name + ".part")
        last_error: Exception | None = None
        for attempt in range(self.retries + 1):
            request = urllib.request.Request(url, headers=headers, method="GET")  # noqa: S310
            try:
                with (
                    urllib.request.urlopen(request, timeout=self.timeout) as response,  # noqa: S310
                    partial.open("wb") as handle,
                ):
                    while chunk := response.read(1024 * 1024):
                        handle.write(chunk)
                partial.replace(destination)
                return
            except urllib.error.HTTPError as error:
                raw = error.read()
                try:
                    payload = json.loads(raw) if raw else None
                except json.JSONDecodeError:
                    payload = {"detail": raw.decode("utf-8", "replace")[:500]}
                if error.code == 409:
                    raise LeaseLostError(_detail_message(payload)) from None
                if error.code >= 500 and attempt < self.retries:
                    last_error = TransportError(f"GET input {item.asset_id}: HTTP {error.code}")
                    time.sleep(self.retry_delay * (2**attempt))
                    continue
                message = (
                    f"GET input {item.asset_id}: HTTP {error.code}: {_detail_message(payload)}"
                )
                if 400 <= error.code < 500:
                    raise RequestRejected(message, error.code) from None
                raise TransportError(message) from None
            except (urllib.error.URLError, TimeoutError, ConnectionError) as error:
                last_error = TransportError(f"GET input {item.asset_id}: {error}")
                if attempt < self.retries:
                    time.sleep(self.retry_delay * (2**attempt))
                    continue
            finally:
                partial.unlink(missing_ok=True)
        raise last_error or TransportError(f"GET input {item.asset_id} failed")

    def upload_output(self, job: JobManifest, output: UploadedOutput, path: Path) -> None:
        quoted = urllib.parse.quote(output.filename, safe="")
        self._request(
            "PUT",
            f"/api/worker/jobs/{job.job_id}/outputs/{quoted}",
            body=path.read_bytes(),
            headers={
                "Content-Type": output.media_type,
                "X-ACCC-Output-Role": output.role,
                "X-ACCC-SHA256": output.sha256,
            },
            lease=job.lease.token,
        )

    def complete(
        self,
        job: JobManifest,
        outputs: list[UploadedOutput],
        metrics: dict[str, Any],
        log_tail: str,
    ) -> dict[str, Any]:
        return self._json(
            "POST",
            f"/api/worker/jobs/{job.job_id}/complete",
            {"outputs": [o.to_dict() for o in outputs], "metrics": metrics, "log_tail": log_tail},
            lease=job.lease.token,
        )

    def fail(
        self, job: JobManifest, code: str, message: str, retryable: bool, log_tail: str
    ) -> dict[str, Any]:
        return self._json(
            "POST",
            f"/api/worker/jobs/{job.job_id}/fail",
            {
                "error": {"code": code, "message": message[:2000]},
                "retryable": retryable,
                "log_tail": log_tail,
            },
            lease=job.lease.token,
        )


def _detail_message(payload: Any) -> str:
    if isinstance(payload, dict):
        detail = payload.get("detail", payload)
        if isinstance(detail, dict):
            return str(detail.get("message") or detail.get("code") or detail)
        return str(detail)
    return str(payload)

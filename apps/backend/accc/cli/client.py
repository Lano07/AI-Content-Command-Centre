"""HTTP client for the command centre API, used by the agent commands.

It authenticates with the agent token, so everything it does is limited to the
agent role: it can create projects and jobs, but never decide approvals or
change providers.
"""

from __future__ import annotations

from typing import Any

import httpx2

from accc.config import LOOPBACK_HOSTS, Settings


class ApiError(Exception):
    def __init__(self, status: int, message: str, detail: Any = None) -> None:
        super().__init__(message)
        self.status = status
        self.detail = detail


def default_server(settings: Settings) -> str:
    host = settings.host if settings.host in LOOPBACK_HOSTS else "127.0.0.1"
    if ":" in host and not host.startswith("["):
        host = f"[{host}]"
    return f"http://{host}:{settings.port}"


class ApiClient:
    def __init__(self, server: str, token: str, *, timeout: float = 30.0) -> None:
        self._client = httpx2.Client(
            base_url=server.rstrip("/"),
            headers={"Authorization": f"Bearer {token}", "Accept": "application/json"},
            timeout=timeout,
        )

    def close(self) -> None:
        self._client.close()

    def __enter__(self) -> ApiClient:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    def request(self, method: str, path: str, **kwargs: Any) -> Any:
        try:
            response = self._client.request(method, f"/api{path}", **kwargs)
        except httpx2.TransportError as error:
            raise ApiError(
                0,
                f"cannot reach the command centre at {self._client.base_url} ({error}). "
                "Is `uv run accc serve` running?",
            ) from None
        if response.status_code == 204:
            return None
        try:
            payload = response.json()
        except ValueError:
            payload = {"detail": response.text[:500]}
        if response.is_error:
            detail = payload.get("detail") if isinstance(payload, dict) else payload
            if isinstance(detail, dict):
                message = detail.get("message", str(detail))
                extra = detail.get("problems") or detail.get("reasons")
                if extra:
                    message += "\n" + "\n".join(
                        f"  - {item['message'] if isinstance(item, dict) else item}"
                        for item in extra
                    )
            elif isinstance(detail, list):
                message = "; ".join(
                    f"{'.'.join(str(p) for p in item.get('loc', []))}: {item.get('msg')}"
                    for item in detail
                    if isinstance(item, dict)
                )
            else:
                message = str(detail)
            raise ApiError(response.status_code, message, detail)
        return payload

    def get(self, path: str, **params: Any) -> Any:
        clean = {k: v for k, v in params.items() if v is not None}
        return self.request("GET", path, params=clean)

    def post(self, path: str, body: dict[str, Any] | None = None) -> Any:
        return self.request("POST", path, json=body or {})

    def patch(self, path: str, body: dict[str, Any]) -> Any:
        return self.request("PATCH", path, json=body)

    def download(self, path: str) -> bytes:
        """The raw bytes of a file route (for example an asset's content)."""
        try:
            response = self._client.get(f"/api{path}")
        except httpx2.TransportError as error:
            raise ApiError(0, f"cannot reach the command centre ({error})") from None
        if response.is_error:
            raise ApiError(response.status_code, response.text[:300])
        return response.content

from __future__ import annotations

import asyncio
import time
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from typing import Any

import httpx

from .config import Settings, sanitize_api_key

TERMINAL_RUN_STATUSES = frozenset({"succeeded", "failed", "canceled", "cancelled"})
RETRYABLE_STATUSES = frozenset({429, 503})
DEFAULT_ACTION_MAJOR = "1"


def parse_retry_after(header_value: str | None, *, max_delay_s: float = 5.0) -> float | None:
    """Parse an HTTP Retry-After header (seconds or HTTP-date), capped at max_delay_s."""
    if not header_value:
        return None
    raw = header_value.strip()
    if not raw:
        return None
    try:
        secs = float(raw)
        return max(0.0, min(max_delay_s, secs))
    except ValueError:
        pass
    try:
        dt = parsedate_to_datetime(raw)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        delta = (dt - datetime.now(timezone.utc)).total_seconds()
        return max(0.0, min(max_delay_s, delta))
    except (TypeError, ValueError):
        return None


def normalize_action_ref(ref: str) -> str:
    cleaned = ref.strip()
    if "@" in cleaned:
        return cleaned
    return f"{cleaned}@{DEFAULT_ACTION_MAJOR}"


class B3IQError(Exception):
    """Structured error returned when an upstream B3IQ API call fails."""

    def __init__(
        self,
        *,
        status: int,
        code: str,
        detail: str,
        endpoint: str,
    ) -> None:
        super().__init__(f"{code} ({status}) on {endpoint}: {detail}")
        self.status = status
        self.code = code
        self.detail = detail
        self.endpoint = endpoint

    def to_dict(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "code": self.code,
            "detail": self.detail,
            "endpoint": self.endpoint,
        }


class B3IQClient:
    """Async client for B3IQ's in-sandbox or API-key gateway."""

    def __init__(
        self,
        settings: Settings,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
        max_retries: int | None = None,
        retry_base_delay_s: float | None = None,
        retry_max_delay_s: float | None = None,
        video_poll_interval_s: float = 1.0,
    ) -> None:
        self.settings = settings
        self.base_url = settings.b3iq_api_url
        self._max_retries = settings.max_retries if max_retries is None else max(0, max_retries)
        self._retry_base_delay_s = (
            settings.retry_base_delay_s if retry_base_delay_s is None else max(0.0, retry_base_delay_s)
        )
        self._retry_max_delay_s = (
            settings.retry_max_delay_s if retry_max_delay_s is None else max(0.0, retry_max_delay_s)
        )
        self._video_poll_interval_s = max(0.0, video_poll_interval_s)
        self._client = httpx.AsyncClient(
            base_url=self.base_url,
            transport=transport,
            timeout=httpx.Timeout(connect=10.0, read=120.0, write=30.0, pool=10.0),
        )

    async def aclose(self) -> None:
        await self._client.aclose()

    def _headers(
        self,
        *,
        for_infer: bool = False,
        content_type: str = "application/json",
        traceparent: str | None = None,
    ) -> dict[str, str]:
        headers: dict[str, str] = {"content-type": content_type}
        key = sanitize_api_key(self.settings.b3iq_api_key)
        if key:
            headers["authorization"] = f"Bearer {key}"
        elif for_infer:
            headers["authorization"] = "Bearer in-sandbox"
        if traceparent:
            headers["traceparent"] = traceparent
        return headers

    def _compute_retry_delay(self, attempt: int, retry_after_header: str | None) -> float:
        parsed = parse_retry_after(retry_after_header, max_delay_s=self._retry_max_delay_s)
        if parsed is not None:
            return parsed
        return min(self._retry_max_delay_s, self._retry_base_delay_s * (2**attempt))

    async def _request(
        self,
        method: str,
        path: str,
        *,
        json_body: Any = None,
        content: bytes | str | None = None,
        content_type: str = "application/json",
        for_infer: bool = False,
        timeout_s: float = 65.0,
        traceparent: str | None = None,
    ) -> dict[str, Any]:
        headers = self._headers(
            for_infer=for_infer,
            content_type=content_type,
            traceparent=traceparent,
        )
        resp: httpx.Response | None = None
        for attempt in range(self._max_retries + 1):
            try:
                if content is not None:
                    resp = await self._client.request(
                        method,
                        path,
                        content=content,
                        headers=headers,
                        timeout=timeout_s,
                    )
                else:
                    resp = await self._client.request(
                        method,
                        path,
                        json=json_body,
                        headers=headers,
                        timeout=timeout_s,
                    )
            except httpx.TimeoutException as exc:
                raise B3IQError(
                    status=504,
                    code="upstream_timeout",
                    detail=f"Request to B3IQ timed out after {timeout_s:.0f}s",
                    endpoint=path,
                ) from exc
            except httpx.HTTPError as exc:
                raise B3IQError(
                    status=502,
                    code="upstream_unreachable",
                    detail=f"Could not reach B3IQ gateway at {self.base_url}: {exc}",
                    endpoint=path,
                ) from exc

            if resp.status_code in RETRYABLE_STATUSES and attempt < self._max_retries:
                delay = self._compute_retry_delay(attempt, resp.headers.get("retry-after"))
                if delay > 0:
                    await asyncio.sleep(delay)
                continue
            break

        assert resp is not None
        if resp.status_code == 204 or not resp.content:
            if resp.is_success:
                return {}
            raise B3IQError(
                status=resp.status_code,
                code=f"http_{resp.status_code}",
                detail=resp.reason_phrase or "Upstream error",
                endpoint=path,
            )

        try:
            data = resp.json()
        except ValueError:
            data = {"detail": resp.text[:400]}

        if not resp.is_success:
            err = data.get("error") if isinstance(data, dict) else None
            if isinstance(err, dict):
                code = str(err.get("code") or err.get("type") or f"http_{resp.status_code}")
                detail = str(err.get("message") or err.get("detail") or resp.reason_phrase)
            elif isinstance(data, dict):
                code = str(data.get("code") or f"http_{resp.status_code}")
                detail = str(data.get("detail") or data.get("message") or resp.reason_phrase)
            else:
                code = f"http_{resp.status_code}"
                detail = str(data)[:300]
            raise B3IQError(
                status=resp.status_code,
                code=code,
                detail=detail,
                endpoint=path,
            )

        return data if isinstance(data, dict) else {"data": data}

    async def chat_completion(
        self,
        messages: list[dict[str, str]],
        *,
        model: str | None = None,
        temperature: float = 0.2,
        max_tokens: int = 2400,
        traceparent: str | None = None,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "model": model or self.settings.b3iq_model,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
        }
        data = await self._request(
            "POST",
            "/v1/infer/chat/completions",
            json_body=payload,
            for_infer=True,
            timeout_s=120.0,
            traceparent=traceparent,
        )
        choices = data.get("choices") or []
        content = ""
        if choices and isinstance(choices[0], dict):
            msg = choices[0].get("message") or {}
            content = str(msg.get("content") or "")
        return {
            "content": content,
            "model": data.get("model") or payload["model"],
            "usage": data.get("usage") or {},
        }

    async def vision_search(
        self,
        query: str,
        *,
        limit: int = 6,
        freshness: str | None = None,
        traceparent: str | None = None,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {"query": query, "limit": max(1, min(20, limit))}
        if freshness in {"day", "week", "month", "year"}:
            payload["freshness"] = freshness
        return await self._request(
            "POST",
            "/v1/vision/search",
            json_body=payload,
            timeout_s=45.0,
            traceparent=traceparent,
        )

    async def vision_scrape(
        self,
        url: str,
        *,
        only_main_content: bool = True,
        traceparent: str | None = None,
    ) -> dict[str, Any]:
        return await self._request(
            "POST",
            "/v1/vision/scrape",
            json_body={
                "url": url,
                "formats": ["markdown"],
                "only_main_content": only_main_content,
            },
            timeout_s=65.0,
            traceparent=traceparent,
        )

    async def run_routine(
        self,
        name: str,
        input_data: dict[str, Any],
        *,
        wait_s: int = 55,
        poll_timeout_s: float = 90.0,
        poll_interval_s: float = 1.0,
        traceparent: str | None = None,
    ) -> dict[str, Any]:
        deadline = time.monotonic() + poll_timeout_s
        run = await self._request(
            "POST",
            f"/v1/routines/{name}/runs?wait={max(1, min(60, wait_s))}",
            json_body={"input": input_data},
            timeout_s=float(wait_s + 15),
            traceparent=traceparent,
        )
        while run.get("status") not in TERMINAL_RUN_STATUSES and time.monotonic() < deadline:
            run_id = run.get("id")
            if not run_id:
                break
            await asyncio.sleep(poll_interval_s)
            run = await self._request(
                "GET",
                f"/v1/routines/runs/{run_id}",
                timeout_s=15.0,
                traceparent=traceparent,
            )
        return run

    async def call_action(
        self,
        ref: str,
        input_data: dict[str, Any],
        *,
        timeout_s: float = 45.0,
        traceparent: str | None = None,
    ) -> dict[str, Any]:
        return await self._request(
            "POST",
            "/v1/actions/call",
            json_body={"ref": normalize_action_ref(ref), "input": input_data},
            timeout_s=timeout_s,
            traceparent=traceparent,
        )

    async def create_hands_sandbox(
        self,
        *,
        vcpu: int = 1,
        memory_mib: int = 1024,
        timeout_s: int = 180,
        metadata: dict[str, str] | None = None,
        traceparent: str | None = None,
    ) -> dict[str, Any]:
        """Spawn an isolated code-interpreter hands sandbox: egress deny, no secrets, no grant."""
        tags = {
            "b3os.item": "sandbox/hands",
            "b3os.app": "deep-research",
        }
        if self.settings.b3iq_sandbox_id:
            tags["head"] = self.settings.b3iq_sandbox_id
        if metadata:
            tags.update(metadata)
        payload = {
            "template": "code-interpreter",
            "vcpu": vcpu,
            "memory_mib": memory_mib,
            "timeout_s": timeout_s,
            "on_idle": "stop",
            "egress": {"mode": "deny"},
            "metadata": tags,
        }
        return await self._request(
            "POST",
            "/v1/sandboxes",
            json_body=payload,
            timeout_s=60.0,
            traceparent=traceparent,
        )

    async def write_sandbox_file(
        self,
        sandbox_id: str,
        path: str,
        text: str,
        *,
        traceparent: str | None = None,
    ) -> None:
        from urllib.parse import urlencode

        qs = urlencode({"path": path, "mkdir": "1"})
        await self._request(
            "PUT",
            f"/v1/sandboxes/{sandbox_id}/files?{qs}",
            content=text.encode("utf-8"),
            content_type="application/octet-stream",
            timeout_s=45.0,
            traceparent=traceparent,
        )

    async def run_sandbox_code(
        self,
        sandbox_id: str,
        code: str,
        *,
        language: str = "python",
        timeout_ms: int = 30000,
        traceparent: str | None = None,
    ) -> dict[str, Any]:
        return await self._request(
            "POST",
            f"/v1/sandboxes/{sandbox_id}/run_code",
            json_body={
                "code": code,
                "language": language,
                "timeout_ms": max(1000, min(60000, timeout_ms)),
            },
            timeout_s=float(timeout_ms / 1000.0 + 15.0),
            traceparent=traceparent,
        )

    async def delete_sandbox(self, sandbox_id: str) -> None:
        await self._request(
            "DELETE",
            f"/v1/sandboxes/{sandbox_id}",
            timeout_s=15.0,
        )

    async def render_screenshot(
        self,
        html_doc: str,
        *,
        width: int = 1200,
        height: int = 675,
        dpr: int = 2,
        fmt: str = "png",
        theme: str = "dark",
        style: dict[str, Any] | None = None,
        metadata: dict[str, str] | None = None,
        traceparent: str | None = None,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "html": html_doc,
            "viewport": {"width": width, "height": height},
            "dpr": dpr,
            "format": fmt,
            "theme": theme,
            "style": style if style is not None else {"background": "auto", "frame": "browser"},
        }
        if metadata:
            payload["metadata"] = metadata
        return await self._request(
            "POST",
            "/v1/render/screenshots",
            json_body=payload,
            timeout_s=60.0,
            traceparent=traceparent,
        )

    async def render_video(
        self,
        *,
        source_url: str,
        title: str | None = None,
        style: dict[str, Any] | None = None,
        metadata: dict[str, str] | None = None,
        traceparent: str | None = None,
    ) -> dict[str, Any]:
        beats = [
            {
                "title": "Executive Overview",
                "say": title or "Executive research briefing overview.",
                "do": [{"kind": "wait", "ms": 800}],
                "hold_ms": 1200,
            },
            {
                "title": "Evidence & Sources",
                "do": [{"kind": "scroll", "by": {"x": 0, "y": 320}}],
                "hold_ms": 1200,
            },
        ]
        payload: dict[str, Any] = {
            "source": {"url": source_url},
            "beats": beats,
            "voice": None,
            "style": style if style is not None else {"background": "auto", "frame": "browser"},
            "formats": ["mp4", "gif", "poster"],
        }
        if metadata:
            payload["metadata"] = metadata
        return await self._request(
            "POST",
            "/v1/render/videos",
            json_body=payload,
            timeout_s=60.0,
            traceparent=traceparent,
        )

    async def get_render_video(
        self, video_id: str, *, traceparent: str | None = None
    ) -> dict[str, Any]:
        return await self._request(
            "GET",
            f"/v1/render/videos/{video_id}",
            timeout_s=20.0,
            traceparent=traceparent,
        )

    async def poll_render_video(
        self,
        video_id: str,
        *,
        initial: dict[str, Any] | None = None,
        poll_timeout_s: float = 60.0,
        poll_interval_s: float | None = None,
        traceparent: str | None = None,
    ) -> dict[str, Any]:
        """Poll GET /v1/render/videos/{id} until terminal JobStatus or timeout."""
        interval = (
            self._video_poll_interval_s
            if poll_interval_s is None
            else max(0.0, poll_interval_s)
        )
        current: dict[str, Any] = dict(initial) if isinstance(initial, dict) else {}
        if current.get("status") in TERMINAL_RUN_STATUSES or poll_timeout_s <= 0:
            return current
        deadline = time.monotonic() + poll_timeout_s
        while current.get("status") not in TERMINAL_RUN_STATUSES and time.monotonic() < deadline:
            if interval > 0:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    break
                await asyncio.sleep(min(interval, remaining))
            current = await self.get_render_video(video_id, traceparent=traceparent)
        return current

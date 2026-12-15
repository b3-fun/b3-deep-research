from __future__ import annotations

import asyncio
import time
from typing import Any, Awaitable

import b3iq
from b3iq import AsyncB3IQ, RequestOptions

from .config import Settings

TERMINAL_RUN_STATUSES = frozenset({"succeeded", "failed", "canceled", "cancelled"})
DEFAULT_ACTION_MAJOR = "1"
DEFAULT_MAX_RETRIES = 3


def normalize_action_ref(ref: str) -> str:
    cleaned = ref.strip()
    if "@" in cleaned:
        return cleaned
    return f"{cleaned}@{DEFAULT_ACTION_MAJOR}"


def _options(timeout_s: float, traceparent: str | None = None) -> RequestOptions:
    """The SDK options of one call: its timeout, and the trace of the request it serves when there is one."""
    options: RequestOptions = {"timeout": timeout_s}
    if traceparent:
        options["traceparent"] = traceparent
    return options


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
    """What the research pipeline needs from B3IQ, called through the `b3iq` SDK."""

    def __init__(
        self,
        settings: Settings,
        *,
        sdk: AsyncB3IQ | None = None,
        video_poll_interval_s: float = 1.0,
    ) -> None:
        self.settings = settings
        # With no options the SDK finds its own way: inside the deployed service it calls the API with no key
        # (the service's `uses:` grant in b3iq.yaml decides what it may call), and on a developer's machine it
        # uses B3IQ_API_KEY.
        self._b3iq = sdk or AsyncB3IQ(max_retries=DEFAULT_MAX_RETRIES)
        self._video_poll_interval_s = max(0.0, video_poll_interval_s)

    async def aclose(self) -> None:
        await self._b3iq.aclose()

    @property
    def in_sandbox(self) -> bool:
        """Whether the SDK calls the API on its own machine with no key, as it does inside a B3IQ sandbox."""
        return self._b3iq.routes["node_kind"] != "edge"

    @property
    def auth_mode(self) -> str:
        """How calls are authorized: `demo` makes none, `api-key` sends a developer's key and
        `sandbox-grant` relies on the service's grant."""
        if self.settings.demo_mode:
            return "demo"
        return "api-key" if self._b3iq.api_key and not self.in_sandbox else "sandbox-grant"

    async def _call(self, endpoint: str, request: Awaitable[Any]) -> dict[str, Any]:
        """Await one SDK call. A failure is the app's own `B3IQError`, and an empty answer is an empty dict."""
        try:
            data = await request
        except b3iq.B3IQTimeoutError as exc:
            raise B3IQError(status=504, code="upstream_timeout", detail=exc.detail, endpoint=endpoint) from exc
        except b3iq.B3IQConnectionError as exc:
            raise B3IQError(status=502, code="upstream_unreachable", detail=exc.detail, endpoint=endpoint) from exc
        except b3iq.B3IQError as exc:
            raise B3IQError(
                status=exc.status or 502,
                code=exc.code,
                detail=exc.detail,
                endpoint=endpoint,
            ) from exc
        return dict(data) if isinstance(data, dict) else {}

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
        data = await self._call(
            "/v1/infer/chat/completions",
            self._b3iq.infer.create_chat_completion(payload, **_options(120.0, traceparent)),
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
        return await self._call(
            "/v1/vision/search",
            self._b3iq.vision.search(payload, **_options(45.0, traceparent)),
        )

    async def vision_scrape(
        self,
        url: str,
        *,
        only_main_content: bool = True,
        traceparent: str | None = None,
    ) -> dict[str, Any]:
        return await self._call(
            "/v1/vision/scrape",
            self._b3iq.vision.scrape(
                {"url": url, "formats": ["markdown"], "only_main_content": only_main_content},
                **_options(65.0, traceparent),
            ),
        )

    async def run_routine(
        self,
        name: str,
        input_data: dict[str, Any],
        *,
        wait_s: float = 90.0,
        traceparent: str | None = None,
    ) -> dict[str, Any]:
        """Run a published routine and wait up to `wait_s` seconds for it to end, whatever its final status."""
        endpoint = f"/v1/routines/{name}/runs"
        request = self._b3iq.routines.create_run(
            name,
            {"input": input_data},
            wait=wait_s,
            raise_on_failure=False,
            # The request that starts the run stays open for at most 60 of those seconds.
            **_options(min(60.0, wait_s) + 15.0, traceparent),
        )
        try:
            # The SDK checks the time only when the run sends an event, so a quiet run is cut off here.
            return await asyncio.wait_for(self._call(endpoint, request), timeout=wait_s + 15.0)
        except asyncio.TimeoutError as exc:
            raise B3IQError(
                status=504,
                code="upstream_timeout",
                detail=f"Routine {name} did not end within {wait_s:.0f}s",
                endpoint=endpoint,
            ) from exc

    async def call_action(
        self,
        ref: str,
        input_data: dict[str, Any],
        *,
        timeout_s: float = 45.0,
        traceparent: str | None = None,
    ) -> dict[str, Any]:
        return await self._call(
            "/v1/actions/call",
            self._b3iq.actions.call(
                {"ref": normalize_action_ref(ref), "input": input_data},
                **_options(timeout_s, traceparent),
            ),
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
        return await self._call(
            "/v1/sandboxes",
            self._b3iq.sandboxes.create_sandbox(payload, **_options(60.0, traceparent)),
        )

    async def write_sandbox_file(
        self,
        sandbox_id: str,
        path: str,
        text: str,
        *,
        traceparent: str | None = None,
    ) -> None:
        await self._call(
            f"/v1/sandboxes/{sandbox_id}/files",
            self._b3iq.sandboxes.write_file(
                sandbox_id, text, path=path, mkdir=True, **_options(45.0, traceparent)
            ),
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
        return await self._call(
            f"/v1/sandboxes/{sandbox_id}/run_code",
            self._b3iq.sandboxes.run_code(
                sandbox_id,
                {
                    "code": code,
                    "language": language,
                    "timeout_ms": max(1000, min(60000, timeout_ms)),
                },
                **_options(float(timeout_ms / 1000.0 + 15.0), traceparent),
            ),
        )

    async def delete_sandbox(self, sandbox_id: str) -> None:
        await self._call(
            f"/v1/sandboxes/{sandbox_id}",
            self._b3iq.sandboxes.delete_sandbox(sandbox_id, **_options(15.0)),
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
        return await self._call(
            "/v1/render/screenshots",
            self._b3iq.render.create_screenshot(payload, **_options(60.0, traceparent)),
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
        return await self._call(
            "/v1/render/videos",
            self._b3iq.render.create_video(payload, **_options(60.0, traceparent)),
        )

    async def get_render_video(
        self, video_id: str, *, traceparent: str | None = None
    ) -> dict[str, Any]:
        return await self._call(
            f"/v1/render/videos/{video_id}",
            self._b3iq.render.get_video(video_id, **_options(20.0, traceparent)),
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
        """Read the video until it ends or the time is up, and return it as last read.

        The service's `render` grant lets it read the videos it made, not follow their event stream.
        """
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

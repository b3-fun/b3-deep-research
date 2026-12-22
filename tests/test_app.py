from __future__ import annotations

import asyncio
import json
import re
import time
from dataclasses import replace
from pathlib import Path
from typing import Any

import httpx
import pytest
from b3iq import ERROR_CATALOG, AsyncB3IQ
from fastapi.testclient import TestClient

from app.b3iq_client import B3IQClient, B3IQError
from app.config import Settings
from app.db import DossierStore
from app.main import create_app
from app.parser import audit_citations, extract_chart_svg, normalize_citation_spacing, parse_arxiv_output, sanitize_svg
from app.researcher import (
    _docs_requested,
    build_evidence_distribution_svg,
    canonicalize_url,
    deduplicate_sources,
    is_degenerate_chart_svg,
    titles_are_near_duplicate,
)

ARXIV_ATOM_XML = """<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns="http://www.w3.org/2005/Atom">
  <title>ArXiv Query</title>
  <entry>
    <id>http://arxiv.org/abs/2205.14135v2</id>
    <published>2022-05-27T17:58:12Z</published>
    <title>FlashAttention: Fast and Memory-Efficient Exact Attention with IO-Awareness</title>
    <summary>We propose FlashAttention, an IO-aware exact attention algorithm that uses tiling to reduce HBM reads and writes between GPU high bandwidth memory and on-chip SRAM.</summary>
    <author><name>Tri Dao</name></author>
    <author><name>Daniel Y. Fu</name></author>
    <link rel="alternate" type="text/html" href="https://arxiv.org/abs/2205.14135"/>
  </entry>
</feed>
"""


def problem(code: str, detail: str, *, retry_after: str | None = None) -> httpx.Response:
    """An error as the API sends it: an RFC 9457 problem with the status and title the API gives that code."""
    status, _, title = ERROR_CATALOG[code]
    headers = {"content-type": "application/problem+json"}
    if retry_after is not None:
        headers["retry-after"] = retry_after
    return httpx.Response(
        status,
        headers=headers,
        json={
            "type": f"https://docs.b3iq.org/errors#{code}",
            "title": title,
            "status": status,
            "code": code,
            "detail": detail,
        },
    )


def mock_sdk(api: Any, *, max_retries: int = 3) -> AsyncB3IQ:
    """The SDK as it runs inside the service, with every call answered by `api`, a handler or a transport."""
    transport = api if isinstance(api, httpx.AsyncBaseTransport) else httpx.MockTransport(api)
    http = httpx.AsyncClient(transport=transport)
    return AsyncB3IQ(node_url="http://127.0.0.1:7700", api_key=None, http_client=http, max_retries=max_retries)


class MockB3IQGateway:
    """In-memory mock of B3IQ's http://127.0.0.1:7700 endpoints for contract verification."""

    def __init__(
        self,
        *,
        fail_all: bool = False,
        routine_404: bool = False,
        run_code_500: bool = False,
        sandbox_429: bool = False,
        video_poll_steps: int = 1,
    ) -> None:
        self.fail_all = fail_all
        self.routine_404 = routine_404
        self.run_code_500 = run_code_500
        self.sandbox_429 = sandbox_429
        self.video_poll_steps = video_poll_steps
        self.calls: list[dict[str, Any]] = []
        self.created_sandboxes: list[dict[str, Any]] = []
        self.deleted_sandboxes: list[str] = []
        self.infer_count = 0
        self.video_poll_count = 0

    def handler(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        body_raw = request.content.decode("utf-8", errors="replace")
        body_json: Any = None
        if body_raw and "json" in (request.headers.get("content-type") or ""):
            try:
                body_json = json.loads(body_raw)
            except json.JSONDecodeError:
                body_json = None

        self.calls.append(
            {
                "method": request.method,
                "path": path,
                "query": str(request.url.query),
                "headers": dict(request.headers),
                "json": body_json,
            }
        )

        if self.fail_all:
            return problem("node_unavailable", "No B3IQ machine answered", retry_after="0")

        if path == "/v1/infer/chat/completions":
            self.infer_count += 1
            msgs = (body_json or {}).get("messages") or []
            sys_txt = (msgs[0].get("content") if msgs else "") or ""
            if "Return strict JSON only" in sys_txt:
                plan = {
                    "title": "FlashAttention IO-Aware GPU Memory Hierarchy",
                    "angle": "Quantifies HBM traffic reduction via SRAM tiling and recomputation.",
                    "sub_questions": [
                        "How does SRAM tiling avoid materializing the NxN attention matrix in HBM?",
                        "What speedup and memory reduction are observed on A100 GPUs?",
                    ],
                    "web_queries": ["FlashAttention SRAM tiling HBM benchmark"],
                    "arxiv_query": "FlashAttention IO-aware exact attention",
                    "wikipedia_queries": ["FlashAttention"],
                    "hn_query": "FlashAttention memory bandwidth",
                }
                return httpx.Response(
                    200,
                    json={
                        "model": "b3iq/qwen3.5-9b",
                        "choices": [{"message": {"role": "assistant", "content": json.dumps(plan)}}],
                        "usage": {"prompt_tokens": 120, "completion_tokens": 90},
                    },
                )
            if "Python 3.12 script" in sys_txt:
                script = (
                    'import json\n'
                    'with open("/workspace/sources.json") as f:\n'
                    '    s = json.load(f)\n'
                    'print(f"Verified {len(s)} primary sources; HBM reduction factor=4.2x")\n'
                )
                return httpx.Response(
                    200,
                    json={
                        "model": "b3iq/qwen3.5-9b",
                        "choices": [{"message": {"role": "assistant", "content": f"```python\n{script}```"}}],
                    },
                )
            report = (
                "## Executive Summary\n\n"
                "FlashAttention reduces GPU HBM memory traffic from O(N^2) to linear O(N) by tiling Q, K, and V blocks inside fast on-chip SRAM [1][2]. "
                "Production benchmarks report 2x to 4x wall-clock speedups without approximation [1][3].\n\n"
                "## Key Findings & Technical Analysis\n\n"
                "### SRAM Tiling & Recomputation\n"
                "Instead of writing intermediate attention matrices to HBM, FlashAttention streams blocks through SRAM and recomputes softmax statistics during the backward pass [1][2]. "
                "Practitioner discussions highlight kernel complexity and warp-occupancy tuning across Hopper architectures [4].\n\n"
                "## Quantitative & Empirical Verification\n\n"
                "| Metric | Standard Attention | FlashAttention |\n"
                "| --- | ---: | ---: |\n"
                "| Memory Complexity | O(N^2) | O(N) [1] |\n"
                "| HBM Traffic Delta | 1.0x | 4.2x lower [1][3] |\n\n"
                "## Risks, Counter-Evidence & Open Questions\n\n"
                "- Custom CUDA/Triton kernels raise maintenance costs on newer GPU generations [4].\n"
            )
            return httpx.Response(
                200,
                json={
                    "model": "b3iq/qwen3.5-9b",
                    "choices": [{"message": {"role": "assistant", "content": report}}],
                },
            )

        if path == "/v1/vision/search":
            return httpx.Response(
                200,
                json={
                    "object": "search",
                    "query": (body_json or {}).get("query", ""),
                    "results": [
                        {
                            "position": 1,
                            "url": "https://systems.example.org/flashattention-benchmarks",
                            "title": "FlashAttention A100 and H100 Memory Bandwidth Benchmarks",
                            "description": "Empirical comparison of SRAM tiling and HBM read/write counters.",
                        }
                    ],
                    "timing": {"total_ms": 110},
                },
            )

        if path == "/v1/actions/call":
            ref = str((body_json or {}).get("ref") or "")
            base_ref = ref.split("@", 1)[0]
            if base_ref == "io.b3os/arxiv/search":
                return httpx.Response(
                    200,
                    json={
                        "object": "action_result",
                        "ref": ref,
                        "output": {"atom": ARXIV_ATOM_XML},
                        "timing": {"total_ms": 95},
                    },
                )
            if base_ref == "io.b3os/wikipedia/search":
                return httpx.Response(
                    200,
                    json={
                        "object": "action_result",
                        "ref": ref,
                        "output": {
                            "results": [
                                {
                                    "title": "Transformer (deep learning architecture)",
                                    "pageid": 12345,
                                    "url": "https://en.wikipedia.org/wiki/Transformer_(deep_learning_architecture)",
                                    "snippet": "Scaled dot-product <span>attention</span> uses quadratic memory in sequence length.",
                                    "wordcount": 4800,
                                    "last_edited": "2026-01-10T00:00:00Z",
                                }
                            ]
                        },
                        "timing": {"total_ms": 50},
                    },
                )
            if base_ref == "io.b3os/wikipedia/get-summary":
                return httpx.Response(
                    200,
                    json={
                        "object": "action_result",
                        "ref": ref,
                        "output": {
                            "title": "Transformer (deep learning architecture)",
                            "description": "Neural network architecture based on self-attention",
                            "extract": "Standard self-attention materializes an NxN score matrix in HBM memory, motivating IO-aware SRAM tiling algorithms.",
                            "type": "standard",
                            "url": "https://en.wikipedia.org/wiki/Transformer_(deep_learning_architecture)",
                            "thumbnail_url": None,
                        },
                        "timing": {"total_ms": 40},
                    },
                )
            if base_ref == "io.b3os/hacker-news/search":
                return httpx.Response(
                    200,
                    json={
                        "object": "action_result",
                        "ref": ref,
                        "output": {
                            "stories": [
                                {
                                    "id": "41001234",
                                    "title": "FlashAttention-3: Fast and Accurate Attention with Asynchrony",
                                    "url": "https://tridao.me/blog/2024/flash3/",
                                    "hn_url": "https://news.ycombinator.com/item?id=41001234",
                                    "author": "gpukernel",
                                    "points": 485,
                                    "comments": 142,
                                    "created_at": "2024-07-11T18:00:00Z",
                                    "created_at_i": 1720720800,
                                    "text": "Discussion of warp specialization and FP8 block quantization.",
                                }
                            ]
                        },
                        "timing": {"total_ms": 60},
                    },
                )

        if path == "/v1/routines/gather-sources/runs":
            if self.routine_404:
                return problem("routine_not_found", "Not published")
            urls = ((body_json or {}).get("input") or {}).get("urls") or []
            pages = [
                {
                    "url": u,
                    "tier": "fetch",
                    "markdown": f"# Scraped Primary Content\n\nDetailed benchmark analysis for {u}: SRAM tiling lowers HBM transfers by 4.2x.",
                    "metadata": {"title": f"Scraped {u}"},
                }
                for u in urls
            ]
            return httpx.Response(
                200,
                json={"id": "run_01test", "status": "succeeded", "result": {"pages": pages}},
            )

        if path == "/v1/vision/scrape":
            u = (body_json or {}).get("url", "")
            return httpx.Response(
                200,
                json={
                    "object": "scrape",
                    "url": u,
                    "final_url": u,
                    "status_code": 200,
                    "tier": "browser",
                    "markdown": f"# Direct Vision Scrape\n\nPrimary evidence extracted for {u}.",
                    "metadata": {"title": "Direct Scrape Title"},
                },
            )

        if path == "/v1/sandboxes" and request.method == "POST":
            if self.sandbox_429:
                return problem("concurrency_limited", "Maximum concurrent sandboxes reached for org", retry_after="0")
            self.created_sandboxes.append(body_json)
            return httpx.Response(
                201,
                json={"id": "sbx_01handsmock00000000000000", "status": "running"},
            )

        if path.startswith("/v1/sandboxes/") and path.endswith("/files"):
            return httpx.Response(204)

        if path.startswith("/v1/sandboxes/") and path.endswith("/run_code"):
            if self.run_code_500:
                return problem("internal", "Kernel died")
            stdout = (
                "Verified 4 primary sources; HBM reduction factor=4.2x\n"
                "<!--CHART_SVG_START-->\n"
                '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 520 160">'
                '<script>alert("xss")</script>'
                '<rect width="520" height="160" fill="#0d1328" onclick="evil()"/>'
                '<rect x="20" y="40" width="240" height="24" fill="#2450ff"/>'
                "</svg>\n"
                "<!--CHART_SVG_END-->\n"
            )
            return httpx.Response(
                200,
                json={
                    "object": "run_code_result",
                    "language": "python",
                    "execution_count": 1,
                    "results": [],
                    "stdout": stdout,
                    "stderr": "",
                    "error": None,
                    "duration_ms": 215.5,
                },
            )

        if path.startswith("/v1/sandboxes/") and request.method == "DELETE":
            sbx_id = path.split("/")[-1]
            self.deleted_sandboxes.append(sbx_id)
            return httpx.Response(204)

        if path == "/v1/render/videos" and request.method == "POST":
            return httpx.Response(
                202,
                json={
                    "id": "vid_01test00000000000000000000",
                    "object": "video",
                    "status": "queued",
                    "poster_url": "https://usercontent.b3os.org/a/test/poster.png",
                    "source": (body_json or {}).get("source", {}),
                },
            )

        if path.startswith("/v1/render/videos/") and request.method == "GET":
            self.video_poll_count += 1
            vid_id = path.split("/")[-1]
            if self.video_poll_count < self.video_poll_steps:
                return httpx.Response(
                    200,
                    json={
                        "id": vid_id,
                        "object": "video",
                        "status": "running",
                    },
                )
            return httpx.Response(
                200,
                json={
                    "id": vid_id,
                    "object": "video",
                    "status": "succeeded",
                    "artifacts": [
                        {
                            "id": "art_poster_01",
                            "object": "artifact",
                            "kind": "poster",
                            "content_type": "image/png",
                            "width": 1200,
                            "height": 675,
                            "url": "https://usercontent.b3os.org/a/test/poster.png",
                            "url_expires_at": "2027-02-01T00:00:00Z",
                        },
                        {
                            "id": "art_mp4_01",
                            "object": "artifact",
                            "kind": "mp4",
                            "content_type": "video/mp4",
                            "width": 1200,
                            "height": 675,
                            "url": "https://usercontent.b3os.org/a/test/briefing.mp4",
                            "url_expires_at": "2027-02-01T00:00:00Z",
                        },
                        {
                            "id": "art_gif_01",
                            "object": "artifact",
                            "kind": "gif",
                            "content_type": "image/gif",
                            "width": 1200,
                            "height": 675,
                            "url": "https://usercontent.b3os.org/a/test/briefing.gif",
                            "url_expires_at": "2027-02-01T00:00:00Z",
                        },
                    ],
                },
            )

        if path == "/v1/render/screenshots":
            return httpx.Response(
                200,
                json={
                    "id": "shot_01test00000000000000000000",
                    "object": "screenshot",
                    "status": "succeeded",
                    "width": 1200,
                    "height": 675,
                    "format": "png",
                    "artifacts": [
                        {
                            "id": "art_01test00000000000000000000",
                            "object": "artifact",
                            "kind": "image",
                            "content_type": "image/png",
                            "width": 2400,
                            "height": 1350,
                            "url": "https://usercontent.b3os.org/a/test/briefing.png",
                        }
                    ],
                    "expires_at": "2027-01-01T00:00:00Z",
                    "metadata": {},
                },
            )

        return problem("route_not_found", f"Unmocked route: {path}")


def make_settings(tmp_path: Path, *, demo_mode: bool = False) -> Settings:
    return Settings(
        app_name="b3-deep-research",
        b3iq_model="b3os/default",
        b3iq_sandbox_id="sbx_head_01",
        data_dir=tmp_path,
        db_path=tmp_path / "research.db",
        demo_mode=demo_mode,
        max_concurrent_runs=2,
    )


def wait_for_dossier(client: TestClient, dossier_id: str, timeout_s: float = 5.0) -> dict[str, Any]:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        r = client.get(f"/api/dossiers/{dossier_id}")
        assert r.status_code == 200
        data = r.json()
        if data["status"] in {"completed", "failed", "canceled"}:
            return data
        time.sleep(0.05)
    raise AssertionError(f"Dossier {dossier_id} did not finish within {timeout_s}s")


def test_parsers_and_svg_sanitization() -> None:
    papers = parse_arxiv_output({"atom": ARXIV_ATOM_XML})
    assert len(papers) == 1
    assert papers[0]["provider"] == "arxiv"
    assert "FlashAttention" in papers[0]["title"]
    assert "Tri Dao" in (papers[0]["authors"] or "")

    stats = audit_citations("Claim A [1] and Claim B [2] plus out-of-range [9].", 3)
    assert stats["total_citations"] == 2
    assert stats["unique_citations"] == 2
    assert stats["invalid_indices"] == [9]
    assert stats["coverage_ratio"] == pytest.approx(0.667, abs=0.01)

    svg, clean_out = extract_chart_svg(
        'Metrics OK\n<!--CHART_SVG_START--><svg><script>bad()</script><rect onclick="x()" width="10"/></svg><!--CHART_SVG_END-->'
    )
    assert clean_out == "Metrics OK"
    assert svg is not None
    assert "<script" not in svg.lower()
    assert "onclick" not in svg.lower()
    assert sanitize_svg("plain text") is None


def test_healthz_and_static_ui_hygiene(tmp_path: Path) -> None:
    gw = MockB3IQGateway()
    app = create_app(settings=make_settings(tmp_path), b3iq_sdk=mock_sdk(gw.handler))
    with TestClient(app) as client:
        h = client.get("/healthz")
        assert h.status_code == 200
        assert h.json()["ok"] is True
        assert h.json()["db"] == "ok"
        assert h.headers["cache-control"] == "private, no-cache"

        index = client.get("/")
        assert index.status_code == 200
        assert index.headers["cache-control"] == "private, no-cache"
        html = index.text
        assert 'rel="icon"' in html
        assert './b3iq-ui.css' in html

        fav = client.get("/favicon.ico")
        assert fav.status_code in {200, 204}
        assert './styles.css' in html
        assert './app.js' in html
        assert 'class="topbar-inner"' in html
        assert 'class="b3-btn b3-btn-brand sidebar-new-btn"' in html
        assert 'source-coverage-card' in html
        # Zero external CDN scripts or stylesheets (must work under egress: deny)
        assert "https://cdn" not in html
        assert "fonts.googleapis.com" not in html

        kit_css = client.get("/b3iq-ui.css")
        assert kit_css.status_code == 200
        assert "text/css" in kit_css.headers["content-type"]
        assert kit_css.headers["cache-control"] == "private, no-cache"

        css = client.get("/styles.css")
        assert css.status_code == 200
        assert ".topbar-inner" in css.text
        assert ".source-coverage-card" in css.text
        assert css.headers["cache-control"] == "private, no-cache"

        js = client.get("/app.js")
        assert js.status_code == 200
        assert "./api/" in js.text
        assert "normalizeCitationSpacing" in js.text
        assert "syncConnectionStatus" in js.text
        assert "syncActiveDossierInSidebar" in js.text
        assert "captureOpenDetails" in js.text
        assert "classifyRenderArtifact" in js.text
        assert "formatVerificationError" in js.text
        assert "openDossier(hashId, { attachStream: true })" in js.text
        assert js.headers["cache-control"] == "private, no-cache"

        for font_path in ("/manrope.woff2", "/geist-mono.woff2"):
            font = client.get(font_path)
            assert font.status_code == 200
            assert font.headers["content-type"] == "font/woff2"
            assert font.headers["cache-control"] == "private, no-cache"
            assert font.content[:4] == b"wOF2"


def test_evidence_chart_never_renders_degenerate_single_bar() -> None:
    legacy_one_bar = (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 520 140">'
        '<rect x="0.5" y="0.5" width="519" height="139" rx="8" fill="#fafafa" stroke="#e4e4e7"/>'
        '<text x="16" y="26">Source Coverage · Firecracker microVM snapshot restore laten</text>'
        '<rect x="116" y="58" width="320" height="22" rx="4" fill="#306aff"/>'
        "</svg>"
    )
    assert is_degenerate_chart_svg(legacy_one_bar) is True

    web_only_sources = [
        {"provider": "web", "url": "https://aws.amazon.com/blogs/compute/firecracker", "title": "AWS Firecracker", "snippet": "a" * 300},
        {"provider": "web", "url": "https://www.aws.amazon.com/firecracker/docs", "title": "Firecracker Docs", "snippet": "b" * 300},
        {"provider": "web", "url": "https://github.com/firecracker-microvm/firecracker", "title": "Firecracker Repo", "snippet": "c" * 300},
        {"provider": "web", "url": "https://fly.io/blog/firecracker-snapshots", "title": "Fly Snapshots", "snippet": "d" * 300},
        {"provider": "web", "url": "https://e2b.dev/blog/microvm-latency", "title": "E2B Latency", "snippet": "e" * 300},
    ]
    svg = build_evidence_distribution_svg(web_only_sources)
    assert is_degenerate_chart_svg(svg) is False
    assert "Top source domains" in svg
    assert "Source Coverage ·" not in svg
    assert "#306aff" in svg
    assert "rgba(63,63,70,0.78)" in svg
    assert "aws.amazon.com" in svg
    assert "github.com" in svg

    # Tied top domains must NOT receive an arbitrary single-tie Cobalt highlight
    tied_sources = [
        {"provider": "web", "url": "https://dev.to/a", "title": "A", "snippet": "x" * 200},
        {"provider": "web", "url": "https://dev.to/b", "title": "B", "snippet": "x" * 200},
        {"provider": "web", "url": "https://krova.cloud/a", "title": "C", "snippet": "x" * 200},
        {"provider": "web", "url": "https://krova.cloud/b", "title": "D", "snippet": "x" * 200},
        {"provider": "web", "url": "https://github.com/org/repo", "title": "E", "snippet": "x" * 200},
    ]
    tied_svg = build_evidence_distribution_svg(tied_sources)
    assert is_degenerate_chart_svg(tied_svg) is False
    assert "#306aff" not in tied_svg
    assert "rgba(63,63,70,0.78)" in tied_svg


def test_citation_spacing_normalization() -> None:
    raw = (
        "achieving sub-100ms latencies on optimized hardware [3] [7] [11] . "
        "This performance gap persists [1] , though edge cases remain [2] [4] ; "
        "see (details [5] ) !\n\n"
        "| Metric | Value |\n"
        "| --- | ---: |\n"
        "| Memory | O(N) [1] |\n\n"
        "Wait ... decimals like .5 or 0.5 stay intact.\n"
        "Inline code `arr[0] [1] .` and fenced:\n"
        "```python\nx = a [1] [2] .\n```\n"
    )
    cleaned = normalize_citation_spacing(raw)
    assert "optimized hardware [3][7][11]. This performance gap" in cleaned
    assert "persists [1], though edge cases remain [2][4]; see (details [5])!" in cleaned
    assert "| Memory | O(N) [1] |" in cleaned
    assert "Wait ... decimals like .5 or 0.5 stay intact." in cleaned
    assert "`arr[0] [1] .`" in cleaned
    assert "x = a [1] [2] ." in cleaned


def test_end_to_end_research_hands_fts5_sse_export_and_render(tmp_path: Path) -> None:
    gw = MockB3IQGateway()
    app = create_app(settings=make_settings(tmp_path), b3iq_sdk=mock_sdk(gw.handler))
    with TestClient(app) as client:
        resp = client.post(
            "/api/research",
            json={
                "topic": "How does FlashAttention reduce HBM memory complexity?",
                "depth": "deep",
                "sources": ["web", "arxiv", "hn", "wikipedia"],
                "verify_with_code": True,
            },
        )
        assert resp.status_code == 202
        dossier_id = resp.json()["id"]

        dossier = wait_for_dossier(client, dossier_id)
        assert dossier["status"] == "completed"
        assert dossier["source_count"] == 4
        assert {s["provider"] for s in dossier["sources"]} == {"web", "arxiv", "hn", "wikipedia"}
        assert dossier["citation_stats"]["unique_citations"] >= 3
        assert dossier["citation_stats"]["invalid_indices"] == []

        # Verify Head & Hands security isolation & warm-pool size contract
        assert len(gw.created_sandboxes) == 1
        sbx_req = gw.created_sandboxes[0]
        assert sbx_req["template"] == "code-interpreter"
        assert sbx_req["vcpu"] == 1
        assert sbx_req["memory_mib"] == 1024
        assert sbx_req["egress"] == {"mode": "deny"}
        assert "secrets" not in sbx_req
        assert "api" not in sbx_req
        assert "env" not in sbx_req
        # Verify hands sandbox was cleanly torn down
        assert gw.deleted_sandboxes == ["sbx_01handsmock00000000000000"]

        # Verify every /v1/actions/call sends @1 versioned refs
        action_calls = [c for c in gw.calls if c["path"] == "/v1/actions/call"]
        assert len(action_calls) >= 4
        assert all(str(c["json"]["ref"]).endswith("@1") for c in action_calls)

        # Verify sanitized chart SVG stored
        assert len(dossier["verifications"]) == 1
        chart_svg = dossier["verifications"][0]["chart_svg"]
        assert chart_svg is not None
        assert "<svg" in chart_svg
        assert "<script" not in chart_svg.lower()
        assert "onclick" not in chart_svg.lower()

        # Verify routine gather-sources was invoked
        routine_calls = [c for c in gw.calls if c["path"] == "/v1/routines/gather-sources/runs"]
        assert len(routine_calls) == 1
        assert "wait=60" in routine_calls[0]["query"]

        # Verify SSE stream replays persisted events cleanly
        with client.stream("GET", f"/api/research/{dossier_id}/stream") as sse:
            assert sse.status_code == 200
            body = "".join(sse.iter_text())
        assert [e["payload"] for e in dossier["events"] if e["type"] == "stage"] == [
            {"phase": "planning"}, {"phase": "discovery"}, {"phase": "synthesis"},
        ]
        for expected_evt in ("event: stage", "event: plan", "event: source", "event: scrape", "event: code_verify", "event: section", "event: done"):
            assert expected_evt in body

        # Verify SQLite FTS5 full-text search
        search_hit = client.get("/api/dossiers", params={"q": "SRAM tiling"})
        assert search_hit.status_code == 200
        assert search_hit.json()["count"] == 1
        assert search_hit.json()["items"][0]["id"] == dossier_id

        search_miss = client.get("/api/dossiers", params={"q": "quantum_unrelated_token"})
        assert search_miss.json()["count"] == 0

        # Verify Export Markdown & Briefing HTML & B3IQ Render
        exp_md = client.get(f"/api/dossiers/{dossier_id}/export.md")
        assert exp_md.status_code == 200
        assert "## References" in exp_md.text
        assert "code-interpreter" in exp_md.text

        briefing = client.get(f"/dossiers/{dossier_id}/briefing")
        assert briefing.status_code == 200
        assert "DEEP RESEARCH STUDIO" in briefing.text

        rendered = client.post(
            f"/api/dossiers/{dossier_id}/render",
            json={"mode": "screenshot", "theme": "dark"},
        )
        assert rendered.status_code == 200
        rdata = rendered.json()
        assert rdata["render_id"] == "shot_01test00000000000000000000"
        assert rdata["artifact_url"] == "https://usercontent.b3os.org/a/test/briefing.png"
        shot_calls = [c for c in gw.calls if c["path"] == "/v1/render/screenshots"]
        assert len(shot_calls) == 1
        assert shot_calls[0]["json"]["dpr"] == 2
        assert "device_scale_factor" not in shot_calls[0]["json"]
        assert shot_calls[0]["json"]["style"] == {"background": "auto", "frame": "browser"}

        # Verify Delete
        deleted = client.delete(f"/api/dossiers/{dossier_id}")
        assert deleted.status_code == 200
        assert client.get(f"/api/dossiers/{dossier_id}").status_code == 404


def test_eval_endpoint_contract_and_traceparent(tmp_path: Path) -> None:
    gw = MockB3IQGateway()
    app = create_app(settings=make_settings(tmp_path), b3iq_sdk=mock_sdk(gw.handler))
    tp = "00-4bf92f3577b34da6a3ce929d0e0e4736-00f067aa0ba902b7-01"
    with TestClient(app) as client:
        r = client.post(
            "/api/eval",
            headers={"traceparent": tp},
            json={
                "topic": "How does FlashAttention reduce GPU HBM traffic?",
                "depth": "quick",
                "sources": ["arxiv", "wikipedia"],
                "verify_with_code": False,
            },
        )
        assert r.status_code == 200
        data = r.json()
        assert data["status"] == "completed"
        assert data["citation_count"] >= 2
        assert data["unique_citations"] >= 1
        assert len(data["sources"]) >= 2
        assert "[1]" in data["report_markdown"]
        # Confirm traceparent was propagated upstream
        assert any(c["headers"].get("traceparent") == tp for c in gw.calls)


def test_honest_error_when_b3iq_unreachable_never_fakes_data(tmp_path: Path) -> None:
    gw = MockB3IQGateway(fail_all=True)
    app = create_app(
        settings=make_settings(tmp_path, demo_mode=False),
        b3iq_sdk=mock_sdk(gw.handler),
    )
    with TestClient(app) as client:
        resp = client.post(
            "/api/research",
            json={
                "topic": "Verify honest upstream error handling",
                "depth": "quick",
                "sources": ["web"],
                "verify_with_code": False,
            },
        )
        assert resp.status_code == 202
        dossier = wait_for_dossier(client, resp.json()["id"])
        assert dossier["status"] == "failed"
        assert dossier["report_markdown"] == ""
        assert dossier["error"]["code"] == "node_unavailable"
        assert dossier["error"]["status"] == 503


def test_saved_sample_in_live_mode(tmp_path: Path) -> None:
    gw = MockB3IQGateway(fail_all=True)
    app = create_app(settings=make_settings(tmp_path), b3iq_sdk=mock_sdk(gw.handler))
    with TestClient(app) as client:
        response = client.post("/api/research", json={"topic": "SQLite WAL at edge", "sample": True})
        dossier = wait_for_dossier(client, response.json()["id"])
        assert dossier["demo_mode"] and dossier["telemetry"]["sample_kind"] == "reference"
        assert dossier["citation_stats"]["unique_citations"] == 3
        assert "Offline sample" in client.get("/api/dossiers/" + dossier["id"] + "/export.md").text


def test_explicit_demo_mode_preview(tmp_path: Path) -> None:
    gw = MockB3IQGateway(fail_all=True)
    app = create_app(
        settings=make_settings(tmp_path, demo_mode=True),
        b3iq_sdk=mock_sdk(gw.handler),
    )
    with TestClient(app) as client:
        resp = client.post(
            "/api/research",
            json={
                "topic": "SQLite WAL durability at edge",
                "depth": "quick",
                "sources": ["web", "arxiv"],
                "verify_with_code": True,
            },
        )
        assert resp.status_code == 202
        dossier = wait_for_dossier(client, resp.json()["id"])
        assert dossier["status"] == "completed"
        assert dossier["demo_mode"] is True
        assert len(dossier["verifications"]) == 1
        assert "<svg" in (dossier["verifications"][0]["chart_svg"] or "")


def test_routine_404_fallback_hands_teardown_on_error_and_video_render(tmp_path: Path) -> None:
    gw = MockB3IQGateway(routine_404=True, run_code_500=True, video_poll_steps=2)
    app = create_app(
        settings=make_settings(tmp_path),
        b3iq_sdk=mock_sdk(gw.handler),
        b3iq_video_poll_interval_s=0.005,
    )
    with TestClient(app) as client:
        resp = client.post(
            "/api/research",
            json={
                "topic": "FlashAttention kernel resilience under sandbox failure",
                "depth": "quick",
                "sources": ["web", "arxiv"],
                "verify_with_code": True,
            },
        )
        assert resp.status_code == 202
        dossier_id = resp.json()["id"]
        dossier = wait_for_dossier(client, dossier_id)
        assert dossier["status"] == "completed"
        # Fell back cleanly to direct vision/scrape when routine returned 404
        assert any(c["path"] == "/v1/vision/scrape" for c in gw.calls)
        # Hands sandbox was STILL deleted even though run_code returned 500
        assert gw.deleted_sandboxes == ["sbx_01handsmock00000000000000"]
        assert dossier["verifications"][0]["error"]["code"] == "internal"

        # Video render polls get_render_video to completion and extracts mp4/poster/url_expires_at
        vid = client.post(
            f"/api/dossiers/{dossier_id}/render",
            headers={
                "x-forwarded-proto": "https",
                "x-forwarded-host": "proxy.b3iq.app",
                "x-forwarded-prefix": "/sbx/host1/8000/tok123",
            },
            json={"mode": "video"},
        )
        assert vid.status_code == 200
        vdata = vid.json()
        assert vdata["render_id"] == "vid_01test00000000000000000000"
        assert vdata["status"] == "succeeded"
        assert vdata["artifact_url"] == "https://usercontent.b3os.org/a/test/briefing.mp4"
        assert vdata["content_type"] == "video/mp4"
        assert vdata["metadata"]["poster_url"] == "https://usercontent.b3os.org/a/test/poster.png"
        assert vdata["metadata"]["gif_url"] == "https://usercontent.b3os.org/a/test/briefing.gif"
        assert vdata["metadata"]["url_expires_at"] == "2027-02-01T00:00:00Z"
        assert gw.video_poll_count == 2

        video_calls = [c for c in gw.calls if c["path"] == "/v1/render/videos"]
        assert len(video_calls) == 1
        vbody = video_calls[0]["json"]
        assert vbody["source"] == {"sandbox": "self", "port": 8000, "path": f"/dossiers/{dossier_id}/briefing"}
        assert (
            vdata["metadata"]["source_url"]
            == f"https://proxy.b3iq.app/sbx/host1/8000/tok123/dossiers/{dossier_id}/briefing"
        )
        assert isinstance(vbody["beats"], list) and len(vbody["beats"]) >= 1
        assert vbody["style"] == {"background": "auto", "frame": "browser"}
        assert "scroll" not in vbody
        assert "goal" not in vbody


def test_source_canonicalization_and_deduplication() -> None:
    # arXiv PDF/abs/version/http/case/fragment/utm normalization
    assert canonicalize_url("https://arxiv.org/pdf/2407.08608.pdf") == "https://arxiv.org/abs/2407.08608"
    assert canonicalize_url("http://ARXIV.ORG/abs/2407.08608v2/") == "https://arxiv.org/abs/2407.08608"
    assert canonicalize_url("https://arxiv.org/html/2407.08608v1#S2") == "https://arxiv.org/abs/2407.08608"
    assert (
        canonicalize_url("https://Example.COM/blog/post/?utm_source=hn&utm_medium=social&id=7#top")
        == "https://example.com/blog/post?id=7"
    )
    assert canonicalize_url("http://www.example.com/blog/post/") == "https://example.com/blog/post"

    # Near-identical titles collapse while distinct versions remain separate
    assert titles_are_near_duplicate(
        "[2407.08608] FlashAttention-3: Fast and Accurate Attention with Asynchrony and Low-precision",
        "FlashAttention-3: Fast and Accurate Attention with Asynchrony and Low-precision - arXiv",
    )
    assert titles_are_near_duplicate(
        "FlashAttention-3: Fast and Accurate Attention with Asynchrony",
        "FlashAttention-3: Fast and Accurate Attention with Asynchrony and Low-precision",
    )
    assert not titles_are_near_duplicate(
        "FlashAttention-2: Faster Attention with Better Parallelism",
        "FlashAttention-3: Fast and Accurate Attention with Asynchrony",
    )
    assert not titles_are_near_duplicate(
        "FlashAttention: Fast and Memory-Efficient Exact Attention with IO-Awareness",
        "FlashAttention-3: Fast and Accurate Attention with Asynchrony",
    )

    items = [
        {
            "provider": "web",
            "title": "[2407.08608] FlashAttention-3: Fast and Accurate Attention with Asynchrony and Low-precision",
            "url": "https://arxiv.org/pdf/2407.08608.pdf?utm_source=search#page=1",
            "snippet": "Short snippet",
            "content_markdown": "Short snippet",
            "scraped": False,
        },
        {
            "provider": "arxiv",
            "title": "FlashAttention-3: Fast and Accurate Attention with Asynchrony and Low-precision",
            "url": "https://arxiv.org/abs/2407.08608v2",
            "snippet": "Full abstract of FlashAttention-3 detailing warp specialization and FP8.",
            "content_markdown": "# FlashAttention-3\n\nFull abstract of FlashAttention-3 detailing warp specialization and FP8.",
            "authors": "Jay Shah, Tri Dao",
            "published_at": "2024-07-11",
            "scraped": True,
            "scrape_tier": "pack",
        },
        {
            "provider": "hn",
            "title": "FlashAttention-3: Fast and Accurate Attention with Asynchrony",
            "url": "https://tridao.me/blog/2024/flash3/?utm_campaign=launch",
            "snippet": "485 points",
            "content_markdown": "485 points",
            "score": 485.0,
            "scraped": False,
        },
        {
            "provider": "web",
            "title": "FlashAttention-2: Faster Attention with Better Parallelism and Work Partitioning",
            "url": "https://arxiv.org/abs/2307.08691",
            "snippet": "FlashAttention-2 improves work partitioning.",
            "content_markdown": "FlashAttention-2 improves work partitioning.",
            "scraped": False,
        },
        {
            "provider": "web",
            "title": "FlashAttention-2: Faster Attention with Better Parallelism and Work Partitioning",
            "url": "https://arxiv.org/pdf/2307.08691.pdf",
            "snippet": "Duplicate PDF",
            "content_markdown": "Duplicate PDF",
            "scraped": False,
        },
    ]
    deduped = deduplicate_sources(items)
    assert len(deduped) == 2
    assert [s["citation_index"] for s in deduped] == [1, 2]
    # Merged richer arXiv pack metadata & upgraded URL from PDF to abs
    assert deduped[0]["provider"] == "arxiv"
    assert deduped[0]["url"] == "https://arxiv.org/abs/2407.08608v2"
    assert deduped[0]["authors"] == "Jay Shah, Tri Dao"
    assert deduped[0]["score"] == 485.0
    assert deduped[0]["scraped"] is True
    assert "FlashAttention-2" in deduped[1]["title"]


@pytest.mark.asyncio
async def test_b3iq_client_retries_a_busy_api_and_reports_the_api_error(tmp_path: Path) -> None:
    # The SDK retries a busy API up to 3 times, so the fourth attempt can still succeed.
    attempts = 0

    def busy_then_ok(request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            return problem("concurrency_limited", "Too many concurrent calls", retry_after="0")
        if attempts in {2, 3}:
            return problem("node_unavailable", "Node restarting", retry_after="0")
        return httpx.Response(200, json={"results": [{"url": "https://example.com", "title": "OK"}]})

    client = B3IQClient(make_settings(tmp_path), sdk=mock_sdk(busy_then_ok))
    try:
        res = await client.vision_search("retry test")
        assert attempts == 4
        assert res["results"][0]["title"] == "OK"
    finally:
        await client.aclose()

    # An error the API returns reaches the app with its status, code and detail, without a retry on 4xx.
    for code in ("invalid_request", "unauthorized", "forbidden", "resource_not_found"):
        attempts = 0

        def refuse(request: httpx.Request, code: str = code) -> httpx.Response:
            nonlocal attempts
            attempts += 1
            return problem(code, "No retry")

        client = B3IQClient(make_settings(tmp_path), sdk=mock_sdk(refuse))
        try:
            with pytest.raises(B3IQError) as exc_info:
                await client.vision_search("fail fast")
            assert exc_info.value.to_dict() == {
                "status": ERROR_CATALOG[code][0],
                "code": code,
                "detail": "No retry",
                "endpoint": "/v1/vision/search",
            }
            assert attempts == 1
        finally:
            await client.aclose()

    # The chat route reports errors in the OpenAI shape. A call that gets no answer is a timeout or an unreachable API.
    no_model = httpx.Response(404, json={"error": {"code": "model_not_available", "message": "No such model"}})
    for answer, status, code in (
        (no_model, 404, "model_not_available"),
        (httpx.ReadTimeout("no answer"), 504, "upstream_timeout"),
        (httpx.ConnectError("refused"), 502, "upstream_unreachable"),
    ):

        def fail(request: httpx.Request, answer: httpx.Response | Exception = answer) -> httpx.Response:
            if isinstance(answer, Exception):
                raise answer
            return answer

        client = B3IQClient(make_settings(tmp_path), sdk=mock_sdk(fail, max_retries=0))
        try:
            with pytest.raises(B3IQError) as exc_info:
                await client.chat_completion([{"role": "user", "content": "hi"}])
            assert (exc_info.value.status, exc_info.value.code) == (status, code)
            assert exc_info.value.endpoint == "/v1/infer/chat/completions"
        finally:
            await client.aclose()


@pytest.mark.asyncio
async def test_run_routine_returns_a_failed_run_and_gives_up_on_one_that_does_not_end(tmp_path: Path) -> None:
    def api(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/v1/routines/broken/runs":
            return httpx.Response(200, json={"id": "run_broken", "status": "failed", "error": {"code": "internal"}})
        if path == "/v1/routines/slow/runs" or path == "/v1/routines/runs/run_slow":
            return httpx.Response(200, json={"id": "run_slow", "status": "running"})
        return problem("route_not_found", f"Unmocked route: {path}")

    client = B3IQClient(make_settings(tmp_path), sdk=mock_sdk(api))
    try:
        # A run that failed is returned with its status: the pipeline decides what to do without it.
        run = await client.run_routine("broken", {"urls": []}, wait_s=5.0)
        assert (run["id"], run["status"]) == ("run_broken", "failed")

        # A run that is still going when the wait ends is an upstream timeout.
        with pytest.raises(B3IQError) as exc_info:
            await client.run_routine("slow", {"urls": []}, wait_s=0.2)
        assert (exc_info.value.status, exc_info.value.code) == (504, "upstream_timeout")
        assert exc_info.value.endpoint == "/v1/routines/slow/runs"
    finally:
        await client.aclose()


@pytest.mark.asyncio
async def test_the_sdk_decides_how_calls_are_authorized(tmp_path: Path) -> None:
    seen: list[tuple[str, str | None]] = []

    def api(request: httpx.Request) -> httpx.Response:
        seen.append((request.url.path, request.headers.get("authorization")))
        if request.url.path == "/v1/infer/chat/completions":
            return httpx.Response(200, json={"choices": [{"message": {"content": "ok"}}], "model": "b3os/default"})
        return httpx.Response(200, json={"results": []})

    async def reported(settings: Settings, sdk: AsyncB3IQ, *, call: bool = True) -> dict[str, Any]:
        """What /api/config and /healthz say about authorization, after one search and one chat call."""
        seen.clear()
        app = create_app(settings=settings, b3iq_sdk=sdk)
        async with app.router.lifespan_context(app):
            if call:
                await app.state.b3iq.vision_search("check headers")
                await app.state.b3iq.chat_completion([{"role": "user", "content": "hi"}])
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://testserver") as ui:
                config = (await ui.get("/api/config")).json()
                assert (await ui.get("/healthz")).json()["auth_mode"] == config["auth_mode"]
                return config

    # Inside the deployed service the SDK calls the API with no key: the service's grant authorizes it.
    config = await reported(make_settings(tmp_path / "service"), mock_sdk(api))
    assert seen == [("/v1/vision/search", None), ("/v1/infer/chat/completions", None)]
    assert (config["auth_mode"], config["in_sandbox"]) == ("sandbox-grant", True)

    # On a developer's machine the SDK sends the key to the API host.
    with_key = AsyncB3IQ(
        api_key="b3iq_key_test",
        base_url="https://api.b3iq.test",
        transport="http",
        http_client=httpx.AsyncClient(transport=httpx.MockTransport(api)),
    )
    config = await reported(make_settings(tmp_path / "developer"), with_key)
    assert seen == [
        ("/v1/vision/search", "Bearer b3iq_key_test"),
        ("/v1/infer/chat/completions", "Bearer b3iq_key_test"),
    ]
    assert (config["auth_mode"], config["in_sandbox"]) == ("api-key", False)

    # Demo mode makes no calls, whatever the SDK would use.
    config = await reported(make_settings(tmp_path / "demo", demo_mode=True), mock_sdk(api), call=False)
    assert config["auth_mode"] == "demo"


def test_the_app_reaches_b3iq_only_through_the_sdk() -> None:
    app_dir = Path(__file__).resolve().parent.parent / "app"
    for module in sorted(app_dir.glob("*.py")):
        code = module.read_text(encoding="utf-8")
        for library in ("httpx", "requests", "aiohttp", "urllib.request"):
            assert not re.search(rf"^\s*(import|from) {re.escape(library)}\b", code, re.M), (
                f"app/{module.name} imports {library}: call B3IQ through the b3iq SDK"
            )


def test_sandbox_429_graceful_local_python_verification_fallback(tmp_path: Path) -> None:
    gw = MockB3IQGateway(sandbox_429=True)
    app = create_app(
        settings=make_settings(tmp_path),
        b3iq_sdk=mock_sdk(gw.handler),
    )
    with TestClient(app) as client:
        resp = client.post(
            "/api/research",
            json={
                "topic": "FlashAttention under sandbox concurrency limits",
                "depth": "quick",
                "sources": ["web", "arxiv", "wikipedia"],
                "verify_with_code": True,
            },
        )
        assert resp.status_code == 202
        dossier_id = resp.json()["id"]
        dossier = wait_for_dossier(client, dossier_id)
        assert dossier["status"] == "completed"
        assert dossier["telemetry"]["verified_with_code"] is True

        # Retried POST /v1/sandboxes 1 + 3 = 4 times before falling back locally
        sandbox_posts = [c for c in gw.calls if c["path"] == "/v1/sandboxes" and c["method"] == "POST"]
        assert len(sandbox_posts) == 4

        assert len(dossier["verifications"]) == 1
        verif = dossier["verifications"][0]
        assert verif["error"] is None
        assert verif["sandbox_id"] == "local-fallback"
        assert "Local deterministic fallback" in verif["stdout"]
        assert "Evidence Corpus Audit" in verif["stdout"]
        assert verif["chart_svg"] and "<svg" in verif["chart_svg"]

        # Trace contains clear fallback_local note
        cv_events = [e for e in dossier["events"] if e["type"] == "code_verify"]
        assert any(e["payload"].get("phase") == "fallback_local" for e in cv_events)
        assert any(
            e["payload"].get("phase") == "executed" and e["payload"].get("fallback") is True
            for e in cv_events
        )


@pytest.mark.parametrize("on_b3iq", [True, False])
def test_render_video_source_and_wait_zero(tmp_path: Path, on_b3iq: bool) -> None:
    gw = MockB3IQGateway(video_poll_steps=2)
    settings = make_settings(tmp_path)
    app = create_app(
        settings=settings if on_b3iq else replace(settings, b3iq_sandbox_id=None),
        b3iq_sdk=mock_sdk(gw.handler),
        b3iq_video_poll_interval_s=0.005,
    )
    with TestClient(app) as client:
        resp = client.post(
            "/api/research",
            json={
                "topic": "FlashAttention video proxy prefix check",
                "depth": "quick",
                "sources": ["web"],
                "verify_with_code": False,
            },
        )
        dossier_id = resp.json()["id"]
        wait_for_dossier(client, dossier_id)

        # wait=0 returns queued immediately without polling, preserving same-origin Referer prefix
        vid = client.post(
            f"/api/dossiers/{dossier_id}/render?wait=0",
            headers={
                "host": "proxy.b3iq.app",
                "x-forwarded-proto": "https",
                "referer": "https://proxy.b3iq.app/sbx/node9/8000/abc/#dossier=" + dossier_id,
            },
            json={"mode": "video"},
        )
        assert vid.status_code == 200
        assert vid.json()["status"] == "queued"
        assert gw.video_poll_count == 0
        video_calls = [c for c in gw.calls if c["path"] == "/v1/render/videos"]
        # On B3IQ the recorder opens the port itself: a link-only address would refuse it.
        url = f"https://proxy.b3iq.app/sbx/node9/8000/abc/dossiers/{dossier_id}/briefing"
        path = f"/dossiers/{dossier_id}/briefing"
        assert video_calls[0]["json"]["source"] == (
            {"sandbox": "self", "port": 8000, "path": path} if on_b3iq else {"url": url}
        )
        assert vid.json()["metadata"]["source_url"] == url


def test_db_startup_recovery_marks_interrupted_dossiers_failed(tmp_path: Path) -> None:
    db_path = tmp_path / "recovery.db"
    store1 = DossierStore(db_path)
    store1.create_dossier(
        dossier_id="dos_queued_01",
        topic="Queued before crash",
        depth="quick",
        sources=["web"],
        verify_with_code=False,
    )
    store1.create_dossier(
        dossier_id="dos_running_01",
        topic="Running before crash",
        depth="deep",
        sources=["web"],
        verify_with_code=True,
    )
    store1.update_dossier("dos_running_01", status="running")
    store1.create_dossier(
        dossier_id="dos_done_01",
        topic="Completed before crash",
        depth="quick",
        sources=["web"],
        verify_with_code=False,
    )
    store1.update_dossier("dos_done_01", status="completed", report_markdown="## Summary\nDone.")
    store1.close()

    # Re-opening store simulates process restart
    store2 = DossierStore(db_path)
    try:
        q = store2.get_dossier("dos_queued_01")
        r = store2.get_dossier("dos_running_01")
        d = store2.get_dossier("dos_done_01")
        assert q is not None and q["status"] == "failed"
        assert q["error"]["detail"] == "Interrupted by server restart"
        assert any(e["type"] == "error" for e in q["events"])

        assert r is not None and r["status"] == "failed"
        assert r["error"]["detail"] == "Interrupted by server restart"

        assert d is not None and d["status"] == "completed"
        assert d["error"] is None
    finally:
        store2.close()


@pytest.mark.asyncio
async def test_delete_active_dossier_cancels_task_cleanly_without_fk_error(tmp_path: Path) -> None:
    started = asyncio.Event()
    release = asyncio.Event()

    class SlowMockTransport(httpx.AsyncBaseTransport):
        async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
            started.set()
            await release.wait()
            return httpx.Response(200, json={"choices": [{"message": {"content": "{}"}}]})

    app = create_app(
        settings=make_settings(tmp_path),
        b3iq_sdk=mock_sdk(SlowMockTransport()),
    )
    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
            resp = await client.post(
                "/api/research",
                json={
                    "topic": "Active run deleted mid-flight",
                    "depth": "quick",
                    "sources": ["web"],
                    "verify_with_code": False,
                },
            )
            assert resp.status_code == 202
            dossier_id = resp.json()["id"]

            await asyncio.wait_for(started.wait(), timeout=2.0)
            assert app.state.orchestrator.is_running(dossier_id)

            # Delete while active — must cancel task cleanly without sqlite3.IntegrityError
            del_resp = await client.delete(f"/api/dossiers/{dossier_id}")
            assert del_resp.status_code == 200
            assert del_resp.json() == {"deleted": True, "id": dossier_id}
            assert not app.state.orchestrator.is_running(dossier_id)
            assert (await client.get(f"/api/dossiers/{dossier_id}")).status_code == 404

            # Direct _emit against a nonexistent/deleted dossier must not raise IntegrityError
            assert app.state.orchestrator._emit(dossier_id, "plan", {"title": "ghost"}) is None
            release.set()


@pytest.mark.asyncio
async def test_fallback_vision_scrape_bounded_to_four_concurrent(tmp_path: Path) -> None:
    in_flight = 0
    max_in_flight = 0

    class ConcurrencyTrackingTransport(httpx.AsyncBaseTransport):
        def __init__(self) -> None:
            self._base = MockB3IQGateway(routine_404=True)

        async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
            nonlocal in_flight, max_in_flight
            if request.url.path == "/v1/vision/search":
                return httpx.Response(
                    200,
                    json={
                        "results": [
                            {
                                "url": f"https://example.org/article-{i}",
                                "title": f"Distinct Research Benchmark Study #{i}",
                                "description": f"Snippet {i}",
                            }
                            for i in range(1, 10)
                        ]
                    },
                )
            if request.url.path == "/v1/vision/scrape":
                in_flight += 1
                max_in_flight = max(max_in_flight, in_flight)
                try:
                    await asyncio.sleep(0.03)
                finally:
                    in_flight -= 1
                u = json.loads(request.content.decode()).get("url", "")
                return httpx.Response(
                    200,
                    json={"url": u, "tier": "browser", "markdown": f"# Scraped {u}", "metadata": {}},
                )
            return self._base.handler(request)

    app = create_app(
        settings=make_settings(tmp_path),
        b3iq_sdk=mock_sdk(ConcurrencyTrackingTransport()),
    )
    async with app.router.lifespan_context(app):
        dossier = await app.state.orchestrator.run_sync(
            topic="Evaluate bounded vision scraping concurrency",
            depth="deep",
            sources=["web"],
            verify_with_code=False,
        )
        assert dossier["status"] == "completed"
        assert dossier["telemetry"]["scraped_count"] == 8
        assert max_in_flight <= 4
        assert max_in_flight >= 2


def test_eval_cases_jsonl_is_well_formed() -> None:
    cases_path = Path(__file__).resolve().parent.parent / "evals" / "cases.jsonl"
    lines = [ln for ln in cases_path.read_text(encoding="utf-8").splitlines() if ln.strip()]
    assert len(lines) >= 5
    seen_ids: set[str] = set()
    for line in lines:
        obj = json.loads(line)
        assert "id" in obj and obj["id"] not in seen_ids
        seen_ids.add(obj["id"])
        assert isinstance(obj["input"], dict)
        assert "topic" in obj["input"]


def test_grounded_followups_persist_and_export_markdown(tmp_path: Path) -> None:
    gateway = MockB3IQGateway()
    app = create_app(
        settings=make_settings(tmp_path),
        b3iq_sdk=mock_sdk(gateway.handler),
    )
    with TestClient(app) as client:
        # Unknown dossier -> 404
        assert client.post("/api/dossiers/dos_missing/followups", json={"question": "Why?"}).status_code == 404

        # Queued dossier without report -> 409
        app.state.store.create_dossier(
            dossier_id="dos_empty",
            topic="Pending topic",
            depth="quick",
            sources=["web"],
            verify_with_code=False,
        )
        assert (
            client.post(
                "/api/dossiers/dos_empty/followups",
                json={"question": "Any findings yet?"},
            ).status_code
            == 409
        )

        # Complete a dossier via /api/eval then ask two grounded follow-ups
        eval_res = client.post(
            "/api/eval",
            json={
                "topic": "Compare FlashAttention-2 and FlashAttention-3 memory throughput",
                "depth": "quick",
                "sources": ["arxiv", "wikipedia"],
                "verify_with_code": False,
            },
        )
        assert eval_res.status_code == 200
        dossier_id = eval_res.json()["dossier_id"]

        r1 = client.post(
            f"/api/dossiers/{dossier_id}/followups",
            json={"question": "Which source quantifies the speedup?"},
        )
        assert r1.status_code == 200
        turn1 = r1.json()
        assert turn1["question"] == "Which source quantifies the speedup?"
        assert turn1["answer_markdown"]

        r2 = client.post(
            f"/api/dossiers/{dossier_id}/followups",
            json={"question": "What are the main production caveats?"},
        )
        assert r2.status_code == 200

        fetched = client.get(f"/api/dossiers/{dossier_id}").json()
        assert len(fetched["followups"]) == 2
        assert fetched["followups"][0]["question"] == "Which source quantifies the speedup?"
        assert fetched["followups"][1]["question"] == "What are the main production caveats?"

        md_export = client.get(f"/api/dossiers/{dossier_id}/export.md").text
        assert "## Follow-up Q&A" in md_export
        assert "### Q: Which source quantifies the speedup?" in md_export


@pytest.mark.asyncio
async def test_optional_slack_publish_routine_is_opt_in_and_non_fatal(tmp_path: Path) -> None:
    publish_calls: list[dict] = []

    class PublishTrackingTransport(httpx.AsyncBaseTransport):
        def __init__(self, fail_publish: bool = False) -> None:
            self._base = MockB3IQGateway()
            self._fail_publish = fail_publish

        async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
            if request.url.path == "/v1/routines/publish-report/runs":
                body = json.loads(request.content.decode())
                publish_calls.append(body)
                if self._fail_publish:
                    return problem("upstream_error", "Slack error")
                return httpx.Response(200, json={"id": "run_pub_1", "status": "succeeded", "output": {}})
            return self._base.handler(request)

    # 1. Enabled: fires publish-report with briefing HTML and Slack channel
    base_cfg = make_settings(tmp_path / "enabled")
    pub_cfg = Settings(
        **{
            **base_cfg.__dict__,
            "publish_enabled": True,
            "publish_routine": "publish-report",
            "slack_channel": "C12345TEST",
            "public_url": "https://deep-research.b3iq.app",
        }
    )
    app = create_app(settings=pub_cfg, b3iq_sdk=mock_sdk(PublishTrackingTransport()))
    async with app.router.lifespan_context(app):
        dossier = await app.state.orchestrator.run_sync(
            topic="Publish test topic",
            depth="quick",
            sources=["arxiv"],
            verify_with_code=False,
        )
        assert dossier["status"] == "completed"
        assert len(publish_calls) == 1
        inp = publish_calls[0]["input"]
        assert inp["dossier_id"] == dossier["id"]
        assert inp["channel"] == "C12345TEST"
        assert inp["report_url"] == f"https://deep-research.b3iq.app/#dossier={dossier['id']}"
        assert "<!DOCTYPE html>" in inp["html"] or "<html" in inp["html"].lower()

    # 2. Failure in publish routine must NEVER fail the completed dossier
    fail_cfg = Settings(
        **{
            **make_settings(tmp_path / "fail").__dict__,
            "publish_enabled": True,
            "publish_routine": "publish-report",
            "slack_channel": "C12345TEST",
        }
    )
    app_fail = create_app(settings=fail_cfg, b3iq_sdk=mock_sdk(PublishTrackingTransport(fail_publish=True)))
    async with app_fail.router.lifespan_context(app_fail):
        dossier2 = await app_fail.state.orchestrator.run_sync(
            topic="Publish non-fatal test",
            depth="quick",
            sources=["arxiv"],
            verify_with_code=False,
        )
        assert dossier2["status"] == "completed"


def test_static_ui_includes_toc_print_and_followup_surfaces() -> None:
    root = Path(__file__).resolve().parent.parent
    index_html = (root / "static" / "index.html").read_text(encoding="utf-8")
    styles_css = (root / "static" / "styles.css").read_text(encoding="utf-8")
    for token in ("btn-print-pdf", "report-toc", "followup-form", "btn-toggle-uncited"):
        assert token in index_html, f"missing {token} in static/index.html"
    assert "@media print" in styles_css




@pytest.mark.parametrize(
    ("topic", "providers", "phrase", "expected_urls"),
    [
        (
            "How does FlashAttention reduce memory use?",
            ["arxiv", "web"],
            "softmax",
            ["arxiv.org/abs/2205.14135", "github.com/Dao-AILab/flash-attention"],
        ),
        (
            "Compare FlashAttention-2 and FlashAttention-3 memory hierarchy and FP8 throughput tradeoffs on modern GPUs.",
            ["arxiv"],
            "Tensor Memory Accelerator",
            ["arxiv.org/abs/2307.08691", "arxiv.org/abs/2407.08608"],
        ),
        (
            "Compare FlashAttention-2 and FlashAttention-3 FP8 throughput.",
            ["web"],
            "authors report",
            ["tridao.me/blog/2024/flash3/"],
        ),
        (
            "Analyze SQLite WAL mode vs Litestream and Turso for durable edge agent state persistence.",
            ["web", "hn"],
            "one writer",
            ["www.sqlite.org/wal.html", "litestream.io/how-it-works/", "docs.turso.tech/features/embedded-replicas/introduction"],
        ),
        (
            "Evaluate Firecracker microVMs vs gVisor for isolating untrusted LLM-generated Python code execution.",
            ["web", "wikipedia"],
            "Sentry",
            ["firecracker-microvm.github.io/", "gvisor.dev/docs/architecture_guide/intro/", "gvisor.dev/docs/architecture_guide/performance/"],
        ),
    ],
)
def test_cited_samples_respect_source_choices(
    tmp_path: Path, topic: str, providers: list[str], phrase: str, expected_urls: list[str]
) -> None:
    gw = MockB3IQGateway(fail_all=True)
    app = create_app(settings=make_settings(tmp_path, demo_mode=True), b3iq_sdk=mock_sdk(gw.handler))
    with TestClient(app) as client:
        resp = client.post("/api/research", json={
            "topic": topic, "depth": "deep", "sources": providers, "verify_with_code": True,
        })
        dossier_id = resp.json()["id"]
        dossier = wait_for_dossier(client, dossier_id)
        assert dossier["telemetry"]["sample_kind"] == "reference"
        assert phrase in dossier["report_markdown"]
        assert all(s["provider"] in providers and not s["scraped"] for s in dossier["sources"])
        assert [s["url"] for s in dossier["sources"]] == [f"https://{url}" for url in expected_urls]
        assert dossier["citation_stats"]["cited_indices"] == list(range(1, len(expected_urls) + 1))
        assert dossier["citation_stats"]["invalid_indices"] == []
        assert dossier["verifications"][0]["sandbox_id"] == "local-sample-citations"
        export = client.get(f"/api/dossiers/{dossier_id}/export.md").text
        assert "Offline sample" in export and "Local citation check" in export
        assert all(t not in export for t in ("410 ms", "2.8×", "concurrency limit", "Sandbox ID", "example.org"))
        if phrase == "softmax":
            assert "32 MiB" in export and "128 MiB" in export
            response = client.post(f"/api/dossiers/{dossier_id}/followups", json={"question": "How does softmax work?"})
            answer = response.json()["answer_markdown"]
            assert "Related sample note" in answer and "softmax" in answer and "[1]" in answer
            unrelated = client.post(f"/api/dossiers/{dossier_id}/followups", json={"question": "Capital of Japan?"})
            assert "cannot research" in unrelated.json()["answer_markdown"]


@pytest.mark.parametrize(("topic", "providers", "reason"), [
    ("Can electric bicycles use solid-state batteries? [7]", ["web", "arxiv"], "no saved answer"),
    ("How much does SQLite support cost?", ["web"], "no saved answer"),
    ("How does FlashAttention reduce memory use?", ["hn", "wikipedia"], "Enable Web or arXiv"),
    ("SQLite WAL at edge", ["arxiv"], "Enable Web"),
])
def test_offline_plan_has_no_invented_evidence(
    tmp_path: Path, topic: str, providers: list[str], reason: str
) -> None:
    gw = MockB3IQGateway(fail_all=True)
    app = create_app(settings=make_settings(tmp_path, demo_mode=True), b3iq_sdk=mock_sdk(gw.handler))
    with TestClient(app) as client:
        resp = client.post("/api/research", json={"topic": topic, "sources": providers, "verify_with_code": True})
        dossier_id = resp.json()["id"]
        dossier = wait_for_dossier(client, dossier_id)
        assert dossier["telemetry"]["sample_kind"] == "plan"
        assert reason in dossier["report_markdown"] and "No sources were retrieved" in dossier["report_markdown"]
        assert dossier["sources"] == [] and dossier["verifications"] == []
        assert dossier["citation_stats"]["total_citations"] == 0
        assert dossier["citation_stats"]["invalid_indices"] == []
        assert not any(e["type"] in ("source", "scrape", "code_verify") for e in dossier["events"])
        turn = client.post(f"/api/dossiers/{dossier_id}/followups", json={"question": "Why?"})
        assert "cannot research" in turn.json()["answer_markdown"]
        export = client.get(f"/api/dossiers/{dossier_id}/export.md").text
        assert "Research plan" in export and "## References" not in export



def test_numbered_citations_resolve_only_against_saved_evidence() -> None:
    from app.parser import link_citations, source_material

    sources = [{"citation_index": 1, "url": "https://example.org/topic?q=1"}]
    report = (
        "Claim [1](https://model.invalid/invented) [9]. "
        "Literal `data[2]`\n\n```python\ndata[3]\n```"
    )
    stats = audit_citations(report, 1)
    assert stats["cited_indices"] == [1]
    assert stats["invalid_indices"] == [9]
    exported = link_citations(report, sources)
    assert "[1](<https://example.org/topic?q=1>)" in exported
    assert "model.invalid" not in exported
    assert "[9] **(missing source)**" in exported
    assert "`data[2]`" in exported and "data[3]\n```" in exported
    source = {"provider": "arxiv", "scrape_tier": "pack", "scraped": True,
              "snippet": "Search summary", "content_markdown": "A" * 2700}
    assert source_material(source, "quick") == {"evidence_type": "Abstract", "evidence_excerpt": "A" * 1400}
    assert len(source_material(source, "deep")["evidence_excerpt"]) == 2200


def test_title_dedup_keeps_provider_and_excerpt_together() -> None:
    title = "A measured comparison of five approaches to local caching"
    site = {"url": "https://example.org/study", "title": title, "provider": "web", "snippet": "Search text"}
    paper = {
        "url": "https://arxiv.org/abs/2407.08608", "title": title, "provider": "arxiv",
        "content_markdown": "Paper text", "scraped": True, "scrape_tier": "pack",
    }
    other = {**paper, "url": "https://elsewhere.example/study", "content_markdown": "Longer unrelated article text"}
    merged = deduplicate_sources([site, paper, other, {**site, "url": "file:///local/file"}])
    assert len(merged) == 1
    assert merged[0]["provider"] == "arxiv"
    assert merged[0]["url"] == paper["url"]
    assert merged[0]["content_markdown"] == "Paper text"


def test_missing_and_reordered_pages_preserve_evidence_in_followups_and_export(tmp_path: Path) -> None:
    gw = MockB3IQGateway()
    urls = ["https://example.org/a", "https://example.org/b", "https://example.org/c"]
    fallback_requests = []

    def handle(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/v1/vision/search":
            return httpx.Response(200, json={"results": [
                {"url": u, "title": f"Study {i}", "description": f"Search snippet {i}"}
                for i, u in enumerate(urls)
            ]})
        if path == "/v1/routines/gather-sources/runs":
            return httpx.Response(200, json={"status": "succeeded", "result": {"pages": [
                {"page": {"url": urls[2], "markdown": "Page C"}},
                {"url": urls[0], "status_code": 404, "markdown": "Error response"},
                {"markdown": "Unattributed text"},
            ]}})
        if path == "/v1/vision/scrape":
            url = json.loads(request.content)["url"]
            fallback_requests.append(url)
            return httpx.Response(200, json={"url": url, "markdown": "Page B"})
        return gw.handler(request)

    app = create_app(settings=make_settings(tmp_path), b3iq_sdk=mock_sdk(handle))
    with TestClient(app) as client:
        res = client.post("/api/research", json={
            "topic": "How does tiling work?", "depth": "quick", "sources": ["web"], "verify_with_code": False,
        })
        dossier_id = res.json()["id"]
        dossier = wait_for_dossier(client, dossier_id)
        assert dossier["status"] == "completed"
        assert fallback_requests == [urls[1]]
        assert [s["evidence_excerpt"] for s in dossier["sources"]] == ["Search snippet 0", "Page B", "Page C"]
        assert [s["evidence_type"] for s in dossier["sources"]] == ["Search snippet", "Page extract", "Page extract"]
        assert dossier["citation_stats"]["invalid_indices"] == [4]
        turn = client.post(f"/api/dossiers/{dossier_id}/followups", json={"question": "Which source compared latency?"}).json()
        assert turn["citation_stats"]["invalid_indices"] == [4]
        for call in gw.calls[-2:]:
            messages = call["json"]["messages"]
            context = messages[1]["content"]
            assert "Page B" in context and "Page C" in context
            assert "Unattributed text" not in context and "Error response" not in context
            assert "Search snippet 1" not in context
        exported = client.get(f"/api/dossiers/{dossier_id}/export.md").text
        assert "Missing references [4]" in exported
        assert exported.count("[4] **(missing source)**") >= 2
        assert "[2](<https://example.org/b>)" in exported
        assert "Search snippet" in exported and "Page extract" in exported
        payload = client.get(f"/api/dossiers/{dossier_id}/export.json").json()
        assert payload["followups"][0]["citation_stats"] == turn["citation_stats"]
        assert payload["sources"][1]["evidence_excerpt"] == "Page B"


@pytest.mark.parametrize("can_read", [True, False])
def test_documentation_search_balances_manuals_and_requires_page_evidence(tmp_path: Path, can_read: bool) -> None:
    gw = MockB3IQGateway()
    synthesis = []
    attempted = []

    def handle(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        body = json.loads(request.content)
        if path == "/v1/infer/chat/completions":
            messages = body["messages"]
            if "Return strict JSON only" in messages[0]["content"]:
                assert "documentation domain" in messages[1]["content"]
                answer = json.dumps({"web_queries": [
                    "site:fern.example export formats", "site:willow.example export formats",
                ]})
            else:
                synthesis.append(messages)
                answer = "## Executive Summary\n\nFern exports CSV [1]. Willow exports JSON [2]."
            return httpx.Response(200, json={"choices": [{"message": {"content": answer}}]})
        if path == "/v1/vision/search":
            site = body["query"].split()[0].split(":")[1]
            return httpx.Response(200, json={"results": [
                {"url": f"https://{site}.another.example/", "title": "Unrelated manual"},
                *[{"url": f"https://docs.{site}/{i}", "title": "Export documentation",
                   "description": "Unverified snippet"} for i in range(4)],
            ]})
        if path == "/v1/routines/gather-sources/runs":
            return httpx.Response(200, json={"status": "succeeded", "result": {"pages": []}})
        if path == "/v1/vision/scrape":
            url = body["url"]
            attempted.append(url)
            page = "Fern supports CSV" if "fern." in url else "Willow supports JSON"
            return httpx.Response(200, json={"url": url, "markdown": page if can_read else ""})
        return gw.handler(request)

    app = create_app(settings=make_settings(tmp_path), b3iq_sdk=mock_sdk(handle))
    with TestClient(app) as client:
        res = client.post("/api/research", json={
            "topic": "Compare exports in Fern and Willow using official docs.",
            "depth": "quick", "sources": ["web", "hn", "arxiv", "wikipedia"], "verify_with_code": False,
        })
        dossier = wait_for_dossier(client, res.json()["id"])
        assert sorted(attempted) == sorted(
            f"https://docs.{site}.example/{i}" for site in ("fern", "willow") for i in range(2)
        )
        assert all(s["provider"] == "web" and ".another." not in s["url"] for s in dossier["sources"])
        if not can_read:
            assert dossier["error"]["code"] == "documentation_unavailable"
            assert not synthesis
            return
        assert dossier["status"] == "completed"
        assert "Not established" in synthesis[0][0]["content"]
        evidence = synthesis[0][1]["content"]
        assert "Fern supports CSV" in evidence and "Willow supports JSON" in evidence
        assert "Unverified snippet" not in evidence
        assert "Unrelated manual" not in evidence


def test_documentation_preference_preserves_explicit_alternative_sources() -> None:
    assert _docs_requested("Use first-party documentation", ["web"])
    assert not _docs_requested("Compare official docs with practitioner forums", ["web", "hn"])
    assert not _docs_requested("Use official docs", ["wikipedia"])


def test_parallel_web_queries_preserve_order_and_user_scope(tmp_path: Path) -> None:
    from app.researcher import _plan_items

    assert _plan_items("  WAL mode ", 2) == ["WAL mode"]
    assert _plan_items(None, 2) == []
    gw = MockB3IQGateway()
    started = []

    async def handle(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        if request.url.path == "/v1/infer/chat/completions" and "Return strict JSON" in body["messages"][0]["content"]:
            plan = {"web_queries": [None, "first", " First ", {}, "second"]}
            return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps(plan)}}]})
        if request.url.path == "/v1/vision/search":
            q = body["query"]
            started.append(q)
            if q == "first":
                await asyncio.wait_for(ready.wait(), timeout=2)
            else:
                ready.set()
            return httpx.Response(200, json={"results": [
                {"url": "https://manual.example.evil.test/extra", "title": "Off-site"},
                {"url": f"https://manual.example/{q}", "title": q, "description": q},
            ]})
        return gw.handler(request)

    ready = asyncio.Event()
    app = create_app(settings=make_settings(tmp_path), b3iq_sdk=mock_sdk(handle))
    with TestClient(app) as client:
        res = client.post("/api/research", json={
            "topic": "site:manual.example Compare the WAL tradeoffs", "sources": ["web"],
            "depth": "quick", "verify_with_code": False,
        })
        dossier = wait_for_dossier(client, res.json()["id"])
        assert sorted(started) == ["first", "second"]
        assert dossier["status"] == "completed"
        assert [s["url"] for s in dossier["sources"]] == [
            "https://manual.example/first", "https://manual.example/second",
        ]

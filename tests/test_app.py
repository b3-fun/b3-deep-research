from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.parser import audit_citations, extract_chart_svg, normalize_citation_spacing, parse_arxiv_output, sanitize_svg
from app.researcher import build_evidence_distribution_svg, is_degenerate_chart_svg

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


class MockB3IQGateway:
    """In-memory mock of B3IQ's http://127.0.0.1:7700 endpoints for contract verification."""

    def __init__(
        self,
        *,
        fail_all: bool = False,
        routine_404: bool = False,
        run_code_500: bool = False,
    ) -> None:
        self.fail_all = fail_all
        self.routine_404 = routine_404
        self.run_code_500 = run_code_500
        self.calls: list[dict[str, Any]] = []
        self.created_sandboxes: list[dict[str, Any]] = []
        self.deleted_sandboxes: list[str] = []
        self.infer_count = 0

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
            return httpx.Response(
                503,
                json={"code": "gateway_unavailable", "detail": "Upstream B3IQ gateway unreachable"},
            )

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
                return httpx.Response(404, json={"code": "routine_not_found", "detail": "Not published"})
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
            self.created_sandboxes.append(body_json)
            return httpx.Response(
                201,
                json={"id": "sbx_01handsmock00000000000000", "status": "running"},
            )

        if path.startswith("/v1/sandboxes/") and path.endswith("/files"):
            return httpx.Response(204)

        if path.startswith("/v1/sandboxes/") and path.endswith("/run_code"):
            if self.run_code_500:
                return httpx.Response(500, json={"code": "kernel_crash", "detail": "Kernel died"})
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

        if path == "/v1/render/videos":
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

        return httpx.Response(404, json={"code": "not_found", "detail": f"Unmocked route: {path}"})


def make_settings(tmp_path: Path, *, demo_mode: bool = False) -> Settings:
    return Settings(
        app_name="b3-deep-research",
        b3iq_api_url="http://127.0.0.1:7700",
        b3iq_api_key=None,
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
    app = create_app(settings=make_settings(tmp_path), b3iq_transport=httpx.MockTransport(gw.handler))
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
        assert './b3iq-ui.css' in html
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
    app = create_app(settings=make_settings(tmp_path), b3iq_transport=httpx.MockTransport(gw.handler))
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

        # Verify SSE stream replays persisted events cleanly
        with client.stream("GET", f"/api/research/{dossier_id}/stream") as sse:
            assert sse.status_code == 200
            body = "".join(sse.iter_text())
        for expected_evt in ("event: plan", "event: source", "event: scrape", "event: code_verify", "event: section", "event: done"):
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
    app = create_app(settings=make_settings(tmp_path), b3iq_transport=httpx.MockTransport(gw.handler))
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
        b3iq_transport=httpx.MockTransport(gw.handler),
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
        assert dossier["error"]["code"] == "gateway_unavailable"
        assert dossier["error"]["status"] == 503


def test_explicit_demo_mode_preview(tmp_path: Path) -> None:
    gw = MockB3IQGateway(fail_all=True)
    app = create_app(
        settings=make_settings(tmp_path, demo_mode=True),
        b3iq_transport=httpx.MockTransport(gw.handler),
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
    gw = MockB3IQGateway(routine_404=True, run_code_500=True)
    app = create_app(settings=make_settings(tmp_path), b3iq_transport=httpx.MockTransport(gw.handler))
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
        assert dossier["verifications"][0]["error"]["code"] == "kernel_crash"

        # Video render uses live B3IQ Render VideoCreateRequest contract
        vid = client.post(f"/api/dossiers/{dossier_id}/render", json={"mode": "video"})
        assert vid.status_code == 200
        assert vid.json()["render_id"] == "vid_01test00000000000000000000"
        video_calls = [c for c in gw.calls if c["path"] == "/v1/render/videos"]
        assert len(video_calls) == 1
        vbody = video_calls[0]["json"]
        assert vbody["source"]["url"].endswith(f"/dossiers/{dossier_id}/briefing")
        assert isinstance(vbody["beats"], list) and len(vbody["beats"]) >= 1
        assert vbody["style"] == {"background": "auto", "frame": "browser"}
        assert "scroll" not in vbody
        assert "goal" not in vbody
        assert "sandbox" not in vbody["source"]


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


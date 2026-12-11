# Deep Research Studio

**Head & Hands multi-source research studio on B3IQ.** Searches arXiv, Wikipedia, and Hacker News via keyless Action Packs, verifies quantitative claims inside an isolated warm `code-interpreter` microVM (`egress: deny`), synthesizes cited dossiers with `b3os/default`, and indexes everything in SQLite FTS5.

<a href="https://b3iq.org/deploy?repo=https://github.com/b3-fun/b3-deep-research">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="./assets/deploy-on-b3iq-dark.svg">
    <source media="(prefers-color-scheme: light)" srcset="./assets/deploy-on-b3iq-light.svg">
    <img alt="Deploy on B3IQ" src="./assets/deploy-on-b3iq-dark.svg" height="38">
  </picture>
</a>

<br/>

![Deep Research Studio live on B3IQ](./assets/preview.png)

### Live Walkthrough (Captured with B3IQ Render)

![Deep Research Studio animated demo on deep-research.b3iq.app](./assets/demo.gif)

---

### Architecture

![Deep Research Studio B3IQ Architecture](./assets/architecture.svg)

| B3IQ Primitive | Role in Deep Research Studio | Keys Needed |
| :--- | :--- | :--- |
| **Action Packs** | `arxiv`, `wikipedia`, and `hacker-news` keyless search & paper retrieval | None |
| **Browsers (`vision`)** | Scrapes linked primary articles and technical references on demand | None |
| **Warm `code-interpreter`** | Isolated Python microVM (`1024 MiB`, `egress: deny`) verifies numbers & plots SVG charts | None |
| **Platform Inference** | `b3os/default` plans queries, cross-checks evidence, and writes inline-cited dossiers | None |
| **Routine + Render + FTS5** | `gather-sources` routine, studio briefing PNG/MP4 exports, `2 GiB` SQLite FTS5 archive | None |

---

### Quickstart

```bash
# Deploy directly from GitHub on B3IQ (zero secrets required)
npx b3iq deploy https://github.com/b3-fun/b3-deep-research

# Or run locally with tests
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt pytest
.venv/bin/pytest -q
DEMO_MODE=1 .venv/bin/uvicorn app.main:app --port 8000
```

<details>
<summary><strong>API, Verification & Evals</strong></summary>

- **Head & Hands:** Claims extracted from papers and threads are double-checked with runnable Python code in a disposable sandbox before synthesis.
- **Endpoints:** `GET /healthz`, `POST /api/research`, `GET /api/research/:id/stream` (SSE), `GET /api/dossiers`, `POST /api/eval`.
- **CI Evals:** `b3iq.yaml` runs `evals/cases.jsonl` scoring JSON schema validity, inline citation presence, and LLM-judged grounding.

</details>

Apache-2.0 · Built with [B3IQ](https://b3iq.org)

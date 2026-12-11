# Deep Research Studio

**Head & Hands multi-source research studio on B3IQ.** Searches arXiv, Wikipedia, and Hacker News via keyless Action Packs, verifies quantitative claims inside an isolated warm `code-interpreter` microVM (`egress: deny`), synthesizes cited dossiers with `b3os/default`, and indexes everything in SQLite FTS5.

<p>
  <a href="https://b3iq.org/deploy?repo=https://github.com/b3-fun/b3-deep-research">
    <picture>
      <source media="(prefers-color-scheme: dark)" srcset="./assets/deploy-on-b3iq-dark.svg">
      <source media="(prefers-color-scheme: light)" srcset="./assets/deploy-on-b3iq-light.svg">
      <img alt="Deploy on B3IQ" src="./assets/deploy-on-b3iq-dark.svg" height="38">
    </picture>
  </a>&nbsp;
  <a href="https://deep-research.b3iq.app">
    <picture>
      <source media="(prefers-color-scheme: dark)" srcset="./assets/try-live-demo-dark.svg">
      <source media="(prefers-color-scheme: light)" srcset="./assets/try-live-demo-light.svg">
      <img alt="Try Live Demo" src="./assets/try-live-demo-dark.svg" height="38">
    </picture>
  </a>
</p>

> **Try it live:** [deep-research.b3iq.app](https://deep-research.b3iq.app) · **Browse all templates:** [b3iq.org/platform/templates](https://b3iq.org/platform/templates)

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

## B3IQ vs. DIY Stack

![B3IQ vs. DIY Stack — Deep Research Studio](./assets/stack-comparison.svg)

| Stack | Vendors | External Keys | Solo (100/mo) | Team (1,000/mo · 4 devs) | Scale (10,000/mo · 5 devs) |
| :--- | :---: | :---: | ---: | ---: | ---: |
| **B3IQ Platform** (`512 MiB` service · `b3iq.yaml`) | **1** | **0** | `$6.81` | **`$17.22`** | **`$121.34`** |
| **Vercel** + Turso + Browserless + OpenRouter | 4 | 3 | `$0.30` | `$137.00` | `$299.00` |
| **Railway** + E2B + Browserless + OpenRouter | 4 | 3 | `$5.30` | `$198.26` | `$342.59` |

<sub>Right-sized 512 MiB B3IQ service; Qwen 3.5 9B FP8 token parity across stacks; Dec 2026 list prices. Solo reflects hobby free tiers. Full methodology, raw latency JSON, and reproducible harnesses in [b3-fun/b3-platform-benchmarks](https://github.com/b3-fun/b3-platform-benchmarks).</sub>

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
- **Endpoints:** `GET /healthz`, `POST /api/research`, `GET /api/research/:id/stream` (SSE), `GET /api/dossiers`, `POST /api/dossiers/:id/followups`, `POST /api/eval`.
- **Optional Slack Publishing:** Deploy with `b3iq apply -f b3iq.slack.yaml` (uses `routines/publish-report.yaml`) to screenshot and post finished dossiers to Slack automatically.
- **CI Evals:** `b3iq.yaml` runs `evals/cases.jsonl` scoring JSON schema validity, inline citation presence, and LLM-judged grounding.

</details>

Apache-2.0 · Built with [B3IQ](https://b3iq.org)

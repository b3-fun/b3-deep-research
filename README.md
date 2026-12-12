<p align="center">
  <img src="./assets/hero-banner.png" alt="Deep Research Studio on B3IQ" width="880" />
</p>

<p align="center">
  <a href="https://b3iq.org/deploy?repo=https://github.com/b3-fun/b3-deep-research">
    <picture>
      <source media="(prefers-color-scheme: dark)" srcset="./assets/deploy-on-b3iq-dark.svg">
      <source media="(prefers-color-scheme: light)" srcset="./assets/deploy-on-b3iq-light.svg">
      <img alt="Deploy on B3IQ" src="./assets/deploy-on-b3iq-dark.svg" height="38">
    </picture>
  </a>&nbsp;&nbsp;
  <a href="https://deep-research.b3iq.app">
    <picture>
      <source media="(prefers-color-scheme: dark)" srcset="./assets/try-live-demo-dark.svg">
      <source media="(prefers-color-scheme: light)" srcset="./assets/try-live-demo-light.svg">
      <img alt="Try Live Demo" src="./assets/try-live-demo-dark.svg" height="38">
    </picture>
  </a>
</p>

<p align="center">
  <a href="https://deep-research.b3iq.app"><b>Live App</b></a> &middot;
  <a href="#live-walkthrough">Demo</a> &middot;
  <a href="#architecture">Architecture</a> &middot;
  <a href="#b3iq-vs-diy-stack">B3IQ vs. DIY</a> &middot;
  <a href="#quickstart">Quickstart</a> &middot;
  <a href="https://b3iq.org/platform/templates">All Templates</a>
</p>

Searches arXiv, Wikipedia, and Hacker News without external API keys, checks quantitative claims inside an isolated Firecracker microVM (`egress: deny`), and saves inline-cited dossiers to SQLite FTS5. One `b3iq.yaml` provisions the app, browsers, code sandbox, co-located inference, and persistent storage.

<p align="center">
  <img src="./assets/preview.png" alt="Deep Research Studio live on B3IQ" width="880" />
</p>

## Live Walkthrough

<p align="center">
  <img src="./assets/demo.gif" alt="Deep Research Studio animated walkthrough on deep-research.b3iq.app" width="880" />
</p>

<p align="center"><em>Running a live multi-source research query and Python verification pass on deep-research.b3iq.app.</em></p>

## Architecture

<p align="center">
  <img src="./assets/architecture.png" alt="Deep Research Studio B3IQ architecture" width="880" />
</p>

<p align="center"><em>All five B3IQ primitives run over the 0.70 ms local bus with zero external keys.</em></p>

## B3IQ vs. DIY Stack

<p align="center">
  <img src="./assets/stack-comparison.png" alt="B3IQ vs. DIY Stack — Deep Research Studio" width="880" />
</p>

<p align="center"><em>Right-sized 512 MiB B3IQ service with Qwen 3.5 9B FP8 token parity (Dec 2026 list prices; solo hobby free tiers differ). Methodology and raw JSON in <a href="https://github.com/b3-fun/b3-platform-benchmarks">b3-fun/b3-platform-benchmarks</a>.</em></p>

<details>
<summary><strong>View full 3-tier cost breakdown (Solo / Team / Scale)</strong></summary>

<br/>

| Stack | Vendors | External Keys | Solo (100/mo) | Team (1,000/mo · 4 devs) | Scale (10,000/mo · 5 devs) |
| :--- | :---: | :---: | ---: | ---: | ---: |
| **B3IQ Platform** (`512 MiB` · `b3iq.yaml`) | **1** | **0** | `$6.81` | **`$17.22`** | `$121.34` |
| **Vercel + Turso + Browserless + OpenRouter** | 4 | 3 | `$0.30` | `$137.00` | `$299.00` |
| **Railway + E2B + Browserless + OpenRouter** | 4 | 3 | `$5.30` | `$198.26` | `$342.59` |

</details>

## Quickstart

```bash
# Deploy directly from GitHub on B3IQ (zero secrets required)
npx b3iq deploy https://github.com/b3-fun/b3-deep-research

# Local tests & offline demo
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt pytest
.venv/bin/pytest -q
DEMO_MODE=1 .venv/bin/uvicorn app.main:app --port 8000
```

<details>
<summary><strong>API, optional Slack routine & CI evals</strong></summary>

<br/>

- **Action Packs:** `io.b3os/arxiv`, `io.b3os/wikipedia`, and `io.b3os/hacker-news` (keyless).
- **Endpoints:** `GET /healthz`, `POST /api/research`, `GET /api/research/:id/stream` (SSE), `GET /api/dossiers`, `POST /api/dossiers/:id/followups`, `POST /api/eval`.
- **Optional Slack publishing:** Deploy with `b3iq apply -f b3iq.slack.yaml` to screenshot and post finished dossiers via `routines/publish-report.yaml`.
- **CI evals:** `b3iq.yaml` runs `evals/cases.jsonl` checking JSON schema validity, inline citations, and grounding.

</details>

---

Apache-2.0 · Built on [B3IQ](https://b3iq.org) · [Browse all templates](https://b3iq.org/platform/templates)

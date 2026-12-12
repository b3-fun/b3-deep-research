# Deep Research

**How does FlashAttention-3 use Hopper GPUs?** Open the FlashAttention-3 sample and select citation **[2]** to read the saved note beside the claim. Use **Copy with source** to take the passage and its link into a design review.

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
  <img src="./assets/preview.png" alt="Sample FlashAttention brief with citation 2 selected and its arXiv source open" width="1040" />
</p>

## Check a claim

1. Choose **Edit question** to adapt the example, or start a new report. Select sources and choose Quick or Deep.
2. Open a numbered citation. Check whether the page extract, abstract, summary or search snippet supports the claim. The citation check flags missing references but cannot establish whether a claim is true.
3. Export Markdown for linked references or JSON for captured text and citation counts. Follow-ups use the saved evidence. Start a new report to refresh it.

## Run locally

From the repository root with Python 3.11 or newer, run

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt pytest pytest-asyncio
.venv/bin/python -m pytest -q
DEMO_MODE=1 DATA_DIR=./data/demo .venv/bin/python -m uvicorn app.main:app --port 8000
```

Open [localhost:8000](http://localhost:8000). **Demo mode** opens saved examples with sources. Other questions produce a research plan. Follow-ups search saved notes, and the local check compares citation numbers with the reference list.

## Run live

Deploy your fork with [b3iq.yaml](./b3iq.yaml). The service uses B3IQ inference, web retrieval and the arXiv, Wikipedia and Hacker News packs. Optional Python checks use an isolated sandbox. The example buttons still open saved material. Submit your question with **Research** to run a live search.

Live runs use credits. The default public deployment shares reports, questions and follow-ups. Restrict access before researching private topics. For optional automatic publishing, configure a Slack connection, your channel and your own public URL in [b3iq.slack.yaml](./b3iq.slack.yaml).

## API

- Start a saved example with `POST /api/research` and `{"topic":"SQLite WAL at edge","sample":true}`. Omit `sample` for regular research.
- Follow `GET /api/research/{id}/stream` and ask a question with `POST /api/dossiers/{id}/followups`.
- Download `GET /api/dossiers/{id}/export.md` or `GET /api/dossiers/{id}/export.json`.

---

Apache-2.0 · Built on [B3IQ](https://b3iq.org) · [Browse all templates](https://b3iq.org/platform/templates)

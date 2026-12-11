# b3-deep-research

<a href="https://b3iq.org/deploy?repo=https://github.com/b3-fun/b3-deep-research">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="./assets/deploy-on-b3iq-dark.svg" />
    <source media="(prefers-color-scheme: light)" srcset="./assets/deploy-on-b3iq-light.svg" />
    <img alt="Deploy on B3IQ" src="./assets/deploy-on-b3iq-dark.svg" height="36" />
  </picture>
</a>

![deep-research B3IQ Architecture](./assets/architecture.svg)

Multi-source research studio running on B3IQ with zero external API keys.

Give it a technical, market, or scientific question. It decomposes the prompt into sub-questions, pulls evidence across Web Search, arXiv, Wikipedia, and Hacker News in parallel, scrapes primary pages through a B3IQ Routine, verifies numbers and renders charts inside an ephemeral `code-interpreter` sandbox (`egress: deny` without secrets or a grant), synthesizes a cited report, and indexes every dossier in SQLite FTS5 on a mounted volume.

## Deploy

Click the button above, or deploy from the CLI:

```bash
npx b3iq deploy https://github.com/b3-fun/b3-deep-research
```

Inside B3IQ, `b3iq.yaml` provisions the `studio` service, the `gather-sources` routine, the `dossiers` volume (`/data`), and a least-privilege sandbox grant capped at $25. No `.env` file or third-party API keys are required.

## What runs on B3IQ (0 external keys)

| Capability | B3IQ primitive | How this app uses it |
| --- | --- | --- |
| Planning & synthesis | `POST /v1/infer/chat/completions` (`b3os/default`) | Breaks prompts into sub-questions, generates Python verification scripts, and writes grounded reports with `[1]`..`[N]` citations. |
| Web discovery | `POST /v1/vision/search` | Finds primary documentation, benchmarks, and engineering posts. |
| Parallel page scraping | `routines/gather-sources.yaml` (`vision/scrape@1`) | Scrapes up to 8 candidate URLs at concurrency 4 in one ephemeral routine run. |
| Academic & community sources | `POST /v1/actions/call` | Calls keyless packs `io.b3os/arxiv`, `io.b3os/wikipedia`, and `io.b3os/hacker-news`. |
| Quantitative verification | `POST /v1/sandboxes` (`code-interpreter`) | Spawns a short-lived hands sandbox (`egress: deny`, zero secrets, zero grant), mounts `/workspace/sources.json`, executes Python checks and SVG chart generation, then deletes the sandbox. |
| Briefing cards | `POST /v1/render/screenshots` and `/v1/render/videos` | Renders a 1200x675 briefing snapshot or walkthrough clip from a finished dossier. |
| Durable storage | Volume `dossiers` -> `/data/research.db` | SQLite in WAL mode with FTS5 full-text search across titles, topics, summaries, and report bodies. |

## Head and hands isolation

The `studio` service is the head. It holds the B3IQ sandbox grant and runs only committed code from this repository, with outbound internet egress denied (`egress: { mode: deny }`).

Model-written Python never executes inside `studio`. For each research run with code verification enabled, `studio` creates a fresh `code-interpreter` sandbox with `egress: { mode: deny }`, omitting `secrets`, head `env` variables, and `api` scopes. The head uploads `/workspace/sources.json`, calls `run_code`, captures sanitized stdout and SVG/PNG charts, and deletes the sandbox in a `finally` block.

## Local development

Run against a live B3IQ gateway using a project API key:

```bash
cp .env.example .env
# Edit .env with your B3IQ_API_URL (e.g. https://api.b3iq.org) and B3IQ_API_KEY
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/uvicorn app.main:app --reload --port 8000
```

Preview the UI offline without B3IQ connectivity by setting `DEMO_MODE=1` explicitly:

```bash
DEMO_MODE=1 DATA_DIR=./data uv run --with fastapi --with uvicorn --with httpx uvicorn app.main:app --port 8000
```

When `DEMO_MODE` is unset or `0`, the app never fabricates results. Upstream failures are persisted on the dossier and shown with their HTTP status, error code, endpoint, and detail message.

## API reference

| Method & path | Purpose |
| --- | --- |
| `GET /healthz` | Liveness and SQLite readiness probe (`{"ok": true, "app": "b3-deep-research", "db": "ok"}`). |
| `GET /api/config` | Active model, auth mode, enabled packs, and routine metadata. |
| `POST /api/research` | Start a research run (`{ topic, depth: "quick"\|"deep", sources, verify_with_code }`). Returns `202` with `{ id }`. |
| `GET /api/research/{id}/stream` | Server-Sent Events stream (`plan`, `source`, `scrape`, `code_verify`, `section`, `done`, `error`) with full replay from SQLite. |
| `GET /api/dossiers?q=` | List saved dossiers or query them with SQLite FTS5 prefix search. |
| `GET /api/dossiers/{id}` | Full dossier payload including report, sources, verification outputs, events, and renders. |
| `DELETE /api/dossiers/{id}` | Remove a dossier and all child records. |
| `GET /api/dossiers/{id}/export.md` | Download self-contained Markdown report with sandbox output and numbered references. |
| `GET /api/dossiers/{id}/export.json` | Download full dossier JSON. |
| `POST /api/dossiers/{id}/render` | Trigger B3IQ Render (`{ mode: "screenshot"\|"video", theme }`) and store the artifact link. |
| `GET /dossiers/{id}/briefing` | Self-contained 1200x675 HTML briefing card used by Render and print previews. |
| `POST /api/eval` | Synchronous structured research endpoint consumed by the `grounding` eval suite in `b3iq.yaml`. |

## Tests and evals

Run the unit and HTTP integration suite (mocked B3IQ gateway covering inference, Vision, keyless packs, routine fallback, Head & Hands teardown, SSE replay, FTS5 search, exports, and Render):

```bash
uv run --with fastapi --with uvicorn --with httpx --with pytest pytest -v
```

Pull requests run the `grounding` suite declared in `b3iq.yaml` (`evals/cases.jsonl`, JSON Schema validation against `evals/schema/eval-output.json`, citation regex check, and the LLM judge rubric in `evals/rubrics/grounded.md`).

## License

Apache-2.0. See [LICENSE](LICENSE).

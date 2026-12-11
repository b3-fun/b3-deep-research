// B3 Deep Research Studio — zero-dependency client using relative URLs (./api/...)
// Works identically at https://<app>.b3iq.app/ and behind /sbx/<host>/<port>/<token>/.

const state = {
  dossiers: [],
  activeId: null,
  activeDossier: null,
  activeTab: "report",
  sourceFilter: "all",
  eventSource: null,
  pollTimer: null,
  searchQuery: "",
  searchTimer: null,
  config: null,
};

const els = {
  sidebar: document.getElementById("sidebar"),
  sidebarBackdrop: document.getElementById("sidebar-backdrop"),
  btnMenu: document.getElementById("btn-menu"),
  btnNew: document.getElementById("btn-new-research"),
  btnTheme: document.getElementById("btn-theme-toggle"),
  themeLabel: document.getElementById("theme-toggle-label"),
  searchInput: document.getElementById("dossier-search"),
  dossierList: document.getElementById("dossier-list"),
  dossierCount: document.getElementById("dossier-count"),
  topbarTitle: document.getElementById("topbar-title"),
  demoBadge: document.getElementById("demo-badge"),
  runtimeModeLabel: document.getElementById("runtime-mode-label"),
  runtimeModelLabel: document.getElementById("runtime-model-label"),

  composerView: document.getElementById("composer-view"),
  researchForm: document.getElementById("research-form"),
  topicInput: document.getElementById("topic-input"),
  verifyToggle: document.getElementById("verify-code-toggle"),
  btnStart: document.getElementById("btn-start-research"),

  dossierView: document.getElementById("dossier-view"),
  dossierBadges: document.getElementById("dossier-badges"),
  dossierTitle: document.getElementById("dossier-title"),
  dossierTopic: document.getElementById("dossier-topic"),
  dossierError: document.getElementById("dossier-error"),
  errorTitle: document.getElementById("error-title"),
  errorDetail: document.getElementById("error-detail"),
  stageRail: document.getElementById("stage-rail"),

  metricSources: document.getElementById("metric-sources"),
  metricCoverage: document.getElementById("metric-coverage"),
  metricSandbox: document.getElementById("metric-sandbox"),
  metricElapsed: document.getElementById("metric-elapsed"),

  btnRenderCard: document.getElementById("btn-render-card"),
  btnCopyMd: document.getElementById("btn-copy-md"),
  btnExportMd: document.getElementById("btn-export-md"),
  btnExportJson: document.getElementById("btn-export-json"),
  btnDelete: document.getElementById("btn-delete-dossier"),

  tabEventsCount: document.getElementById("tab-events-count"),
  tabSourcesCount: document.getElementById("tab-sources-count"),
  renderStrip: document.getElementById("render-strip"),
  inlineChartBox: document.getElementById("inline-chart-box"),
  reportProse: document.getElementById("report-prose"),
  citationsFooter: document.getElementById("citations-footer"),
  citationsList: document.getElementById("citations-list"),
  timelineFeed: document.getElementById("timeline-feed"),
  verifyContent: document.getElementById("verify-content"),
  sourceFilters: document.getElementById("source-filters"),
  sourcesGrid: document.getElementById("sources-grid"),
  toastRegion: document.getElementById("toast-region"),
};

// ------------------------------------------------------------------
// Theme Toggle (B3IQ Light Zinc default + Dark Zinc toggle)
// ------------------------------------------------------------------
function getRenderedTheme() {
  const saved = safeStorageGet("b3dr-color-scheme");
  return saved === "dark" ? "dark" : "light";
}

function applyTheme(explicit) {
  const theme = explicit === "dark" ? "dark" : "light";
  const meta = document.querySelector('meta[name="color-scheme"]');
  if (meta) meta.content = theme;
  document.documentElement.dataset.theme = theme;
  els.themeLabel.textContent = theme === "dark" ? "Light" : "Dark";
}

function toggleTheme() {
  const rendered = getRenderedTheme();
  const target = rendered === "dark" ? "light" : "dark";
  safeStorageSet("b3dr-color-scheme", target);
  applyTheme(target);
  if (state.activeDossier) {
    renderInlineChart(state.activeDossier);
    renderVerification(state.activeDossier.verifications || []);
  }
}

function safeStorageGet(k) {
  try { return localStorage.getItem(k); } catch { return null; }
}
function safeStorageSet(k, v) {
  try { localStorage.setItem(k, v); } catch { /* ignore */ }
}
function safeStorageRemove(k) {
  try { localStorage.removeItem(k); } catch { /* ignore */ }
}

// ------------------------------------------------------------------
// Toast Helper
// ------------------------------------------------------------------
function toast(message) {
  const node = document.createElement("div");
  node.className = "toast";
  node.textContent = message;
  els.toastRegion.appendChild(node);
  setTimeout(() => {
    node.style.opacity = "0";
    node.style.transform = "translateY(6px)";
    setTimeout(() => node.remove(), 220);
  }, 2600);
}

// ------------------------------------------------------------------
// API Helpers (strictly relative paths)
// ------------------------------------------------------------------
async function apiFetch(path, options = {}) {
  const res = await fetch(path, {
    ...options,
    headers: {
      "content-type": "application/json",
      ...(options.headers || {}),
    },
  });
  const text = await res.text();
  let data = {};
  try {
    data = text ? JSON.parse(text) : {};
  } catch {
    data = { detail: text };
  }
  if (!res.ok) {
    const err = data.error || data;
    throw new Error(err.detail || err.message || `Request failed (${res.status})`);
  }
  return data;
}

async function loadConfig() {
  try {
    const cfg = await apiFetch("./api/config");
    state.config = cfg;
    els.runtimeModelLabel.textContent = cfg.model || "b3os/default";
    const isDemo = Boolean(cfg.demo_mode);
    els.demoBadge.hidden = !isDemo;
    if (isDemo) {
      els.runtimeModeLabel.textContent = "DEMO_MODE=1 · Offline Preview";
    } else if (cfg.auth_mode === "api-key") {
      els.runtimeModeLabel.textContent = "B3IQ API Key · Live Gateway";
    } else {
      els.runtimeModeLabel.textContent = "B3IQ Sandbox Grant · 0 Keys";
    }
  } catch {
    els.demoBadge.hidden = true;
    els.runtimeModeLabel.textContent = "Gateway status unknown";
  }
}

async function loadDossiers(q = state.searchQuery) {
  const qs = q ? `?q=${encodeURIComponent(q)}` : "";
  try {
    const data = await apiFetch(`./api/dossiers${qs}`);
    state.dossiers = data.items || [];
    renderSidebarList();
    return state.dossiers;
  } catch (err) {
    toast(`Failed to load dossiers: ${err.message}`);
    return [];
  }
}

async function openDossier(id, { attachStream = true } = {}) {
  closeStream();
  state.activeId = id;
  closeMobileSidebar();
  try {
    const dossier = await apiFetch(`./api/dossiers/${encodeURIComponent(id)}`);
    state.activeDossier = dossier;
    els.composerView.hidden = true;
    els.dossierView.hidden = false;
    renderSidebarList();
    renderDossier();

    if (attachStream && (dossier.status === "queued" || dossier.status === "running")) {
      const lastSeq = (dossier.events || []).reduce((m, e) => Math.max(m, e.seq || 0), 0);
      attachSse(id, lastSeq);
    }
  } catch (err) {
    toast(`Could not load dossier: ${err.message}`);
  }
}

function showComposer() {
  closeStream();
  state.activeId = null;
  state.activeDossier = null;
  els.dossierView.hidden = true;
  els.composerView.hidden = false;
  els.topbarTitle.textContent = "New Research Brief";
  renderSidebarList();
  closeMobileSidebar();
  els.topicInput.focus();
}

// ------------------------------------------------------------------
// SSE Live Stream + Polling Fallback
// ------------------------------------------------------------------
function closeStream() {
  if (state.eventSource) {
    state.eventSource.close();
    state.eventSource = null;
  }
  if (state.pollTimer) {
    clearInterval(state.pollTimer);
    state.pollTimer = null;
  }
}

function attachSse(id, afterSeq = 0) {
  closeStream();
  const url = `./api/research/${encodeURIComponent(id)}/stream?after_seq=${afterSeq}`;
  const es = new EventSource(url);
  state.eventSource = es;

  const eventTypes = ["plan", "source", "scrape", "code_verify", "section", "done", "error"];
  for (const type of eventTypes) {
    es.addEventListener(type, (e) => {
      if (state.activeId !== id || !state.activeDossier) return;
      let evt;
      try {
        evt = JSON.parse(e.data);
      } catch {
        return;
      }
      handleLiveEvent(evt);
    });
  }

  es.onerror = () => {
    if (
      state.activeDossier &&
      ["completed", "failed", "canceled"].includes(state.activeDossier.status)
    ) {
      closeStream();
    }
  };

  // Lightweight polling fallback guarantees live updates behind SSE-buffering proxies.
  state.pollTimer = setInterval(async () => {
    if (state.activeId !== id) {
      closeStream();
      return;
    }
    try {
      const latest = await apiFetch(`./api/dossiers/${encodeURIComponent(id)}`);
      if (state.activeId !== id) return;
      state.activeDossier = latest;
      renderDossier();
      if (["completed", "failed", "canceled"].includes(latest.status)) {
        closeStream();
        void loadDossiers();
        if (latest.status === "completed") {
          toast("Research dossier completed");
        }
      }
    } catch {
      // ignore transient poll errors while SSE is active
    }
  }, 1200);
}

function handleLiveEvent(evt) {
  const d = state.activeDossier;
  if (!d) return;
  d.events = d.events || [];
  if (!d.events.some((x) => x.seq === evt.seq)) {
    d.events.push(evt);
  }
  const p = evt.payload || {};

  if (evt.type === "plan") {
    d.status = "running";
    if (p.title) d.title = p.title;
    if (p.angle) d.angle = p.angle;
    if (p.sub_questions) d.sub_questions = p.sub_questions;
  } else if (evt.type === "source" && !p.warning) {
    d.sources = d.sources || [];
    if (!d.sources.some((s) => s.citation_index === p.citation_index)) {
      d.sources.push({
        citation_index: p.citation_index,
        provider: p.provider,
        title: p.title,
        url: p.url,
        snippet: p.snippet || "",
        published_at: p.published_at || null,
        score: p.score ?? null,
        scraped: false,
      });
      d.source_count = d.sources.length;
    }
  } else if (evt.type === "section" && p.markdown) {
    const existing = d.report_markdown || "";
    if (!existing.includes(p.markdown.slice(0, 60))) {
      d.report_markdown = existing ? `${existing}\n\n${p.markdown}` : p.markdown;
    }
  } else if (evt.type === "done") {
    closeStream();
    openDossier(d.id, { attachStream: false });
    loadDossiers();
    toast("Research dossier completed");
    return;
  } else if (evt.type === "error") {
    closeStream();
    d.status = "failed";
    d.error = p;
    openDossier(d.id, { attachStream: false });
    loadDossiers();
    return;
  }

  renderDossier();
}

// ------------------------------------------------------------------
// Rendering
// ------------------------------------------------------------------
function renderSidebarList() {
  els.dossierCount.textContent = String(state.dossiers.length);
  els.dossierList.replaceChildren();

  if (!state.dossiers.length) {
    const empty = document.createElement("div");
    empty.className = "empty-list";
    empty.textContent = state.searchQuery
      ? `No dossiers match "${state.searchQuery}".`
      : "No dossiers yet.";
    els.dossierList.appendChild(empty);
    return;
  }

  for (const item of state.dossiers) {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = `dossier-item${item.id === state.activeId ? " active" : ""}`;
    btn.addEventListener("click", () => openDossier(item.id));

    const title = document.createElement("div");
    title.className = "dossier-item-title";
    title.textContent = item.title || item.topic;

    const meta = document.createElement("div");
    meta.className = "dossier-item-meta";

    const dot = document.createElement("span");
    dot.className = `status-dot ${item.status}`;
    meta.appendChild(dot);

    const depth = document.createElement("span");
    depth.className = "dossier-item-badge";
    depth.textContent = item.depth || "deep";
    meta.appendChild(depth);

    const src = document.createElement("span");
    src.textContent = `${item.source_count || 0} src`;
    meta.appendChild(src);

    const dt = document.createElement("span");
    dt.textContent = formatShortTime(item.created_at);
    meta.appendChild(dt);

    btn.append(title, meta);
    els.dossierList.appendChild(btn);
  }
}

function renderDossier() {
  const d = state.activeDossier;
  if (!d) return;

  els.topbarTitle.textContent = d.title || d.topic;
  els.dossierTitle.textContent = d.title || d.topic;
  els.dossierTopic.textContent = d.angle ? `${d.topic} — ${d.angle}` : d.topic;

  // Badges
  els.dossierBadges.replaceChildren();
  els.dossierBadges.appendChild(makePill(d.status.toUpperCase(), d.status === "completed" ? "pill-accent" : ""));
  els.dossierBadges.appendChild(makePill((d.depth || "deep").toUpperCase(), "mono"));
  els.dossierBadges.appendChild(makePill(d.id, "mono"));
  if (d.demo_mode) {
    els.dossierBadges.appendChild(makePill("DEMO PREVIEW", "pill-demo"));
  }

  // Export links (strictly relative)
  els.btnExportMd.href = `./api/dossiers/${encodeURIComponent(d.id)}/export.md`;
  els.btnExportJson.href = `./api/dossiers/${encodeURIComponent(d.id)}/export.json`;

  // Honest Error Banner
  if (d.error) {
    els.dossierError.hidden = false;
    els.errorTitle.textContent = `${d.error.code || "error"} (${d.error.status || 500}) · ${d.error.endpoint || "b3iq"}`;
    els.errorDetail.textContent = d.error.detail || "Upstream request failed.";
  } else {
    els.dossierError.hidden = true;
  }

  // Stage Rail
  const seenTypes = new Set((d.events || []).map((e) => e.type));
  const stages = ["plan", "source", "scrape", "code_verify", "section"];
  let lastDoneIdx = -1;
  stages.forEach((st, i) => {
    if (seenTypes.has(st)) lastDoneIdx = i;
  });
  els.stageRail.querySelectorAll(".stage-node").forEach((node, idx) => {
    node.classList.remove("active", "done");
    if (d.status === "completed") {
      node.classList.add("done");
    } else if (idx < lastDoneIdx) {
      node.classList.add("done");
    } else if (idx === lastDoneIdx || (lastDoneIdx === -1 && idx === 0 && d.status === "running")) {
      node.classList.add("active");
    }
  });

  // Metrics
  const sources = d.sources || [];
  const stats = d.citation_stats || {};
  const verifs = d.verifications || [];
  const coverage = Math.round((stats.coverage_ratio || 0) * 100);
  els.metricSources.textContent = String(sources.length);
  els.metricCoverage.textContent = sources.length ? `${coverage}%` : "—";
  if (verifs.length) {
    els.metricSandbox.textContent = verifs[0].error ? "Failed" : "Verified";
  } else {
    els.metricSandbox.textContent = d.verify_with_code ? (d.status === "running" ? "Pending" : "Skipped") : "Off";
  }
  const elapsedMs = d.telemetry && d.telemetry.elapsed_ms;
  els.metricElapsed.textContent = elapsedMs ? `${(elapsedMs / 1000).toFixed(1)}s` : d.status === "running" ? "Live…" : "—";

  els.tabEventsCount.textContent = String((d.events || []).length);
  els.tabSourcesCount.textContent = String(sources.length);

  renderBriefingStrip(d);
  renderInlineChart(d);
  renderReportProse(d);
  renderCitationsFooter(sources);
  renderTimeline(d.events || []);
  renderVerification(verifs);
  renderSourcesTab(sources);
}

function renderBriefingStrip(d) {
  const renders = d.renders || [];
  if (!renders.length) {
    els.renderStrip.replaceChildren();
    els.renderStrip.hidden = true;
    return;
  }
  const latest = renders[0];
  els.renderStrip.hidden = false;
  els.renderStrip.replaceChildren();

  const head = document.createElement("div");
  head.className = "render-strip-head";

  const info = document.createElement("div");
  info.className = "mono";
  info.style.fontSize = "12px";
  info.textContent = `B3IQ Render · ${latest.mode.toUpperCase()} (${latest.render_id}) · ${latest.status}`;

  const links = document.createElement("div");
  links.style.display = "flex";
  links.style.gap = "8px";

  const htmlLink = document.createElement("a");
  htmlLink.className = "btn btn-ghost btn-sm";
  htmlLink.href = `./dossiers/${encodeURIComponent(d.id)}/briefing`;
  htmlLink.target = "_blank";
  htmlLink.rel = "noopener noreferrer";
  htmlLink.textContent = "Open Briefing HTML";
  links.appendChild(htmlLink);

  if (latest.artifact_url) {
    const artLink = document.createElement("a");
    artLink.className = "btn btn-secondary btn-sm";
    artLink.href = latest.artifact_url;
    artLink.target = "_blank";
    artLink.rel = "noopener noreferrer";
    artLink.textContent = "Open Rendered Artifact";
    links.appendChild(artLink);
  }

  head.append(info, links);
  els.renderStrip.appendChild(head);

  if (latest.artifact_url && (latest.content_type || "").startsWith("image/")) {
    const img = document.createElement("img");
    img.className = "render-preview-img";
    img.src = latest.artifact_url;
    img.alt = `Rendered executive briefing card for ${d.title}`;
    els.renderStrip.appendChild(img);
  }
}

function renderInlineChart(d) {
  const v = (d.verifications || [])[0];
  if (!v || (!v.chart_svg && !v.chart_png_b64)) {
    els.inlineChartBox.hidden = true;
    return;
  }
  els.inlineChartBox.hidden = false;
  els.inlineChartBox.replaceChildren();

  const label = document.createElement("div");
  label.className = "eyebrow";
  label.style.marginBottom = "10px";
  label.textContent = `SANDBOX VERIFIED VISUALIZATION · ${v.sandbox_id || "code-interpreter"} (${Math.round(v.duration_ms || 0)} ms)`;
  els.inlineChartBox.appendChild(label);

  if (v.chart_svg) {
    const svgNode = parseSafeSvg(v.chart_svg);
    if (svgNode) els.inlineChartBox.appendChild(svgNode);
  } else if (v.chart_png_b64) {
    const img = document.createElement("img");
    img.src = `data:image/png;base64,${v.chart_png_b64}`;
    img.alt = "Python sandbox generated chart";
    img.className = "render-preview-img";
    els.inlineChartBox.appendChild(img);
  }
}

function renderReportProse(d) {
  els.reportProse.replaceChildren();
  if (!d.report_markdown) {
    const p = document.createElement("p");
    p.textContent =
      d.status === "running" || d.status === "queued"
        ? "Research pipeline is gathering primary sources and synthesizing grounded evidence…"
        : d.status === "failed"
          ? "Report could not be generated because an upstream B3IQ call failed. See error details above or inspect the Pipeline & Trace tab."
          : "No report text recorded.";
    els.reportProse.appendChild(p);
    return;
  }
  const frag = renderMarkdownToDom(d.report_markdown, (idx) => jumpToCitation(idx));
  els.reportProse.appendChild(frag);
}

function renderCitationsFooter(sources) {
  if (!sources.length) {
    els.citationsFooter.hidden = true;
    return;
  }
  els.citationsFooter.hidden = false;
  els.citationsList.replaceChildren();
  for (const s of sources) {
    const li = document.createElement("li");
    li.className = "citation-row";
    li.id = `citation-${s.citation_index}`;

    const idx = document.createElement("span");
    idx.className = "mono";
    idx.style.color = "var(--accent-text)";
    idx.textContent = `[${s.citation_index}]`;

    const prov = document.createElement("span");
    prov.className = "dossier-item-badge mono";
    prov.textContent = (s.provider || "web").toUpperCase();

    const link = document.createElement("a");
    link.href = safeUrl(s.url);
    link.target = "_blank";
    link.rel = "noopener noreferrer";
    link.textContent = s.title || s.url;

    li.append(idx, prov, link);
    els.citationsList.appendChild(li);
  }
}

function jumpToCitation(idx) {
  const row = document.getElementById(`citation-${idx}`);
  if (!row) return;
  row.scrollIntoView({ behavior: "smooth", block: "center" });
  row.classList.add("highlight");
  setTimeout(() => row.classList.remove("highlight"), 1800);
}

function renderTimeline(events) {
  els.timelineFeed.replaceChildren();
  if (!events.length) {
    const empty = document.createElement("div");
    empty.className = "empty-list";
    empty.textContent = "Waiting for pipeline events…";
    els.timelineFeed.appendChild(empty);
    return;
  }
  for (const evt of events) {
    const row = document.createElement("div");
    row.className = "event-row";

    const head = document.createElement("div");
    head.className = "event-head";
    const left = document.createElement("span");
    const seq = document.createElement("span");
    seq.style.color = "var(--text-muted)";
    seq.textContent = `#${String(evt.seq).padStart(2, "0")} `;
    const tp = document.createElement("span");
    tp.className = "event-type";
    tp.textContent = evt.type;
    left.append(seq, tp);

    const ts = document.createElement("span");
    ts.style.color = "var(--text-muted)";
    ts.textContent = formatShortTime(evt.created_at);
    head.append(left, ts);

    const sum = document.createElement("div");
    sum.className = "event-summary";
    sum.textContent = summarizeEvent(evt);

    const details = document.createElement("details");
    details.className = "event-details";
    const summary = document.createElement("summary");
    summary.textContent = "Inspect payload JSON";
    const pre = document.createElement("pre");
    pre.textContent = JSON.stringify(evt.payload, null, 2);
    details.append(summary, pre);

    row.append(head, sum, details);
    els.timelineFeed.appendChild(row);
  }
}

function renderVerification(verifs) {
  els.verifyContent.replaceChildren();
  if (!verifs.length) {
    const box = document.createElement("div");
    box.className = "verify-box";
    box.textContent = "No Python sandbox verification recorded for this dossier.";
    els.verifyContent.appendChild(box);
    return;
  }
  for (const v of verifs) {
    const box = document.createElement("div");
    box.className = "verify-box";

    const meta = document.createElement("div");
    meta.className = "verify-meta";
    meta.append(
      makePill(`SANDBOX ${v.sandbox_id || "ephemeral"}`, "mono"),
      makePill("TEMPLATE code-interpreter", "mono"),
      makePill("EGRESS deny", "mono"),
      makePill("SECRETS none", "mono"),
      makePill(`${Math.round(v.duration_ms || 0)} ms`, "mono")
    );
    box.appendChild(meta);

    if (v.chart_svg) {
      const wrap = document.createElement("div");
      wrap.className = "verify-chart";
      const svgNode = parseSafeSvg(v.chart_svg);
      if (svgNode) {
        wrap.appendChild(svgNode);
        box.appendChild(wrap);
      }
    } else if (v.chart_png_b64) {
      const img = document.createElement("img");
      img.src = `data:image/png;base64,${v.chart_png_b64}`;
      img.alt = "Sandbox PNG chart";
      img.className = "render-preview-img";
      box.appendChild(img);
    }

    if (v.stdout) {
      const lbl = document.createElement("div");
      lbl.className = "eyebrow";
      lbl.textContent = "VERIFICATION STDOUT";
      const pre = document.createElement("pre");
      pre.className = "code-block";
      pre.textContent = v.stdout;
      box.append(lbl, pre);
    }

    if (v.error) {
      const errDiv = document.createElement("div");
      errDiv.className = "error-banner";
      errDiv.textContent = JSON.stringify(v.error);
      box.appendChild(errDiv);
    }

    if (v.code) {
      const det = document.createElement("details");
      det.className = "event-details";
      const s = document.createElement("summary");
      s.textContent = "View executed Python script";
      const pre = document.createElement("pre");
      pre.className = "code-block";
      pre.textContent = v.code;
      det.append(s, pre);
      box.appendChild(det);
    }

    els.verifyContent.appendChild(box);
  }
}

function renderSourcesTab(sources) {
  const providers = ["all", ...new Set(sources.map((s) => s.provider || "web"))];
  els.sourceFilters.replaceChildren();
  for (const prov of providers) {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = `btn btn-sm ${state.sourceFilter === prov ? "btn-primary" : "btn-ghost"}`;
    const count = prov === "all" ? sources.length : sources.filter((s) => s.provider === prov).length;
    btn.textContent = `${prov.toUpperCase()} (${count})`;
    btn.addEventListener("click", () => {
      state.sourceFilter = prov;
      renderSourcesTab(sources);
    });
    els.sourceFilters.appendChild(btn);
  }

  const shown =
    state.sourceFilter === "all"
      ? sources
      : sources.filter((s) => s.provider === state.sourceFilter);

  els.sourcesGrid.replaceChildren();
  if (!shown.length) {
    const empty = document.createElement("div");
    empty.className = "empty-list";
    empty.textContent = "No sources captured yet.";
    els.sourcesGrid.appendChild(empty);
    return;
  }

  for (const s of shown) {
    const card = document.createElement("div");
    card.className = "source-card";

    const head = document.createElement("div");
    head.className = "source-card-head";
    head.appendChild(makePill(`[${s.citation_index}]`, "mono pill-accent"));
    head.appendChild(makePill((s.provider || "web").toUpperCase(), "mono"));
    if (s.scraped) {
      head.appendChild(makePill(`SCRAPED · ${s.scrape_tier || "vision"}`, "mono"));
    }
    if (s.published_at) {
      head.appendChild(makePill(s.published_at, "mono"));
    }

    const link = document.createElement("a");
    link.className = "source-card-title";
    link.href = safeUrl(s.url);
    link.target = "_blank";
    link.rel = "noopener noreferrer";
    link.textContent = s.title || s.url;

    const snip = document.createElement("p");
    snip.className = "source-snippet";
    snip.textContent = s.snippet || s.url;

    card.append(head, link, snip);

    if (s.content_markdown && s.content_markdown.length > (s.snippet || "").length + 40) {
      const det = document.createElement("details");
      det.className = "event-details";
      const sum = document.createElement("summary");
      sum.textContent = `Read captured evidence (${s.content_markdown.length.toLocaleString()} chars)`;
      const pre = document.createElement("pre");
      pre.textContent = s.content_markdown.slice(0, 3500);
      det.append(sum, pre);
      card.appendChild(det);
    }

    els.sourcesGrid.appendChild(card);
  }
}

// ------------------------------------------------------------------
// Safe DOM Markdown & SVG Builders (zero raw innerHTML XSS)
// ------------------------------------------------------------------
function safeUrl(raw) {
  try {
    const u = new URL(raw, window.location.href);
    if (u.protocol === "http:" || u.protocol === "https:") return u.href;
  } catch { /* fall through */ }
  return "#";
}

function parseSafeSvg(svgString) {
  try {
    const doc = new DOMParser().parseFromString(svgString, "image/svg+xml");
    const svg = doc.querySelector("svg");
    if (!svg || doc.querySelector("parsererror")) return null;
    // Strip any forbidden tags or event attributes defensively
    svg.querySelectorAll("script, foreignObject, iframe, object, embed").forEach((n) => n.remove());
    svg.querySelectorAll("*").forEach((el) => {
      for (const attr of [...el.attributes]) {
        const name = attr.name.toLowerCase();
        if (name.startsWith("on") || attr.value.trim().toLowerCase().startsWith("javascript:")) {
          el.removeAttribute(attr.name);
        }
      }
    });
    // Adapt legacy dark-navy sandbox charts to B3IQ Light/Dark Zinc card styling
    const isDark = document.documentElement.dataset.theme === "dark";
    const darkBgSet = new Set(["#0d1328", "#0b0f1e", "#11172f", "#0b1020", "#0e1429"]);
    const hasLegacyDarkBg = [...svg.querySelectorAll("rect")].some((r) =>
      darkBgSet.has((r.getAttribute("fill") || "").trim().toLowerCase())
    );
    if (hasLegacyDarkBg && !isDark) {
      svg.querySelectorAll("*").forEach((el) => {
        const fill = (el.getAttribute("fill") || "").trim().toLowerCase();
        if (darkBgSet.has(fill)) {
          el.setAttribute("fill", "#fafafa");
          if (!el.getAttribute("stroke")) el.setAttribute("stroke", "#e4e4e7");
        } else if (fill === "#ffffff" || fill === "#e6e8f0" || fill === "#eceef5") {
          el.setAttribute("fill", "#111114");
        } else if (fill === "#c9c8d0" || fill === "#b6bacb") {
          el.setAttribute("fill", "#3f3f46");
        } else if (fill === "#9496a8") {
          el.setAttribute("fill", "#71717a");
        } else if (fill === "#3a4572") {
          el.setAttribute("fill", "#d4d4d8");
        } else if (fill === "#2450ff") {
          el.setAttribute("fill", "#306aff");
        }
      });
    } else if (isDark) {
      svg.querySelectorAll("*").forEach((el) => {
        const fill = (el.getAttribute("fill") || "").trim().toLowerCase();
        if (fill === "#fafafa" || fill === "#ffffff" || darkBgSet.has(fill)) {
          if (el.tagName.toLowerCase() === "rect") {
            el.setAttribute("fill", "#1b1c20");
            el.setAttribute("stroke", "#34353a");
          }
        } else if (fill === "#111114") {
          el.setAttribute("fill", "#f4f4f6");
        } else if (fill === "#3f3f46" || fill === "#52525b") {
          el.setAttribute("fill", "#a2a6ae");
        } else if (fill === "#71717a") {
          el.setAttribute("fill", "#86878d");
        } else if (fill === "#d4d4d8") {
          el.setAttribute("fill", "#34353a");
        }
      });
    }
    return document.importNode(svg, true);
  } catch {
    return null;
  }
}

function renderMarkdownToDom(md, onCitationClick) {
  const frag = document.createDocumentFragment();
  const lines = String(md || "").replace(/\r\n/g, "\n").split("\n");
  let i = 0;

  while (i < lines.length) {
    const line = lines[i];
    if (!line.trim()) {
      i++;
      continue;
    }

    // Fenced code block
    if (line.trim().startsWith("```")) {
      const buf = [];
      i++;
      while (i < lines.length && !lines[i].trim().startsWith("```")) {
        buf.push(lines[i]);
        i++;
      }
      i++;
      const pre = document.createElement("pre");
      const code = document.createElement("code");
      code.textContent = buf.join("\n");
      pre.appendChild(code);
      frag.appendChild(pre);
      continue;
    }

    // Headings
    const hMatch = line.match(/^(#{1,3})\s+(.*)$/);
    if (hMatch) {
      const level = hMatch[1].length;
      const h = document.createElement(`h${level}`);
      appendInline(h, hMatch[2].trim(), onCitationClick);
      frag.appendChild(h);
      i++;
      continue;
    }

    // Markdown Table
    if (line.includes("|") && i + 1 < lines.length && /^\s*\|?[\s:-]+\|/.test(lines[i + 1])) {
      const tableWrap = document.createElement("div");
      tableWrap.className = "table-scroll";
      const table = document.createElement("table");
      const thead = document.createElement("thead");
      const tbody = document.createElement("tbody");

      const headerCells = splitTableRow(line);
      const trH = document.createElement("tr");
      for (const cell of headerCells) {
        const th = document.createElement("th");
        appendInline(th, cell, onCitationClick);
        trH.appendChild(th);
      }
      thead.appendChild(trH);
      i += 2;
      while (i < lines.length && lines[i].includes("|") && lines[i].trim()) {
        const tr = document.createElement("tr");
        for (const cell of splitTableRow(lines[i])) {
          const td = document.createElement("td");
          appendInline(td, cell, onCitationClick);
          tr.appendChild(td);
        }
        tbody.appendChild(tr);
        i++;
      }
      table.append(thead, tbody);
      tableWrap.appendChild(table);
      frag.appendChild(tableWrap);
      continue;
    }

    // Blockquote
    if (line.startsWith(">")) {
      const buf = [];
      while (i < lines.length && lines[i].startsWith(">")) {
        buf.push(lines[i].replace(/^>\s?/, ""));
        i++;
      }
      const bq = document.createElement("blockquote");
      appendInline(bq, buf.join(" "), onCitationClick);
      frag.appendChild(bq);
      continue;
    }

    // Unordered list
    if (/^\s*[-*]\s+/.test(line)) {
      const ul = document.createElement("ul");
      while (i < lines.length && /^\s*[-*]\s+/.test(lines[i])) {
        const li = document.createElement("li");
        appendInline(li, lines[i].replace(/^\s*[-*]\s+/, ""), onCitationClick);
        ul.appendChild(li);
        i++;
      }
      frag.appendChild(ul);
      continue;
    }

    // Ordered list
    if (/^\s*\d+\.\s+/.test(line)) {
      const ol = document.createElement("ol");
      while (i < lines.length && /^\s*\d+\.\s+/.test(lines[i])) {
        const li = document.createElement("li");
        appendInline(li, lines[i].replace(/^\s*\d+\.\s+/, ""), onCitationClick);
        ol.appendChild(li);
        i++;
      }
      frag.appendChild(ol);
      continue;
    }

    // Paragraph
    const para = [];
    while (
      i < lines.length &&
      lines[i].trim() &&
      !lines[i].startsWith("#") &&
      !lines[i].startsWith(">") &&
      !lines[i].trim().startsWith("```") &&
      !/^\s*[-*]\s+/.test(lines[i]) &&
      !/^\s*\d+\.\s+/.test(lines[i])
    ) {
      para.push(lines[i].trim());
      i++;
    }
    const p = document.createElement("p");
    appendInline(p, para.join(" "), onCitationClick);
    frag.appendChild(p);
  }

  return frag;
}

function splitTableRow(row) {
  return row.trim().replace(/^\||\|$/g, "").split("|").map((c) => c.trim());
}

function appendInline(parent, text, onCitationClick) {
  // Tokenize bold (**...**), italic (*...*), inline code (`...`), links ([t](u)), and citations ([1])
  const tokenRe = /(\*\*[^*]+\*\*|\*[^*]+\*|`[^`]+`|\[([^\]]+)\]\((https?:\/\/[^)\s]+)\)|\[(\d+)\])/g;
  let last = 0;
  let m;
  while ((m = tokenRe.exec(text)) !== null) {
    if (m.index > last) {
      parent.appendChild(document.createTextNode(text.slice(last, m.index)));
    }
    const tok = m[0];
    if (tok.startsWith("**")) {
      const el = document.createElement("strong");
      el.textContent = tok.slice(2, -2);
      parent.appendChild(el);
    } else if (tok.startsWith("*")) {
      const el = document.createElement("em");
      el.textContent = tok.slice(1, -1);
      parent.appendChild(el);
    } else if (tok.startsWith("`")) {
      const el = document.createElement("code");
      el.textContent = tok.slice(1, -1);
      parent.appendChild(el);
    } else if (m[2] && m[3]) {
      const a = document.createElement("a");
      a.href = safeUrl(m[3]);
      a.target = "_blank";
      a.rel = "noopener noreferrer";
      a.textContent = m[2];
      parent.appendChild(a);
    } else if (m[4]) {
      const idx = Number(m[4]);
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "cit-chip";
      btn.textContent = `[${idx}]`;
      btn.title = `Jump to reference [${idx}]`;
      btn.addEventListener("click", () => onCitationClick(idx));
      parent.appendChild(btn);
    }
    last = m.index + tok.length;
  }
  if (last < text.length) {
    parent.appendChild(document.createTextNode(text.slice(last)));
  }
}

function summarizeEvent(evt) {
  const p = evt.payload || {};
  switch (evt.type) {
    case "plan":
      return `Planned ${(p.sub_questions || []).length} sub-questions (${p.model || "b3os/default"})`;
    case "source":
      return p.warning
        ? `Connector warning (${p.provider}): ${p.detail || p.code}`
        : `[${p.citation_index}] ${(p.provider || "").toUpperCase()} — ${p.title}`;
    case "scrape":
      if (p.phase === "page") return `Scraped [${p.citation_index}] (${p.chars} chars via ${p.tier})`;
      if (p.phase === "completed") return `Completed ${p.scraped_count}/${p.attempted} pages via ${p.method}`;
      return `Running ${p.method} on ${p.url_count || 0} URLs`;
    case "code_verify":
      if (p.phase === "executed") return `Sandbox ${p.sandbox_id} finished in ${Math.round(p.duration_ms || 0)} ms`;
      if (p.phase === "destroyed") return `Tore down ephemeral hands sandbox ${p.sandbox_id}`;
      return `Hands sandbox (${p.phase || "running"})`;
    case "section":
      return `Synthesized section ${p.index}: ${p.heading}`;
    case "done":
      return `Completed in ${((p.elapsed_ms || 0) / 1000).toFixed(1)}s · ${p.source_count || 0} sources`;
    case "error":
      return `${p.code || "error"}: ${p.detail || "Upstream failure"}`;
    default:
      return evt.type;
  }
}

function makePill(text, extraClass = "") {
  const span = document.createElement("span");
  span.className = `pill ${extraClass}`.trim();
  span.textContent = text;
  return span;
}

function formatShortTime(iso) {
  if (!iso) return "";
  try {
    const d = new Date(iso);
    return d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
  } catch {
    return "";
  }
}

function closeMobileSidebar() {
  els.sidebar.classList.remove("open");
  els.sidebarBackdrop.hidden = true;
  els.btnMenu.setAttribute("aria-expanded", "false");
}

function setActiveTab(name) {
  state.activeTab = name;
  document.querySelectorAll(".tab-btn").forEach((btn) => {
    const active = btn.dataset.tab === name;
    btn.classList.toggle("active", active);
    btn.setAttribute("aria-selected", String(active));
  });
  ["report", "timeline", "verify", "sources"].forEach((tab) => {
    const panel = document.getElementById(`panel-${tab}`);
    if (panel) panel.hidden = tab !== name;
  });
}

// ------------------------------------------------------------------
// Event Wiring
// ------------------------------------------------------------------
els.researchForm.addEventListener("submit", async (e) => {
  e.preventDefault();
  const topic = els.topicInput.value.trim();
  if (topic.length < 3) return;
  const sources = [...els.researchForm.querySelectorAll('input[name="source"]:checked')].map(
    (el) => el.value
  );
  if (!sources.length) {
    toast("Select at least one evidence source.");
    return;
  }
  const depthEl = els.researchForm.querySelector('input[name="depth"]:checked');
  const depth = depthEl ? depthEl.value : "deep";
  const verify_with_code = els.verifyToggle.checked;

  els.btnStart.disabled = true;
  els.btnStart.textContent = "Launching…";
  try {
    const created = await apiFetch("./api/research", {
      method: "POST",
      body: JSON.stringify({ topic, depth, sources, verify_with_code }),
    });
    els.topicInput.value = "";
    setActiveTab("report");
    await loadDossiers();
    await openDossier(created.id, { attachStream: true });
  } catch (err) {
    toast(`Could not start research: ${err.message}`);
  } finally {
    els.btnStart.disabled = false;
    els.btnStart.textContent = "Run Deep Research";
  }
});

// IME-safe Enter-to-submit (handles Chrome/Firefox isComposing + Safari keyCode === 229)
els.topicInput.addEventListener("keydown", (event) => {
  if (event.key === "Enter" && !event.shiftKey) {
    event.preventDefault();
    if (event.isComposing || event.keyCode === 229) return;
    els.researchForm.requestSubmit();
  }
});

document.querySelectorAll(".prompt-pill").forEach((btn) => {
  btn.addEventListener("click", () => {
    els.topicInput.value = btn.dataset.prompt || "";
    els.topicInput.focus();
  });
});

els.btnNew.addEventListener("click", showComposer);
els.btnTheme.addEventListener("click", toggleTheme);

window.addEventListener("storage", (e) => {
  if (e.key === "b3dr-color-scheme") applyTheme(e.newValue);
});

els.btnMenu.addEventListener("click", () => {
  const open = els.sidebar.classList.toggle("open");
  els.sidebarBackdrop.hidden = !open;
  els.btnMenu.setAttribute("aria-expanded", String(open));
});
els.sidebarBackdrop.addEventListener("click", closeMobileSidebar);

els.searchInput.addEventListener("input", () => {
  state.searchQuery = els.searchInput.value.trim();
  clearTimeout(state.searchTimer);
  state.searchTimer = setTimeout(() => loadDossiers(state.searchQuery), 160);
});

document.querySelectorAll(".tab-btn").forEach((btn) => {
  btn.addEventListener("click", () => setActiveTab(btn.dataset.tab));
});

els.btnCopyMd.addEventListener("click", async () => {
  if (!state.activeDossier) return;
  try {
    const res = await fetch(`./api/dossiers/${encodeURIComponent(state.activeDossier.id)}/export.md`);
    const md = await res.text();
    await navigator.clipboard.writeText(md);
    toast("Copied dossier Markdown to clipboard");
  } catch {
    toast("Clipboard copy unavailable in this browser context");
  }
});

els.btnRenderCard.addEventListener("click", async () => {
  if (!state.activeDossier) return;
  els.btnRenderCard.disabled = true;
  els.btnRenderCard.textContent = "Rendering…";
  try {
    const rendered = await apiFetch(
      `./api/dossiers/${encodeURIComponent(state.activeDossier.id)}/render`,
      {
        method: "POST",
        body: JSON.stringify({ mode: "screenshot", theme: getRenderedTheme() }),
      }
    );
    state.activeDossier.renders = [rendered, ...(state.activeDossier.renders || [])];
    renderBriefingStrip(state.activeDossier);
    toast("Rendered executive briefing card via B3IQ Render");
  } catch (err) {
    toast(`Render failed: ${err.message}`);
  } finally {
    els.btnRenderCard.disabled = false;
    els.btnRenderCard.textContent = "Render Briefing Card";
  }
});

els.btnDelete.addEventListener("click", async () => {
  if (!state.activeDossier) return;
  const id = state.activeDossier.id;
  if (!window.confirm("Delete this research dossier and all stored sources?")) return;
  try {
    await apiFetch(`./api/dossiers/${encodeURIComponent(id)}`, { method: "DELETE" });
    toast("Dossier deleted");
    showComposer();
    await loadDossiers();
  } catch (err) {
    toast(`Delete failed: ${err.message}`);
  }
});

// Keyboard shortcuts (/ focus search, n new research, Escape close mobile menu)
document.addEventListener("keydown", (e) => {
  const tag = (e.target && e.target.tagName) || "";
  const typing = tag === "INPUT" || tag === "TEXTAREA" || e.target.isContentEditable;
  if (e.key === "Escape") {
    closeMobileSidebar();
    return;
  }
  if (typing || e.metaKey || e.ctrlKey || e.altKey) return;
  if (e.key === "/") {
    e.preventDefault();
    els.searchInput.focus();
  } else if (e.key.toLowerCase() === "n") {
    e.preventDefault();
    showComposer();
  }
});

// Boot: auto-load the latest completed dossier when SQLite already has saved runs
async function boot() {
  applyTheme(safeStorageGet("b3dr-color-scheme"));
  void loadConfig();
  const dossiers = await loadDossiers();
  const latestCompleted = dossiers.find((d) => d.status === "completed");
  if (latestCompleted && !state.activeId) {
    await openDossier(latestCompleted.id, { attachStream: false });
  }
}

void boot();

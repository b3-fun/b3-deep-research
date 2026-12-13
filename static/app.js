// B3 Deep Research Studio — relative API URLs (./api/...)
// Works identically at https://<app>.b3iq.app/ and behind /sbx/<host>/<port>/<token>/.

B3UI.mount();

const state = {
  dossiers: [],
  activeId: null,
  activeDossier: null,
  activeTab: "report",
  sourceFilter: "all",
  eventSource: null,
  pollTimer: null,
  sseGraceTimer: null,
  sseConnected: false,
  openSeq: 0,
  offline: false,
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
  searchInput: document.getElementById("dossier-search"),
  dossierList: document.getElementById("dossier-list"),
  dossierCount: document.getElementById("dossier-count"),
  topbarTitle: document.getElementById("topbar-title"),
  connectionStatus: document.getElementById("connection-status"),
  connectionDot: document.getElementById("connection-dot"),
  connectionLabel: document.getElementById("connection-label"),

  composerView: document.getElementById("composer-view"),
  researchForm: document.getElementById("research-form"),
  topicInput: document.getElementById("topic-input"),
  verifyToggle: document.getElementById("verify-code-toggle"),
  btnStart: document.getElementById("btn-start-research"),
  btnStartLabel: document.getElementById("btn-start-label"),

  dossierView: document.getElementById("dossier-view"),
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
  btnRenderLabel: document.getElementById("btn-render-label"),
  exportMenu: document.getElementById("dossier-export-menu"),
  btnCopyLink: document.getElementById("btn-copy-link"),
  btnCopyMd: document.getElementById("btn-copy-md"),
  btnPrintPdf: document.getElementById("btn-print-pdf"),
  btnExportMd: document.getElementById("btn-export-md"),
  btnExportJson: document.getElementById("btn-export-json"),
  btnDelete: document.getElementById("btn-delete-dossier"),

  tabEventsCount: document.getElementById("tab-events-count"),
  tabSourcesCount: document.getElementById("tab-sources-count"),
  renderStrip: document.getElementById("render-strip"),
  reportToc: document.getElementById("report-toc"),
  reportTocList: document.getElementById("report-toc-list"),
  inlineChartBox: document.getElementById("inline-chart-box"),
  reportProse: document.getElementById("report-prose"),
  citationsFooter: document.getElementById("citations-footer"),
  citationsCount: document.getElementById("citations-count"),
  citationsList: document.getElementById("citations-list"),
  citationsUncitedWrap: document.getElementById("citations-uncited-wrap"),
  btnToggleUncited: document.getElementById("btn-toggle-uncited"),
  citationsUncitedList: document.getElementById("citations-uncited-list"),
  followupSection: document.getElementById("followup-section"),
  followupCount: document.getElementById("followup-count"),
  followupList: document.getElementById("followup-list"),
  followupForm: document.getElementById("followup-form"),
  followupInput: document.getElementById("followup-input"),
  btnFollowupSend: document.getElementById("btn-followup-send"),
  btnFollowupLabel: document.getElementById("btn-followup-label"),
  timelineCountLabel: document.getElementById("timeline-count-label"),
  timelineFeed: document.getElementById("timeline-feed"),
  verifyContent: document.getElementById("verify-content"),
  sourceFilters: document.getElementById("source-filters"),
  sourcesGrid: document.getElementById("sources-grid"),
  toastRegion: document.getElementById("toast-region"),
};

const SVG_NS = "http://www.w3.org/2000/svg";

const PROVIDER_LABELS = {
  web: "Web",
  arxiv: "arXiv",
  hn: "Hacker News",
  wikipedia: "Wikipedia",
};

// Only pass fixed tool labels and aggregate counts to the activity dock.
// Replayed SSE events and polling snapshots can contain the same stage.
function startActivity(title, mode) {
  const run = window.B3Activity?.start({ title, mode });
  const seen = new Set();
  let ended = false;
  let partial = false;
  return {
    mode,
    log(tool, label, tone = "info", detail = "") {
      const key = tool + "/" + label;
      if (ended || seen.has(key)) return;
      seen.add(key);
      if (tone === "warning") partial = true;
      run?.log(tool, label, { tone, detail });
    },
    end(label, tone) {
      if (ended) return;
      ended = true;
      run?.end(label, { tone: tone || (partial ? "warning" : "success") });
    },
  };
}

const stageActions = new Map([
  ["planning", ["Inference", "Planning research"]],
  ["discovery", ["Search", "Finding sources"]],
  ["synthesis", ["Inference", "Writing the report"]],
]);

function reportProgress(activity, evt) {
  const p = evt.payload || {};
  const live = activity.mode === "live";
  const log = activity.log;
  if (evt.type === "stage" && live && stageActions.has(p.phase)) log(...stageActions.get(p.phase));
  if (evt.type === "source") {
    if (!live) return log("Library", "Loaded saved references", "success");
    const name = Object.hasOwn(PROVIDER_LABELS, p.provider) ? PROVIDER_LABELS[p.provider] : "Search";
    if (p.warning) log(name, "Some results unavailable", "warning");
    else log(name, "Found source material", "success");
  }
  if (evt.type === "scrape" && live) {
    if (p.phase === "started") log("Browsers", "Opening sources");
    if (p.phase === "completed") {
      if (p.method === "vision/scrape" || p.method === "routine/gather-sources + vision/scrape") {
        log("Browsers", "Used direct page retrieval");
      }
      const count = Number.isInteger(p.scraped_count) && Number.isInteger(p.attempted)
        ? p.scraped_count + " of " + p.attempted + " pages" : "";
      log("Browsers", "Page retrieval finished", p.scraped_count < p.attempted ? "warning" : "success", count);
    }
  }
  if (evt.type === "code_verify") {
    if (p.phase === "sample_audit") log("References", "Checked citation numbers", "success");
    if (!live) return;
    if (p.phase === "generating_script") log("Python", "Preparing verification");
    if (p.phase === "sandbox_ready") log("Sandbox", "Running Python checks");
    if (p.phase === "fallback_local") log("Python", "Sandbox busy · checking locally", "warning");
    if (p.phase === "failed" || p.error) log("Python", "Verification unavailable", "warning");
    else if (p.phase === "executed") log("Python", p.fallback ? "Local check finished" : "Sandbox check finished", "success");
    if (p.phase === "destroyed") log("Sandbox", "Released workspace", "success");
  }
  if (evt.type === "done") {
    if (p.citation_stats?.invalid_indices?.length) log("References", "Some citations are missing", "warning");
    else if (p.citation_stats?.unique_citations) log("References", "Citation numbers matched", "success");
  }
}

function finishReport(activity, dossier) {
  if (dossier.status === "completed") {
    activity.end(dossier.telemetry?.sample_kind === "plan" ? "Research plan ready" : "Report ready");
  } else if (dossier.status === "failed" || dossier.status === "canceled") {
    activity.end(dossier.status === "failed" ? "Research failed" : "Research canceled", "error");
  }
}

const STAGE_LABELS = {
  stage: "Research",
  plan: "Plan",
  source: "Source",
  scrape: "Scrape",
  code_verify: "Sandbox verify",
  section: "Synthesize",
  done: "Completed",
  error: "Error",
};

function providerLabel(raw) {
  const key = String(raw || "web").toLowerCase();
  return PROVIDER_LABELS[key] || key.charAt(0).toUpperCase() + key.slice(1);
}

function makeSvgIcon(name, size = 12, extraClass = "") {
  const svg = document.createElementNS(SVG_NS, "svg");
  svg.setAttribute("width", String(size));
  svg.setAttribute("height", String(size));
  svg.setAttribute("viewBox", "0 0 16 16");
  svg.setAttribute("fill", "none");
  svg.setAttribute("aria-hidden", "true");
  if (extraClass) svg.setAttribute("class", extraClass);

  const addPath = (d) => {
    const p = document.createElementNS(SVG_NS, "path");
    p.setAttribute("d", d);
    p.setAttribute("stroke", "currentColor");
    p.setAttribute("stroke-width", "1.5");
    p.setAttribute("stroke-linecap", "round");
    p.setAttribute("stroke-linejoin", "round");
    svg.appendChild(p);
  };
  const addCircle = (cx, cy, r) => {
    const c = document.createElementNS(SVG_NS, "circle");
    c.setAttribute("cx", String(cx));
    c.setAttribute("cy", String(cy));
    c.setAttribute("r", String(r));
    c.setAttribute("stroke", "currentColor");
    c.setAttribute("stroke-width", "1.5");
    svg.appendChild(c);
  };

  if (name === "check") {
    addCircle(8, 8, 6);
    addPath("M5.5 8.1 7.2 9.8 10.6 6.2");
  } else if (name === "alert") {
    addCircle(8, 8, 6);
    addPath("M8 5.2v3.3M8 10.8h.01");
  } else if (name === "spinner") {
    addPath("M8 2.5a5.5 5.5 0 1 1-4.8 2.8");
  } else if (name === "layers") {
    addPath("M8 2.5 2.5 5.5 8 8.5l5.5-3L8 2.5Z");
    addPath("M2.5 8.5 8 11.5l5.5-3");
  }
  return svg;
}

function makePill(text, { tone = "quiet", icon = null, spin = false } = {}) {
  const span = document.createElement("span");
  span.className = "b3-pill";
  span.dataset.tone = tone;
  if (icon) {
    span.appendChild(makeSvgIcon(icon, 12, spin ? "icon-spin" : ""));
  }
  const label = document.createElement("span");
  label.textContent = text;
  span.appendChild(label);
  return span;
}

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
}

function toggleTheme() {
  const rendered = getRenderedTheme();
  const target = rendered === "dark" ? "light" : "dark";
  safeStorageSet("b3dr-color-scheme", target);
  applyTheme(target);
  if (state.activeDossier) {
    renderInlineChart(state.activeDossier);
    renderVerification(state.activeDossier.verifications || [], state.activeDossier);
  }
}

function safeStorageGet(k) {
  try { return localStorage.getItem(k); } catch { return null; }
}
function safeStorageSet(k, v) {
  try { localStorage.setItem(k, v); } catch { /* ignore */ }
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

function syncConnectionStatus() {
  if (!els.connectionStatus || !els.connectionLabel) return;
  if (state.offline) {
    els.connectionStatus.dataset.tone = "error";
    els.connectionLabel.textContent = "Offline";
    return;
  }
  const d = state.activeDossier;
  if (d && (d.status === "running" || d.status === "queued")) {
    els.connectionStatus.dataset.tone = "brand";
    els.connectionLabel.textContent = "Running";
    return;
  }
  if (d && d.status === "failed") {
    els.connectionStatus.dataset.tone = "error";
    els.connectionLabel.textContent = "Failed";
    return;
  }
  if (state.config && state.config.demo_mode) {
    els.connectionStatus.dataset.tone = "warning";
    els.connectionLabel.textContent = "Demo";
    return;
  }
  els.connectionStatus.dataset.tone = "live";
  els.connectionLabel.textContent = "Ready";
}

function syncActiveDossierInSidebar() {
  const d = state.activeDossier;
  if (!d) return;
  const idx = state.dossiers.findIndex((item) => item.id === d.id);
  if (idx === -1) return;
  const item = state.dossiers[idx];
  const nextCount = Array.isArray(d.sources)
    ? d.sources.length
    : (typeof d.source_count === "number" ? d.source_count : item.source_count || 0);
  const nextTitle = d.title || item.title;
  const nextStatus = d.status || item.status;
  if (
    item.source_count !== nextCount ||
    item.title !== nextTitle ||
    item.status !== nextStatus
  ) {
    item.source_count = nextCount;
    item.title = nextTitle;
    item.status = nextStatus;
    renderSidebarList();
  }
}

async function loadConfig() {
  try {
    const cfg = await apiFetch("./api/config");
    state.config = cfg;
    if (cfg.demo_mode) {
      document.querySelector(".hero-sub").textContent =
        "Try a saved example with sources. Other questions open a research plan.";
      document.getElementById("verify-label").textContent = "Check citation numbers";
    }
    state.offline = false;
    syncConnectionStatus();
  } catch {
    state.offline = true;
    syncConnectionStatus();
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

function syncPrimaryCta(isDossierView) {
  if (!els.btnNew) return;
  // Keep strictly ONE Brand Cobalt (#0c3eff) primary CTA visible per view.
  if (isDossierView) {
    els.btnNew.classList.add("b3-btn-brand");
    els.btnNew.classList.remove("b3-btn-raised");
  } else {
    els.btnNew.classList.remove("b3-btn-brand");
    els.btnNew.classList.add("b3-btn-raised");
  }
}

async function openDossier(id, { attachStream = true, activity = null } = {}) {
  const reqToken = ++state.openSeq;
  closeStream();
  closeExportMenu();
  state.activeId = id;
  state.sourceFilter = "all";
  closeMobileSidebar();
  try {
    const dossier = await apiFetch(`./api/dossiers/${encodeURIComponent(id)}`);
    if (reqToken !== state.openSeq || state.activeId !== id) {
      activity?.end("Tracking paused", "warning");
      return;
    }
    const changed = state.activeDossier?.id !== id;
    state.activeDossier = dossier;
    safeStorageSet("b3dr-last", id);
    els.composerView.hidden = true;
    els.dossierView.hidden = false;
    syncPrimaryCta(true);
    try {
      window.history.replaceState(null, "", `#dossier=${encodeURIComponent(id)}`);
    } catch { /* ignore */ }
    renderSidebarList();
    renderDossier();
    // New reports start with the title and answer. Live refreshes keep the reader's tab and place.
    if (changed) {
      setActiveTab("report");
      document.getElementById("main-scroll").scrollTop = 0;
    }

    const running = dossier.status === "queued" || dossier.status === "running";
    if (!activity && attachStream && running) {
      activity = startActivity("Research brief", dossier.demo_mode ? "sample" : "live");
    }
    if (activity) {
      for (const evt of dossier.events || []) reportProgress(activity, evt);
      finishReport(activity, dossier);
    }
    if (attachStream && running) {
      const lastSeq = (dossier.events || []).reduce((m, e) => Math.max(m, e.seq || 0), 0);
      attachSse(id, lastSeq, reqToken, activity);
    }
  } catch (err) {
    activity?.end("Could not load report", "error");
    if (reqToken !== state.openSeq) return;
    toast(`Could not load dossier: ${err.message}`);
  }
}

function showComposer() {
  returnToClaim(false);
  state.openSeq++;
  closeStream();
  closeExportMenu();
  state.activeId = null;
  safeStorageSet("b3dr-last", "");
  state.activeDossier = null;
  els.dossierView.hidden = true;
  els.composerView.hidden = false;
  document.getElementById("main-scroll").scrollTop = 0;
  syncPrimaryCta(false);
  els.topbarTitle.textContent = "New brief";
  syncConnectionStatus();
  try {
    window.history.replaceState(null, "", `${window.location.pathname}${window.location.search}`);
  } catch { /* ignore */ }
  renderSidebarList();
  closeMobileSidebar();
  els.topicInput.focus();
}

function closeExportMenu() {
  if (els.exportMenu) els.exportMenu.open = false;
}

// ------------------------------------------------------------------
// SSE Live Stream + Disconnected Polling Fallback
// ------------------------------------------------------------------
function stopPollFallback() {
  if (state.pollTimer) {
    clearInterval(state.pollTimer);
    state.pollTimer = null;
  }
}

function closeStream() {
  state.reportActivity?.end("Tracking paused", "warning");
  state.reportActivity = null;
  if (state.eventSource) {
    state.eventSource.close();
    state.eventSource = null;
  }
  if (state.sseGraceTimer) {
    clearTimeout(state.sseGraceTimer);
    state.sseGraceTimer = null;
  }
  state.sseConnected = false;
  stopPollFallback();
}

function dossierSnapshotSignature(d) {
  if (!d) return "";
  return [
    d.id,
    d.status,
    d.updated_at || "",
    (d.events || []).length,
    (d.sources || []).length,
    (d.verifications || []).length,
    (d.renders || []).length,
    (d.followups || []).length,
    (d.report_markdown || "").length,
  ].join("|");
}

function startPollFallback(id, reqToken) {
  if (state.pollTimer) return;
  const activity = state.reportActivity;
  activity?.log("Updates", "Checking progress by polling");
  let failures = 0;
  state.pollTimer = setInterval(async () => {
    if (state.activeId !== id || state.openSeq !== reqToken) {
      return;
    }
    if (state.sseConnected && state.eventSource && state.eventSource.readyState === EventSource.OPEN) {
      stopPollFallback();
      return;
    }
    try {
      const latest = await apiFetch(`./api/dossiers/${encodeURIComponent(id)}`);
      if (state.activeId !== id || state.openSeq !== reqToken || state.reportActivity !== activity || state.sseConnected) return;
      failures = 0;
      for (const evt of latest.events || []) reportProgress(activity, evt);
      finishReport(activity, latest);
      const changed = dossierSnapshotSignature(latest) !== dossierSnapshotSignature(state.activeDossier);
      state.activeDossier = latest;
      if (changed) {
        renderDossier();
      } else {
        syncConnectionStatus();
        syncActiveDossierInSidebar();
      }
      if (["completed", "failed", "canceled"].includes(latest.status)) {
        closeStream();
        void loadDossiers();
        if (latest.status === "completed") {
          toast("Report ready");
        }
      }
    } catch {
      if (state.reportActivity === activity && !state.sseConnected && ++failures >= 4) {
        activity?.end("Updates unavailable", "warning");
        closeStream();
        toast("Reopen the report to check progress.");
      }
    }
  }, 1800);
}

function attachSse(id, afterSeq, reqToken, activity) {
  state.reportActivity = activity;
  const url = `./api/research/${encodeURIComponent(id)}/stream?after_seq=${afterSeq}`;
  const es = new EventSource(url);
  state.eventSource = es;
  state.sseConnected = false;

  es.onopen = () => {
    if (state.activeId !== id || state.openSeq !== reqToken) return;
    state.sseConnected = true;
    if (state.sseGraceTimer) {
      clearTimeout(state.sseGraceTimer);
      state.sseGraceTimer = null;
    }
    stopPollFallback();
  };

  const eventTypes = ["stage", "plan", "source", "scrape", "code_verify", "section", "done", "error"];
  for (const type of eventTypes) {
    es.addEventListener(type, (e) => {
      if (state.eventSource !== es || state.activeId !== id || state.openSeq !== reqToken || !state.activeDossier || !e.data) return;
      state.sseConnected = true;
      if (state.sseGraceTimer) {
        clearTimeout(state.sseGraceTimer);
        state.sseGraceTimer = null;
      }
      stopPollFallback();
      let evt;
      try {
        evt = JSON.parse(e.data);
      } catch {
        return;
      }
      reportProgress(activity, evt);
      handleLiveEvent(evt, activity);
    });
  }

  es.onerror = () => {
    if (state.eventSource !== es || state.activeId !== id || state.openSeq !== reqToken) return;
    state.sseConnected = false;
    if (
      state.activeDossier &&
      ["completed", "failed", "canceled"].includes(state.activeDossier.status)
    ) {
      closeStream();
      return;
    }
    // Only poll when SSE is disconnected or failed to connect
    startPollFallback(id, reqToken);
  };

  // Start fallback polling only if SSE fails to open within 3s (e.g. buffering proxy)
  state.sseGraceTimer = setTimeout(() => {
    state.sseGraceTimer = null;
    if (
      state.activeId === id &&
      state.openSeq === reqToken &&
      (!state.sseConnected || !state.eventSource || state.eventSource.readyState !== EventSource.OPEN)
    ) {
      startPollFallback(id, reqToken);
    }
  }, 3000);
}

function handleLiveEvent(evt, activity) {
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
  } else if (evt.type === "scrape" && p.phase === "page" && p.citation_index) {
    const src = (d.sources || []).find((s) => s.citation_index === p.citation_index);
    if (src) {
      src.scraped = true;
      if (p.tier) src.scrape_tier = p.tier;
    }
  } else if (evt.type === "section" && p.markdown) {
    const existing = d.report_markdown || "";
    if (!existing.includes(p.markdown.slice(0, 60))) {
      d.report_markdown = existing ? `${existing}\n\n${p.markdown}` : p.markdown;
    }
  } else if (evt.type === "done") {
    state.reportActivity = null;
    closeStream();
    openDossier(d.id, { attachStream: false, activity });
    loadDossiers();
    toast("Report ready");
    return;
  } else if (evt.type === "error") {
    activity.end("Research failed", "error");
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
function dossierStatusMeta(status) {
  if (status === "completed") return { label: "Completed", tone: "success", icon: "check", spin: false };
  if (status === "failed") return { label: "Failed", tone: "error", icon: "alert", spin: false };
  if (status === "running" || status === "queued") {
    return { label: status === "queued" ? "Queued" : "Running", tone: "brand", icon: "spinner", spin: true };
  }
  return { label: status ? status.charAt(0).toUpperCase() + status.slice(1) : "Draft", tone: "quiet", icon: null, spin: false };
}

function renderSidebarList() {
  els.dossierCount.textContent = String(state.dossiers.length);
  els.dossierList.replaceChildren();

  if (!state.dossiers.length) {
    const empty = document.createElement("div");
    empty.className = "empty-list";
    empty.textContent = state.searchQuery
      ? `No reports match "${state.searchQuery}".`
      : "No reports yet.";
    els.dossierList.appendChild(empty);
    return;
  }

  for (const item of state.dossiers) {
    const active = item.id === state.activeId;
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = B3UI.cn("dossier-item", active && "active");
    if (active) btn.setAttribute("aria-current", "page");
    btn.addEventListener("click", () => openDossier(item.id));

    const title = document.createElement("div");
    title.className = "dossier-item-title";
    title.textContent = item.title || item.topic;

    const meta = document.createElement("div");
    meta.className = "dossier-item-meta";

    const st = dossierStatusMeta(item.status);
    if (st.icon) {
      const iconWrap = document.createElement("span");
      iconWrap.className = B3UI.cn("dossier-status-icon", `tone-${st.tone}`);
      iconWrap.title = st.label;
      iconWrap.appendChild(makeSvgIcon(st.icon, 12, st.spin ? "icon-spin" : ""));
      meta.appendChild(iconWrap);
    }

    const depth = document.createElement("span");
    depth.textContent = (item.depth || "deep") === "quick" ? "Quick" : "Deep";
    meta.appendChild(depth);

    const sep1 = document.createElement("span");
    sep1.className = "dossier-meta-sep";
    sep1.textContent = "·";
    meta.appendChild(sep1);

    const srcCount = item.source_count || 0;
    const src = document.createElement("span");
    src.className = "tabular-nums";
    src.textContent = `${srcCount} ${srcCount === 1 ? "source" : "sources"}`;
    meta.appendChild(src);

    const dtText = formatShortTime(item.created_at);
    if (dtText) {
      const sep2 = document.createElement("span");
      sep2.className = "dossier-meta-sep";
      sep2.textContent = "·";
      const dt = document.createElement("span");
      dt.className = "tabular-nums";
      dt.textContent = dtText;
      meta.append(sep2, dt);
    }

    btn.append(title, meta);
    els.dossierList.appendChild(btn);
  }
}

// Decide whether the dossier subtitle adds distinct context or just paraphrases the title
function pickDistinctSubtitle(title, topic, angle) {
  const normWords = (s) =>
    new Set(
      String(s || "")
        .toLowerCase()
        .replace(/[^a-z0-9\s]/g, " ")
        .split(/\s+/)
        .filter((w) => w.length > 3)
    );
  const titleWords = normWords(title);
  const overlapRatio = (candidate) => {
    const cw = normWords(candidate);
    if (!cw.size) return 1;
    let shared = 0;
    for (const w of cw) {
      if (titleWords.has(w)) shared++;
    }
    return shared / cw.size;
  };

  if (angle && angle.trim() && overlapRatio(angle) < 0.65) {
    return angle.trim();
  }
  if (topic && topic.trim() && topic.trim().toLowerCase() !== String(title || "").trim().toLowerCase() && overlapRatio(topic) < 0.5) {
    return topic.trim();
  }
  return "";
}

function renderDossier() {
  const d = state.activeDossier;
  if (!d) return;

  // Quiet topbar context — current report date or clean "Dossier"
  const reportDate = formatShortDate(d.created_at);
  els.topbarTitle.textContent = reportDate || "Dossier";

  const sampleScope = d.demo_mode && d.telemetry?.sample_kind === "reference" && d.angle;
  const fullTitle = sampleScope || d.title || d.topic || "Research dossier";
  els.dossierTitle.textContent = fullTitle.replace(/^Technical Dossier: /, "");
  const demoLabel = document.getElementById("demo-label");
  demoLabel.hidden = !d.demo_mode;
  demoLabel.textContent = d.telemetry?.sample_kind === "plan"
    ? "Research plan"
    : d.demo_mode && d.status === "completed" && !d.telemetry?.sample_kind
      ? "Legacy demo · simulated figures"
      : "Sample report";

  const elapsedMs = d.telemetry && d.telemetry.elapsed_ms;
  const elapsedSec = elapsedMs ? (elapsedMs / 1000).toFixed(1) : "";
  const depthLabel = (d.depth || "deep") === "quick" ? "Quick" : "Deep";
  const st = dossierStatusMeta(d.status);


  // Clean 1-line subtitle: concise thesis sentence OR "Deep · Completed in 30.1s"
  const distinctSub = pickDistinctSubtitle(fullTitle, d.topic, d.angle);
  let subtitleText = "";
  if (d.status === "completed") {
    subtitleText = distinctSub
      ? trimLabel(distinctSub, 120)
      : `${depthLabel} · Completed${elapsedSec ? ` in ${elapsedSec}s` : ""}`;
  } else {
    subtitleText = `${depthLabel} · ${st.label}`;
  }
  els.dossierTopic.hidden = !subtitleText || (d.demo_mode && d.status === "completed");
  els.dossierTopic.textContent = subtitleText;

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

  // Live 5-Stage Pipeline Rail: shown ONLY while running / queued / failed
  if (d.status === "completed") {
    els.stageRail.hidden = true;
  } else {
    els.stageRail.hidden = false;
    const seenTypes = new Set((d.events || []).map((e) => e.type));
    const stages = ["plan", "source", "scrape", "code_verify", "section"];
    let lastDoneIdx = -1;
    stages.forEach((stage, i) => {
      if (seenTypes.has(stage)) lastDoneIdx = i;
    });
    els.stageRail.querySelectorAll(".stage-node").forEach((node, idx) => {
      node.classList.remove("active", "done");
      if (idx < lastDoneIdx) {
        node.classList.add("done");
      } else if (idx === lastDoneIdx || (lastDoneIdx === -1 && idx === 0 && d.status === "running")) {
        node.classList.add("active");
      }
    });
  }

  // Unified KPI Strip (Manrope 600 proportional figures with tabular-nums)
  const sources = d.sources || [];
  const stats = d.citation_stats || {};
  const verifs = d.verifications || [];
  const coverage = Math.round((stats.coverage_ratio ?? (stats.unique_citations || 0) / Math.max(1, sources.length)) * 100);
  els.metricSources.textContent = String(sources.length);
  els.metricCoverage.textContent = sources.length ? `${coverage}%` : "—";
  const sample = d.demo_mode && d.telemetry?.sample_kind;
  els.metricSandbox.previousElementSibling.textContent = sample ? "Citations" : "Sandbox";
  if (sample) {
    els.metricSandbox.textContent = verifs.length ? "Checked" : sources.length ? "Off" : "—";
  } else if (verifs.length) {
    els.metricSandbox.textContent = verifs[0].error
      ? "Failed"
      : String(verifs[0].sandbox_id || "").startsWith("local-")
        ? "Local"
        : "Ran";
  } else {
    els.metricSandbox.textContent = d.verify_with_code
      ? (d.status === "running" || d.status === "queued" ? "Pending" : "Skipped")
      : "Off";
  }
  els.metricElapsed.textContent = sample && elapsedMs < 100
    ? (elapsedMs ? `${elapsedMs} ms` : "<1 ms")
    : elapsedSec
    ? `${elapsedSec} s`
    : (d.status === "running" || d.status === "queued" ? "Live…" : "—");

  els.tabEventsCount.textContent = String((d.events || []).length);
  els.tabSourcesCount.textContent = String(sources.length);

  syncConnectionStatus();
  syncActiveDossierInSidebar();

  renderBriefingStrip(d);
  renderInlineChart(d);
  renderReportProse(d);
  renderCitationsFooter(sources, d);
  renderFollowups(d);
  renderTimeline(d.events || []);
  renderVerification(verifs, d);
  renderSourcesTab(sources);
}

function classifyRenderArtifact(render) {
  const ct = String(render?.content_type || "").toLowerCase();
  const url = String(render?.artifact_url || "");
  const mode = String(render?.mode || "").toLowerCase();
  if (ct.startsWith("video/") || (mode === "video" && /\.(mp4|webm)(\?|$)/i.test(url))) {
    return { kind: "video", label: "Open Video" };
  }
  if (ct === "image/gif" || /\.gif(\?|$)/i.test(url)) {
    return { kind: "image", label: "Open GIF" };
  }
  if (ct.startsWith("image/") || /\.(png|jpe?g|webp)(\?|$)/i.test(url)) {
    const label =
      ct === "image/jpeg" || /\.jpe?g(\?|$)/i.test(url)
        ? "Open JPG"
        : ct === "image/webp" || /\.webp(\?|$)/i.test(url)
          ? "Open WebP"
          : "Open PNG";
    return { kind: "image", label };
  }
  if (ct.includes("text/html") || /\/briefing(\?|$)/i.test(url)) {
    return { kind: "html", label: "Open HTML" };
  }
  if (mode === "video") {
    return { kind: "video", label: "Open Video" };
  }
  return { kind: "other", label: "Open Artifact" };
}

function buildRenderExpiredFallback(d, message) {
  const well = document.createElement("div");
  well.className = "b3-well";
  const note = document.createElement("div");
  note.textContent = message;
  const actions = document.createElement("div");
  actions.className = "render-fallback-actions";

  const htmlBtn = document.createElement("a");
  htmlBtn.className = "b3-btn b3-btn-raised";
  htmlBtn.dataset.size = "xs";
  htmlBtn.href = `./dossiers/${encodeURIComponent(d.id)}/briefing`;
  htmlBtn.target = "_blank";
  htmlBtn.rel = "noopener noreferrer";
  htmlBtn.textContent = "Open live HTML briefing";
  actions.appendChild(htmlBtn);

  if (els.btnRenderCard) {
    const rerenderBtn = document.createElement("button");
    rerenderBtn.type = "button";
    rerenderBtn.className = "b3-btn b3-btn-quiet";
    rerenderBtn.dataset.size = "xs";
    rerenderBtn.textContent = "Re-render PNG";
    rerenderBtn.addEventListener("click", () => els.btnRenderCard.click());
    actions.appendChild(rerenderBtn);
  }

  well.append(note, actions);
  return well;
}

function renderBriefingStrip(d) {
  const renders = d.renders || [];
  if (!renders.length) {
    els.renderStrip.replaceChildren();
    els.renderStrip.hidden = true;
    return;
  }
  const latest = renders[0];
  const artifactInfo = classifyRenderArtifact(latest);
  const briefingHref = `./dossiers/${encodeURIComponent(d.id)}/briefing`;

  els.renderStrip.hidden = false;
  els.renderStrip.replaceChildren();

  const head = document.createElement("div");
  head.className = "b3-panel-head";

  const title = document.createElement("span");
  title.className = "panel-title";
  title.textContent =
    latest.mode === "video" ? "Executive briefing video" : "Executive briefing card";

  const links = document.createElement("div");
  links.style.display = "flex";
  links.style.gap = "6px";

  const htmlLink = document.createElement("a");
  htmlLink.className = "b3-btn b3-btn-raised";
  htmlLink.dataset.size = "xs";
  htmlLink.href = briefingHref;
  htmlLink.target = "_blank";
  htmlLink.rel = "noopener noreferrer";
  htmlLink.textContent = "Open HTML";
  links.appendChild(htmlLink);

  if (latest.artifact_url && artifactInfo.kind !== "html") {
    const artLink = document.createElement("a");
    artLink.className = "b3-btn b3-btn-raised";
    artLink.dataset.size = "xs";
    artLink.href = safeUrl(latest.artifact_url);
    artLink.target = "_blank";
    artLink.rel = "noopener noreferrer";
    artLink.textContent = artifactInfo.label;
    links.appendChild(artLink);
  }

  head.append(title, links);
  els.renderStrip.appendChild(head);

  if (latest.artifact_url && artifactInfo.kind === "image") {
    const body = document.createElement("div");
    body.className = "render-strip-body";
    const img = document.createElement("img");
    img.className = "render-preview-img b3-media-frame";
    img.src = safeUrl(latest.artifact_url);
    img.alt = `Rendered executive briefing card for ${d.title}`;
    img.addEventListener("error", () => {
      body.replaceChildren(
        buildRenderExpiredFallback(
          d,
          "Rendered briefing image link has expired or could not be loaded."
        )
      );
    });
    body.appendChild(img);
    els.renderStrip.appendChild(body);
  } else if (latest.artifact_url && artifactInfo.kind === "video") {
    const body = document.createElement("div");
    body.className = "render-strip-body";
    const video = document.createElement("video");
    video.className = "render-preview-img b3-media-frame";
    video.controls = true;
    video.playsInline = true;
    video.preload = "metadata";
    video.src = safeUrl(latest.artifact_url);
    const posterUrl = latest.metadata && latest.metadata.poster_url;
    if (posterUrl) {
      video.poster = safeUrl(posterUrl);
    }
    video.addEventListener("error", () => {
      body.replaceChildren(
        buildRenderExpiredFallback(
          d,
          "Rendered briefing video link has expired or could not be loaded."
        )
      );
    });
    body.appendChild(video);
    els.renderStrip.appendChild(body);
  }
}

// ------------------------------------------------------------------
// Multi-Bar B3IQ Evidence Chart (fixes legacy 1-bar / truncated SVGs)
// ------------------------------------------------------------------
function extractDomain(url) {
  try {
    return new URL(url).hostname.toLowerCase().replace(/^www\./, "");
  } catch {
    return "";
  }
}

function trimLabel(text, maxLen = 24) {
  const clean = String(text || "").replace(/\s+/g, " ").trim();
  if (clean.length <= maxLen) return clean;
  const cut = clean.slice(0, maxLen - 1);
  const lastSpace = cut.lastIndexOf(" ");
  const base = lastSpace >= Math.floor(maxLen / 2) ? cut.slice(0, lastSpace) : cut;
  return `${base.replace(/[.,;:\-\s]+$/, "")}…`;
}

function isDegenerateSvg(svgString) {
  if (!svgString || !svgString.includes("<svg")) return true;
  if (svgString.includes("Source Coverage ·") || svgString.includes("Source Coverage &middot;")) {
    return true;
  }
  try {
    const doc = new DOMParser().parseFromString(svgString, "image/svg+xml");
    const svg = doc.querySelector("svg");
    if (!svg || doc.querySelector("parsererror")) return true;
    const vb = (svg.getAttribute("viewBox") || "").trim().split(/[\s,]+/).map(Number);
    const vbW = vb.length === 4 && vb[2] > 0 ? vb[2] : 520;
    const rects = [...svg.querySelectorAll("rect")];
    let dataBars = 0;
    for (const r of rects) {
      const w = Number(r.getAttribute("width") || "0");
      const fill = (r.getAttribute("fill") || "").trim().toLowerCase();
      if (w >= vbW * 0.88) continue;
      if (fill === "none" || fill === "transparent" || fill.includes("0.05")) continue;
      dataBars++;
    }
    const otherMarks = svg.querySelectorAll("path, circle, ellipse, polygon, polyline").length;
    return dataBars < 2 && otherMarks === 0;
  } catch {
    return true;
  }
}

function buildClientEvidenceChart(dossier) {
  const sources = dossier?.sources || [];
  if (!sources.length) return null;

  const totalChars = sources.reduce(
    (sum, s) => sum + ((s.content_markdown || s.snippet || "").length),
    0
  );

  const provCounts = new Map();
  const domainCounts = new Map();
  const domainChars = new Map();

  for (const s of sources) {
    const prov = String(s.provider || "web").toLowerCase();
    provCounts.set(prov, (provCounts.get(prov) || 0) + 1);

    const dom = extractDomain(s.url);
    if (dom) {
      domainCounts.set(dom, (domainCounts.get(dom) || 0) + 1);
      domainChars.set(dom, (domainChars.get(dom) || 0) + (s.content_markdown || s.snippet || "").length);
    }
  }

  let heading = "Top source domains";
  let bars = [];

  if (provCounts.size >= 2 && domainCounts.size < 3) {
    heading = "Evidence by source channel";
    bars = [...provCounts.entries()]
      .sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]))
      .slice(0, 6)
      .map(([prov, cnt]) => ({
        label: providerLabel(prov),
        value: cnt,
        valueText: `${cnt} ${cnt === 1 ? "source" : "sources"}`,
      }));
  } else if (domainCounts.size >= 2) {
    heading = "Top source domains";
    bars = [...domainCounts.entries()]
      .sort((a, b) => b[1] - a[1] || (domainChars.get(b[0]) || 0) - (domainChars.get(a[0]) || 0) || a[0].localeCompare(b[0]))
      .slice(0, 5)
      .map(([dom, cnt]) => ({
        label: trimLabel(dom, 24),
        value: cnt,
        valueText: `${cnt} ${cnt === 1 ? "source" : "sources"}`,
      }));
  } else {
    heading = "Evidence depth by source";
    bars = [...sources]
      .sort((a, b) => (b.content_markdown || b.snippet || "").length - (a.content_markdown || a.snippet || "").length)
      .slice(0, 5)
      .map((s) => {
        const chars = Math.max(1, (s.content_markdown || s.snippet || "").length);
        return {
          label: trimLabel(s.title || extractDomain(s.url) || `Source [${s.citation_index}]`, 24),
          value: chars,
          valueText: chars >= 1000 ? `${(chars / 1000).toFixed(1)}k chars` : `${chars} chars`,
        };
      });
  }

  const maxVal = Math.max(1, ...bars.map((b) => b.value));
  const width = 880;
  const barX = 172;
  const barMaxW = 610;
  const valX = width - 4;
  const rowH = 26;
  const topY = 38;
  const height = Math.max(110, topY + bars.length * rowH + 4);

  const svg = document.createElementNS(SVG_NS, "svg");
  svg.setAttribute("viewBox", `0 0 ${width} ${height}`);
  svg.setAttribute("role", "img");
  svg.setAttribute("aria-label", heading);

  const mkText = (x, y, text, opts = {}) => {
    const t = document.createElementNS(SVG_NS, "text");
    t.setAttribute("x", String(x));
    t.setAttribute("y", String(y));
    t.setAttribute("fill", opts.fill || "var(--app-ptext)");
    t.setAttribute("font-family", "var(--b3-font-sans)");
    t.setAttribute("font-size", String(opts.size || 12));
    t.setAttribute("font-weight", String(opts.weight || 500));
    if (opts.anchor) t.setAttribute("text-anchor", opts.anchor);
    t.textContent = text;
    return t;
  };

  svg.appendChild(mkText(0, 14, heading, { size: 13, weight: 600, fill: "var(--app-ptext)" }));
  const subText = `${sources.length} sources · ${domainCounts.size || 1} ${domainCounts.size === 1 ? "domain" : "domains"} · ${totalChars.toLocaleString()} chars`;
  svg.appendChild(mkText(0, 29, subText, { size: 11.5, weight: 400, fill: "var(--app-stext)" }));

  const hasUniqueLeader = bars.length >= 2 && bars[0].value > bars[1].value;

  bars.forEach((b, idx) => {
    const y = topY + idx * rowH;
    const barW = Math.max(10, Math.round((b.value / maxVal) * barMaxW));
    const isLeader = idx === 0 && hasUniqueLeader;

    svg.appendChild(mkText(0, y + 12, b.label, { size: 12, weight: 500, fill: "var(--app-ptext)" }));

    const track = document.createElementNS(SVG_NS, "rect");
    track.setAttribute("x", String(barX));
    track.setAttribute("y", String(y + 1));
    track.setAttribute("width", String(barMaxW));
    track.setAttribute("height", "15");
    track.setAttribute("rx", "4");
    track.setAttribute("fill", "var(--app-track)");
    svg.appendChild(track);

    const bar = document.createElementNS(SVG_NS, "rect");
    bar.setAttribute("x", String(barX));
    bar.setAttribute("y", String(y + 1));
    bar.setAttribute("width", String(barW));
    bar.setAttribute("height", "15");
    bar.setAttribute("rx", "4");
    bar.setAttribute("fill", isLeader ? "var(--hp4-accent)" : "var(--hp4-data-mass)");
    svg.appendChild(bar);

    svg.appendChild(
      mkText(valX, y + 12, b.valueText, {
        size: 11.5,
        weight: isLeader ? 600 : 500,
        fill: isLeader ? "var(--app-ptext)" : "var(--app-stext)",
        anchor: "end",
      })
    );
  });

  return { heading, svg };
}

function buildChartElement(v, dossier) {
  if (v && v.chart_svg && !isDegenerateSvg(v.chart_svg)) {
    const svgNode = parseSafeSvg(v.chart_svg);
    if (svgNode) return { heading: "Evidence distribution", node: svgNode };
  }
  if (v && v.chart_png_b64) {
    const img = document.createElement("img");
    img.src = `data:image/png;base64,${v.chart_png_b64}`;
    img.alt = "Python sandbox generated chart";
    img.className = "render-preview-img";
    return { heading: "Sandbox visualization", node: img };
  }
  if (dossier && (dossier.sources || []).length >= 2) {
    const built = buildClientEvidenceChart(dossier);
    if (built) return { heading: built.heading, node: built.svg };
  }
  return null;
}

function renderInlineChart(d) {
  const sources = d.sources || [];
  const v = (d.verifications || [])[0];
  if (!sources.length) {
    els.inlineChartBox.hidden = true;
    return;
  }
  if (!v && d.status !== "completed" && sources.length < 2) {
    els.inlineChartBox.hidden = true;
    return;
  }

  const domainCounts = new Map();
  const domainChars = new Map();
  let totalChars = 0;
  for (const s of sources) {
    const chars = (s.content_markdown || s.snippet || "").length;
    totalChars += chars;
    const dom = extractDomain(s.url) || providerLabel(s.provider);
    domainCounts.set(dom, (domainCounts.get(dom) || 0) + 1);
    domainChars.set(dom, (domainChars.get(dom) || 0) + chars);
  }

  const ranked = [...domainCounts.entries()].sort(
    (a, b) => b[1] - a[1] || (domainChars.get(b[0]) || 0) - (domainChars.get(a[0]) || 0) || a[0].localeCompare(b[0])
  );
  const topDomains = ranked.slice(0, 5);
  const overflowDomains = ranked.slice(5);
  const overflowCount = overflowDomains.reduce((sum, [, cnt]) => sum + cnt, 0);

  els.inlineChartBox.hidden = false;
  els.inlineChartBox.replaceChildren();

  // Row 1: compact header + verified badge
  const head = document.createElement("div");
  head.className = "coverage-head";

  const headLeft = document.createElement("div");
  headLeft.className = "coverage-head-left";

  const title = document.createElement("span");
  title.className = "coverage-title";
  title.textContent = "Source coverage";

  const charsText = totalChars >= 1000 ? `${(totalChars / 1000).toFixed(1)}k chars` : `${totalChars} chars`;
  const meta = document.createElement("span");
  meta.className = "coverage-meta tabular-nums";
  meta.textContent = `${sources.length} ${sources.length === 1 ? "source" : "sources"} · ${ranked.length} ${ranked.length === 1 ? "domain" : "domains"} · ${charsText}`;

  headLeft.append(title, meta);
  head.appendChild(headLeft);

  if (v && !v.error) {
    const durText = v.duration_ms ? ` · ${Math.round(v.duration_ms).toLocaleString("en-US")} ms` : "";
    const label = v.sandbox_id === "local-sample-citations" ? "Citation numbers checked"
      : v.sandbox_id === "local-fallback" ? "Local corpus audit" : `Code ran${durText}`;
    head.appendChild(makePill(label, { tone: "success", icon: "check" }));
  }

  // Row 2: sleek 6px proportional neutral zinc horizontal breakdown bar
  const bar = document.createElement("div");
  bar.className = "coverage-bar";
  bar.setAttribute("role", "img");
  bar.setAttribute(
    "aria-label",
    `Source coverage across ${ranked.length} domains: ${topDomains.map(([dom, cnt]) => `${dom} ${cnt}`).join(", ")}`
  );

  topDomains.forEach(([dom, cnt], idx) => {
    const seg = document.createElement("span");
    seg.className = "coverage-seg";
    seg.style.flexGrow = String(cnt);
    seg.style.background = `var(--cov-seg-${Math.min(idx, 4)})`;
    const pct = Math.round((cnt / sources.length) * 100);
    seg.title = `${dom} · ${cnt} ${cnt === 1 ? "source" : "sources"} (${pct}%)`;
    bar.appendChild(seg);
  });

  if (overflowCount > 0) {
    const otherSeg = document.createElement("span");
    otherSeg.className = "coverage-seg";
    otherSeg.style.flexGrow = String(overflowCount);
    otherSeg.style.background = "var(--cov-seg-other)";
    otherSeg.title = `${overflowDomains.length} other ${overflowDomains.length === 1 ? "domain" : "domains"} · ${overflowCount} sources`;
    bar.appendChild(otherSeg);
  }

  // Row 3: inline neutral zinc domain chips (zero arbitrary tie Cobalt highlight)
  const chips = document.createElement("div");
  chips.className = "coverage-chips";

  topDomains.forEach(([dom, cnt], idx) => {
    const chip = document.createElement("span");
    chip.className = "coverage-chip";
    chip.title = `${dom} (${cnt} ${cnt === 1 ? "source" : "sources"})`;

    const swatch = document.createElement("span");
    swatch.className = "coverage-swatch";
    swatch.style.background = `var(--cov-seg-${Math.min(idx, 4)})`;
    swatch.setAttribute("aria-hidden", "true");

    const domEl = document.createElement("span");
    domEl.className = "coverage-domain";
    domEl.textContent = trimLabel(dom, 26);

    const sep = document.createElement("span");
    sep.className = "coverage-sep";
    sep.textContent = "·";

    const valEl = document.createElement("span");
    valEl.className = "coverage-val tabular-nums";
    valEl.textContent = String(cnt);

    chip.append(swatch, domEl, sep, valEl);
    chips.appendChild(chip);
  });

  if (overflowDomains.length > 0) {
    const moreSpan = document.createElement("span");
    moreSpan.className = "coverage-more tabular-nums";
    moreSpan.textContent = `+${overflowDomains.length} more`;
    chips.appendChild(moreSpan);
  }

  els.inlineChartBox.append(head, bar, chips);
}

function normalizeCitationSpacing(text) {
  if (!text) return "";
  const parts = String(text).split(/(```[\s\S]*?```|`[^`\n]+`)/g);
  for (let i = 0; i < parts.length; i += 2) {
    let seg = parts[i];
    if (!seg) continue;
    seg = seg.replace(/(\[\d+\])[ \t]+(?=\[\d+\])/g, "$1");
    seg = seg.replace(/[ \t]{2,}(\[\d+\])/g, " $1");
    seg = seg.replace(/(\[\d+\])[ \t]+([.,;:!?)])(?!\.)/g, "$1$2");
    seg = seg.replace(/([A-Za-z0-9)\]*`])[ \t]+([.,;:!?])(?=\s|$|[)\]"'])/g, "$1$2");
    parts[i] = seg;
  }
  return parts.join("");
}

// Strip redundant leading H1 from markdown so the report starts cleanly at Executive Summary
function stripLeadingH1(md) {
  const lines = String(md || "").replace(/\r\n/g, "\n").split("\n");
  let idx = 0;
  while (idx < lines.length && !lines[idx].trim()) idx++;
  if (idx < lines.length && /^#\s+/.test(lines[idx])) {
    return lines.slice(idx + 1).join("\n").trimStart();
  }
  return String(md || "");
}

function renderReportProse(d) {
  returnToClaim(false);
  els.reportProse.replaceChildren();
  if (els.reportToc) {
    els.reportToc.hidden = true;
    els.reportTocList.replaceChildren();
  }
  if (!d.report_markdown) {
    const p = document.createElement("p");
    p.textContent =
      d.status === "running" || d.status === "queued"
        ? (d.demo_mode ? "Opening sample…" : "Research pipeline is gathering sources…")
        : d.status === "failed"
          ? "Report could not be generated because an upstream call failed. See error details above or inspect the Trace tab."
          : "No report text recorded.";
    els.reportProse.appendChild(p);
    return;
  }
  let cleanedMd = normalizeCitationSpacing(stripLeadingH1(d.report_markdown));
  // The demo warning stays visible at the title. Keep the actual document
  // untouched for exports and leave any other caveats in the report.
  if (d.demo_mode) cleanedMd = cleanedMd.replace(/\*\(DEMO_MODE=1 offline preview [^\n]*?research\.\)\*\s*/, "");
  if (d.status === "completed" && !d.demo_mode) {
    appendCitationWarning(els.reportProse, d.citation_stats);
  }
  const headings = [];
  // In the saved library the concise scope doubles as the second heading.
  if (d.demo_mode && d.telemetry?.sample_kind === "reference" && d.angle) {
    cleanedMd = cleanedMd.replace("## " + d.angle + "\n", "## Findings\n");
  }
  const frag = renderMarkdownToDom(cleanedMd, inspectCitation, headings);
  els.reportProse.appendChild(frag);
  if (d.telemetry?.sample_kind === "plan") {
    const revise = document.createElement("button");
    revise.type = "button";
    revise.className = "b3-btn b3-btn-raised";
    revise.textContent = "Edit question or choose an example";
    revise.addEventListener("click", () => {
      els.topicInput.value = d.topic;
      showComposer();
      els.topicInput.select();
    });
    els.reportProse.appendChild(revise);
  }
  if (els.reportToc && headings.length >= 2) {
    for (const h of headings) {
      const li = document.createElement("li");
      li.className = "toc-item";
      li.dataset.level = String(h.level);
      const a = document.createElement("a");
      a.href = `#${h.id}`;
      a.textContent = h.text;
      a.addEventListener("click", (e) => {
        e.preventDefault();
        const target = document.getElementById(h.id);
        if (target) target.scrollIntoView({ behavior: "smooth", block: "start" });
      });
      li.appendChild(a);
      els.reportTocList.appendChild(li);
    }
    els.reportToc.hidden = false;
  }
}

function appendCitationWarning(container, stats) {
  if (!stats || (!stats.invalid_indices?.length && stats.unique_citations)) return;
  const msg = document.createElement("div");
  msg.className = "citation-warning";
  msg.textContent = stats.invalid_indices?.length
    ? "Missing references " + stats.invalid_indices.map(n => "[" + n + "]").join(" ") + ". Check the marked claims."
    : "No inline citations match the saved sources.";
  container.appendChild(msg);
}

function makeCitationRow(s) {
  const li = document.createElement("li");
  li.className = "citation-row";
  li.id = `citation-${s.citation_index}`;

  const idx = document.createElement("span");
  idx.className = "citation-idx tabular-nums";
  idx.textContent = `[${s.citation_index}]`;

  const prov = makePill(providerLabel(s.provider), { tone: "quiet" });

  const link = document.createElement("a");
  if (canLinkToSources()) link.href = safeUrl(s.url);
  link.target = "_blank";
  link.rel = "noopener noreferrer";
  link.textContent = s.title || s.url;

  li.append(idx, prov, link);
  return li;
}

function renderCitationsFooter(sources, dossier = state.activeDossier) {
  if (!sources.length) {
    els.citationsFooter.hidden = true;
    return;
  }
  els.citationsFooter.hidden = false;
  els.citationsList.replaceChildren();
  if (els.citationsUncitedList) els.citationsUncitedList.replaceChildren();
  if (els.citationsUncitedWrap) els.citationsUncitedWrap.hidden = true;

  const citedRaw = dossier?.citation_stats?.cited_indices;
  const citedSet = Array.isArray(citedRaw) ? new Set(citedRaw.map(Number)) : null;
  for (const turn of dossier?.followups || []) {
    for (const idx of turn.citation_stats?.cited_indices || []) citedSet?.add(Number(idx));
  }

  const primarySources = citedSet
    ? sources.filter((s) => citedSet.has(Number(s.citation_index)))
    : sources;
  const uncitedSources = citedSet
    ? sources.filter((s) => !citedSet.has(Number(s.citation_index)))
    : [];

  const shown = primarySources;
  const hiddenRest = uncitedSources;

  els.citationsCount.textContent = hiddenRest.length
    ? `${shown.length} cited · ${sources.length} total`
    : `${sources.length} ${sources.length === 1 ? "source" : "sources"}`;

  for (const s of shown) {
    els.citationsList.appendChild(makeCitationRow(s));
  }

  if (hiddenRest.length && els.citationsUncitedWrap && els.btnToggleUncited && els.citationsUncitedList) {
    for (const s of hiddenRest) {
      els.citationsUncitedList.appendChild(makeCitationRow(s));
    }
    els.citationsUncitedList.hidden = true;
    els.btnToggleUncited.setAttribute("aria-expanded", "false");
    els.btnToggleUncited.textContent = `Show ${hiddenRest.length} not cited`;
    els.citationsUncitedWrap.hidden = false;
  }
}

function renderFollowups(d) {
  if (!els.followupSection || !els.followupList) return;
  const hasReport = Boolean(d && String(d.report_markdown || "").trim());
  if (!hasReport || d.telemetry?.sample_kind === "plan") {
    els.followupSection.hidden = true;
    return;
  }
  els.followupSection.hidden = false;
  els.followupInput.placeholder = d.demo_mode ? "Search saved notes…" : "Ask a follow-up about this report…";
  const turns = Array.isArray(d.followups) ? d.followups : [];
  els.followupCount.textContent = turns.length
    ? `${turns.length} ${turns.length === 1 ? "answer" : "answers"}`
    : d.demo_mode ? "Saved notes only" : "Ask about this report";
  els.followupList.replaceChildren();
  for (const turn of turns) {
    const item = document.createElement("div");
    item.className = "followup-turn";
    const qEl = document.createElement("div");
    qEl.className = "followup-q";
    qEl.textContent = turn.question || "";
    const aEl = document.createElement("div");
    aEl.className = "followup-a";
    if (!d.demo_mode) appendCitationWarning(aEl, turn.citation_stats);
    aEl.appendChild(
      renderMarkdownToDom(normalizeCitationSpacing(turn.answer_markdown || ""), inspectCitation
      )
    );
    item.append(qEl, aEl);
    els.followupList.appendChild(item);
  }
}

const reader = document.getElementById("source-reader");
const readerBreakpoint = matchMedia("(max-width: 1120px)");
let citationTrigger;
let citedPassage;

// Each chip belongs to a paragraph, list item or table cell. Never present a
// word overlap as a verified quotation or drop adjacent references on copy.
function passageSources(passage) {
  const chips = new Map();
  for (const button of passage.querySelectorAll(".cit-chip")) {
    const n = Number(button.dataset.citation);
    if (!chips.has(n)) chips.set(n, button);
  }
  return [...chips].map(([n, button]) => ({
    n, button, source: state.activeDossier.sources.find(s => Number(s.citation_index) === n),
  }));
}

function returnToClaim(restoreFocus = true) {
  if (!citationTrigger) return;
  reader.close();
  citationTrigger.removeAttribute("aria-expanded");
  citedPassage?.classList.remove("selected-passage");
  if (restoreFocus && citationTrigger.isConnected) {
    citationTrigger.focus({preventScroll:true});
    citationTrigger.scrollIntoView({block:"nearest"});
  }
  citedPassage = citationTrigger = null;
}
document.getElementById("return-to-claim").addEventListener("click", () => returnToClaim());
reader.addEventListener("cancel", event => {event.preventDefault();returnToClaim()});
document.addEventListener("keydown", event => {
  if (reader.open && event.key === "Escape") {
    event.preventDefault();
    returnToClaim();
  }
});
function positionReader() {
  const modal = readerBreakpoint.matches || !citationTrigger.closest("#report-prose");
  if (reader.open && reader.matches(":modal") !== modal) reader.close();
  if (!reader.open) modal ? reader.showModal() : reader.show();
  reader.scrollTop = 0;
  reader.parentElement.scrollTop = 0;
}
readerBreakpoint.addEventListener("change", () => {
  if (reader.open && citationTrigger?.isConnected) positionReader();
});

function inspectCitation(idx, trigger) {
  const source = state.activeDossier?.sources?.find(s => Number(s.citation_index) === idx);
  if (!source) {
    toast(`Source [${idx}] is unavailable.`);
    return;
  }
  citationTrigger?.removeAttribute("aria-expanded");
  citedPassage?.classList.remove("selected-passage");
  citationTrigger = trigger;
  citedPassage = trigger.closest("p, li, td, th, blockquote, h1, h2, h3, h4, h5, h6") || trigger.parentElement;
  citedPassage.classList.add("selected-passage");
  trigger.setAttribute("aria-expanded", "true");
  const refs = passageSources(citedPassage);
  const passage = citedPassage.textContent.trim();
  document.getElementById("source-claim").textContent = passage;
  document.getElementById("source-label").textContent = `[${idx}] ${providerLabel(source.provider)}`;
  const related = document.getElementById("claim-refs");
  related.hidden = refs.length < 2;
  related.replaceChildren();
  for (const ref of refs) {
    const button = document.createElement("button");
    button.type = "button";
    button.textContent = `[${ref.n}]`;
    button.title = ref.source?.title || `Source ${ref.n}`;
    button.setAttribute("aria-label", `Source ${ref.n} · ${button.title}`);
    button.setAttribute("aria-pressed", String(ref.n === idx));
    button.classList.toggle("active",ref.n === idx);
    button.onclick = () => {
      inspectCitation(ref.n, ref.button);
      related.querySelector('[aria-pressed="true"]').focus({preventScroll:true});
    };
    related.appendChild(button);
  }
  const link = document.getElementById("source-title");
  link.textContent = source.title || source.url;
  const href = source.url && safeUrl(source.url);
  if (canLinkToSources() && href && href !== "#") link.href = href;
  else link.removeAttribute("href");
  const excerpt = document.getElementById("source-excerpt");
  const material = source.evidence_excerpt ?? source.content_markdown ?? source.snippet;
  const titleLine = material?.match(/^#\s+([^\n]+)\n+/);
  const body = titleLine && titleLine[1] === source.title ? material.slice(titleLine[0].length) : material;
  // Page captures can contain navigation links and internal footnotes.
  // Render them as source text, never as references into our own report.
  if (body && source.evidence_type === "Page extract") {
    excerpt.replaceChildren(renderMarkdownToDom(body, null));
  } else {
    excerpt.textContent = body || "Only the title and URL are available.";
  }
  excerpt.scrollTop = 0;
  document.getElementById("source-meta").textContent = [
    source.evidence_type, extractDomain(href), source.published_at,
  ].filter(Boolean).join(" · ");
  const copyButton = document.getElementById("copy-source");
  copyButton.hidden = !material || !link.hasAttribute("href");
  copyButton.onclick = () => copyEvidence([source.title, source.url, source.evidence_type, "", material].join("\n"), "Copied source");
  const copyClaim = document.getElementById("copy-claim");
  copyClaim.hidden = !canLinkToSources() || !refs.length || !!citedPassage.querySelector(".missing-reference")
    || refs.some(({source:s})=>!s?.url || safeUrl(s.url) === "#");
  const notes = refs.map(({n,source:s})=>`[${n}] ${s?.title || ""} · ${s?.evidence_type || "Reference"}\n${s?.url || ""}`);
  copyClaim.onclick = () => copyEvidence([passage, ...notes].join("\n\n"), "Copied passage and references");
  positionReader();
  document.getElementById("return-to-claim").focus({ preventScroll: true });
}
async function copyEvidence(text, success) {
  try {
    await navigator.clipboard.writeText(text);
    toast(success);
  } catch {
    toast("Could not access the clipboard");
  }
}

function captureOpenDetails(container) {
  const openKeys = new Set();
  if (!container) return openKeys;
  container.querySelectorAll("details[open][data-detail-key]").forEach((el) => {
    openKeys.add(el.dataset.detailKey);
  });
  return openKeys;
}

function formatVerificationError(err) {
  if (!err) return { title: "Verification error", detail: "" };
  if (typeof err === "string") return { title: "Verification error", detail: err };
  const titleParts = [];
  if (err.code || err.name) titleParts.push(String(err.code || err.name));
  if (err.status) titleParts.push(`(${err.status})`);
  if (err.endpoint) titleParts.push(`· ${err.endpoint}`);
  const title = titleParts.length ? titleParts.join(" ") : "Verification error";
  const tb = Array.isArray(err.traceback) ? err.traceback.join("\n") : err.traceback || "";
  const detail = String(
    err.detail || err.message || err.value || tb || "Sandbox execution did not complete."
  );
  return { title, detail };
}

function renderTimeline(events) {
  const dossierKey = state.activeId || "dossier";
  const openDetails = captureOpenDetails(els.timelineFeed);
  els.timelineCountLabel.textContent = `${events.length} ${events.length === 1 ? "event" : "events"}`;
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
    left.className = "event-head-left";
    const seq = document.createElement("span");
    seq.className = "event-seq tabular-nums";
    seq.textContent = `#${String(evt.seq).padStart(2, "0")}`;
    const tp = document.createElement("span");
    tp.className = "event-type";
    tp.textContent = evt.payload?.phase === "sample_audit" ? "Citation check" : STAGE_LABELS[evt.type] || evt.type;
    left.append(seq, tp);

    const ts = document.createElement("span");
    ts.className = "event-ts tabular-nums";
    ts.textContent = formatShortTime(evt.created_at);
    head.append(left, ts);

    const sum = document.createElement("div");
    sum.className = "event-summary";
    sum.textContent = summarizeEvent(evt);

    const details = document.createElement("details");
    details.className = "event-details";
    const detKey = `${dossierKey}:event-${evt.seq}`;
    details.dataset.detailKey = detKey;
    if (openDetails.has(detKey)) details.open = true;
    const summary = document.createElement("summary");
    summary.textContent = "Inspect payload";
    const pre = document.createElement("pre");
    pre.textContent = JSON.stringify(evt.payload, null, 2);
    details.append(summary, pre);

    row.append(head, sum, details);
    els.timelineFeed.appendChild(row);
  }
}

function renderVerification(verifs, dossier = state.activeDossier) {
  const dossierKey = (dossier && dossier.id) || state.activeId || "dossier";
  const openDetails = captureOpenDetails(els.verifyContent);
  els.verifyContent.replaceChildren();
  if (!verifs.length) {
    const well = document.createElement("div");
    well.className = "b3-well";
    well.textContent = dossier?.demo_mode
      ? (dossier.sources?.length ? "Citation checks were off." : "No references to check.")
      : "No Python sandbox verification recorded for this dossier.";
    els.verifyContent.appendChild(well);
    return;
  }
  verifs.forEach((v, idx) => {
    const sampleAudit = v.sandbox_id === "local-sample-citations";
    const isLocalFallback = String(v.sandbox_id || "").startsWith("local-");
    const box = document.createElement("div");
    box.className = "b3-card verify-box";
    box.dataset.kind = "box";

    const head = document.createElement("div");
    head.className = "b3-panel-head";

    const title = document.createElement("span");
    title.className = "panel-title";
    title.textContent = sampleAudit ? "Citation numbers" : isLocalFallback
      ? "Local corpus audit"
      : "Python sandbox";

    const statusPill = v.error
      ? makePill("Execution failed", { tone: "error", icon: "alert" })
      : makePill(
          sampleAudit ? "Checked locally" : `Ran · ${Math.round(v.duration_ms || 0)} ms`,
          { tone: "success", icon: "check" }
        );

    head.append(title, statusPill);
    box.appendChild(head);

    const body = document.createElement("div");
    body.className = "verify-body";

    const meta = document.createElement("div");
    meta.className = "verify-meta";
    if (sampleAudit) {
      meta.append(makePill("Saved references", { tone: "quiet" }));
    } else if (isLocalFallback) {
      meta.append(
        makePill("Local deterministic fallback", { tone: "warning" }),
        makePill("Remote sandbox at capacity", { tone: "quiet" })
      );
    } else {
      meta.append(
        makePill("code-interpreter", { tone: "quiet" }),
        makePill("Egress denied", { tone: "quiet" }),
        makePill("Zero secrets", { tone: "quiet" })
      );
    }
    if (v.sandbox_id && !sampleAudit) {
      meta.appendChild(makePill(v.sandbox_id, { tone: "quiet" }));
    }
    body.appendChild(meta);

    const built = buildChartElement(v, dossier);
    if (built) {
      const wrap = document.createElement("div");
      wrap.className = "verify-chart";
      wrap.appendChild(built.node);
      body.appendChild(wrap);
    }

    if (v.stdout) {
      const lbl = document.createElement("div");
      lbl.className = "b3-label";
      lbl.textContent = "Verification output";
      const pre = document.createElement("pre");
      pre.className = "code-block";
      pre.textContent = v.stdout;
      body.append(lbl, pre);
    }

    if (v.error) {
      const formatted = formatVerificationError(v.error);
      const errDiv = document.createElement("div");
      errDiv.className = "error-banner";
      const errTitle = document.createElement("div");
      errTitle.className = "error-title";
      errTitle.textContent = formatted.title;
      const errDetail = document.createElement("div");
      errDetail.className = "error-detail";
      errDetail.textContent = formatted.detail;
      errDiv.append(errTitle, errDetail);
      body.appendChild(errDiv);
    }

    if (v.code && (!isLocalFallback || sampleAudit)) {
      const det = document.createElement("details");
      det.className = "event-details";
      const detKey = `${dossierKey}:verify-${v.id ?? idx}`;
      det.dataset.detailKey = detKey;
      if (openDetails.has(detKey)) det.open = true;
      const s = document.createElement("summary");
      s.textContent = sampleAudit ? "View citation check" : "View Python script";
      const pre = document.createElement("pre");
      pre.className = "code-block";
      pre.textContent = v.code;
      det.append(s, pre);
      body.appendChild(det);
    }

    box.appendChild(body);
    els.verifyContent.appendChild(box);
  });
}

function renderSourcesTab(sources) {
  const dossierKey = state.activeId || "dossier";
  const openDetails = captureOpenDetails(els.sourcesGrid);
  const providers = ["all", ...new Set(sources.map((s) => s.provider || "web"))];
  els.sourceFilters.replaceChildren();
  els.sourceFilters.hidden = providers.length <= 2;

  for (const prov of providers) {
    const btn = document.createElement("button");
    btn.type = "button";
    const active = state.sourceFilter === prov;
    btn.className = active ? "active" : "";
    btn.setAttribute("aria-pressed", String(active));
    const count = prov === "all" ? sources.length : sources.filter((s) => s.provider === prov).length;
    const label = prov === "all" ? "All" : providerLabel(prov);
    btn.textContent = `${label} (${count})`;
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
    empty.className = "b3-well";
    empty.textContent = "No sources captured yet.";
    els.sourcesGrid.appendChild(empty);
    return;
  }

  for (const s of shown) {
    const card = document.createElement("div");
    card.className = "b3-card source-card";
    card.dataset.kind = "tile";

    const head = document.createElement("div");
    head.className = "source-card-head";
    head.appendChild(makePill(`[${s.citation_index}]`, { tone: "brand" }));
    head.appendChild(makePill(providerLabel(s.provider), { tone: "quiet" }));
    const dom = extractDomain(s.url);
    if (dom) {
      head.appendChild(makePill(dom, { tone: "quiet" }));
    }
    if (s.evidence_type) head.appendChild(makePill(s.evidence_type, { tone: "quiet" }));
    if (s.published_at) {
      head.appendChild(makePill(s.published_at, { tone: "quiet" }));
    }

    const link = document.createElement("a");
    link.className = "source-card-title";
    if (canLinkToSources()) link.href = safeUrl(s.url);
    link.target = "_blank";
    link.rel = "noopener noreferrer";
    link.textContent = s.title || s.url;

    const snip = document.createElement("p");
    snip.className = "source-snippet";
    snip.textContent = trimLabel(s.evidence_excerpt || s.snippet || s.url, 290);

    card.append(head, link, snip);

    if (s.content_markdown?.length > 290) {
      const det = document.createElement("details");
      det.className = "event-details";
      const detKey = `${dossierKey}:source-${s.citation_index}`;
      det.dataset.detailKey = detKey;
      if (openDetails.has(detKey)) det.open = true;
      const sum = document.createElement("summary");
      sum.textContent = `Read captured evidence (${s.content_markdown.length.toLocaleString()} chars)`;
      const pre = document.createElement("pre");
      pre.textContent = s.content_markdown;
      det.append(sum, pre);
      card.appendChild(det);
    }

    els.sourcesGrid.appendChild(card);
  }
}

// ------------------------------------------------------------------
// Safe DOM Markdown & SVG Builders (zero raw innerHTML XSS)
// ------------------------------------------------------------------
function canLinkToSources() {
  // Previous demo dossiers used placeholder URLs. Keep those links disabled.
  const d = state.activeDossier;
  return !d?.demo_mode || d.telemetry?.sample_kind === "reference";
}

function safeUrl(raw) {
  try {
    const u = new URL(raw, window.location.href);
    if (!u.username && !u.password && /^https?:\/\//i.test(raw) && (u.protocol === "http:" || u.protocol === "https:")) return u.href;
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

    // Remove redundant full-canvas outer grey/navy card frames so SVGs sit cleanly inside OvCard
    const vb = (svg.getAttribute("viewBox") || "").trim().split(/[\s,]+/).map(Number);
    const vbW = vb.length === 4 && vb[2] > 0 ? vb[2] : 520;
    const vbH = vb.length === 4 && vb[3] > 0 ? vb[3] : 200;
    const frameBgSet = new Set(["#fafafa", "#ffffff", "#0d1328", "#0b0f1e", "#11172f", "#0b1020", "#0e1429"]);
    svg.querySelectorAll("rect").forEach((r) => {
      const w = Number(r.getAttribute("width") || "0");
      const h = Number(r.getAttribute("height") || "0");
      const fill = (r.getAttribute("fill") || "").trim().toLowerCase();
      if (w >= vbW * 0.9 && h >= vbH * 0.9 && frameBgSet.has(fill)) {
        r.remove();
      }
    });

    // Adapt SVG fills cleanly for both Light Zinc and Dark Zinc
    const isDark = document.documentElement.dataset.theme === "dark";
    svg.querySelectorAll("*").forEach((el) => {
      const fill = (el.getAttribute("fill") || "").trim().toLowerCase();
      if (isDark) {
        if (fill === "#111114" || fill === "#3f3f46" || fill === "#27272a") {
          el.setAttribute("fill", "#eeeef0");
        } else if (fill === "#52525b" || fill === "#71717a") {
          el.setAttribute("fill", "#a2a6ae");
        } else if (fill === "rgba(63,63,70,0.78)" || fill === "#d4d4d8") {
          el.setAttribute("fill", "rgba(212,212,216,0.80)");
        } else if (fill === "rgba(9,9,11,0.05)") {
          el.setAttribute("fill", "rgba(255,255,255,0.06)");
        }
      } else {
        if (fill === "#ffffff" || fill === "#e6e8f0" || fill === "#eceef5" || fill === "#111114") {
          el.setAttribute("fill", "#3f3f46");
        } else if (fill === "#c9c8d0" || fill === "#b6bacb" || fill === "#9496a8") {
          el.setAttribute("fill", "#71717a");
        } else if (fill === "#2450ff") {
          el.setAttribute("fill", "#306aff");
        }
      }
    });

    return document.importNode(svg, true);
  } catch {
    return null;
  }
}

function renderMarkdownToDom(md, onCitationClick, headingsOut = null) {
  const frag = document.createDocumentFragment();
  const lines = String(md || "").replace(/\r\n/g, "\n").split("\n");
  const seenSlugs = new Map();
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
    const hMatch = line.match(/^(#{1,6})\s+(.*)$/);
    if (hMatch) {
      const level = hMatch[1].length;
      const headingText = hMatch[2].trim();
      const h = document.createElement(`h${level}`);
      if (headingsOut && level >= 2) {
        const baseSlug = headingText
          .toLowerCase()
          .replace(/[^a-z0-9]+/g, "-")
          .replace(/^-+|-+$/g, "") || `section-${headingsOut.length + 1}`;
        const n = (seenSlugs.get(baseSlug) || 0) + 1;
        seenSlugs.set(baseSlug, n);
        const hid = `sec-${baseSlug}${n > 1 ? `-${n}` : ""}`;
        h.id = hid;
        headingsOut.push({ id: hid, level, text: headingText.replace(/\[\d+\]/g, "").trim() });
      }
      appendInline(h, headingText, onCitationClick);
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
      !/^#{1,6}\s+/.test(lines[i]) &&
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
  const normalized = normalizeCitationSpacing(text);
  const tokenRe = /(\*\*[^*]+\*\*|\*[^*]+\*|`[^`]+`|\[([^\]]+)\]\((https?:\/\/[^)\s]+)\)|\[(\d+)\])/g;
  let last = 0;
  let m;
  while ((m = tokenRe.exec(normalized)) !== null) {
    if (m.index > last) {
      parent.appendChild(document.createTextNode(normalized.slice(last, m.index)));
    }
    const tok = m[0];
    if (tok.startsWith("**")) {
      const el = document.createElement("strong");
      appendInline(el, tok.slice(2, -2), onCitationClick);
      parent.appendChild(el);
    } else if (tok.startsWith("*")) {
      const el = document.createElement("em");
      appendInline(el, tok.slice(1, -1), onCitationClick);
      parent.appendChild(el);
    } else if (tok.startsWith("`")) {
      const el = document.createElement("code");
      el.textContent = tok.slice(1, -1);
      parent.appendChild(el);
    } else if (!onCitationClick) {
      parent.appendChild(document.createTextNode(m[2] || tok));
    } else if (m[2] && m[3] && !/^\d+$/.test(m[2])) {
      const a = document.createElement("a");
      a.href = safeUrl(m[3]);
      a.target = "_blank";
      a.rel = "noopener noreferrer";
      a.textContent = m[2];
      parent.appendChild(a);
    } else if (m[4] || m[2]) {
      const idx = Number(m[4] || m[2]);
      const known = state.activeDossier?.sources?.some(s => Number(s.citation_index) === idx);
      if (!known) {
        const label = document.createElement("span");
        label.className = "missing-reference";
        label.textContent = `[${idx}] missing`;
        parent.appendChild(label);
        last = m.index + tok.length;
        continue;
      }
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "cit-chip";
      btn.dataset.citation = String(idx);
      btn.textContent = `[${idx}]`;
      btn.title = `Inspect source [${idx}]`;
      btn.setAttribute("aria-label", btn.title);
      btn.setAttribute("aria-controls", "source-reader");
      btn.addEventListener("click", () => onCitationClick(idx, btn));
      parent.appendChild(btn);
    }
    last = m.index + tok.length;
  }
  if (last < normalized.length) {
    parent.appendChild(document.createTextNode(normalized.slice(last)));
  }
}

function summarizeEvent(evt) {
  const p = evt.payload || {};
  switch (evt.type) {
    case "stage": return stageActions.get(p.phase)?.[1] || "Research in progress";
    case "plan":
      return `Planned ${(p.sub_questions || []).length} sub-questions`;
    case "source":
      return p.warning
        ? `Connector warning (${providerLabel(p.provider)}): ${p.detail || p.code}`
        : `[${p.citation_index}] ${providerLabel(p.provider)} — ${p.title}`;
    case "scrape":
      if (p.phase === "page") return `Scraped [${p.citation_index}] (${p.chars} chars via ${p.tier})`;
      if (p.phase === "completed") return `Completed ${p.scraped_count}/${p.attempted} pages via ${p.method}`;
      return `Running ${p.method} on ${p.url_count || 0} URLs`;
    case "code_verify":
      if (p.phase === "sample_audit") return "Checked citation numbers against saved references";
      if (p.phase === "fallback_local") {
        return p.note || "Remote sandbox at capacity (429); running local deterministic verification";
      }
      if (p.phase === "executed") {
        if (p.fallback) {
          return `Local deterministic verification finished in ${Math.round(p.duration_ms || 0)} ms`;
        }
        return `Sandbox ${p.sandbox_id} finished in ${Math.round(p.duration_ms || 0)} ms`;
      }
      if (p.phase === "failed") {
        const err = formatVerificationError(p.error);
        return `Sandbox verification failed: ${err.title} — ${err.detail}`;
      }
      if (p.phase === "destroyed") return `Tore down ephemeral sandbox ${p.sandbox_id}`;
      return `Sandbox verification (${p.phase || "running"})`;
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

function formatShortTime(iso) {
  if (!iso) return "";
  try {
    const d = new Date(iso);
    return d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
  } catch {
    return "";
  }
}

function formatShortDate(iso) {
  if (!iso) return "";
  try {
    const d = new Date(iso);
    if (Number.isNaN(d.getTime())) return "";
    return d.toLocaleDateString([], { month: "short", day: "numeric", year: "numeric" });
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
  returnToClaim(false);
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
els.researchForm.addEventListener("submit", (e) => {
  e.preventDefault();
  void startResearch();
});

async function startResearch(example = "") {
  if (els.btnStart.disabled) return;
  const topic = example || els.topicInput.value.trim();
  if (topic.length < 3) return;
  const sources = example ? ["web", "arxiv"] : [...els.researchForm.querySelectorAll('[role="checkbox"][name="source"]')]
    .filter(control => control.checked)
    .map(control => control.value);
  if (!sources.length) {
    toast("Select at least one evidence source.");
    return;
  }
  const depthEl = els.researchForm.querySelector('[role="radiogroup"] [role="radio"][aria-checked="true"]');
  const depth = depthEl ? depthEl.value : "deep";
  const verify_with_code = els.verifyToggle.checked;

  const mode = example ? "sample" : state.config?.demo_mode ? "demo" : "live";
  const activity = startActivity("Research brief", mode);
  activity.log("Research", mode === "live" ? "Submitting question" : "Opening saved material");
  const request = state.openSeq;
  els.btnStart.disabled = true;
  els.btnStartLabel.textContent = "Launching…";
  try {
    const created = await apiFetch("./api/research", {
      method: "POST",
      body: JSON.stringify(example
        ? { sample: true, topic, sources, depth: "deep", verify_with_code: true }
        : { topic, depth, sources, verify_with_code }),
    });
    void loadDossiers();
    if (request !== state.openSeq) return activity.end("Tracking paused", "warning");
    if (!example) els.topicInput.value = "";
    await openDossier(created.id, { attachStream: true, activity });
  } catch (err) {
    activity.end("Could not start research", "error");
    toast(`Could not start research: ${err.message}`);
  } finally {
    els.btnStart.disabled = false;
    els.btnStartLabel.textContent = "Research";
  }
}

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
    void startResearch(btn.dataset.prompt);
  });
});

document.getElementById("reuse-topic").addEventListener("click", () => {
  const question = state.activeDossier?.topic || "";
  showComposer();
  els.topicInput.value = question;
  els.topicInput.select();
});
els.btnNew.addEventListener("click", showComposer);
els.btnTheme.addEventListener("click", toggleTheme);

// Close Export menu cleanly on outside click or item selection
document.addEventListener("click", (e) => {
  if (els.exportMenu && els.exportMenu.open && !els.exportMenu.contains(e.target)) {
    closeExportMenu();
  }
});
if (els.exportMenu) {
  els.exportMenu.querySelectorAll(".b3-menu-item").forEach((item) => {
    item.addEventListener("click", () => closeExportMenu());
  });
}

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

els.btnCopyLink.addEventListener("click", async () => {
  if (!state.activeDossier) return;
  const shareUrl = `${window.location.origin}${window.location.pathname}#dossier=${encodeURIComponent(state.activeDossier.id)}`;
  try {
    await navigator.clipboard.writeText(shareUrl);
    toast("Copied report link");
  } catch {
    toast("Clipboard copy unavailable in this browser context");
  }
});

els.btnCopyMd.addEventListener("click", async () => {
  if (!state.activeDossier) return;
  try {
    const res = await fetch(`./api/dossiers/${encodeURIComponent(state.activeDossier.id)}/export.md`);
    if (!res.ok) {
      let detail = `Export failed (${res.status})`;
      const errText = await res.text();
      try {
        const parsed = errText ? JSON.parse(errText) : {};
        detail = parsed?.error?.detail || parsed?.detail || detail;
      } catch {
        if (errText) detail = errText.slice(0, 160);
      }
      toast(`Could not copy Markdown: ${detail}`);
      return;
    }
    const md = await res.text();
    await navigator.clipboard.writeText(md);
    toast("Markdown copied");
  } catch (err) {
    toast(`Could not copy Markdown: ${err?.message || "Clipboard copy unavailable"}`);
  }
});

if (els.btnPrintPdf) {
  els.btnPrintPdf.addEventListener("click", () => {
    closeExportMenu();
    setActiveTab("report");
    window.print();
  });
}

if (els.btnToggleUncited && els.citationsUncitedList) {
  els.btnToggleUncited.addEventListener("click", () => {
    const opening = els.citationsUncitedList.hidden;
    els.citationsUncitedList.hidden = !opening;
    els.btnToggleUncited.setAttribute("aria-expanded", String(opening));
    const count = els.citationsUncitedList.children.length;
    els.btnToggleUncited.textContent = opening
      ? `Hide ${count} not cited`
      : `Show ${count} not cited`;
  });
}

if (els.followupForm && els.followupInput) {
  els.followupForm.addEventListener("submit", async (e) => {
    e.preventDefault();
    const d = state.activeDossier;
    if (!d) return;
    const question = els.followupInput.value.trim();
    if (question.length < 2) return;
    els.btnFollowupSend.disabled = true;
    els.followupInput.disabled = true;
    els.btnFollowupLabel.textContent = "Thinking…";
    const activity = startActivity("Follow-up", d.demo_mode ? "sample" : "live");
    activity.log(d.demo_mode ? "Library" : "Inference", d.demo_mode ? "Searching saved notes" : "Reading saved excerpts");
    try {
      const turn = await apiFetch(
        `./api/dossiers/${encodeURIComponent(d.id)}/followups`,
        {
          method: "POST",
          body: JSON.stringify({ question }),
        }
      );
      activity.end("Answer ready", turn.citation_stats?.invalid_indices?.length ? "warning" : "success");
      if (state.activeDossier !== d) return;
      d.followups = [...(d.followups || []), turn];
      renderCitationsFooter(d.sources || [], d);
      els.followupInput.value = "";
      renderFollowups(d);
      const lastTurn = els.followupList.lastElementChild;
      if (lastTurn) lastTurn.scrollIntoView({ behavior: "smooth", block: "nearest" });
    } catch (err) {
      activity.end("Follow-up failed", "error");
      toast(`Follow-up failed: ${err.message}`);
    } finally {
      els.btnFollowupSend.disabled = false;
      els.followupInput.disabled = false;
      els.btnFollowupLabel.textContent = "Ask";
      if (state.activeDossier === d) els.followupInput.focus();
    }
  });
}

els.btnRenderCard.addEventListener("click", async () => {
  if (!state.activeDossier) return;
  const dossier = state.activeDossier;
  const activity = startActivity("Briefing card", dossier.demo_mode ? "sample" : "live");
  activity.log(dossier.demo_mode ? "Preview" : "Render", "Preparing briefing card");
  els.btnRenderCard.disabled = true;
  els.btnRenderLabel.textContent = "Rendering…";
  try {
    const rendered = await apiFetch(
      `./api/dossiers/${encodeURIComponent(state.activeDossier.id)}/render`,
      {
        method: "POST",
        body: JSON.stringify({ mode: "screenshot", theme: getRenderedTheme() }),
      }
    );
    const ready = Boolean(rendered.artifact_url);
    activity.end(ready ? "Card ready" : "Card unavailable", ready ? "success" : "warning");
    if (state.activeDossier !== dossier) return;
    state.activeDossier.renders = [rendered, ...(state.activeDossier.renders || [])];
    renderBriefingStrip(state.activeDossier);
    toast(ready ? "Briefing card ready" : "No card available");
  } catch (err) {
    activity.end("Card failed", "error");
    toast(`Render failed: ${err.message}`);
  } finally {
    els.btnRenderCard.disabled = false;
    els.btnRenderLabel.textContent = "Briefing card";
  }
});

els.btnDelete.addEventListener("click", async () => {
  if (!state.activeDossier) return;
  const id = state.activeDossier.id;
  if (!await B3UI.confirm({
    title: "Delete this report?",
    description: "The report and its saved sources will be removed from this workspace.",
    confirmLabel: "Delete report",
    cancelLabel: "Cancel",
    destructive: true,
  })) return;
  try {
    await apiFetch(`./api/dossiers/${encodeURIComponent(id)}`, { method: "DELETE" });
    toast("Report deleted");
    if (state.activeId === id) showComposer();
    await loadDossiers();
  } catch (err) {
    toast(`Delete failed: ${err.message}`);
  }
});

// Keyboard shortcuts (/ focus search, n new research, Escape close menus/mobile sidebar)
document.addEventListener("keydown", (e) => {
  if (e.defaultPrevented || e.target.closest?.('[role="alertdialog"], [role="listbox"], [role="combobox"]')) return;
  const tag = (e.target && e.target.tagName) || "";
  const typing = tag === "INPUT" || tag === "TEXTAREA" || e.target.isContentEditable;
  if (e.key === "Escape") {
    closeMobileSidebar();
    closeExportMenu();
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

// Boot: open hash-linked dossier if valid, else latest completed dossier
async function boot() {
  applyTheme(safeStorageGet("b3dr-color-scheme"));
  syncPrimaryCta(false);
  void loadConfig();
  const dossiers = await loadDossiers();
  const hashMatch = window.location.hash.match(/^#dossier=([^&]+)/);
  const hashId = hashMatch ? decodeURIComponent(hashMatch[1]) : null;
  if (hashId && dossiers.some((d) => d.id === hashId)) {
    await openDossier(hashId, { attachStream: true });
    return;
  }
  const latestCompleted = dossiers.find((d) => d.id === safeStorageGet("b3dr-last") && d.status === "completed");
  if (latestCompleted && !state.activeId) {
    await openDossier(latestCompleted.id, { attachStream: false });
  }
}

void boot();

// B3IQ activity. Keep only this page's events. Callers supply public summaries,
// never request bodies, raw tool output, credentials, trace IDs or source code.
(() => {
  "use strict";
  const roots = new WeakMap();
  const paths = {
    pulse: "M2 12h5l3-8 4 16 3-8h5", down: "m6 9 6 6 6-6", up: "m6 15 6-6 6 6",
    close:"m6 6 12 12M6 18 18 6", log:"m4 6 6 6-6 6m9 0h7",
    box:"m12 2 9 5v10l-9 5-9-5V7zM3 7l9 5 9-5M12 12v10",
    spark:"M10 3 8 10l-6 2 6 2 2 7 2-7 6-2-6-2zM19 2v6m-3-3h6",
    fork:"M6 4v16M6 14c6 0 12-1 12-10M4 4h4m8 0h4M4 20h4",
    check:"m5 12 4 4L19 6", warn:"M12 4 2 21h20zM12 10v4m0 3v.5",
    web:"M3 4h18v16H3zM3 9h18m-14-2h.2m3 0h.2",
    file:"M5 3h10l4 4v14H5zM14 3v6h5M8 13h8m-8 4h6",
    chart:"M4 3v17h17M8 15v-4m5 4V7m5 8V4",
  };
  function el(tag, cls, label) {
    const n = document.createElement(tag);
    n.className = B3UI.cn(cls);
    if (label !== undefined) n.textContent = label;
    return n;
  }
  function icon(name) {
    const n = document.createElementNS("http://www.w3.org/2000/svg","svg");
    n.setAttribute("viewBox","0 0 24 24");
    n.setAttribute("aria-hidden","true");
    const p = document.createElementNS(n.namespaceURI,"path");
    p.setAttribute("d",paths[name]);
    n.append(p);
    return n;
  }
  function control(label, symbol) {
    const b = el("button","b3-btn b3-btn-raised ba-control");
    b.type = "button";
    b.title = label;
    b.setAttribute("aria-label", label);
    b.append(icon(symbol));
    return b;
  }
  function glyph(name,tone) {
    if (tone === "error" || tone === "warning") return "warn";
    if (tone === "success") return "check";
    if (/fork|harness|agent|branch|wave/i.test(name)) return "fork";
    if (/inference|model|vision|generat/i.test(name)) return "spark";
    if (/sandbox|vm|container/i.test(name)) return "box";
    if (/browser|scrape|render|fetch|http/i.test(name)) return "web";
    if (/file|report|storage|volume|parse|snapshot/i.test(name)) return "file";
    if (/test|eval|check|verify|audit/i.test(name)) return "chart";
    return "log";
  }
  const safe = (s,max=120) => String(s ?? "").replace(/[\u0000-\u001f]/g," ").replace(/(?:Bearer\s+\S+|(?:b3iq_key_|ghp_|github_pat_|sk-)[\w-]+)/gi,"[hidden]").trim().slice(0,max);
  const seconds = t => (t/1000).toFixed(1)+"s";

  function makePanel(target) {
    const docked = !target;
    const root = el("section","ba-root b3-card"+(docked?" ba-dock":" ba-inline"));
    root.setAttribute("aria-label","B3IQ activity");
    const head = el("div","b3-panel-head ba-head");
    const identity = el("div","ba-label");
    const time = el("span","ba-time");
    const toggle = control("Collapse activity","down");
    const dismiss = control("Dismiss activity","close");
    const body = el("div","ba-body");
    const bar = el("div","ba-bar");
    const name = el("strong","ba-title");
    const mode = el("span","ba-mode");
    const list = el("div","ba-list");
    list.setAttribute("role","log");
    list.setAttribute("aria-label","Tool activity");
    list.tabIndex = 0;
    const follow = el("button","ba-follow b3-btn b3-btn-raised","Jump to latest");
    follow.type = "button";
    follow.hidden = true;
    const summary = el("span","ba-summary");
    bar.append(name,mode);
    identity.append(icon("pulse"),el("span","ba-brand","B3IQ"),summary);
    const mapHost = el("span","bm-host");
    head.append(identity,time,mapHost,toggle);
    if (docked) head.append(dismiss);
    body.append(bar,list,follow);
    root.append(head,body);
    (target || document.body).append(root);
    let userOpen = false, pinned = true, queued = false, closeTimer;
    let selected;
    const renderMap = B3UI.attachMap(mapHost, () => { userOpen = true; });
    let pendingMap = false;
    function refreshMap() {
      if (pendingMap) return;
      pendingMap = true;
      queueMicrotask(() => { pendingMap = false; renderMap(selected); });
    }
    const recent = [];
    function scroll() {
      if (queued) return;
      queued = true;
      requestAnimationFrame(() => {
        queued = false;
        if (pinned) list.scrollTop = list.scrollHeight;
      });
    }
    function expand(open) {
      body.hidden = !open;
      root.classList.toggle("ba-folded",!open);
      toggle.setAttribute("aria-expanded",String(open));
      toggle.title = (open ? "Collapse" : "Expand")+" activity";
      toggle.setAttribute("aria-label",toggle.title);
      toggle.replaceChildren(icon(open ? "down" : "up"));
      if (open) scroll();
    }
    const flip = () => { userOpen = body.hidden; expand(body.hidden); };
    // Expanding replaces the SVG. Keep the detached icon's click from
    // reaching the header and toggling the panel a second time.
    toggle.onclick = event => { event.stopPropagation(); flip(); };
    head.onclick = e => { if (!e.target.closest("button")) flip(); };
    dismiss.onclick = () => { root.hidden = true; };
    root.addEventListener("keydown", e => {
      if (e.key === "Escape" && !body.hidden) { expand(false); toggle.focus(); }
    });
    let lastTop = 0;
    list.onscroll = () => {
      const atEnd = list.scrollTop + list.clientHeight >= list.scrollHeight - 12;
      if (atEnd) pinned = true;
      else if (list.scrollTop < lastTop - 1 && !queued) pinned = false;
      lastTop = list.scrollTop;
      follow.hidden = pinned;
    };
    follow.onclick = () => { pinned = true; follow.hidden = true; scroll(); list.focus({preventScroll:true}); };
    const field = el("b3-select","ba-picker");
    field.setAttribute("aria-label","Activity run");
    bar.prepend(field);
    B3UI.mount(bar);
    const picker = bar.querySelector(".ba-picker");
    function refreshPicker() {
      const options = recent.map((v,i) => ({
        label: v.title+" · #"+v.number+(v.done?"":" · Running"), value: String(i),
      }));
      B3UI.setOptions(picker, options, String(recent.indexOf(selected)));
    }
    function display(r, reset = false) {
      selected = r;
      refreshMap();
      lastTop = 0;
      clearTimeout(closeTimer);
      pinned = true;
      follow.hidden = true;
      if (reset) { root.hidden = false; userOpen = false; expand(true); }
      refreshPicker();
      picker.hidden = recent.length < 2;
      name.hidden = !picker.hidden;
      name.textContent = r.title;
      name.title = r.title;
      mode.textContent = r.mode === "live" ? (r.done?"Run log":"Live") : r.mode === "sample"?"Sample":"Simulation";
      root.dataset.mode = r.mode;
      root.dataset.status = r.done ? r.tone : "active";
      time.textContent = seconds(r.elapsed());
      summary.textContent = r.done ? r.summary : "Activity";
      list.replaceChildren(...r.rows);
      scroll();
    }
    picker.onchange = () => {userOpen = true; display(recent[Number(picker.value)]);};
    let number = 0;
    function start(options) {
      const then = performance.now();
      const r = {
        number:++number, title:safe(options.title || "Run",80), mode: options.mode || "live", rows:[], events:[], agents:[],
        elapsed:()=> (r.until ?? performance.now()) - then,
      };
      recent.unshift(r);
      if (recent.length > 10) {
        const oldest = recent.pop();
        oldest.agents.length = 0;
      }
      display(r,true);
      const ticker = setInterval(() => {
        if (selected === r && !root.hidden) time.textContent = seconds(r.elapsed());
      }, 200);
      function log(tool, message, {detail = "", tone = "info"} = {}) {
        if (r.done) return;
        const details = safe(detail,480);
        const row = el(details ? "details" : "div","ba-row");
        row.dataset.tone = tone;
        const line = el(details ? "summary" : "div","ba-line");
        const title = safe(tool,35);
        line.append(icon(glyph(title,tone)),el("span","ba-tool",title),el("span","ba-text",safe(message,185)),el("span","ba-stamp",seconds(r.elapsed())));
        row.append(line);
        if (details) {
          row.append(el("div","ba-detail",details));
          row.ontoggle = () => {if(row.open){userOpen=true;pinned=false;follow.hidden=false;}};
        }
        r.events.push({tool:title, message:safe(message,185), detail:details, at:r.elapsed(), tone});
        if (r.events.length>160) r.events.shift();
        r.rows.push(row);
        if (r.rows.length>160) r.rows.shift().remove();
        if (selected !== r) return;
        refreshMap();
        list.append(row);
        scroll();
      }
      function end(label, {tone="success"}={}) {
        if (r.done) return;
        clearInterval(ticker);
        r.until = performance.now();
        r.tone = tone;
        r.summary = safe(label || "Finished",90);
        log("Result",r.summary,{tone});
        r.done = true;
        if (selected !== r) {
          refreshPicker();
          return;
        }
        const keep = pinned;
        const pos = list.scrollTop;
        display(r);
        if (!keep) { pinned=false;list.scrollTop=pos;follow.hidden=false; }
        if (docked && tone==="success") closeTimer = setTimeout(() => {
          if (userOpen || !pinned || root.contains(document.activeElement) || matchMedia("(hover:hover)").matches && root.matches(":hover")) return;
          const active = recent.find(v=>!v.done);
          if (active) display(active);
          else expand(false);
        }, 2600);
      }
      // Only explicit, measured values enter the map. Never infer dollars
      // or VM lifetimes from the time between browser events.
      function snapshot(data = {}) {
        if (Array.isArray(data.agents)) {
          r.agents = data.agents.slice(0,64).map((a,i) => ({
            key:safe(a.key ?? i,100), label:safe(a.label,100) || "Agent "+(i+1),
            group:safe(a.group,100), status:safe(a.status,40) || "queued",
            detail:safe(a.detail,480), ms:Number.isFinite(a.ms) && a.ms>=0 ? a.ms : undefined,
            inspect:typeof a.inspect==="function" ? a.inspect : undefined,
          }));
        }
        for (const metric of ["vms","released","costUsd"]) {
          if (Number.isFinite(data[metric]) && data[metric]>=0) r[metric] = data[metric];
        }
        if (selected===r) refreshMap();
      }
      return {log,end,snapshot,show:()=>{display(r);root.hidden=false;userOpen=true;expand(true);}};
    }
    return {start};
  }
  window.B3Activity = {
    start(options = {}) {
      const target = options.target || null;
      const key = target || document;
      if (!roots.has(key)) roots.set(key,makePanel(target));
      return roots.get(key).start(options);
    }
  };
})();

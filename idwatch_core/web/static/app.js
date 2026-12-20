// idwatch web GUI — frontend logic
const BASE = "";

async function json(path, opts = {}) {
  const res = await fetch(`${BASE}${path}`, {
    headers: opts.body ? { "Content-Type": "application/json" } : {},
    ...opts,
  });
  if (!res.ok) {
    const txt = await res.text().catch(() => "");
    throw new Error(txt || res.status);
  }
  return res.json();
}

function $(sel) { return document.querySelector(sel); }
function $$(sel) { return document.querySelectorAll(sel); }

function escapeHtml(unsafe) {
  if (unsafe == null) return "";
  return String(unsafe)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#039;");
}

function renderTable(tbodyId, rows, rowRenderer) {
  const tbody = $(`#${tbodyId}`);
  if (!tbody) return;
  tbody.innerHTML = "";
  if (!rows || rows.length === 0) {
    const tr = document.createElement("tr");
    const td = document.createElement("td");
    td.colSpan = 99;
    td.className = "empty";
    td.textContent = "Data tidak tersedia.";
    tr.appendChild(td);
    tbody.appendChild(tr);
    return;
  }
  rows.forEach((row, i) => {
    const tr = rowRenderer(row, i);
    tbody.appendChild(tr);
  });
}

function setStat(id, value) {
  const el = $(id);
  if (el) el.textContent = value;
}

// ---------- Endpoints ----------
async function loadEndpoints() {
  let rows = [];
  try {
    rows = await json("/api/endpoints");
  } catch (e) {
    console.error(e);
  }

  const statusFilter = $("#filter-status").value;
  const textFilter = $("#filter-endpoints").value.toLowerCase();

  let filtered = rows.filter((r) => {
    if (statusFilter !== "all" && r.status !== statusFilter) return false;
    const haystack = [
      r.method, r.template, r.matched_seed, ...r.body_keys, ...r.query_keys,
      ...r.tags, r.source,
    ].join(" ").toLowerCase();
    return haystack.includes(textFilter);
  });

  // Sort: unchecked (TODO) first, then by method/template
  filtered.sort((a, b) => {
    const pa = a.status !== "TODO" ? 1 : 0;
    const pb = b.status !== "TODO" ? 1 : 0;
    if (pa !== pb) return pa - pb;
    return (a.method + a.template).localeCompare(b.method + b.template);
  });

  const hasUnchecked = filtered.some((r) => r.status === "TODO");
  let dividerAdded = false;

  renderTable("table-endpoints", filtered, (row, idx) => {
    const tr = document.createElement("tr");

    if (row.status !== "TODO" && !dividerAdded && hasUnchecked) {
      const dtr = document.createElement("tr");
      const dtd = document.createElement("td");
      dtd.colSpan = 11;
      dtd.className = "divider-row";
      dtd.textContent = "SUDAH DI-CHECK";
      dtr.appendChild(dtd);
      document.querySelector("#table-endpoints tbody").appendChild(dtr);
      dividerAdded = true;
    }

    const num = document.createElement("td");
    num.className = "mono";
    num.textContent = idx + 1;
    tr.appendChild(num);

    const method = document.createElement("td");
    method.className = "mono";
    method.textContent = row.method;
    tr.appendChild(method);

    const template = document.createElement("td");
    template.className = "mono";
    template.textContent = row.template;
    tr.appendChild(template);

    const profile = document.createElement("td");
    profile.textContent = escapeHtml(row.matched_seed || "");
    tr.appendChild(profile);

    const base = document.createElement("td");
    base.className = "mono";
    base.textContent = row.http_status || "";
    tr.appendChild(base);

    const atk = document.createElement("td");
    atk.className = "mono";
    atk.textContent = "";
    tr.appendChild(atk);

    const check = document.createElement("td");
    const cb = document.createElement("span");
    cb.className = `check-cell ${row.status === "TODO" ? "unchecked" : "checked"}`;
    cb.textContent = row.status === "TODO" ? "\u2610" : "\u2713";
    cb.title = row.status === "TODO" ? "Tandai sudah dicek" : "Hapus tanda dicek";
    cb.onclick = async () => {
      try {
        await json(`/api/findings/check`, {
          method: "POST",
          body: JSON.stringify({ key: row.key }),
        });
        loadEndpoints();
        loadCompare();
      } catch (e) {
        alert("Gagal toggle check: " + e.message);
      }
    };
    check.appendChild(cb);
    tr.appendChild(check);

    const body = document.createElement("td");
    body.className = "mono";
    body.textContent = row.body_template ? "\u2026" : "";
    tr.appendChild(body);

    const tags = document.createElement("td");
    tags.innerHTML = row.tags.map((t) => {
      const cls = t === "BOLA-candidate" ? "badge bola" : "badge";
      return `<span class="${cls}">${escapeHtml(t)}</span>`;
    }).join("");
    tr.appendChild(tags);

    const hits = document.createElement("td");
    hits.className = "mono";
    hits.textContent = row.hits;
    tr.appendChild(hits);

    const url = document.createElement("td");
    url.className = "mono";
    url.title = row.example_url || "";
    url.textContent = row.example_url ? row.example_url.length > 40 ? row.example_url.slice(0, 40) + "\u2026" : row.example_url : "";
    tr.appendChild(url);

    return tr;
  });

  setStat("#stat-matched", rows.length);
}

$("#filter-endpoints").addEventListener("input", loadEndpoints);
$("#filter-status").addEventListener("change", loadEndpoints);

// ---------- Compare ----------
async function loadCompare() {
  let rows = [];
  try {
    rows = await json("/api/findings");
  } catch (e) {
    console.error(e);
  }

  const textFilter = $("#filter-compare").value.toLowerCase();
  const filtered = rows.filter((r) => {
    const haystack = [
      r.method, r.template, r.profile, r.url, r.seed,
    ].join(" ").toLowerCase();
    return haystack.includes(textFilter);
  });

  // Sort: unchecked first, then checked
  filtered.sort((a, b) => (a.checked === b.checked ? 0 : a.checked ? 1 : -1));

  const hasUnchecked = filtered.some((r) => !r.checked);
  let dividerAdded = false;

  const tbody = $("#table-compare tbody");
  tbody.innerHTML = "";
  let currentItem = null;

  filtered.forEach((row, idx) => {
    if (!row.checked && !dividerAdded && hasUnchecked === false) {
      // no divider needed if all unchecked
    }
    if (row.checked && !dividerAdded && hasUnchecked) {
      const dtr = document.createElement("tr");
      const dtd = document.createElement("td");
      dtd.colSpan = 8;
      dtd.className = "divider-row";
      dtd.textContent = "SUDAH DI-CHECK";
      dtr.appendChild(dtd);
      tbody.appendChild(dtr);
      dividerAdded = true;
    }

    const tr = document.createElement("tr");
    tr.style.cursor = "pointer";
    tr.onclick = () => {
      currentItem = row;
      showCompareDetail(row);
      $$("#table-compare tbody tr").forEach((r) => r.classList.remove("active"));
      tr.classList.add("active");
    };

    const num = document.createElement("td");
    num.className = "mono";
    num.textContent = idx + 1;
    tr.appendChild(num);

    const method = document.createElement("td");
    method.className = "mono";
    method.textContent = row.method;
    tr.appendChild(method);

    const template = document.createElement("td");
    template.className = "mono";
    template.textContent = row.template;
    tr.appendChild(template);

    const profile = document.createElement("td");
    profile.textContent = escapeHtml(row.profile || "");
    tr.appendChild(profile);

    const base = document.createElement("td");
    base.className = "mono";
    base.textContent = row.baseline_http_status || "";
    tr.appendChild(base);

    const atk = document.createElement("td");
    atk.className = "mono";
    atk.textContent = row.attacker_http_status || "";
    tr.appendChild(atk);

    const check = document.createElement("td");
    const cb = document.createElement("span");
    cb.className = `check-cell ${row.checked ? "checked" : "unchecked"}`;
    cb.textContent = row.checked ? "\u2713" : "\u2610";
    cb.title = row.checked ? "Hapus tanda dicek" : "Tandai sudah dicek";
    cb.onclick = async (e) => {
      e.stopPropagation();
      try {
        await json(`/api/findings/check`, {
          method: "POST",
          body: JSON.stringify({ key: row.key }),
        });
        loadCompare();
        loadEndpoints();
      } catch (e) {
        alert("Gagal toggle check: " + e.message);
      }
    };
    check.appendChild(cb);
    tr.appendChild(check);

    const body = document.createElement("td");
    body.className = "mono";
    body.textContent = row.body_comparison ? (row.body_comparison.equal ? "same" : "diff") : "\u2014";
    tr.appendChild(body);

    tbody.appendChild(tr);

    if (idx === 0) {
      tr.classList.add("active");
      currentItem = row;
      showCompareDetail(row);
    }
  });

  setStat("#stat-unchecked", filtered.filter((r) => !r.checked).length);
}

function showCompareDetail(item) {
  const baseline = $("#pane-baseline");
  const attacker = $("#pane-attacker");
  const diff = $("#pane-diff");

  baseline.textContent = JSON.stringify(
    {
      headers: item.baseline_request_headers,
      body: item.baseline_request_body,
      resp_body: item.baseline_resp_body,
      status: item.baseline_http_status,
    },
    null,
    2
  );

  attacker.textContent = JSON.stringify(
    {
      headers: item.attacker_request_headers,
      body: item.attacker_request_body,
      resp_body: item.attacker_resp_body,
      status: item.attacker_http_status,
      replaced_headers: item.replaced_header_names,
    },
    null,
    2
  );

  if (item.body_comparison) {
    diff.textContent = JSON.stringify(item.body_comparison, null, 2);
  } else {
    diff.textContent = "Body comparison tidak tersedia.";
  }
}

$("#filter-compare").addEventListener("input", loadCompare);

// ---------- Coverage ----------
async function loadCoverage() {
  let rows = [];
  try {
    rows = await json("/api/coverage");
  } catch (e) {
    console.error(e);
  }

  renderTable("table-coverage", rows, (row) => {
    const tr = document.createElement("tr");
    row.endpoints.forEach((ep) => {
      const t = document.createElement("tr");
      const seed = document.createElement("td");
      seed.textContent = row.seed;
      seed.className = "mono";
      t.appendChild(seed);
      const method = document.createElement("td");
      method.className = "mono";
      method.textContent = ep.method;
      t.appendChild(method);
      const template = document.createElement("td");
      template.className = "mono";
      template.textContent = ep.template;
      t.appendChild(template);
      const hits = document.createElement("td");
      hits.className = "mono";
      hits.textContent = ep.hits;
      t.appendChild(hits);
      document.querySelector("#table-coverage tbody").appendChild(t);
    });
    return tr;
  });
}

// ---------- Events ----------
async function loadEvents() {
  let rows = [];
  try {
    rows = await json("/api/events");
  } catch (e) {
    console.error(e);
  }

  renderTable("table-events", rows, (row) => {
    const tr = document.createElement("tr");
    const time = document.createElement("td");
    time.className = "mono";
    time.textContent = row.timestamp || "";
    tr.appendChild(time);

    const method = document.createElement("td");
    method.className = "mono";
    method.textContent = row.method || "";
    tr.appendChild(method);

    const template = document.createElement("td");
    template.className = "mono";
    template.textContent = row.template || "";
    tr.appendChild(template);

    const status = document.createElement("td");
    status.className = "mono";
    status.textContent = row.http_status || "";
    tr.appendChild(status);

    const seed = document.createElement("td");
    seed.className = "mono";
    seed.textContent = row.seed || "";
    tr.appendChild(seed);

    const tags = document.createElement("td");
    tags.textContent = row.tags || "";
    tr.appendChild(tags);

    return tr;
  });
}

// ---------- Scope ----------
async function loadScope() {
  let data = { scope: [] };
  try {
    data = await json("/api/scope");
  } catch (e) {
    console.error(e);
  }

  renderTable("table-scope", data.scope, (val) => {
    const tr = document.createElement("tr");
    const td = document.createElement("td");
    td.className = "mono";
    td.textContent = val;
    tr.appendChild(td);
    const td2 = document.createElement("td");
    const btn = document.createElement("button");
    btn.className = "btn";
    btn.textContent = "Hapus";
    btn.onclick = async () => {
      try {
        await json(`/api/scope?value=${encodeURIComponent(val)}`, {
          method: "DELETE",
        });
        loadScope();
      } catch (e) {
        alert("Gagal hapus scope: " + e.message);
      }
    };
    td2.appendChild(btn);
    tr.appendChild(td2);
    return tr;
  });
}

$("#scope-add").addEventListener("click", async () => {
  const input = $("#scope-input");
  const val = input.value.trim();
  if (!val) return;
  try {
    await json(`/api/scope?value=${encodeURIComponent(val)}`, {
      method: "POST",
    });
    input.value = "";
    loadScope();
  } catch (e) {
    alert("Gagal tambah scope: " + e.message);
  }
});

// ---------- Seeds ----------
async function loadSeeds() {
  let data = { seeds: [] };
  try {
    data = await json("/api/seeds");
  } catch (e) {
    console.error(e);
  }

  renderTable("table-seeds", data.seeds, (val) => {
    const tr = document.createElement("tr");
    const td = document.createElement("td");
    td.className = "mono";
    td.textContent = val;
    tr.appendChild(td);
    return tr;
  });
}

$("#seed-add").addEventListener("click", async () => {
  const input = $("#seed-input");
  const val = input.value.trim();
  if (!val) return;
  try {
    await json(`/api/seeds?raw=${encodeURIComponent(val)}`, {
      method: "POST",
    });
    input.value = "";
    loadSeeds();
  } catch (e) {
    alert("Gagal tambah seed: " + e.message);
  }
});

// ---------- Tab navigation ----------
const navItems = $$(".nav-item");
const panels = $$(".panel");

function showTab(tabId) {
  navItems.forEach((item) => {
    item.classList.toggle("active", item.dataset.tab === tabId);
  });
  panels.forEach((panel) => {
    panel.classList.toggle("hidden", panel.id !== `tab-${tabId}`);
  });

  if (tabId === "endpoints") loadEndpoints();
  if (tabId === "compare") loadCompare();
  if (tabId === "coverage") loadCoverage();
  if (tabId === "events") loadEvents();
  if (tabId === "scope") loadScope();
  if (tabId === "seeds") loadSeeds();

  $("#page-title").textContent =
    tabId === "endpoints" ? "Endpoints"
    : tabId === "compare" ? "Compare"
    : tabId === "coverage" ? "Coverage"
    : tabId === "events" ? "Events"
    : tabId === "scope" ? "Scope"
    : "Seeds";
}

navItems.forEach((item) => {
  item.addEventListener("click", (e) => {
    e.preventDefault();
    showTab(item.dataset.tab);
  });
});

// ---------- Init ----------
async function init() {
  try {
    const health = await json("/api/health");
    if (health.status === "ok") {
      setStat("#stat-events", "ok");
    }
  } catch (e) {
    console.error("Health check failed", e);
  }
  showTab("endpoints");
}

init();

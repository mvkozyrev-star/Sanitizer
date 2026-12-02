"use strict";

const $ = (sel) => document.querySelector(sel);
const $$ = (sel) => Array.from(document.querySelectorAll(sel));

const state = {
  projects: [],
  pid: null,
  catalog: [],          // entity catalog [{key,label,group}]
  staged: [],           // [{stage_id, filename, size}]
  perFile: {},          // stage_id -> array of entity keys (absent = project policy)
  perFileModel: {},     // stage_id -> model name (absent = project policy)
  policyDirty: false,
};

const MODEL_LABELS = {
  auto: "Best available (auto)",
  en_core_web_lg: "en_core_web_lg — most accurate (slower)",
  en_core_web_md: "en_core_web_md — balanced",
  en_core_web_sm: "en_core_web_sm — fast (~3-4x)",
};
function modelOptionsHTML(selected, includeDefault) {
  const models = (state.config && state.config.models) || [];
  let opts = includeDefault
    ? [`<option value="">Project default</option>`]
    : [`<option value="auto" ${selected === "auto" || !selected ? "selected" : ""}>${MODEL_LABELS.auto}</option>`];
  for (const m of models) {
    opts.push(`<option value="${esc(m)}" ${selected === m ? "selected" : ""}>${esc(MODEL_LABELS[m] || m)}</option>`);
  }
  return opts.join("");
}

function toast(msg, ms = 2600) {
  const t = $("#toast");
  t.textContent = msg;
  t.hidden = false;
  clearTimeout(t._timer);
  t._timer = setTimeout(() => (t.hidden = true), ms);
}
function esc(s) {
  return (s || "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}
function proj() { return state.projects.find((p) => p.id === state.pid); }
function selectedMode() {
  const el = document.querySelector('input[name="mode"]:checked');
  return el ? el.value : "reversible";
}
async function jfetch(url, opts) {
  const r = await fetch(url, opts);
  if (!r.ok) {
    let msg = r.statusText;
    try { msg = (await r.json()).detail || msg; } catch (e) {}
    throw new Error(msg);
  }
  return r.json();
}

/* ---- tabs ---- */
$$(".tab").forEach((btn) => {
  btn.addEventListener("click", () => {
    if (!btn.dataset.tab) return;   // e.g. the Connect AI dropdown trigger
    $$(".tab").forEach((b) => b.classList.remove("active"));
    $$(".panel").forEach((p) => p.classList.remove("active"));
    btn.classList.add("active");
    $("#tab-" + btn.dataset.tab).classList.add("active");
    if (btn.dataset.tab === "library") loadLibrary();
    if (btn.dataset.tab === "policy") renderPolicy();
    if (btn.dataset.tab === "connect") fillConnect();
    if (btn.dataset.tab === "settings") fillSettings();
    if (btn.dataset.tab === "search") loadSemStatus();
  });
});
function switchTab(name) {
  const b = document.querySelector(`.tab[data-tab="${name}"]`);
  if (b) b.click();
}
/* lightweight "learn more" foldouts (data-toggle="elementId") */
document.addEventListener("click", (e) => {
  const t = e.target.closest("[data-toggle]");
  if (!t) return;
  const el = document.getElementById(t.dataset.toggle);
  if (el) el.hidden = !el.hidden;
});

/* ===== Connect AI: copy a prompt + folder path for ANY assistant ===== */
async function copyText(t) {
  try { await navigator.clipboard.writeText(t); return true; }
  catch (e) {
    try {
      const ta = document.createElement("textarea");
      ta.value = t; ta.style.position = "fixed"; ta.style.opacity = "0";
      document.body.appendChild(ta); ta.select();
      document.execCommand("copy"); ta.remove(); return true;
    } catch (_) { return false; }
  }
}

function connectPromptText() {
  const p = proj();
  const path = p ? p.data_dir : "<project folder>";
  return (
    "I have a folder of sanitized project documents on my computer — all sensitive "
    + "information has already been removed, so it is safe for you to read. The folder is:\n\n"
    + path + "\n\n"
    + "Please start by opening CONNECT.md in that folder: it explains how the documents "
    + "are organized (a MANIFEST.md inventory, sanitized Markdown files in a sanitized\\ "
    + "subfolder, and a SQLite full-text index you can query) and how to search and cite "
    + "them. Then help me with: "
  );
}

function fillConnect() {
  const p = proj();
  const pr = $("#connectPrompt");
  const pa = $("#connectPath");
  if (pr) pr.value = connectPromptText();
  if (pa) pa.value = p ? p.data_dir : "";
  const note = $("#copyPromptNote");
  if (note) note.textContent = "";
}

const _copyPromptBtn = $("#copyPromptBtn");
if (_copyPromptBtn) _copyPromptBtn.addEventListener("click", async () => {
  const ok = await copyText($("#connectPrompt").value);
  const note = $("#copyPromptNote");
  if (note) note.textContent = ok ? "Copied — paste it into your assistant." : "Select the text and press Ctrl+C.";
  if (ok) toast("Prompt copied — paste it into your AI assistant.");
});
const _copyPathBtn = $("#copyPathBtn");
if (_copyPathBtn) _copyPathBtn.addEventListener("click", async () => {
  const ok = await copyText($("#connectPath").value);
  if (ok) toast("Folder path copied.");
});
const _openFolderBtn = $("#openFolderBtn");
if (_openFolderBtn) _openFolderBtn.addEventListener("click", async () => {
  if (!state.pid) { toast("Create or select a project first."); return; }
  try {
    await jfetch(`/api/projects/${state.pid}/open-folder`, { method: "POST" });
  } catch (e) { toast("Couldn't open the folder: " + e.message); }
});
// Open folder from the Sanitized tab
const _openFolderLibBtn = $("#openFolderLibBtn");
if (_openFolderLibBtn) _openFolderLibBtn.addEventListener("click", async () => {
  if (!state.pid) { toast("Create or select a project first."); return; }
  try {
    await jfetch(`/api/projects/${state.pid}/open-folder`, { method: "POST" });
  } catch (e) { toast("Couldn't open the folder: " + e.message); }
});

/* ===== appearance / theme (client-side; instant, no flash) ===== */
function applyTheme(t) {
  try {
    if (t === "light" || t === "dark")
      document.documentElement.setAttribute("data-theme", t);
    else
      document.documentElement.removeAttribute("data-theme");
    localStorage.setItem("sanitizer-theme", t || "system");
  } catch (e) { /* storage may be unavailable */ }
  tellShellTheme(t);
}
// The desktop window's title bar is drawn by Windows, outside this page —
// tell the shell which theme is in use so it can match.
function tellShellTheme(t) {
  try {
    if (window.chrome && window.chrome.webview)
      window.chrome.webview.postMessage("theme:" + (t === "light" || t === "dark" ? t : "system"));
  } catch (e) { /* plain browser: no shell */ }
}
function currentTheme() {
  try { return localStorage.getItem("sanitizer-theme") || "system"; }
  catch (e) { return "system"; }
}
tellShellTheme(currentTheme());
document.addEventListener("change", (e) => {
  if (e.target && e.target.name === "theme") applyTheme(e.target.value);
});

/* ===== settings (default folder + default policy) ===== */
async function fillSettings() {
  const t = currentTheme();
  const tr = document.querySelector(`input[name="theme"][value="${t}"]`);
  if (tr) tr.checked = true;
  let s;
  try { s = await jfetch("/api/settings"); } catch (e) { return; }
  state.settings = s;
  $("#setDataRoot").value = s.default_data_root || "";
  const um = document.querySelector(`input[name="updmode"][value="${s.update_mode || "notify"}"]`);
  if (um) um.checked = true;
  const pol = s.default_policy || {};
  $("#setPolicyGrid").innerHTML = entityGridHTML(new Set(pol.entities || []), "set");
  resetPreset("#setPreset", "#setPresetDesc");
  const m = document.querySelector(`input[name="setmode"][value="${pol.default_mode || "reversible"}"]`);
  if (m) m.checked = true;
  $("#setOcr").checked = !!pol.ocr_images;
  $("#setPreserve").checked = pol.preserve_engineering !== false;
  $("#setAnon").checked = !!pol.anonymize_filenames;
  $("#setScrub").checked = !!pol.redact_images;
  $("#setTerms").value = (pol.custom_terms || []).join("\n");
  $("#setIgnore").value = (pol.ignore_terms || []).join("\n");
  if ($("#setOcrEngine")) $("#setOcrEngine").value = s.ocr_engine || "auto";
  if ($("#setOcrPre")) $("#setOcrPre").checked = s.ocr_preprocess !== false;
}


function collectDefaultPolicy() {
  const base = (state.settings && state.settings.default_policy) || {};
  const entities = $$("#setPolicyGrid input[data-ent]")
    .filter((el) => el.checked).map((el) => el.dataset.ent);
  const modeEl = document.querySelector('input[name="setmode"]:checked');
  return Object.assign({}, base, {
    entities,
    default_mode: modeEl ? modeEl.value : "reversible",
    ocr_images: $("#setOcr").checked,
    preserve_engineering: $("#setPreserve").checked,
    anonymize_filenames: $("#setAnon").checked,
    redact_images: $("#setScrub").checked,
    custom_terms: $("#setTerms").value.split("\n").map((x) => x.trim()).filter((x) => x.length >= 2),
    ignore_terms: $("#setIgnore").value.split("\n").map((x) => x.trim()).filter((x) => x.length >= 2),
  });
}

async function putSettings(body, noteId, msg) {
  try {
    await jfetch("/api/settings", {
      method: "PUT", headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
    state.settings = await jfetch("/api/settings");
    if (noteId) { const n = $(noteId); if (n) n.textContent = "Saved."; }
    if (msg) toast(msg);
    return true;
  } catch (e) { toast("Save failed: " + e.message); return false; }
}

const _saveDataRootBtn = $("#saveDataRootBtn");
if (_saveDataRootBtn) _saveDataRootBtn.addEventListener("click", () =>
  putSettings({ default_data_root: $("#setDataRoot").value.trim() }, "#setDataRootNote", "Default folder saved."));

const _saveOcrBtn = $("#saveOcrBtn");
if (_saveOcrBtn) _saveOcrBtn.addEventListener("click", () =>
  putSettings({ ocr_engine: $("#setOcrEngine").value, ocr_preprocess: $("#setOcrPre").checked }, "#ocrNote", "OCR settings saved."));
const _resetDataRootBtn = $("#resetDataRootBtn");
if (_resetDataRootBtn) _resetDataRootBtn.addEventListener("click", async () => {
  if (await putSettings({ default_data_root: "" }, "#setDataRootNote", "Reset to the default location."))
    $("#setDataRoot").value = (state.settings && state.settings.default_data_root) || "";
});
const _setDataRootBrowse = $("#setDataRootBrowse");
if (_setDataRootBrowse) _setDataRootBrowse.addEventListener("click", async () => {
  try {
    const r = await jfetch("/api/pick-folder", { method: "POST" });
    if (r.path) $("#setDataRoot").value = r.path.replace(/\//g, "\\");
  } catch (e) { toast("Folder picker unavailable — type the path. (" + e.message + ")"); }
});
const _saveDefaultPolicyBtn = $("#saveDefaultPolicyBtn");
if (_saveDefaultPolicyBtn) _saveDefaultPolicyBtn.addEventListener("click", () =>
  putSettings({ default_policy: collectDefaultPolicy() }, "#setPolicyNote", "Default policy saved — applies to new projects."));

/* ==================== projects ==================== */
async function loadProjects(keepPid) {
  const data = await jfetch("/api/projects");
  state.projects = data.projects || [];
  if (!keepPid || !proj()) {
    state.pid = state.projects.length ? state.projects[0].id : null;
  }
  const sel = $("#projSel");
  sel.innerHTML = state.projects.map((p) =>
    `<option value="${esc(p.id)}" ${p.id === state.pid ? "selected" : ""}>${esc(p.name)}</option>`).join("");
  onProjectChanged();
}

function onProjectChanged() {
  const p = proj();
  $("#projPath").textContent = p ? p.data_dir : "";
  // default mode radio follows project policy
  if (p && p.policy && p.policy.default_mode) {
    const el = document.querySelector(`input[name="mode"][value="${p.policy.default_mode}"]`);
    if (el) el.checked = true;
  }
  state.staged = [];
  state.perFile = {};
  state.perFileModel = {};
  // Clear every per-project list SYNCHRONOUSLY first, so the previous
  // project's files can never linger if an async reload below is slow or
  // errors out (the bug where a new/other project still showed old files).
  const _ing = $("#ingestedList"); if (_ing) _ing.innerHTML = "";
  const _ingW = $("#ingestedWrap"); if (_ingW) _ingW.hidden = true;
  const _stg = $("#stagedList"); if (_stg) _stg.innerHTML = "";
  if (!activePoll) { const _q = $("#ingestQueue"); if (_q) _q.innerHTML = ""; }
  const lib = $("#libraryList");
  if (lib) lib.innerHTML = "";
  $("#docDetail").hidden = true;
  $("#searchResults").innerHTML = "";
  renderStaged();
  loadStaged();          // restore this project's previously staged files
  loadIngested();        // previously ingested files (pruned against disk)
  loadLibrary();         // refresh sanitized-documents list for this project
  loadStats();
  renderPolicy();
  fillConnect();
}

$("#projSel").addEventListener("change", (e) => {
  state.pid = e.target.value;
  onProjectChanged();
});

/* ===== new-project wizard ===== */
let wizStep = 1;
let wizGridBuilt = false;

function wizRender() {
  for (let i = 1; i <= 3; i++) $("#wizStep" + i).hidden = (i !== wizStep);
  $$("#wizDots li").forEach((li) => {
    const n = Number(li.dataset.step);
    li.classList.toggle("on", n === wizStep);
    li.classList.toggle("done", n < wizStep);
  });
  $("#wizBack").hidden = (wizStep === 1);
  $("#wizNext").hidden = (wizStep === 3);
  $("#npCreate").hidden = (wizStep !== 3);
  $("#npErr").textContent = "";
  if (wizStep === 2) buildWizGrid();
}

function wizDefaultPolicy() {
  return (state.settings && state.settings.default_policy) || {};
}
function buildWizGrid() {
  if (wizGridBuilt) return;
  const pol = wizDefaultPolicy();
  const checked = new Set(pol.entities && pol.entities.length
    ? pol.entities : state.catalog.map((e) => e.key));
  $("#wizEntGrid").innerHTML = entityGridHTML(checked, "wiz");
  resetPreset("#wizPreset", "#wizPresetDesc");
  if ($("#wizModel")) $("#wizModel").innerHTML = modelOptionsHTML(pol.spacy_model || "auto", false);
  if ($("#wizOcr")) $("#wizOcr").checked = pol.ocr_images !== false;
  if ($("#wizPreserve")) $("#wizPreserve").checked = pol.preserve_engineering !== false;
  if ($("#wizAnon")) $("#wizAnon").checked = !!pol.anonymize_filenames;
  if ($("#wizScrub")) $("#wizScrub").checked = !!pol.redact_images;
  if ($("#wizTerms")) $("#wizTerms").value = (pol.custom_terms || []).join("\n");
  if ($("#wizIgnore")) $("#wizIgnore").value = (pol.ignore_terms || []).join("\n");
  wizGridBuilt = true;
}

function wizGoto(n) {
  if (n < 1 || n > 3) return;
  if (n > wizStep && wizStep === 1 && !$("#npName").value.trim()) {
    $("#npErr").textContent = "Please give the project a name.";
    $("#npName").focus();
    return;
  }
  wizStep = n;
  wizRender();
}

async function openWizard() {
  wizStep = 1;
  wizGridBuilt = false;
  $("#npName").value = "";
  $("#npPath").value = "";
  $("#npErr").textContent = "";
  // Pull the default policy so the wizard's Policy step starts pre-filled.
  if (!state.settings) { try { state.settings = await jfetch("/api/settings"); } catch (e) { /* use built-ins */ } }
  const custom = document.querySelector('input[name="wizprotect"][value="custom"]');
  if (custom) custom.checked = true;      // Customize is selected by default
  $("#wizCustom").hidden = false;
  buildWizGrid();
  const pol = wizDefaultPolicy();
  const rev = document.querySelector(`input[name="wizmode"][value="${pol.default_mode || "reversible"}"]`);
  if (rev) rev.checked = true;
  wizRender();
  $("#modalBack").hidden = false;
  $("#npName").focus();
}

$("#newProjBtn").addEventListener("click", openWizard);
$("#wizBack").addEventListener("click", () => wizGoto(wizStep - 1));
$("#wizNext").addEventListener("click", () => wizGoto(wizStep + 1));
$("#npCancel").addEventListener("click", () => ($("#modalBack").hidden = true));
$("#npName").addEventListener("keydown", (e) => { if (e.key === "Enter") wizGoto(2); });
document.addEventListener("change", (e) => {
  if (e.target && e.target.name === "wizprotect")
    $("#wizCustom").hidden = (e.target.value !== "custom");
});
/* Native shell bridge: inside the packaged app (WebView2), file/folder
   dialogs are real Windows dialogs owned by the app window. The web
   endpoints (tkinter) remain the fallback for the portable/browser mode. */
const shellHost = (window.chrome && window.chrome.webview) || null;
function shellPick(cmd) {
  return new Promise((resolve, reject) => {
    const timer = setTimeout(() => {
      cleanup(); reject(new Error("no response from app shell"));
    }, 300000);
    function onMsg(e) {
      let d = e.data;
      if (typeof d === "string") { try { d = JSON.parse(d); } catch { return; } }
      if (!d || d.cmd !== cmd) return;
      cleanup(); resolve(d);
    }
    function cleanup() { clearTimeout(timer); shellHost.removeEventListener("message", onMsg); }
    shellHost.addEventListener("message", onMsg);
    shellHost.postMessage(cmd);
  });
}

$("#npBrowse").addEventListener("click", async () => {
  $("#npBrowse").disabled = true;
  $("#npErr").textContent = "";
  try {
    const r = await jfetch("/api/pick-folder", { method: "POST" });
    if (r.path) $("#npPath").value = r.path.replace(/\//g, "\\");
  } catch (e) {
    $("#npErr").textContent = "Folder picker unavailable — please type the path. (" + e.message + ")";
  } finally {
    $("#npBrowse").disabled = false;
  }
});
$("#modalBack").addEventListener("click", (e) => {
  if (e.target === $("#modalBack")) $("#modalBack").hidden = true;
});
document.addEventListener("keydown", (e) => {
  if (e.key === "Escape") {
    $("#modalBack").hidden = true;
    $("#delModalBack").hidden = true;
  }
});
$("#npCreate").addEventListener("click", async () => {
  const name = $("#npName").value.trim();
  if (!name) { wizGoto(1); $("#npErr").textContent = "Please give the project a name."; return; }
  const btn = $("#npCreate");
  btn.disabled = true;
  try {
    const p = await jfetch("/api/projects", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ name, data_dir: $("#npPath").value }),
    });
    // apply the wizard's policy as an override (Customize = full policy for
    // this project; "Use the default policy" = leave the created default as-is)
    const protect = (document.querySelector('input[name="wizprotect"]:checked') || {}).value || "custom";
    const mode = (document.querySelector('input[name="wizmode"]:checked') || {}).value || "reversible";
    const lines = (id) => $(id).value.split("\n").map((s) => s.trim()).filter((s) => s.length >= 2);
    const base = p.policy || {};
    const policy = Object.assign({}, base);
    let changed = false;
    if (protect === "custom") {
      policy.entities = $$("#wizEntGrid input[data-ent]").filter((el) => el.checked).map((el) => el.dataset.ent);
      policy.custom_terms = lines("#wizTerms");
      policy.ignore_terms = lines("#wizIgnore");
      policy.spacy_model = ($("#wizModel").value || "auto");
      policy.ocr_images = $("#wizOcr").checked;
      policy.preserve_engineering = $("#wizPreserve").checked;
      policy.anonymize_filenames = $("#wizAnon").checked;
      policy.redact_images = $("#wizScrub").checked;
      changed = true;
    }
    if (mode !== (base.default_mode || "reversible")) { policy.default_mode = mode; changed = true; }
    if (changed) {
      try {
        const upd = await jfetch(`/api/projects/${p.id}`, {
          method: "PUT", headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ policy }),
        });
        p.policy = upd.policy || policy;
      } catch (e) { /* project still created; policy is editable in the Policy tab */ }
    }
    $("#modalBack").hidden = true;
    state.pid = p.id;
    await loadProjects(true);
    switchTab("ingest");
    toast(`Project "${p.name}" created — add your first documents`);
  } catch (e) {
    wizGoto(1);
    $("#npErr").textContent = String(e.message || e);
  } finally {
    btn.disabled = false;
  }
});

/* ==================== stats / config ==================== */
async function loadStats() {
  if (!state.pid) return;
  try {
    const s = await jfetch(`/api/projects/${state.pid}/stats`);
    $("#stats").innerHTML =
      `<div><b>${s.documents}</b>documents</div>` +
      `<div><b>${s.chunks}</b>chunks</div>`;
  } catch (e) { /* ignore */ }
}

async function loadConfig() {
  try {
    const c = await jfetch("/api/config");
    state.config = c;
    const det = c.analyzer_engine === "presidio" ? "Presidio NLP" : c.analyzer_engine;
    const ocr = c.ocr_engine ? `OCR: ${c.ocr_engine}`
      : "OCR: not available" + ((c.ocr_errors || []).length
          ? ` (${c.ocr_errors.join(" | ")})` : "");
    $("#engineNote").textContent = `Detector: ${det} · ${ocr}`;
    const note = $("#ocrEngineNote");
    if (note) note.textContent = c.ocr_engine
      ? `Engine available: ${c.ocr_engine}.`
      : "No OCR engine detected — this option will be skipped until one is installed.";
    renderEdition(c.edition);
  } catch (e) { /* ignore */ }
}

function renderEdition(edition) {
  const tag = $("#editionTag");
  if (tag) {
    tag.textContent = edition === "Business" ? "(Business)"
      : edition === "Personal" ? "(Personal)" : "(Developer build)";
  }
  const el = $("#editionLine");
  if (!el) return;
  if (edition === "Business") {
    el.innerHTML = `<span class="editionbadge">Sanitizer (Business)</span>` +
      `<span class="muted small"> — licensed for commercial and business use.</span>`;
  } else if (edition === "Personal") {
    el.innerHTML = `<span class="editionbadge">Sanitizer (Personal)</span>` +
      `<span class="muted small"> — free for personal, non-commercial use. ` +
      `Business and commercial use is licensed through the Microsoft Store ` +
      `(<a href="https://apps.microsoft.com/detail/9P70613CV9QX" target="_blank" ` +
      `rel="noopener">Sanitizer Business</a>).</span>`;
  } else {
    el.innerHTML = `<span class="editionbadge">Sanitizer (Developer build)</span>`;
  }
}

async function loadCatalog() {
  const data = await jfetch("/api/entities");
  state.catalog = data.catalog || [];
}

/* ==================== policy tab ==================== */
/* ==================== policy presets ==================== */
// Each preset is a tailored entity set + the engineering-preserve default for a
// kind of work. Picking one just fills the checkboxes; the user can tweak and
// then Save. "*" means every available entity.
const PRESETS = [
  { id: "contracts", name: "Contracts & HR", preserve: false,
    desc: "Agreements, offers, employment files — names, addresses, pay & money, client names, dates.",
    entities: ["URL","PERSON","ID_NUMBER","ORGANIZATION","EMAIL_ADDRESS","PHONE_NUMBER","LOCATION","US_ZIP","US_SSN","US_ITIN","US_DRIVER_LICENSE","US_PASSPORT","DATE_TIME","MONEY","CREDIT_CARD","US_BANK_NUMBER","IBAN_CODE"] },
  { id: "financial", name: "Financial", preserve: false,
    desc: "Invoices, statements, banking — card & account numbers, amounts, SSNs.",
    entities: ["URL","PERSON","ID_NUMBER","EMAIL_ADDRESS","PHONE_NUMBER","US_SSN","US_ITIN","CREDIT_CARD","US_BANK_NUMBER","IBAN_CODE","CRYPTO","MONEY","LOCATION","US_ZIP","DATE_TIME"] },
  { id: "medical", name: "Medical / HIPAA", preserve: false,
    desc: "Clinical & insurance records — identity, dates, license and account numbers.",
    entities: ["URL","PERSON","ID_NUMBER","EMAIL_ADDRESS","PHONE_NUMBER","LOCATION","US_ZIP","US_SSN","US_ITIN","US_DRIVER_LICENSE","US_PASSPORT","MEDICAL_LICENSE","DATE_TIME","US_BANK_NUMBER","CREDIT_CARD","ORGANIZATION"] },
  { id: "engineering", name: "Engineering / Technical (low-PII)", preserve: true,
    desc: "Specs, drawings, manuals — only people & contact info; leaves part numbers, tags and amounts intact.",
    entities: ["PERSON","EMAIL_ADDRESS","PHONE_NUMBER","API_KEY","AWS_ACCESS_KEY","PRIVATE_KEY_BLOCK"] },
  { id: "code", name: "Code & Secrets", preserve: false,
    desc: "Source, configs, logs — keys, tokens, crypto wallets, IPs, URLs, emails.",
    entities: ["API_KEY","AWS_ACCESS_KEY","PRIVATE_KEY_BLOCK","CRYPTO","IP_ADDRESS","EMAIL_ADDRESS","URL","US_BANK_NUMBER","CREDIT_CARD"] },
  { id: "maximum", name: "Maximum (everything)", preserve: false,
    desc: "Redact every supported type. Highest recall, most over-redaction — best for unknown or mixed content.",
    entities: "*" },
];

function presetOptionsHTML() {
  return `<option value="">Custom…</option>`
    + PRESETS.map((p) => `<option value="${p.id}">${esc(p.name)}</option>`).join("");
}

function applyPreset(presetId, gridSel, preserveSel, descSel) {
  const preset = PRESETS.find((p) => p.id === presetId);
  const d = descSel && $(descSel);
  if (d) d.textContent = preset ? preset.desc : "";
  if (!preset) return;
  const wantAll = preset.entities === "*";
  const set = wantAll ? null : new Set(preset.entities);
  $$(gridSel + " input[data-ent]").forEach((cb) => {
    cb.checked = wantAll || set.has(cb.dataset.ent);
  });
  if (preserveSel && $(preserveSel)) $(preserveSel).checked = !!preset.preserve;
}

// Reset a preset dropdown back to "Custom…" (e.g. after loading a saved policy
// that may not match any preset).
function resetPreset(selSel, descSel) {
  if ($(selSel)) $(selSel).value = "";
  if ($(descSel)) $(descSel).textContent = "";
}

(function wirePresets() {
  const setups = [
    ["#policyPreset", "#policyGrid", "#polPreserve", "#policyPresetDesc"],
    ["#setPreset", "#setPolicyGrid", "#setPreserve", "#setPresetDesc"],
    ["#wizPreset", "#wizEntGrid", "#wizPreserve", "#wizPresetDesc"],
  ];
  for (const [sel, grid, pres, desc] of setups) {
    const el = $(sel);
    if (!el) continue;
    el.innerHTML = presetOptionsHTML();
    el.addEventListener("change", () => applyPreset(el.value, grid, pres, desc));
  }
})();

document.addEventListener("change", (e) => {
  const t = e.target;
  if (!t || !t.dataset || !t.dataset.ent) return;
  if (t.closest("#policyGrid")) resetPreset("#policyPreset", "#policyPresetDesc");
  else if (t.closest("#setPolicyGrid")) resetPreset("#setPreset", "#setPresetDesc");
  else if (t.closest("#wizEntGrid")) resetPreset("#wizPreset", "#wizPresetDesc");
});

function entityGridHTML(checkedSet, idPrefix) {
  const groups = {};
  for (const e of state.catalog) (groups[e.group] = groups[e.group] || []).push(e);
  return Object.entries(groups).map(([g, items]) =>
    `<div class="entgroup">
       <div class="entgroup-title">${esc(g)}</div>
       ${items.map((e) =>
      `<label class="entline">
         <input type="checkbox" data-ent="${esc(e.key)}" id="${idPrefix}_${esc(e.key)}"
                ${checkedSet.has(e.key) ? "checked" : ""} />
         <span>${esc(e.label)}</span>
       </label>`).join("")}
     </div>`).join("");
}

function renderPolicy() {
  const p = proj();
  if (!p) return;
  $("#polProjName").textContent = p.name;
  $("#polLocation").textContent = p.data_dir;
  const checked = new Set(p.policy.entities || []);
  $("#policyGrid").innerHTML = entityGridHTML(checked, "pol");
  resetPreset("#policyPreset", "#policyPresetDesc");
  const match = PRESETS.find((ps) => {
    const all = ps.entities === "*" ? state.catalog.map((e) => e.key) : ps.entities;
    return all.length === checked.size && all.every((k) => checked.has(k))
      && !!ps.preserve === (p.policy.preserve_engineering !== false);
  });
  if (match) {
    $("#policyPreset").value = match.id;
    $("#policyPresetDesc").textContent = match.desc;
  }
  $("#polModel").innerHTML = modelOptionsHTML(p.policy.spacy_model || "auto", false);
  $("#polOcr").checked = !!p.policy.ocr_images;
  $("#polPreserve").checked = p.policy.preserve_engineering !== false;
  $("#polAnon").checked = !!p.policy.anonymize_filenames;
  $("#polScrub").checked = !!p.policy.redact_images;
  $("#polTerms").value = (p.policy.custom_terms || []).join("\n");
  $("#polIgnore").value = (p.policy.ignore_terms || []).join("\n");
  const m = document.querySelector(`input[name="polmode"][value="${p.policy.default_mode || "reversible"}"]`);
  if (m) m.checked = true;
}

$("#savePolicyBtn").addEventListener("click", async () => {
  const p = proj();
  if (!p) return;
  const entities = $$("#policyGrid input[data-ent]")
    .filter((el) => el.checked).map((el) => el.dataset.ent);
  const modeEl = document.querySelector('input[name="polmode"]:checked');
  const policy = {
    entities,
    ocr_images: $("#polOcr").checked,
    preserve_engineering: $("#polPreserve").checked,
    anonymize_filenames: $("#polAnon").checked,
    redact_images: $("#polScrub").checked,
    default_mode: modeEl ? modeEl.value : "reversible",
    spacy_model: $("#polModel").value || "auto",
    custom_terms: $("#polTerms").value.split("\n")
      .map((s) => s.trim()).filter((s) => s.length >= 2),
    ignore_terms: $("#polIgnore").value.split("\n")
      .map((s) => s.trim()).filter((s) => s.length >= 2),
  };
  const before = policyKey(p.policy);
  const btn = $("#savePolicyBtn");
  let upd;
  btn.disabled = true;
  try {
    upd = await jfetch(`/api/projects/${p.id}`, {
      method: "PUT", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ policy }),
    });
  } catch (e) {
    toast("Policy was NOT saved: " + e.message, 7000);
    return;
  } finally { btn.disabled = false; }
  // Saved. Nothing below may turn a successful save into a "failed" message.
  const i = state.projects.findIndex((x) => x.id === p.id);
  if (i >= 0) state.projects[i] = upd;
  const when = new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
  btn.textContent = "Saved ✓";
  setTimeout(() => { btn.textContent = "Save policy"; }, 2500);
  toast(`Policy saved for “${upd.name}” at ${when}`);
  try { onProjectChanged(); } catch (e) { console.error(e); }
  if (policyKey(upd.policy) !== before) offerReprocess(p.id);
});

// The settings that change what a sanitized copy looks like.
function policyKey(pol) {
  pol = pol || {};
  const arr = (a) => (a || []).slice().sort();
  return JSON.stringify([arr(pol.entities), arr(pol.custom_terms), arr(pol.ignore_terms),
    pol.preserve_engineering !== false, !!pol.ocr_images, !!pol.redact_images,
    !!pol.anonymize_filenames, pol.default_mode || "reversible", pol.spacy_model || "auto"]);
}

// Start one job that re-runs stored originals with the current project policy.
// uids = specific documents; omitted = every document not known to match it.
async function reprocessDocs(pid, uids) {
  if (activePoll) { toast("Processing is already running — wait for it to finish."); return; }
  try {
    const job = await jfetch(`/api/projects/${pid}/reprocess`, {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify(uids ? { doc_uids: uids } : { outdated: true }),
    });
    switchTab("ingest");
    toast(`Processing ${job.total} document${job.total === 1 ? "" : "s"} again with the current policy…`);
    startProgress(job.job_id);
  } catch (e) { toast("Couldn't reprocess: " + e.message); }
}

// After the project policy changed: offer to bring existing documents in line.
async function offerReprocess(pid) {
  try {
    const data = await jfetch(`/api/projects/${pid}/ingested`);
    if (state.pid !== pid) return;
    const n = (data.files || []).filter((f) =>
      f.doc_uid && f.can_reprocess !== false && f.has_sanitized !== false && f.outdated !== false).length;
    if (!n) return;
    if (confirm(`Policy saved.\n\n${n} document${n === 1 ? " was" : "s were"} sanitized with the previous policy. Process ${n === 1 ? "it" : "them"} again now with the new policy?\n\nThe current sanitized ${n === 1 ? "copy is" : "copies are"} replaced. You can also do this later from the Documents list.`))
      reprocessDocs(pid);
  } catch (e) { /* the Documents list still shows which copies are out of date */ }
}

/* ---- delete project (two scopes) ---- */
function openDelModal() {
  const p = proj();
  if (!p) return;
  if (p.id === "default") { toast("The Default project can't be deleted"); return; }
  $("#delProjName").textContent = p.name;
  $("#delModalBack").hidden = false;
}
async function doDelete(purge) {
  const p = proj();
  if (!p) return;
  if (purge && !confirm(`Permanently delete ALL data of "${p.name}"? This cannot be undone.`)) return;
  try {
    const r = await jfetch(`/api/projects/${p.id}?purge=${purge}`, { method: "DELETE" });
    $("#delModalBack").hidden = true;
    state.pid = null;
    await loadProjects(false);
    toast(purge
      ? (r.errors && r.errors.length ? "Deleted (some files were locked)" : "Project and all its data deleted")
      : "Project removed — files kept on disk");
  } catch (e) { toast("Delete failed: " + e.message); }
}
$("#delProjBtn").addEventListener("click", openDelModal);
$("#delKeepBtn").addEventListener("click", () => doDelete(false));
$("#delPurgeBtn").addEventListener("click", () => doDelete(true));
$("#delCancelBtn").addEventListener("click", () => ($("#delModalBack").hidden = true));
$("#delModalBack").addEventListener("click", (e) => {
  if (e.target === $("#delModalBack")) $("#delModalBack").hidden = true;
});

/* ==================== staged ingest ==================== */
const dz = $("#dropzone");
$("#fileInput").addEventListener("change", (e) => { stageFiles(e.target.files); e.target.value = ""; });
["dragover", "dragenter"].forEach((ev) =>
  dz.addEventListener(ev, (e) => { e.preventDefault(); e.stopPropagation(); dz.classList.add("drag"); }));
["dragleave", "drop"].forEach((ev) =>
  dz.addEventListener(ev, (e) => { e.preventDefault(); e.stopPropagation(); dz.classList.remove("drag"); }));
dz.addEventListener("drop", (e) => stageFiles(e.dataTransfer.files));
// Stop the browser from opening a file dropped anywhere outside the dropzone.
["dragover", "drop"].forEach((ev) =>
  window.addEventListener(ev, (e) => {
    if (!(e.target.closest && e.target.closest("#dropzone"))) e.preventDefault();
  }));

async function loadStaged() {
  if (!state.pid) return;
  const pid = state.pid;
  try {
    const data = await jfetch(`/api/projects/${pid}/stage`);
    if (state.pid !== pid) return;   // user switched away meanwhile
    state.staged = (data.staged || []).map((s) => ({
      stage_id: s.stage_id, filename: s.filename, size: s.size,
    }));
    state.perFile = {};
    state.perFileModel = {};
    for (const s of data.staged || []) {
      if (s.entities) state.perFile[s.stage_id] = s.entities;
      if (s.model) state.perFileModel[s.stage_id] = s.model;
    }
    renderStaged();
  } catch (e) { /* project may have no staging yet */ }
}

async function stageFiles(fileList) {
  const files = Array.from(fileList || []);
  if (!files.length) return;
  if (!state.pid) { toast("Create or select a project first."); return; }
  const fd = new FormData();
  files.forEach((f) => fd.append("files", f));
  toast(`Adding ${files.length} file${files.length > 1 ? "s" : ""}…`, 1500);
  try {
    const data = await jfetch(`/api/projects/${state.pid}/stage`, { method: "POST", body: fd });
    state.staged.push(...(data.staged || []));
    renderStaged();
  } catch (e) { toast("Upload failed: " + e.message); }
}

$("#pickFilesBtn").addEventListener("click", () => {
  if (!state.pid) { toast("Create or select a project first."); return; }
  // Native OS file picker — reliable in both the browser and the WebView2
  // shell (both open the real OS dialog from a <input type=file> click).
  $("#fileInput").click();
});

let _ingestedSeq = 0;
async function loadIngested(_retry) {
  if (!state.pid) return;
  const pid = state.pid;
  const seq = ++_ingestedSeq;
  try {
    const data = await jfetch(`/api/projects/${pid}/ingested`);
    if (state.pid !== pid) return;
    if (seq !== _ingestedSeq) return;   // a newer refresh is on its way: never paint older data over it
    const files = data.files || [];
    $("#ingestedWrap").hidden = !files.length;
    let banner = $("#policyBanner");
    if (!banner) {
      banner = document.createElement("div");
      banner.id = "policyBanner";
      banner.className = "note";
      $("#ingestedList").parentNode.insertBefore(banner, $("#ingestedList"));
    }
    const stale = files.filter((f) => f.outdated === true && f.can_reprocess !== false && f.doc_uid);
    banner.hidden = !stale.length;
    banner.innerHTML = stale.length
      ? `<span>The project policy changed. ${stale.length} document${stale.length === 1 ? " was" : "s were"} sanitized with the previous policy.</span>
         <button class="btn small" id="reprocessStaleBtn">Process ${stale.length === 1 ? "it" : "all " + stale.length} again</button>`
      : "";
    const sb = $("#reprocessStaleBtn");
    if (sb) sb.addEventListener("click", () => { sb.disabled = true; reprocessDocs(pid); });
    $("#ingestedList").innerHTML = files.map((f) => {
      const origin = f.source_path
        ? `<br><span class="muted small">${esc(f.source_path)}</span>` : "";
      // "Customize" re-processes with different settings. Always available —
      // it re-stages from the raw copy Sanitizer kept at ingest time, so it
      // works for browser-uploaded files too (which have no disk path).
      const canRe = f.doc_uid && f.can_reprocess !== false;
      const againBtn = canRe
        ? `<button class="link" data-reprocess="${esc(f.doc_uid)}" title="Sanitize this file again now, with the project's current policy. Replaces the current sanitized copy.">Process again</button>`
        : "";
      const customBtn = canRe
        ? `<button class="link" data-recustom="${esc(f.doc_uid)}" title="Re-process this file with different settings">Customize</button>`
        : "";
      let state_ = "";
      if (f.adopted) state_ = `<span class="badge" title="Found in this folder. The original file is not stored in this project, so it can't be processed again here.">sanitized copy only</span>`;
      else if (f.has_sanitized === false) state_ = `<span class="badge" title="The sanitized copy was deleted. Use Process again to recreate it.">not sanitized</span>`;
      else if (f.outdated === true) state_ = `<span class="badge warn" title="The project policy changed after this file was sanitized. Use Process again to apply the current policy.">policy changed</span>`;
      else if (f.custom) state_ = `<span class="badge" title="Sanitized with its own settings (Customize), not the project policy.">custom settings</span>`;
      return `<div class="srow"><div class="srow-head">
        <div><strong>${esc(f.source_name)}</strong> ${state_}${origin}</div>
        <div class="rowtools">
          <span class="muted small">${esc(f.ingested_at || "")}</span>
          ${againBtn}
          ${customBtn}
          <button class="link danger" data-rmdoc="${esc(f.doc_uid || "")}">Remove</button>
        </div>
      </div></div>`;
    }).join("");
    $$("#ingestedList [data-rmdoc]").forEach((b) => b.addEventListener("click", async () => {
      const uid = b.dataset.rmdoc;
      if (!uid) { toast("This entry has no linked document."); return; }
      b.disabled = true;
      try {
        await jfetch(`/api/projects/${pid}/documents/${uid}`, { method: "DELETE" });
        toast("Removed from project — the original file on disk is untouched.");
        loadIngested(); loadStats(); loadLibrary();
      } catch (e) { toast("Remove failed: " + e.message); b.disabled = false; }
    }));
    // Process again: one click. Re-stages the stored original and starts
    // processing it straight away with the project's current policy.
    $$("#ingestedList [data-reprocess]").forEach((b) => b.addEventListener("click", async () => {
      const uid = b.dataset.reprocess;
      if (!uid) return;
      if (activePoll) { toast("Processing is already running — wait for it to finish."); return; }
      b.disabled = true;
      try {
        const data = await jfetch(
          `/api/projects/${pid}/documents/${encodeURIComponent(uid)}/restage`,
          { method: "POST" });
        const staged = data.staged || [];
        if (!staged.length) throw new Error("no stored copy of the original");
        const job = await jfetch(`/api/projects/${pid}/process`, {
          method: "POST", headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ items: staged.map((s) => ({ stage_id: s.stage_id })), mode: selectedMode() }),
        });
        toast("Processing again with the current project policy…");
        startProgress(job.job_id);
      } catch (e) {
        toast("Couldn't process again: " + e.message);
        b.disabled = false;
        loadStaged();
      }
    }));
    // Customize an already-processed file: re-stage its original and open the
    // per-file panel. Re-processing produces the same doc id (hash of the
    // file), so it replaces the existing sanitized copy — no duplicate.
    $$("#ingestedList [data-recustom]").forEach((b) => b.addEventListener("click", async () => {
      const uid = b.dataset.recustom;
      if (!uid) return;
      b.disabled = true;
      try {
        const data = await jfetch(
          `/api/projects/${pid}/documents/${encodeURIComponent(uid)}/restage`,
          { method: "POST" });
        const staged = data.staged || [];
        if (!staged.length) {
          toast("Couldn't re-add the file — no stored copy of the original.");
          b.disabled = false; return;
        }
        state.staged.push(...staged);
        renderStaged();
        $("#stagedWrap").hidden = false;
        switchTab("ingest");
        const sid = staged[0].stage_id;
        state.restaged = state.restaged || {};
        state.restaged[sid] = true;
        toggleCustomize(sid);
        const det = document.getElementById("det_" + sid);
        if (det) det.scrollIntoView({ behavior: "smooth", block: "center" });
        toast("Added back to “Ready to process”. Adjust what to protect, then Start processing — it replaces the current sanitized copy.", 6000);
      } catch (e) {
        toast("Couldn't customize: " + e.message);
        b.disabled = false;
      }
    }));
  } catch (e) {
    // one quiet retry, so a slow first read can't leave the list blank
    if (!_retry) setTimeout(() => { if (state.pid === pid) loadIngested(true); }, 900);
  }
}

function fmtSize(b) {
  if (b > 1048576) return (b / 1048576).toFixed(1) + " MB";
  if (b > 1024) return (b / 1024).toFixed(0) + " KB";
  return b + " B";
}

function renderStaged() {
  const wrap = $("#stagedWrap");
  const list = $("#stagedList");
  if (!state.staged.length) { wrap.hidden = true; list.innerHTML = ""; return; }
  wrap.hidden = false;
  const total = (proj()?.policy.entities || []).length;
  list.innerHTML = state.staged.map((f) => {
    const ov = state.perFile[f.stage_id];
    const mOv = state.perFileModel[f.stage_id];
    let policyTxt = ov ? `custom (${ov.length} types)` : `project policy (${total} types)`;
    if (mOv) policyTxt += ` · ${mOv.replace("en_core_web_", "")} model`;
    return `<div class="srow" data-sid="${esc(f.stage_id)}">
      <div class="srow-head">
        <div><strong>${esc(f.filename)}</strong> <span class="muted small">${fmtSize(f.size)}</span></div>
        <div>
          <span class="badge">${policyTxt}</span>
          <button class="link" data-preview="${esc(f.stage_id)}" title="See what would be redacted without processing">Preview</button>
          <button class="link" data-custom="${esc(f.stage_id)}">Customize</button>
          <button class="link danger" data-remove="${esc(f.stage_id)}">Remove</button>
        </div>
      </div>
      <div class="srow-detail" id="det_${esc(f.stage_id)}" hidden></div>
    </div>`;
  }).join("");
  $("#startBtn").textContent = `Start processing (${state.staged.length} file${state.staged.length > 1 ? "s" : ""})`;

  $$("#stagedList [data-remove]").forEach((b) => b.addEventListener("click", async () => {
    const sid = b.dataset.remove;
    await fetch(`/api/projects/${state.pid}/stage/` + sid, { method: "DELETE" });
    state.staged = state.staged.filter((x) => x.stage_id !== sid);
    delete state.perFile[sid];
    delete state.perFileModel[sid];
    renderStaged();
  }));
  $$("#stagedList [data-custom]").forEach((b) => b.addEventListener("click", () => toggleCustomize(b.dataset.custom)));
  $$("#stagedList [data-preview]").forEach((b) => b.addEventListener("click", () => previewStaged(b.dataset.preview, b)));
}

async function previewStaged(sid, btn) {
  const det = $("#det_" + sid);
  if (!det) return;
  det.hidden = false;
  det.innerHTML = `<p class="muted small">Scanning for sensitive data…</p>`;
  if (btn) btn.disabled = true;
  try {
    const ov = state.perFile[sid];
    const mOv = state.perFileModel[sid];
    const body = {};
    if (ov) body.entities = ov;
    if (mOv) body.model = mOv;
    const r = await jfetch(`/api/projects/${state.pid}/preview/${sid}`, {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
    const counts = r.counts || {};
    const rows = Object.keys(counts).sort((a, c) => counts[c] - counts[a]);
    const chips = rows.length
      ? rows.map((k) => `<span class="badge">${esc(k)} · ${counts[k]}</span>`).join(" ")
      : `<span class="muted small">No sensitive data detected in the text layer.</span>`;
    const samples = (r.samples || []).slice(0, 24).map((s) =>
      `<tr><td class="muted small">${esc(s.entity)}</td><td class="small">${esc(s.text)}</td></tr>`).join("");
    det.innerHTML = `
      <div class="previewbox">
        <p class="small"><strong>${r.total || 0}</strong> item${(r.total === 1) ? "" : "s"} would be redacted${r.ocr_skipped ? ` <span class="muted">(text only — image/OCR text is scanned during the real run)</span>` : ""}.</p>
        <div class="chips">${chips}</div>
        ${samples ? `<table class="prevtab"><thead><tr><th>Type</th><th>Matched text</th></tr></thead><tbody>${samples}</tbody></table>
        <p class="muted small">A sample of matches — check for anything that shouldn't be redacted, then adjust the policy with Customize.</p>` : ""}
      </div>`;
  } catch (e) {
    det.innerHTML = `<p class="muted small">Preview failed: ${esc(e.message)}</p>`;
  } finally {
    if (btn) btn.disabled = false;
  }
}

function toggleCustomize(sid) {
  const det = $("#det_" + sid);
  if (!det.hidden) { det.hidden = true; det.innerHTML = ""; return; }
  const current = new Set(state.perFile[sid] || proj()?.policy.entities || []);
  det.innerHTML =
    `<p class="muted small">Sanitize in this file:</p>
     <div class="entgrid">${entityGridHTML(current, "f" + sid)}</div>
     <p class="muted small" style="margin-top:10px">Detection model for this file:</p>
     <select data-model>${modelOptionsHTML(state.perFileModel[sid] || "", true)}</select>
     <div class="row-between" style="margin-top:10px">
       <button class="btn small" data-apply="${esc(sid)}">Apply to this file</button>
       <button class="link" data-reset="${esc(sid)}">Reset to project policy</button>
     </div>`;
  det.hidden = false;
  det.querySelector("[data-apply]").addEventListener("click", async () => {
    state.perFile[sid] = Array.from(det.querySelectorAll("input[data-ent]"))
      .filter((el) => el.checked).map((el) => el.dataset.ent);
    const mv = det.querySelector("[data-model]").value;
    if (mv) state.perFileModel[sid] = mv; else delete state.perFileModel[sid];
    // persist so the override survives switching projects / restarting
    try {
      await jfetch(`/api/projects/${state.pid}/stage/${sid}`, {
        method: "PUT", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ entities: state.perFile[sid] || null,
                               model: state.perFileModel[sid] || null }),
      });
    } catch (e) { toast("Could not save override: " + e.message); }
    det.hidden = true;
    renderStaged();
    // An already-processed file whose own settings just changed: offer to
    // run it right away instead of leaving it waiting in the list.
    const sf = state.staged.find((f) => f.stage_id === sid);
    if (sf && state.restaged && state.restaged[sid] && !activePoll &&
        confirm(`Settings for “${sf.filename}” changed.\n\nProcess it again now? The current sanitized copy is replaced.`)) {
      const it = { stage_id: sid };
      if (state.perFile[sid]) it.entities = state.perFile[sid];
      if (state.perFileModel[sid]) it.model = state.perFileModel[sid];
      try {
        const job = await jfetch(`/api/projects/${state.pid}/process`, {
          method: "POST", headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ items: [it], mode: selectedMode() }),
        });
        state.staged = state.staged.filter((f) => f.stage_id !== sid);
        delete state.perFile[sid]; delete state.perFileModel[sid]; delete state.restaged[sid];
        renderStaged();
        startProgress(job.job_id);
      } catch (e) { toast("Could not start: " + e.message); }
    }
  });
  det.querySelector("[data-reset]").addEventListener("click", async () => {
    delete state.perFile[sid];
    delete state.perFileModel[sid];
    try {
      await jfetch(`/api/projects/${state.pid}/stage/${sid}`, {
        method: "PUT", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({}),
      });
    } catch (e) { /* staged file may already be gone */ }
    det.hidden = true;
    renderStaged();
  });
}

function clearStaged() {
  for (const f of state.staged)
    fetch(`/api/projects/${state.pid}/stage/` + f.stage_id, { method: "DELETE" });
  state.staged = [];
  state.perFile = {};
  state.perFileModel = {};
  renderStaged();
  toast("Cleared");
}
$("#clearStagedBtn").addEventListener("click", clearStaged);

$("#startBtn").addEventListener("click", async () => {
  if (!state.staged.length) return;
  const items = state.staged.map((f) => {
    const it = { stage_id: f.stage_id };
    if (state.perFile[f.stage_id]) it.entities = state.perFile[f.stage_id];
    if (state.perFileModel[f.stage_id]) it.model = state.perFileModel[f.stage_id];
    return it;
  });
  try {
    const job = await jfetch(`/api/projects/${state.pid}/process`, {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ items, mode: selectedMode() }),
    });
    state.staged = []; state.perFile = {}; state.perFileModel = {};
    renderStaged();
    startProgress(job.job_id);
  } catch (e) { toast("Could not start: " + e.message); }
});

/* ==================== progress ==================== */
let activePoll = null;

function startProgress(jobId) {
  const q = $("#ingestQueue");
  q.innerHTML = `<div class="qitem progress-card" id="progressCard">
      <div class="qname" id="progHead"><span class="spinner"></span> Starting…</div>
      <div class="qmeta" id="progStage"></div>
      <div class="pbar"><div class="pbar-fill" id="progBar" style="width:0%"></div></div>
      <div class="pbar-label"><span id="progPct">0%</span><span id="progCount"></span></div>
      <div id="progDone" class="progdone"></div>
    </div>`;
  if (activePoll) clearInterval(activePoll);
  const seen = new Set();
  const tick = async () => {
    let s;
    try { s = await jfetch("/api/ingest/status/" + jobId); } catch (e) { return; }
    renderProgress(s, seen);
    if (s.done) {
      if (!activePoll) return;          // another tick already handled the finish
      clearInterval(activePoll); activePoll = null;
      loadStats(); loadIngested(); loadLibrary();
      // and once more shortly after, in case the first read raced the last write
      setTimeout(() => { loadStats(); loadIngested(); }, 1200);
    }
  };
  activePoll = setInterval(tick, 400);
  tick();
}

function renderProgress(s, seen) {
  const fileNo = Math.min(s.current_index + 1, s.total);
  const head = $("#progHead");
  if (!head) return;
  if (s.done) {
    const ok = s.reports.length, bad = s.errors.length;
    head.innerHTML = `✅ Finished — ${ok} processed${bad ? `, ${bad} failed` : ""}`;
    $("#progStage").textContent = "";
  } else {
    head.innerHTML = `<span class="spinner"></span> Processing file ${fileNo} of ${s.total}: <strong>${esc(s.current_file)}</strong>`;
    $("#progStage").textContent = s.stage + " — " + s.file_pct + "% of this file";
  }
  $("#progBar").style.width = s.overall_pct + "%";
  $("#progPct").textContent = s.overall_pct + "%";
  $("#progCount").textContent = `${s.reports.length + s.errors.length} / ${s.total} files`;

  const done = $("#progDone");
  for (const r of s.reports) {
    if (seen.has("r:" + r.doc_uid)) continue;
    seen.add("r:" + r.doc_uid);
    const counts = Object.entries(r.entity_counts || {})
      .map(([k, v]) => `<span class="badge">${esc(k)} ×${v}</span>`).join("") || '<span class="badge ok">no PII found</span>';
    const ocrTxt = r.ocr_images_read
      ? ` · OCR: ${r.ocr_images_read} drawings → ${r.ocr_chars.toLocaleString()} chars`
      : (r.images_extracted ? ` · ${r.images_extracted} images extracted (local)` : "");
    done.insertAdjacentHTML("beforeend",
      `<div class="doneline">✅ <strong>${esc(r.source_name)}</strong>
         <span class="qmeta">${r.mode} · ${r.chunk_count} chunks${ocrTxt}</span>
         <div>${counts}</div></div>`);
  }
  for (const e of s.errors) {
    if (seen.has("e:" + e.file)) continue;
    seen.add("e:" + e.file);
    done.insertAdjacentHTML("beforeend",
      `<div class="doneline err">❌ <strong>${esc(e.file)}</strong> <span class="qmeta">${esc(e.error)}</span></div>`);
  }
}

/* ==================== library ==================== */
async function loadLibrary() {
  if (!state.pid) return;
  const wrap = $("#libraryList");
  wrap.innerHTML = '<p class="muted">Loading…</p>';
  const data = await jfetch(`/api/projects/${state.pid}/documents`);
  const docs = data.documents || [];
  if (!docs.length) { wrap.innerHTML = '<p class="muted">No documents yet. Add some in the Ingest tab.</p>'; return; }
  wrap.innerHTML = docs.map((d) => {
    const total = Object.values(d.entity_counts || {}).reduce((a, b) => a + b, 0);
    return `<div class="docrow" data-uid="${esc(d.doc_uid)}">
      <div>
        <div class="dtitle">${esc(d.title || d.source_name)}</div>
        <div class="dmeta">${esc(d.source_name)} · ${d.redaction_mode} · ${total} redactions · ${d.char_count} chars</div>
      </div>
      <button class="btn danger small" data-del="${esc(d.doc_uid)}">Delete</button>
    </div>`;
  }).join("");
  $$("#libraryList .docrow").forEach((row) =>
    row.addEventListener("click", (e) => {
      if (e.target.dataset.del) return;
      openDoc(row.dataset.uid);
    }));
  $$("#libraryList [data-del]").forEach((b) =>
    b.addEventListener("click", async (e) => {
      e.stopPropagation();
      if (!confirm("Delete this sanitized copy?\n\nIf this project holds the original, it is put back under “Ready to process” so you can run it again (with different settings if you like). If the project only has the sanitized copy, it is simply deleted.")) return;
      const uid = b.dataset.del;
      await jfetch(`/api/projects/${state.pid}/documents/` + encodeURIComponent(uid) + "?keep_original=true", { method: "DELETE" });
      $("#docDetail").hidden = true;
      // Re-stage from Sanitizer's raw copy so "Start processing" comes right
      // back — works even for drag-dropped files with no original disk path.
      let restaged = false;
      try {
        const r = await jfetch(
          `/api/projects/${state.pid}/documents/${encodeURIComponent(uid)}/restage`,
          { method: "POST" });
        if ((r.staged || []).length) { state.staged.push(...r.staged); restaged = true; }
      } catch (err) { /* no stored copy; fall back to a plain delete */ }
      if (restaged) {
        renderStaged();
        $("#stagedWrap").hidden = false;
        toast("Sanitized copy deleted — original moved to “Ready to process”. Adjust settings, then Start processing.", 6000);
        switchTab("ingest");
      } else {
        toast("Sanitized copy deleted. No original is stored in this project, so it can't be processed again here — add the source file again if you need it.", 7000);
      }
      loadLibrary(); loadStats(); loadIngested();
    }));
}

async function openDoc(uid) {
  const d = await jfetch(`/api/projects/${state.pid}/documents/` + encodeURIComponent(uid));
  const det = $("#docDetail");
  const imgs = (d.images || []).map((im) =>
    `<a href="/api/projects/${state.pid}/file?path=${encodeURIComponent(im.path)}" target="_blank">
       <img src="/api/projects/${state.pid}/file?path=${encodeURIComponent(im.path)}"/></a>`).join("");
  det.hidden = false;
  det.innerHTML =
    `<div class="row-between"><h2>${esc(d.title || d.source_name)}</h2>
       <button class="btn ghost small" id="closeDoc">Close</button></div>
     <div class="dmeta muted">${esc(d.source_name)} · ${d.redaction_mode} · ${d.chunk_count} chunks · uid ${esc(d.doc_uid)}</div>
     ${imgs ? `<div class="imgs">${imgs}</div>` : ""}
     <div class="docmd">${esc(d.content || "")}</div>`;
  $("#closeDoc").addEventListener("click", () => (det.hidden = true));
  det.scrollIntoView({ behavior: "smooth" });
}
$("#refreshLib").addEventListener("click", loadLibrary);

/* ==================== search ==================== */
function searchMode() {
  const el = document.querySelector('input[name="smode"]:checked');
  return el ? el.value : "keyword";
}

async function runSearch() {
  const q = $("#searchInput").value.trim();
  if (!q || !state.pid) return;
  const box = $("#searchResults");
  box.innerHTML = '<p class="muted">Searching…</p>';
  const ep = searchMode() === "semantic" ? "semantic-search" : "search";
  let data;
  try {
    data = await jfetch(`/api/projects/${state.pid}/${ep}?q=` + encodeURIComponent(q) + "&limit=20");
  } catch (e) {
    box.innerHTML = `<p class="muted">${esc(e.message)}</p>`;
    return;
  }
  const hits = data.hits || [];
  if (!hits.length) { box.innerHTML = '<p class="muted">No matches.</p>'; return; }
  box.innerHTML = hits.map((h) => {
    const snip = esc(h.snippet).replace(/«/g, '<span class="mk">').replace(/»/g, "</span>");
    const score = h.score !== undefined && searchMode() === "semantic"
      ? ` <span class="badge">${Math.round(h.score * 100)}% match</span>` : "";
    return `<div class="hit">
      <div class="htitle" data-uid="${esc(h.doc_uid)}">${esc(h.title || h.source_name)}${h.heading ? " — " + esc(h.heading) : ""}${score}</div>
      <div class="hsnip">${snip}</div>
    </div>`;
  }).join("");
  $$("#searchResults .htitle").forEach((el) =>
    el.addEventListener("click", () => {
      $$(".tab").forEach((b) => b.classList.remove("active"));
      $$(".panel").forEach((p) => p.classList.remove("active"));
      document.querySelector('.tab[data-tab="library"]').classList.add("active");
      $("#tab-library").classList.add("active");
      loadLibrary().then(() => openDoc(el.dataset.uid));
    }));
}
$("#searchBtn").addEventListener("click", runSearch);
$("#searchInput").addEventListener("keydown", (e) => { if (e.key === "Enter") runSearch(); });

/* semantic index build + status */
let semPoll = null;
async function loadSemStatus() {
  if (!state.pid) return;
  try {
    const s = await jfetch(`/api/projects/${state.pid}/semantic-index/status`);
    const el = $("#semStatus");
    const job = s.job || {};
    if (job.running) {
      el.textContent = job.phase === "embedding"
        ? `Embedding ${job.done}/${job.total} chunks…`
        : (job.phase || "working…");
      if (!semPoll) semPoll = setInterval(loadSemStatus, 800);
      return;
    }
    if (semPoll) { clearInterval(semPoll); semPoll = null; }
    if (job.phase === "failed") { el.textContent = "Failed: " + (job.error || ""); return; }
    if (!s.engine.ready && !s.engine.model_downloaded) {
      el.textContent = "Not built yet — first build downloads a small local model (~35 MB).";
    } else if (s.vectors.vectors < s.vectors.chunks) {
      el.textContent = `${s.vectors.vectors}/${s.vectors.chunks} chunks embedded.`;
    } else if (s.vectors.chunks > 0) {
      el.textContent = `Ready — ${s.vectors.vectors} chunks embedded.`;
    } else {
      el.textContent = "";
    }
  } catch (e) { /* ignore */ }
}
$("#semBuildBtn").addEventListener("click", async () => {
  if (!state.pid) return;
  try {
    await jfetch(`/api/projects/${state.pid}/semantic-index`, { method: "POST" });
    loadSemStatus();
  } catch (e) { toast("Could not start: " + e.message); }
});

/* ==================== un-redact ==================== */
$("#unredactBtn").addEventListener("click", async () => {
  const text = $("#unredactIn").value;
  if (!text.trim() || !state.pid) return;
  try {
    const data = await jfetch(`/api/projects/${state.pid}/unredact`, {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ text }),
    });
    $("#unredactOut").value = data.text || "";
    toast("Restored");
  } catch (e) { toast("Un-redact failed (reversible mode only)"); }
});

/* Warn before closing the window while files are still processing. */
window.addEventListener("beforeunload", (e) => {
  if (activePoll) { e.preventDefault(); e.returnValue = ""; }
});

/* ==================== init ==================== */
(async function init() {
  await loadCatalog();
  await loadConfig();
  // keep a project the user already picked or created while the app was
  // still starting up (the detector can take a few seconds to load)
  await loadProjects(true);
  launchUpdateCheck();   // respects the Settings → updates preference
})();

/* ==================== updates (About + Settings) ==================== */
async function renderUpdateCheck(out) {
  if (!out) return null;
  out.innerHTML = "Checking the Microsoft Store\u2026";
  let r;
  try { r = await jfetch("/api/updates"); }
  catch (e) { out.textContent = "Update check failed: " + e.message; return null; }
  if (!r.configured) {
    out.innerHTML = `<div class="updrow">Installed version: <strong>${esc(r.installed)}</strong></div>` +
      `<p class="muted small">${esc(r.detail || "")}</p>`;
  } else if (r.error) {
    out.innerHTML = `<div class="updrow">Installed version: <strong>${esc(r.installed)}</strong></div>` +
      `<p class="muted small">${esc(r.error)}</p>`;
  } else if (r.update_available) {
    out.innerHTML =
      `<div class="updrow">Installed: <strong>${esc(r.installed)}</strong> \u00B7 ` +
      `Available: <strong>${esc(r.latest)}</strong> \u2B06\uFE0F</div>` +
      `<button class="btn small updNowBtn">Update now</button>` +
      `<p class="muted small">Opens this app's Microsoft Store page \u2014 the update ` +
      `installs from there and your projects, policies and vaults are untouched.</p>`;
    out.querySelector(".updNowBtn").addEventListener("click", async () => {
      try { await jfetch("/api/updates/open-store", { method: "POST" }); }
      catch (e) { toast("Could not open the Store: " + e.message); }
    });
  } else {
    out.innerHTML = `<div class="updrow">\u2705 You are up to date \u2014 version ` +
      `<strong>${esc(r.installed)}</strong> is the latest published version.</div>`;
  }
  return r;
}

const updBtn = $("#updCheckBtn");
if (updBtn) updBtn.addEventListener("click", async () => {
  updBtn.disabled = true;
  try { await renderUpdateCheck($("#updResults")); } finally { updBtn.disabled = false; }
});
const updSetBtn = $("#updCheckSetBtn");
if (updSetBtn) updSetBtn.addEventListener("click", async () => {
  updSetBtn.disabled = true;
  try { await renderUpdateCheck($("#updResultsSet")); } finally { updSetBtn.disabled = false; }
});

// Update-mode preference \u2014 saves as soon as you pick one.
document.addEventListener("change", (e) => {
  if (!e.target || e.target.name !== "updmode") return;
  putSettings({ update_mode: e.target.value }, "#updModeNote", null);
});

// On launch, unless set to "Manually", check once and surface a result.
async function launchUpdateCheck() {
  try {
    if (!state.settings) state.settings = await jfetch("/api/settings");
    const mode = (state.settings && state.settings.update_mode) || "notify";
    if (mode === "manual") return;
    const r = await jfetch("/api/updates");
    if (!r || !r.configured || r.error || !r.update_available) return;
    if (mode === "auto") {
      try { await jfetch("/api/updates/open-store", { method: "POST" }); } catch (e) { /* ignore */ }
      toast(`Sanitizer ${r.latest} is installing through the Microsoft Store\u2026`, 6000);
    } else {
      toast(`Sanitizer ${r.latest} is available \u2014 open Settings to update.`, 7000);
    }
  } catch (e) { /* ignore */ }
}

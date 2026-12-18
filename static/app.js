/* ReviewCopilot front end (no build step, no external libraries). */
"use strict";

const $ = (id) => document.getElementById(id);
const S = {
  catalog: null, frameworks: [], fw: "PICOS",
  csv: null, pdf: null,
  taPilot: null, ftPilot: null,     // latest pilot (or quick) summaries for the whole-review card
  priceOverrides: {}, jobs: {},
  provider: null, keys: {},          // provider whose fields are on screen; session-only API keys
};

// ------------------------------------------------------------ utilities
const store = {
  get(k, d) { try { const v = localStorage.getItem("rc." + k); return v === null ? d : JSON.parse(v); } catch { return d; } },
  set(k, v) { try { localStorage.setItem("rc." + k, JSON.stringify(v)); } catch { /* ignore */ } },
  del(k) { try { localStorage.removeItem("rc." + k); } catch { /* ignore */ } },
};
function esc(s) { return String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c])); }
function money(x) {
  if (x === null || x === undefined || isNaN(x)) return "–";
  if (x === 0) return "$0";
  if (x < 0.01) return "$" + x.toFixed(5);
  if (x < 1) return "$" + x.toFixed(4);
  if (x < 100) return "$" + x.toFixed(2);
  return "$" + Math.round(x).toLocaleString();
}
function num(x, d = 0) { return (x === null || x === undefined || isNaN(x)) ? "–" : Number(x).toLocaleString(undefined, { maximumFractionDigits: d }); }
function pct(x) { return (x === null || x === undefined) ? "–" : (100 * x).toFixed(1) + "%"; }
function dur(sec) {
  if (!sec && sec !== 0) return "–";
  if (sec < 90) return Math.round(sec) + " s";
  if (sec < 5400) return Math.round(sec / 60) + " min";
  return (sec / 3600).toFixed(1) + " h";
}
function toast(msg, isErr = false) {
  const t = $("toast"); t.textContent = msg; t.className = "toast" + (isErr ? " error" : "");
  clearTimeout(toast._t); toast._t = setTimeout(() => t.classList.add("hidden"), isErr ? 7000 : 3500);
}
async function api(path, opts = {}) {
  const init = { method: opts.method || (opts.body || opts.form ? "POST" : "GET"), headers: {} };
  if (opts.form) init.body = opts.form;
  else if (opts.body) { init.body = JSON.stringify(opts.body); init.headers["Content-Type"] = "application/json"; }
  const r = await fetch(path, init);
  let data; try { data = await r.json(); } catch { data = {}; }
  if (!r.ok) throw new Error(data.error || r.statusText);
  return data;
}
function busy(btn, on, label) {
  if (!btn) return;
  if (on) { btn.dataset.label = btn.textContent; btn.disabled = true; if (label) btn.textContent = label; }
  else { btn.disabled = false; if (btn.dataset.label) btn.textContent = btn.dataset.label; }
}

// ----------------------------------------------------------------- tabs
function showTab(name) {
  document.querySelectorAll(".tab").forEach((b) => b.classList.toggle("active", b.dataset.tab === name));
  document.querySelectorAll(".panel").forEach((p) => p.classList.toggle("active", p.id === "tab-" + name));
  store.set("tab", name);
}
document.querySelectorAll(".tab").forEach((b) => b.addEventListener("click", () => showTab(b.dataset.tab)));

// ---------------------------------------------------------------- welcome / citation
const CITATION = {
  text: "Zhan J, Suvada K, Xu M, Tian W, Cara KC, Wallace TC, Ali MK. Accelerating the pace and accuracy of systematic reviews using AI: a validation study. Systematic Reviews. 2025;15:24. doi:10.1186/s13643-025-02997-8",
  bibtex: `@article{zhan2025reviewcopilot,
  author  = {Zhan, Jiada and Suvada, Kara and Xu, Muwu and Tian, Wenya and Cara, Kelly C. and Wallace, Taylor C. and Ali, Mohammed K.},
  title   = {Accelerating the pace and accuracy of systematic reviews using {AI}: a validation study},
  journal = {Systematic Reviews},
  year    = {2025},
  volume  = {15},
  pages   = {24},
  doi     = {10.1186/s13643-025-02997-8}
}`,
  ris: ["TY  - JOUR", "AU  - Zhan, Jiada", "AU  - Suvada, Kara", "AU  - Xu, Muwu", "AU  - Tian, Wenya", "AU  - Cara, Kelly C.",
    "AU  - Wallace, Taylor C.", "AU  - Ali, Mohammed K.", "TI  - Accelerating the pace and accuracy of systematic reviews using AI: a validation study",
    "JO  - Systematic Reviews", "PY  - 2025", "VL  - 15", "SP  - 24", "DO  - 10.1186/s13643-025-02997-8",
    "UR  - https://doi.org/10.1186/s13643-025-02997-8", "ER  - ", ""].join("\r\n"),
};
async function copyText(text, label) {
  try { await navigator.clipboard.writeText(text); }
  catch {
    const ta = document.createElement("textarea"); ta.value = text; document.body.appendChild(ta); ta.select();
    try { document.execCommand("copy"); } finally { ta.remove(); }
  }
  $("copyResult").textContent = `${label} copied.`; setTimeout(() => { $("copyResult").textContent = ""; }, 2500);
}
function bindHome() {
  $("copyCite").addEventListener("click", () => copyText(CITATION.text, "Citation"));
  $("copyBib").addEventListener("click", () => copyText(CITATION.bibtex, "BibTeX"));
  $("dlRis").href = URL.createObjectURL(new Blob([CITATION.ris], { type: "application/x-research-info-systems" }));
  document.querySelectorAll(".step[data-go]").forEach((b) => b.addEventListener("click", () => showTab(b.dataset.go)));
  $("homeStart").addEventListener("click", () => showTab("model"));
  $("homeExample").addEventListener("click", () => { showTab("ta"); loadExampleData("ta", $("taExample")); });
  $("footCite").addEventListener("click", (e) => { e.preventDefault(); showTab("home"); $("cite").scrollIntoView({ behavior: "smooth", block: "center" }); });
}
function citeNudge() {
  return `<div class="cite-nudge">Publishing these results? Please cite ReviewCopilot: Zhan et al., <i>Systematic Reviews</i> 2025, <a href="https://doi.org/10.1186/s13643-025-02997-8" target="_blank" rel="noopener">doi:10.1186/s13643-025-02997-8</a>.</div>`;
}

// ---------------------------------------------------------------- model
function modelsFor(provider) { return S.catalog.models.filter((m) => m.provider === provider); }
function currentModelId() { return $("modelSelect").value === "__custom" ? $("customModel").value.trim() : $("modelSelect").value; }
function catalogModel(provider, id) { return S.catalog.models.find((m) => m.provider === provider && m.id === id); }
function keyStoreName(p) { return "key." + p; }
// OpenAI Flex processing: Batch-API prices, slower, occasionally unavailable (retried, not billed).
function hasFlex(provider, id) { const m = catalogModel(provider, id); return !!(m && m.flex_input !== undefined); }
function modelPrices(provider, id, tier) {
  const m = catalogModel(provider, id);
  if (tier === "flex" && m && m.flex_input !== undefined) {
    const ov = S.priceOverrides[`${provider}:${id}:flex`] || {};
    return { input: ov.input ?? m.flex_input, output: ov.output ?? m.flex_output };
  }
  const ov = S.priceOverrides[`${provider}:${id}`] || {};
  return { input: ov.input ?? (m ? m.input : 0), output: ov.output ?? (m ? m.output : 0) };
}
function tierFor(provider, id, sel) { return hasFlex(provider, id) && sel && sel.value === "flex" ? "flex" : "default"; }

function fillProviders() {
  const sel = $("provider");
  sel.innerHTML = Object.entries(S.catalog.providers).map(([k, p]) => `<option value="${k}">${esc(p.label)}</option>`).join("");
  sel.value = store.get("provider", "openai");
  onProvider(true);
}
function onProvider(initial = false) {
  const p = $("provider").value;
  const info = S.catalog.providers[p];
  const ms = modelsFor(p);
  $("modelSelect").innerHTML = ms.map((m) => `<option value="${esc(m.id)}">${esc(m.label)} — ${esc(m.id)}</option>`).join("")
    + `<option value="__custom">Other model ID…</option>`;
  const saved = store.get("model." + p, ms[0] ? ms[0].id : "__custom");
  const custom = store.get("customModel." + p, "");
  $("customModel").value = custom;
  if (ms.some((m) => m.id === saved)) $("modelSelect").value = saved;
  else if (saved === "__custom" && custom) $("modelSelect").value = "__custom";
  else $("modelSelect").value = ms[0] ? ms[0].id : "__custom";
  $("baseUrl").value = store.get("baseUrl." + p, info.base_url);
  $("baseUrlNote").textContent = info.base_url_note || "";
  $("pricingLink").href = info.pricing_url || "#";
  $("keyHint").innerHTML = (info.env_key_set ? `(using ${esc(info.env_key)} from your environment if left blank)` : `(or set ${esc(info.env_key)})`)
    + (info.key_url ? ` · <a href="${esc(info.key_url)}" target="_blank" rel="noopener">get a key</a>` : "");
  $("apiKey").value = S.keys[p] ?? store.get(keyStoreName(p), "");
  S.provider = p;
  if (!initial) store.set("provider", p);
  onModel(initial);
}
function onModel(initial = false) {
  const p = $("provider").value;
  $("customModelWrap").classList.toggle("hidden", $("modelSelect").value !== "__custom");
  const id = currentModelId();
  if (!initial) { store.set("model." + p, $("modelSelect").value); store.set("customModel." + p, $("customModel").value.trim()); }
  const m = catalogModel(p, id);
  const flexOk = hasFlex(p, id);
  $("tierWrap").classList.toggle("hidden", !flexOk);
  const pr = modelPrices(p, id, tierFor(p, id, $("tier")));
  $("priceIn").value = pr.input; $("priceOut").value = pr.output;
  $("tierNote").textContent = flexOk ? (tierFor(p, id, $("tier")) === "flex"
    ? "Requests can be slower and are retried automatically when Flex capacity is busy (those retries are not billed)."
    : `Flex would cost ${money(catalogModel(p, id).flex_input)} / ${money(catalogModel(p, id).flex_output)} per 1M tokens.`) : "";
  $("reasoningNote").innerHTML = (m && m.reasoning
    ? `<span class="tag">reasoning model</span> Hidden "thinking" tokens are billed as output, so output cost varies between articles. Run a pilot for a reliable estimate.`
    : (m ? "" : `<span class="tag">custom model</span> Enter its prices above so cost estimates are correct.`))
    + (m && (m.temperature === false || m.provider === "anthropic")
      ? `<br><span class="tag">temperature</span> ${m.provider === "anthropic"
          ? "This model only runs at its default temperature, so the Temperature setting is not sent."
          : "This model uses your Temperature setting only when reasoning effort is “None”."}` : "")
    + (m && m.note ? `<br><span class="tag">note</span> ${esc(m.note)}` : "");
  updateRvNote();
}
function updatePill() {
  const p = S.catalog.providers[$("provider").value];
  if (!p) return; // providers not filled in yet (start-up)
  $("modelPill").textContent = `${p.label.split(" (")[0]} · ${currentModelId() || "no model"}${tierFor($("provider").value, currentModelId(), $("tier")) === "flex" ? " (Flex)" : ""}`
    + ($("ftm-model") && ftDifferent() ? ` · full text: ${pickerModelId("ftm")}` : "")
    + ($("rvOn").checked && $("arb-model") ? reviewersLabel() : "");
}
function savePriceFromInputs() {
  const flex = tierFor($("provider").value, currentModelId(), $("tier")) === "flex";
  const key = `${$("provider").value}:${currentModelId()}${flex ? ":flex" : ""}`;
  S.priceOverrides[key] = { input: parseFloat($("priceIn").value) || 0, output: parseFloat($("priceOut").value) || 0 };
  store.set("priceOverrides", S.priceOverrides);
  renderPriceTable();
}
function renderPriceTable() {
  const rows = S.catalog.models.map((m) => {
    const key = `${m.provider}:${m.id}`; const ov = S.priceOverrides[key] || {};
    return `<tr><td>${esc(S.catalog.providers[m.provider].label.split(" (")[0])}</td><td>${esc(m.label)}</td>
      <td><input type="number" step="0.01" min="0" data-k="${esc(key)}" data-f="input" value="${ov.input ?? m.input}"></td>
      <td><input type="number" step="0.01" min="0" data-k="${esc(key)}" data-f="output" value="${ov.output ?? m.output}"></td></tr>`;
  }).join("");
  $("priceTable").innerHTML = `<tr><th>Provider</th><th>Model</th><th>Input $/1M</th><th>Output $/1M</th></tr>${rows}`;
  $("priceTable").querySelectorAll("input").forEach((inp) => inp.addEventListener("change", () => {
    const k = inp.dataset.k; const m = S.catalog.models.find((x) => `${x.provider}:${x.id}` === k);
    S.priceOverrides[k] = S.priceOverrides[k] || { input: m.input, output: m.output };
    S.priceOverrides[k][inp.dataset.f] = parseFloat(inp.value) || 0;
    store.set("priceOverrides", S.priceOverrides);
    if (k === `${$("provider").value}:${currentModelId()}`) onModel(true);
  }));
}
function modelPayload() {
  const p = $("provider").value;
  return {
    provider: p, model: currentModelId(), api_key: $("apiKey").value.trim(), base_url: $("baseUrl").value.trim(),
    temperature: $("temperature").value, effort: $("effort").value, max_output_tokens: $("maxTokens").value,
    input_price: $("priceIn").value, output_price: $("priceOut").value,
    service_tier: tierFor(p, currentModelId(), $("tier")),
  };
}
// Save the fields that are on screen under the provider they belong to (S.provider),
// which is not yet updated when the provider dropdown has just changed.
function persistModelFields() {
  const p = S.provider || $("provider").value;
  const key = $("apiKey").value.trim();
  S.keys[p] = key;
  if ($("rememberKey").checked) {
    Object.entries(S.keys).forEach(([k, v]) => (v ? store.set(keyStoreName(k), v) : store.del(keyStoreName(k))));
  } else {
    Object.keys(S.catalog.providers).forEach((k) => store.del(keyStoreName(k)));
  }
  store.set("rememberKey", $("rememberKey").checked);
  const base = $("baseUrl").value.trim();
  if (base && base !== S.catalog.providers[p].base_url) store.set("baseUrl." + p, base); else store.del("baseUrl." + p);
  store.set("adv", { temperature: $("temperature").value, effort: $("effort").value, effortFt: $("effortFt").value, maxTokens: $("maxTokens").value });
}

// ------------------------- model pickers: full-text model, reviewer 2, arbiter
// Each picker has its own provider/model/key/prices. Reviewer 2 and the arbiter have a
// reasoning effort per stage; the full-text model has only a full-text effort.
const PICKER_DEFAULTS = {
  rv2: { provider: "anthropic", model: "claude-haiku-5-5", effort: "low", effortFt: "medium" },
  arb: { provider: "openai", model: "gpt-6.1-terra", effort: "medium", effortFt: "medium" },
  ftm: { provider: "openai", model: "gpt-6.1-terra", effortFt: "medium" },
};
const PICKER_MOUNT = { rv2: "rv2Picker", arb: "arbPicker", ftm: "ftmPicker" };
const EFFORT_OPTS = [["default", "Model default"], ["none", "None"], ["low", "Low"], ["medium", "Medium"], ["high", "High"], ["xhigh", "Extra high"]]
  .map(([v, l]) => `<option value="${v}">${l}</option>`).join("");
const ASSUMED_CONFLICT_RATE = 0.15; // quick estimates only; a pilot measures the real rate
function rvState() { return store.get("rv", { on: false, conflict: "include", mode: "independent", rv2: { ...PICKER_DEFAULTS.rv2 }, arb: { ...PICKER_DEFAULTS.arb } }); }
function pickerState(k) { return k === "ftm" ? store.get("ftm", null) : rvState()[k]; }
function readPicker(k) {
  const g = (f) => $(`${k}-${f}`);
  return { provider: g("provider").value, model: g("model").value, custom: g("custom").value.trim(),
    effort: g("effort") ? g("effort").value : undefined, effortFt: g("effortFt").value, tier: g("tier").value,
    baseUrl: g("baseUrl").value.trim(), priceIn: g("priceIn").value, priceOut: g("priceOut").value };
}
function savePicker(k) {
  if (k === "ftm") return store.set("ftm", readPicker("ftm"));
  saveRv();
}
function saveRv() {
  const st = rvState();
  st.on = $("rvOn").checked;
  st.conflict = document.querySelector('input[name="rvConflict"]:checked').value;
  st.mode = rvMode();
  ["rv2", "arb"].forEach((k) => { if ($(`${k}-model`)) st[k] = readPicker(k); });
  store.set("rv", st);
}
function pickerModelId(k) { return $(`${k}-model`).value === "__custom" ? $(`${k}-custom`).value.trim() : $(`${k}-model`).value; }
function buildPicker(k) {
  const both = k !== "ftm";
  $(PICKER_MOUNT[k]).innerHTML = `
    <label>Provider <select id="${k}-provider">${Object.entries(S.catalog.providers).map(([p, i]) => `<option value="${p}">${esc(i.label)}</option>`).join("")}</select></label>
    <label>Model <select id="${k}-model"></select></label>
    <label class="hidden" id="${k}-customWrap">Model ID <input id="${k}-custom"></label>
    <div class="grid two">
      ${both ? `<label>Reasoning effort · title/abstract <select id="${k}-effort">${EFFORT_OPTS}</select></label>` : ""}
      <label>Reasoning effort · full text <select id="${k}-effortFt">${EFFORT_OPTS}</select></label>
    </div>
    <label class="hidden" id="${k}-tierWrap">Processing <select id="${k}-tier"><option value="default">Standard</option><option value="flex">Flex: half price, slower (OpenAI)</option></select></label>
    <label>API key <span class="muted" id="${k}-keyHint"></span><input id="${k}-key" type="password" autocomplete="off" placeholder="Leave blank to reuse the key for this provider"></label>
    <label class="hidden" id="${k}-baseWrap">Base URL <input id="${k}-baseUrl"></label>
    <div class="grid two">
      <label>Input $/1M tokens <input id="${k}-priceIn" type="number" min="0" step="0.01"></label>
      <label>Output $/1M tokens <input id="${k}-priceOut" type="number" min="0" step="0.01"></label>
    </div>
    <div class="row"><button class="secondary small-btn" id="${k}-test">Test connection</button><span id="${k}-testResult" class="small"></span></div>`;
  const def = PICKER_DEFAULTS[k];
  const st = pickerState(k) || def;
  const g = (f) => $(`${k}-${f}`);
  const fillModels = (keepModel) => {
    const p = g("provider").value;
    g("model").innerHTML = modelsFor(p).map((m) => `<option value="${esc(m.id)}">${esc(m.label)} — ${esc(m.id)}</option>`).join("") + `<option value="__custom">Other model ID…</option>`;
    if (keepModel && [...g("model").options].some((o) => o.value === keepModel)) g("model").value = keepModel;
    const info = S.catalog.providers[p];
    g("baseWrap").classList.toggle("hidden", p !== "custom");
    if (!g("baseUrl").value || !keepModel) g("baseUrl").value = info.base_url;
    g("keyHint").textContent = info.env_key_set ? `(or ${info.env_key} from your environment)` : `(or set ${info.env_key})`;
    g("key").value = S.keys[p] ?? store.get(keyStoreName(p), "");
  };
  const onPickModel = (keepPrices) => {
    g("customWrap").classList.toggle("hidden", g("model").value !== "__custom");
    const p = g("provider").value, id = pickerModelId(k);
    g("tierWrap").classList.toggle("hidden", !hasFlex(p, id));
    if (!keepPrices) {
      const pr = modelPrices(p, id, tierFor(p, id, g("tier")));
      g("priceIn").value = pr.input; g("priceOut").value = pr.output;
    }
    updateRvNote();
  };
  g("provider").value = st.provider in S.catalog.providers ? st.provider : def.provider;
  g("baseUrl").value = st.baseUrl || "";
  fillModels(st.model || def.model);
  g("custom").value = st.custom || "";
  if (g("effort")) g("effort").value = st.effort || def.effort;
  g("tier").value = st.tier === "flex" ? "flex" : "default";
  g("effortFt").value = st.effortFt || def.effortFt;
  const hasSavedPrices = st.priceIn !== undefined && st.priceIn !== "";
  onPickModel(false);
  if (hasSavedPrices && st.model === g("model").value) { g("priceIn").value = st.priceIn; g("priceOut").value = st.priceOut; }
  g("provider").addEventListener("change", () => { fillModels(null); onPickModel(false); savePicker(k); });
  g("model").addEventListener("change", () => { onPickModel(false); savePicker(k); });
  g("custom").addEventListener("input", () => { onPickModel(false); savePicker(k); });
  g("tier").addEventListener("change", () => { onPickModel(false); savePicker(k); });
  ["effort", "effortFt", "baseUrl", "priceIn", "priceOut"].forEach((f) => g(f) && g(f).addEventListener("change", () => { savePicker(k); updateRvNote(); }));
  g("key").addEventListener("change", () => {
    const p = g("provider").value; S.keys[p] = g("key").value.trim();
    if (p === $("provider").value) $("apiKey").value = S.keys[p];
    persistModelFields();
  });
  g("test").addEventListener("click", async () => {
    busy(g("test"), true, "Testing…"); g("testResult").textContent = "";
    try {
      const r = await api("/api/test-connection", { body: pickerPayload(k, both ? "ta" : "ft") });
      g("testResult").innerHTML = `<span class="dec-Include">Connected.</span> ${money(r.cost)}`;
    } catch (err) { g("testResult").innerHTML = `<span class="dec-Exclude">${esc(err.message)}</span>`; } finally { busy(g("test"), false); }
  });
}
function pickerPayload(k, stage = "ta") {
  const g = (f) => $(`${k}-${f}`);
  const p = g("provider").value;
  const sameAsMain = p === $("provider").value;
  return {
    provider: p, model: pickerModelId(k),
    api_key: g("key").value.trim() || (sameAsMain ? $("apiKey").value.trim() : "") || S.keys[p] || "",
    base_url: p === "custom" ? g("baseUrl").value.trim() : (sameAsMain ? $("baseUrl").value.trim() : ""),
    temperature: $("temperature").value, effort: (stage === "ft" || !g("effort")) ? g("effortFt").value : g("effort").value,
    max_output_tokens: $("maxTokens").value, input_price: g("priceIn").value, output_price: g("priceOut").value,
    service_tier: tierFor(p, pickerModelId(k), g("tier")),
  };
}
// The model for a stage: full text can use its own model; otherwise the main model with that stage's effort.
function ftDifferent() { return $("ftDiff").checked && !!$("ftm-model"); }
function modelPayloadFor(stage) {
  if (stage === "ft" && ftDifferent()) return pickerPayload("ftm", "ft");
  return { ...modelPayload(), effort: stage === "ft" ? $("effortFt").value : $("effort").value };
}
function rvMode() { return document.querySelector('input[name="rvMode"]:checked').value; }
// A reviewer 2 in "check" mode reads reviewer 1's extraction instead of the article: its input as a share of
// reviewer 1's (measured on the benchmark; mirrors costs.CHECK_INPUT_SHARE).
const CHECK_INPUT_SHARE = { ta: 0.7, ft: 0.15 };
function reviewersPayload(stage = "ta") {
  if (!$("rvOn").checked) return null;
  const conflict = document.querySelector('input[name="rvConflict"]:checked').value;
  return { second: pickerPayload("rv2", stage), mode: rvMode(), conflict, arbiter: conflict === "arbiter" ? pickerPayload("arb", stage) : null };
}
function reviewersExtraPerRecord(stage, inTok, outTok) {
  const rv = reviewersPayload(stage); if (!rv) return 0;
  const c = (m, share = 1) => (inTok * share * (+m.input_price || 0) + outTok * (+m.output_price || 0)) / 1e6;
  return c(rv.second, rv.mode === "check" ? CHECK_INPUT_SHARE[stage] || 1 : 1) + (rv.arbiter ? ASSUMED_CONFLICT_RATE * c(rv.arbiter) : 0);
}
function reviewersLabel(stage = "ta") {
  const rv = reviewersPayload(stage); if (!rv) return "";
  return ` + ${rv.second.model}` + (rv.mode === "check" ? " checking reviewer 1" : "") + (rv.arbiter ? ` (arbiter ${rv.arbiter.model})` : " (include on conflict)");
}
function updateRvNote() {
  if (!$("rv2-model") || !$("arb-model") || !$("ftm-model")) return updatePill(); // pickers still being built
  $("ftmBody").classList.toggle("hidden", !$("ftDiff").checked);
  $("ftSameNote").classList.toggle("hidden", $("ftDiff").checked);
  const on = $("rvOn").checked;
  $("rvBody").classList.toggle("hidden", !on);
  const conflict = document.querySelector('input[name="rvConflict"]:checked').value;
  $("arbBody").classList.toggle("hidden", conflict !== "arbiter");
  if (on) {
    const same = $("rv2-provider").value === $("provider").value && pickerModelId("rv2") === currentModelId();
    const check = rvMode() === "check";
    $("rvNote").innerHTML = check
      ? `<span class="tag">checks reviewer 1</span> <b>${esc(currentModelId())}</b> screens every record; <b>${esc(pickerModelId("rv2"))}</b> then reviews its extracted elements, decision and reason against your criteria, without the article. `
        + (conflict === "arbiter" ? `Conflicts go to <b>${esc(pickerModelId("arb"))}</b>, which reads the article; its decision is final.` : `Conflicts are included.`)
        + ` Results show each reviewer's decision and a Conflict column.`
      : same
      ? `<span class="tag">same model</span> Reviewer 2 is an independent re-run of the same model. With temperature 0 and reasoning off the two runs will mostly agree; a different model gives a more independent second opinion.`
      : `Every record is screened by <b>${esc(currentModelId())}</b>${ftDifferent() ? ` (full text: <b>${esc(pickerModelId("ftm"))}</b>)` : ""} and <b>${esc(pickerModelId("rv2"))}</b>. `
        + (conflict === "arbiter" ? `Conflicts go to <b>${esc(pickerModelId("arb"))}</b>, whose decision is final.` : `Conflicts are included.`)
        + ` Results show each reviewer's decision and a Conflict column.`;
  }
  updatePill();
}
function validateReviewers(stage) {
  const rv = reviewersPayload(stage); if (!rv) return;
  if (!rv.second.model) throw new Error("Choose a model for reviewer 2 (tab 1), or switch the second reviewer off.");
  if (rv.arbiter && !rv.arbiter.model) throw new Error("Choose an arbiter model (tab 1).");
}

// ----------------------------------------------------------- frameworks
const EXAMPLE = {
  framework: "PICOS",
  criteria: {
    Population: "Include adult hospitalized critical care patients with any diagnosis (disease or condition) who are being fed by enteral nutrition. Exclude: patients who are not hospitalized critical care, pregnant or lactating women, cancer patients, inflammatory bowel disease (IBD, ulcerative colitis, Crohn's disease, colostomy), renal or kidney disease/failure patients.",
    Intervention: "Include enteral nutrition formulations with any dietary fiber, including prebiotics, probiotics, synbiotics, fiber (soluble and insoluble, including beta-glucan), and multi-fiber formulas. Exclude enteral nutrition with no fiber, prebiotics, probiotics, or synbiotics. Exclude prebiotics, probiotics, synbiotics, or fiber alone.",
    Comparison: "Include most comparisons. Exclude studies with no comparator and fiber-based placebo (e.g., inulin).",
    Outcome: "Any adverse events or any health-related outcomes.",
    Study_type: "Randomized controlled trials, non-randomized controlled trials (including quasi-experimental and controlled before-and-after studies), uncontrolled trials, Mendelian randomization studies, cohort studies, case-control and nested case-control studies, case reports/case studies, cross-sectional studies, meta-analyses, systematic reviews.",
  },
};
function fwDef(key) { return S.frameworks.find((f) => f.key === key); }
function currentElements() {
  if (S.fw === "CUSTOM") {
    const seen = new Set();
    return $("customElements").value.split("\n").map((s) => s.trim()).filter(Boolean).map((label) => {
      const base = label.replace(/[^A-Za-z0-9]+/g, "_").replace(/^_|_$/g, "") || "Element";
      let key = base, i = 2;
      while (seen.has(key)) key = `${base}_${i++}`;   // same rule as frameworks.resolve_elements
      seen.add(key);
      return { key, letter: label[0].toUpperCase(), label };
    });
  }
  return fwDef(S.fw).elements;
}
function renderFrameworks() {
  $("fwGrid").innerHTML = S.frameworks.map((f) => `<button class="fw ${f.key === S.fw ? "active" : ""}" data-k="${f.key}"><b>${esc(f.name)}</b><span>${esc(f.use)}</span></button>`).join("");
  $("fwGrid").querySelectorAll(".fw").forEach((b) => b.addEventListener("click", () => { saveCriteria(); S.fw = b.dataset.k; store.set("fw", S.fw); renderFrameworks(); }));
  $("customEditor").classList.toggle("hidden", S.fw !== "CUSTOM");
  $("fwUse").textContent = "· " + fwDef(S.fw).use;
  renderCriteriaFields();
}
function renderCriteriaFields() {
  const saved = store.get("criteria", {});
  const els = currentElements();
  $("criteriaFields").innerHTML = els.length ? els.map((e) => `<label><span class="letter">${esc(e.letter)}</span>${esc(e.label)}
    <textarea rows="2" data-el="${esc(e.key)}" placeholder="Include… / Exclude…">${esc(saved[e.key] || "")}</textarea></label>`).join("")
    : `<p class="muted">Add at least one element above.</p>`;
  $("criteriaFields").querySelectorAll("textarea").forEach((t) => t.addEventListener("input", saveCriteria));
}
function saveCriteria() {
  const saved = store.get("criteria", {});
  $("criteriaFields").querySelectorAll("textarea").forEach((t) => { saved[t.dataset.el] = t.value; });
  store.set("criteria", saved);
}
function criteriaPayload() {
  const crit = {};
  $("criteriaFields").querySelectorAll("textarea").forEach((t) => { crit[t.dataset.el] = t.value; });
  return crit;
}

// ---------------------------------------------------------- CSV upload
function fillSelect(sel, cols, value, allowNone) {
  sel.innerHTML = (allowNone ? `<option value="">(none)</option>` : "") + cols.map((c) => `<option>${esc(c)}</option>`).join("");
  sel.value = value || "";
}
$("csvFile").addEventListener("change", async (e) => {
  const f = e.target.files[0]; if (!f) return;
  const fd = new FormData(); fd.append("file", f);
  $("csvInfo").textContent = "Reading…";
  try { setCsvUpload(await api("/api/upload/csv", { form: fd })); }
  catch (err) { $("csvInfo").textContent = ""; toast(err.message, true); }
  e.target.value = "";
});
function setCsvUpload(r) {
  S.csv = r;
  $("csvInfo").innerHTML = `<b>${esc(r.filename)}</b>: ${num(r.n_rows)} records` +
    (r.format && r.format !== "csv" ? ` <span class="pill">${esc(r.format_title)}</span>` : `, ${r.columns.length} columns`) + ".";
  fillSelect($("colId"), r.columns, r.guess.id, true);
  fillSelect($("colTitle"), r.columns, r.guess.title);
  fillSelect($("colAbstract"), r.columns, r.guess.abstract);
  fillSelect($("colHuman"), r.columns, r.guess.human, true);
  $("colMap").classList.remove("hidden");
  $("taTargetN").placeholder = r.n_rows;
  loadHumanValues();
  updateWholeReview();
}
async function loadHumanValues() {
  const col = $("colHuman").value;
  if (!col || !S.csv) { $("humanValues").innerHTML = ""; return; }
  const r = await api(`/api/upload/${S.csv.upload_id}/values?col=${encodeURIComponent(col)}`);
  $("humanValues").innerHTML = `Tick the values that mean the record <b>should be included</b> at this stage:<div class="chips">` +
    r.values.map((v) => {
      const guess = /include/i.test(v.value) || /^full_text/i.test(v.value) || /^(yes|1|true)$/i.test(v.value);
      return `<label class="chip"><input type="checkbox" value="${esc(v.value)}" ${guess ? "checked" : ""}>${esc(v.value || "(blank)")} <span class="muted">${v.count}</span></label>`;
    }).join("") + "</div>";
}
$("colHuman").addEventListener("change", loadHumanValues);

// ---------------------------------------------------------- PDF upload
async function uploadPdfList(fileList, input) {
  const files = [...fileList].filter((f) => /\.pdf$/i.test(f.name) && !f.name.startsWith("._"));
  if (input) input.value = "";
  if (!files.length) return toast("No PDF files found in that selection.", true);
  const fd = new FormData(); files.forEach((f) => fd.append("files", f, f.webkitRelativePath || f.name));
  const mb = files.reduce((a, f) => a + f.size, 0) / 1e6;
  $("pdfInfo").textContent = `Uploading ${files.length} PDF(s) (${mb.toFixed(0)} MB)…`;
  try { setPdf(await api("/api/upload/pdfs", { form: fd })); $("pdfFolder").value = ""; }
  catch (err) { $("pdfInfo").textContent = ""; toast(err.message, true); }
}
$("pdfFiles").addEventListener("change", (e) => uploadPdfList(e.target.files, e.target));
$("pdfDirInput").addEventListener("change", (e) => uploadPdfList(e.target.files, e.target));
async function loadFolder(path) {
  $("pdfInfo").textContent = "Reading folder…";
  try {
    const r = await api("/api/pdf-folder", { body: { path } });
    $("pdfFolder").value = r.folder; store.set("pdfFolder", r.folder); setPdf(r);
    if (r.warnings && r.warnings.length) toast(`Some subfolders could not be read: ${r.warnings[0]}`, true);
  } catch (err) { $("pdfInfo").textContent = ""; toast(err.message, true); }
}
$("pdfFolderBtn").addEventListener("click", () => loadFolder($("pdfFolder").value));
$("pdfFolder").addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); loadFolder($("pdfFolder").value); } });
$("chooseFolderBtn").addEventListener("click", async () => {
  const b = $("chooseFolderBtn"); busy(b, true, "Waiting for the folder dialog…");
  try { const r = await api("/api/choose-folder", { method: "POST" }); if (r.path) await loadFolder(r.path); }
  catch (err) { toast(err.message, true); } finally { busy(b, false); }
});
function setPdf(r) {
  S.pdf = r;
  $("pdfInfo").innerHTML = `<b>${num(r.n_files)} PDF(s)</b> ready${r.folder ? ` from <code>${esc(r.folder)}</code>` : " (uploaded)"}.`;
  $("ftTargetN").placeholder = "from stage 1";
}

// --------------------------------------------------- example dataset (Juice)
function applyCriteria(c) {
  S.fw = c.framework || "PICOS"; store.set("fw", S.fw);
  store.set("criteria", { ...store.get("criteria", {}), ...(c.criteria || {}) });
  if (c.additional_criteria !== undefined) { $("additionalCriteria").value = c.additional_criteria; store.set("f.additionalCriteria", c.additional_criteria); }
  if (c.inclusive !== undefined) { $("inclusive").checked = !!c.inclusive; store.set("f.inclusive", !!c.inclusive); }
  if (c.missing_threshold !== undefined) { $("missingThreshold").value = c.missing_threshold; store.set("f.missingThreshold", String(c.missing_threshold)); }
  renderFrameworks();
}
async function loadExampleData(stage, btn) {
  try {
    busy(btn, true, "Loading…");
    const r = await api(`/api/examples/juice/${stage}`, { method: "POST", body: {} });
    const hasCriteria = Object.values(criteriaPayload()).some((v) => v.trim());
    const label = stage === "ta" ? "title/abstract" : "full-text";
    if (!hasCriteria || confirm(`Also replace the criteria in tab 2 with the Juice review's original ${label} criteria? (Recommended for this example.)`)) applyCriteria(r.criteria);
    if (stage === "ta") {
      setCsvUpload(r);
      if (r.exclusion_keywords) { $("exclKeywords").value = r.exclusion_keywords.split(",").join(", "); store.set("f.exclKeywords", $("exclKeywords").value); }
      if (r.human) {
        $("colHuman").value = r.human.column;
        await loadHumanValues();
        $("humanValues").querySelectorAll("input").forEach((i) => { i.checked = r.human.include.includes(i.value); });
      }
    } else setPdf(r);
    toast(`Example loaded. ${r.note}`);
  } catch (err) { toast(err.message, true); } finally { busy(btn, false); }
}

// --------------------------------------------------------- job settings
function commonSettings() {
  saveCriteria();
  return {
    framework: S.fw,
    custom_elements: S.fw === "CUSTOM" ? currentElements().map((e) => e.label) : undefined,
    criteria: criteriaPayload(),
    additional_criteria: $("additionalCriteria").value,
    inclusive: $("inclusive").checked,
    missing_threshold: parseInt($("missingThreshold").value || "0", 10),
    price_overrides: S.priceOverrides,
  };
}
function taSettings(extra = {}) {
  if (!S.csv) throw new Error("Upload a records CSV in the Title/Abstract tab first.");
  const human = $("colHuman").value;
  return {
    ...commonSettings(),
    upload_id: S.csv.upload_id,
    columns: { id: $("colId").value, title: $("colTitle").value, abstract: $("colAbstract").value, human },
    human_include_values: human ? [...$("humanValues").querySelectorAll("input:checked")].map((i) => i.value) : null,
    exclusion_keywords: $("exclKeywords").value.split(",").map((s) => s.trim()).filter(Boolean),
    min_abstract_words: parseInt($("minWords").value || "0", 10),
    max_abstract_words: parseInt($("maxWords").value || "0", 10),
    batch_size: parseInt($("batchSize").value || "2", 10),
    workers: parseInt($("workers").value || "50", 10),
    ...extra,
  };
}
function ftSettings(extra = {}) {
  if (!S.pdf) throw new Error("Load PDFs in the Full text tab first.");
  return {
    ...commonSettings(), upload_id: S.pdf.upload_id,
    strip_references: $("stripRefs").checked,
    max_chars: parseInt($("maxChars").value || "0", 10),
    workers: parseInt($("ftWorkers").value || "50", 10),
    ...extra,
  };
}
function validateCommon(stage = "ta") {
  if (!currentModelId()) throw new Error("Choose a model in tab 1.");
  if (stage === "ft" && ftDifferent() && !pickerModelId("ftm")) throw new Error("Choose the full-text model in tab 1.");
  if (!currentElements().length) throw new Error("Define your framework elements in tab 2.");
  const crit = criteriaPayload();
  if (!Object.values(crit).some((v) => v.trim())) throw new Error("Write at least one criterion in tab 2.");
  validateReviewers(stage);
}

// ------------------------------------------------------------- run jobs
async function startJob(kind, settings, mountId, btn) {
  try {
    validateCommon(kind); persistModelFields();
    busy(btn, true, "Starting…");
    const r = await api("/api/jobs", { body: { kind, settings, model: modelPayloadFor(kind), reviewers: reviewersPayload(kind) } });
    toast(settings.pilot ? "Pilot started" : "Screening started");
    watchJob(r.job_id, mountId);
    return r.job_id;
  } catch (err) { toast(err.message, true); } finally { busy(btn, false); }
}
function watchJob(id, mountId) {
  const mount = $(mountId);
  const tick = async () => {
    let j; try { j = await api(`/api/jobs/${id}`); } catch { return setTimeout(tick, 3000); }
    S.jobs[id] = j;
    if (mount) mount.innerHTML = jobCard(j);
    bindJobCard(mount, j);
    refreshRuns();
    if (["done", "error", "cancelled"].includes(j.status)) {
      onJobFinished(j);
      if (mount && !/PilotStatus$/.test(mountId)) {
        const full = await api(`/api/jobs/${id}?full=1`);
        mount.innerHTML = jobCard(full) + resultsTable(full);
        bindJobCard(mount, full); bindResultsFilter(mount, full);
      }
      return;
    }
    setTimeout(tick, 1500);
  };
  tick();
}
function jobCard(j) {
  const pctDone = j.total ? (100 * j.done / j.total) : 0;
  const s = j.summary || {};
  const title = `${j.pilot ? "Pilot · " : ""}${j.kind === "ta" ? "Title/abstract" : "Full-text"} screening`;
  let extra = "";
  if (s.reviewers) extra += reviewersBlock(s.reviewers);
  else if (j.review_stats && j.reviewers) extra += `<p class="small muted">Two reviewers: ${num(j.review_stats.agreed)} agreed, ${num(j.review_stats.conflicts)} conflicts so far.</p>`;
  if (s.agreement) extra += agreementBlock(s.agreement);
  if (j.status === "error" && j.message) extra += `<div class="callout">${esc(j.message)}</div>`;
  return `<div class="card job" data-id="${j.id}">
    <div class="row between"><h3>${title} <span class="muted small">· ${esc(j.model)}</span></h3>
      <span class="status ${j.status}">${j.status}</span></div>
    <div class="progress"><div style="width:${pctDone.toFixed(1)}%"></div></div>
    <div class="stats">
      ${stat("Processed", `${num(j.done)} / ${num(j.total)}`)}
      ${stat("Input tokens", num(j.in_tokens))}
      ${stat("Output tokens", num(j.out_tokens))}
      ${stat("Cost so far", money(j.cost))}
      ${stat("Elapsed", dur(j.elapsed))}
      ${s.n_include !== undefined ? stat("AI includes", `${num(s.n_include)} (${pct(s.include_rate)})`) : ""}
      ${j.n_errors ? stat("Errors / retries", num(j.n_errors)) : ""}
    </div>
    ${extra}
    <details><summary>Log</summary><div class="log">${esc((j.log || []).join("\n"))}</div></details>
    <div class="row">
      ${["running", "queued"].includes(j.status) ? `<button class="danger small-btn" data-act="cancel">Cancel</button>` : ""}
      ${["done", "error", "cancelled"].includes(j.status) ? `<span class="small muted">Downloads:</span> <span class="dl small" data-id="${j.id}">loading…</span>` : ""}
    </div>
    ${["done", "error", "cancelled"].includes(j.status) ? `<div class="export-row small" data-csv="${j.id}">
      <b>Results CSV</b> <span class="muted">extracted ${esc(fwLabel())} elements, AI decision and rationale for each ${j.kind === "ta" ? "record" : "article"}:</span>
      <select data-x="decision"><option value="all">All ${j.kind === "ta" ? "records" : "articles"}</option><option value="Include">AI includes</option><option value="Exclude">AI excludes</option></select>
      <a class="primary small-btn filebtn" data-x="link" href="/api/jobs/${j.id}/results.csv">Download CSV</a>
    </div>${citeNudge()}` : ""}
    ${j.kind === "ta" && ["done", "cancelled"].includes(j.status) ? `<div class="export-row small" data-export="${j.id}">
      <span class="muted">Export records for your reference manager:</span>
      <select data-x="decision"><option value="Include">AI includes</option><option value="Exclude">AI excludes</option><option value="all">All records</option></select>
      <select data-x="format">${writableFormats().map((f) => `<option value="${f.id}">${esc(f.title)}</option>`).join("")}</select>
      <a class="secondary small-btn filebtn" data-x="link" href="#">Download</a>
      <span class="muted">The AI decision is added as a label, a keyword and a note.</span>
    </div>` : ""}
  </div>`;
}
function reviewersBlock(r) {
  const res = r.conflict === "arbiter"
    ? `arbiter ${esc(r.arbiter)}: ${num(r.arbiter_include)} included, ${num(r.arbiter_exclude)} excluded${r.arbiter_failed ? `, ${num(r.arbiter_failed)} no decision (included)` : ""}`
    : `${num(r.included_on_conflict)} included`;
  const cost = Object.entries(r.cost_by_reviewer || {}).map(([k, v]) => `${({ primary: "reviewer 1", second: "reviewer 2", arbiter: "arbiter" })[k]} ${money(v)}`).join(" · ");
  return `<div class="callout info"><b>Two AI reviewers</b>: ${esc(r.primary)} + ${esc(r.second)}${r.mode === "check" ? " (checking reviewer 1's extraction and decision)" : ""}
    <div class="stats">${stat("Agreed", num(r.agreed))}${stat("Conflicts", `${num(r.conflicts)} (${pct(r.conflict_rate)})`)}</div>
    <span class="small">Conflicts: ${res}. Cost: ${cost}.</span></div>`;
}
function writableFormats() { return (S.formats || []).filter((f) => f.write && f.id !== "endnoteEnlX"); }
function stat(k, v) { return `<div class="stat"><div class="k">${k}</div><div class="v">${v}</div></div>`; }
function agreementBlock(a) {
  return `<div class="callout info"><b>Agreement with human decisions</b> (n = ${a.n}; AI “Include” = positive)
    <div class="stats">${stat("Sensitivity (recall)", pct(a.sensitivity))}${stat("Specificity", pct(a.specificity))}
    ${stat("PPV (precision)", pct(a.ppv))}${stat("NPV", pct(a.npv))}${stat("F1", a.f1 === null ? "–" : a.f1.toFixed(3))}
    ${stat("Workload saved", pct(a.workload_saved))}</div>
    <span class="small">TP ${a.tp} · FP ${a.fp} · TN ${a.tn} · FN ${a.fn}</span></div>`;
}
function fwLabel() { const f = fwDef(S.fw); return f ? f.key : "framework"; }
function bindJobCard(mount, j) {
  if (!mount) return;
  mount.querySelectorAll(`[data-csv="${j.id}"]`).forEach((row) => {
    const sel = row.querySelector('[data-x="decision"]');
    const upd = () => { row.querySelector('[data-x="link"]').href = `/api/jobs/${j.id}/results.csv?decision=${sel.value}`; };
    sel.addEventListener("change", upd); upd();
  });
  mount.querySelectorAll(`[data-export="${j.id}"]`).forEach((row) => {
    const upd = () => {
      const fmt = row.querySelector('[data-x="format"]').value, dec = row.querySelector('[data-x="decision"]').value;
      row.querySelector('[data-x="link"]').href = `/api/jobs/${j.id}/export?format=${fmt}&decision=${dec}`;
    };
    row.querySelectorAll("select").forEach((sel) => sel.addEventListener("change", upd)); upd();
  });
  const c = mount.querySelector(`[data-act="cancel"]`);
  if (c) c.onclick = () => api(`/api/jobs/${j.id}/cancel`, { method: "POST" }).then(() => toast("Cancelling…"));
  mount.querySelectorAll(`.dl[data-id="${j.id}"]`).forEach(async (el) => {
    const r = await api(`/api/jobs/${j.id}/files`);
    el.innerHTML = r.files.map((f) => `<a href="/api/jobs/${j.id}/download/${encodeURIComponent(f)}">${esc(f)}</a>`).join(" · ")
      + ` <span class="muted">(saved in ${esc(r.folder)})</span>`;
  });
}
function resultsTable(j) {
  const rows = j.rows || [];
  if (!rows.length) return "";
  const cols = Object.keys(rows[0]).filter((c) => !["abstract"].includes(c));
  return `<div class="card"><div class="row between"><h3>Results</h3>
    <div class="filter-row"><select data-f="dec"><option value="">All decisions</option><option>Include</option><option>Exclude</option><option>Error</option><option>Not screened</option></select>
    <input data-f="q" placeholder="Search…"></div></div>
    <div class="table-wrap"><table><thead><tr>${cols.map((c) => `<th>${esc(c)}</th>`).join("")}</tr></thead><tbody data-tbody></tbody></table></div>
    <p class="muted small" data-count></p></div>`;
}
function bindResultsFilter(mount, j) {
  const rows = j.rows || []; if (!rows.length) return;
  const cols = Object.keys(rows[0]).filter((c) => !["abstract"].includes(c));
  const tb = mount.querySelector("[data-tbody]"); const dec = mount.querySelector(`[data-f="dec"]`); const q = mount.querySelector(`[data-f="q"]`);
  const draw = () => {
    const d = dec.value; const s = q.value.toLowerCase();
    const shown = rows.filter((r) => (!d || r.AI_Decision === d) && (!s || JSON.stringify(r).toLowerCase().includes(s)));
    tb.innerHTML = shown.slice(0, 500).map((r) => `<tr>${cols.map((c) => c === "AI_Decision"
      ? `<td class="dec-${esc(String(r[c]).replace(/\s+/g, "-"))}">${esc(r[c])}</td>` : `<td><div class="clip">${esc(r[c])}</div></td>`).join("")}</tr>`).join("");
    mount.querySelector("[data-count]").textContent = `Showing ${Math.min(shown.length, 500)} of ${shown.length} matching rows (${rows.length} total). Download the CSV for everything.`;
  };
  dec.onchange = draw; q.oninput = draw; draw();
}

// ------------------------------------------------------- cost estimator
function onJobFinished(j) {
  if (!j.pilot || !j.summary) return;
  if (j.kind === "ta") S.taPilot = { ...j.summary, job_id: j.id, model: j.model, source: "pilot" };
  else S.ftPilot = { ...j.summary, job_id: j.id, model: j.model, source: "pilot" };
  renderCostResults(); updateWholeReview(true);
}
function pilotKind(kind) { return kind === "ta" ? "taPilot" : "ftPilot"; }
async function runPilot(kind, btn) {
  let settings;
  try {
    settings = kind === "ta"
      ? taSettings({ pilot: true, pilot_n: +$("taPilotN").value || 30, seed: +$("taSeed").value || 2023, target_n: +$("taTargetN").value || (S.csv && S.csv.n_rows) })
      : ftSettings({ pilot: true, pilot_n: +$("ftPilotN").value || 5, seed: +$("ftSeed").value || 2023, target_n: +$("ftTargetN").value || expectedFullTexts() || (S.pdf && S.pdf.n_files) });
  } catch (err) { return toast(err.message, true); }
  showTab("cost");
  await startJob(kind, settings, kind === "ta" ? "taPilotStatus" : "ftPilotStatus", btn);
}
async function runQuick(kind, btn) {
  try {
    validateCommon(kind);
    const settings = kind === "ta" ? taSettings() : ftSettings();
    busy(btn, true, "Estimating…");
    const target = kind === "ta" ? (+$("taTargetN").value || null) : (+$("ftTargetN").value || expectedFullTexts() || null);
    const mp = modelPayloadFor(kind);
    const r = await api("/api/estimate/quick", { body: { kind, settings, model: mp, target_n: target, price_overrides: S.priceOverrides } });
    const cur = r.by_model.find((m) => m.provider === mp.provider && m.model === mp.model);
    const extra = reviewersExtraPerRecord(kind, r.in_tokens_per_record, r.out_tokens_per_record);
    const perRec = (r.in_tokens_per_record * (+mp.input_price || 0) + r.out_tokens_per_record * (+mp.output_price || 0)) / 1e6 + extra;
    const summary = { source: "quick", model: mp.model + reviewersLabel(kind), reviewers_note: extra ? `Includes reviewer 2${reviewersPayload(kind).arbiter ? ` and the arbiter on an assumed ${Math.round(ASSUMED_CONFLICT_RATE * 100)}% of records` : ""}.` : "", n_records: r.n_records, cost_per_record: perRec, in_tokens_per_record: r.in_tokens_per_record,
      out_tokens_per_record: r.out_tokens_per_record, projection: { target_n: r.target_n, cost: perRec * r.target_n, input_tokens: r.input_tokens, output_tokens: r.output_tokens, by_model: r.by_model }, n_pre_ai_excluded: r.n_pre_ai_excluded, _cur: cur };
    if (kind === "ta" && S.taPilot && S.taPilot.source === "pilot" && !confirm("Replace the title/abstract pilot result with a quick estimate?")) return;
    if (kind === "ft" && S.ftPilot && S.ftPilot.source === "pilot" && !confirm("Replace the full-text pilot result with a quick estimate?")) return;
    S[pilotKind(kind)] = summary;
    showTab("cost"); renderCostResults(); updateWholeReview(true);
  } catch (err) { toast(err.message, true); } finally { busy(btn, false); }
}
function expectedFullTexts() {
  const p = S.taPilot; if (!p || p.include_rate === undefined || p.include_rate === null) return null;
  const n = (p.projection && p.projection.target_n) || (S.csv && S.csv.n_rows);
  return n ? Math.round(p.include_rate * n) : null;
}
function renderCostResults() {
  const parts = [];
  if (S.taPilot) parts.push(costBlock("ta", S.taPilot));
  if (S.ftPilot) parts.push(costBlock("ft", S.ftPilot));
  $("costResults").innerHTML = parts.join("");
  ["ta", "ft"].forEach((k) => {
    const inp = $(`reproj-${k}`); if (!inp) return;
    inp.addEventListener("change", () => reproject(k, +inp.value));
  });
}
function costBlock(kind, p) {
  const label = kind === "ta" ? "Title/abstract" : "Full text";
  const unit = kind === "ta" ? "record" : "article";
  const proj = p.projection || {};
  const isQuick = p.source === "quick";
  const ci = proj.cost_ci ? `95% CI ${money(proj.cost_ci[0])} – ${money(proj.cost_ci[1])}` : (isQuick ? "rough estimate, no API calls" : "");
  const maxCost = Math.max(...(proj.by_model || []).map((m) => m.cost), 1e-9);
  const table = (proj.by_model || []).map((m) => `<tr class="${m.current ? "current" : ""}">
      <td>${esc(m.provider_label.split(" (")[0])}</td><td>${esc(m.label)}${m.reasoning ? `<span class="tag">reasoning</span>` : ""}${m.current ? ` <b>(selected)</b>` : ""}</td>
      <td class="num">${money(m.input_price)} / ${money(m.output_price)}</td>
      <td class="num">${money(m.cost)}</td><td style="width:28%"><div class="bar" style="width:${(100 * m.cost / maxCost).toFixed(1)}%"></div></td></tr>`).join("");
  return `<div class="card">
    <div class="row between"><h3>${label}: ${isQuick ? "quick estimate" : "pilot result"} <span class="muted small">· ${esc(p.model)}</span></h3>
    <label class="small" style="margin:0">Project to <input id="reproj-${kind}" type="number" min="1" value="${proj.target_n || ""}" style="display:inline-block;width:110px"> ${unit}s</label></div>
    <div class="projection">
      <div class="big-number">${money(proj.cost)}<span class="sub">projected total for ${num(proj.target_n)} ${unit}s${ci ? " · " + ci : ""}</span></div>
      <div class="big-number">${money(p.cost_per_record)}<span class="sub">per ${unit} ${isQuick ? "(estimated)" : "(incl. retries)"}</span></div>
      <div class="big-number">${num(p.in_tokens_per_record)} / ${num(p.out_tokens_per_record)}<span class="sub">input / output tokens per ${unit}</span></div>
      ${proj.time_sec ? `<div class="big-number">${dur(proj.time_sec)}<span class="sub">projected run time at the same parallelism</span></div>` : ""}
      ${kind === "ta" && proj.expected_includes !== undefined ? `<div class="big-number">${num(proj.expected_includes)}<span class="sub">expected AI includes → full texts (${pct(p.include_rate)} include rate)</span></div>` : ""}
    </div>
    ${kind === "ft" && p.include_rate !== null && p.include_rate !== undefined ? `<p class="small">Pilot include rate at full text: ${pct(p.include_rate)}.</p>` : ""}
    ${!isQuick ? `<p class="small muted">Pilot: ${num(p.n_records)} ${unit}s (${num(p.n_ai || 0)} sent to the model${p.n_pre_ai_excluded ? `, ${num(p.n_pre_ai_excluded)} excluded before AI at no cost` : ""}${p.n_errors ? `, ${p.n_errors} not completed` : ""}), actual spend ${money(p.cost)}.</p>` : `<p class="small muted">Assumes ~4 characters per token and the output length set on the server (${num(p.out_tokens_per_record)} tokens per ${unit}). Run a pilot for measured numbers.</p>`}
    ${p.reviewers_note ? `<p class="small"><span class="tag">2 reviewers</span> ${esc(p.reviewers_note)} The model comparison below prices one model only.</p>` : ""}
    ${p.reviewers ? reviewersBlock(p.reviewers) : ""}
    ${p.agreement ? agreementBlock(p.agreement) : ""}
    ${proj.note ? `<p class="small muted">${esc(proj.note)}</p>` : ""}
    ${(proj.by_model || []).length ? `<details ${isQuick ? "open" : ""}><summary>Compare models using the same token counts</summary>
      <div class="callout">Re-pricing assumes every model uses the same number of tokens as the ${isQuick ? "estimate" : "pilot model"}. In practice tokenizers differ by roughly ±30%, and reasoning models can produce many more output tokens. Run a short pilot with the model you plan to use before committing.</div>
      <div class="table-wrap"><table><thead><tr><th>Provider</th><th>Model</th><th class="num">$/1M in / out</th><th class="num">Projected</th><th></th></tr></thead><tbody>${table}</tbody></table></div>
    </details>` : ""}
  </div>`;
}
async function reproject(kind, target) {
  const p = S[pilotKind(kind)]; if (!p || !target) return;
  if (p.source === "quick") {
    const f = target / (p.projection.target_n || 1);
    p.projection = { ...p.projection, target_n: target, cost: p.cost_per_record * target,
      input_tokens: p.projection.input_tokens * f, output_tokens: p.projection.output_tokens * f,
      by_model: p.projection.by_model.map((m) => ({ ...m, cost: m.cost * f })) };
  } else {
    try { p.projection = await api("/api/estimate/reproject", { body: { job_id: p.job_id, target_n: target, price_overrides: S.priceOverrides } }); }
    catch (err) { return toast(err.message, true); }
  }
  renderCostResults(); updateWholeReview(true);
}
function updateWholeReview(fromPilots = false) {
  if (fromPilots || !$("wrN").value) {
    const n = (S.taPilot && S.taPilot.projection && S.taPilot.projection.target_n) || (S.csv && S.csv.n_rows) || "";
    if (n) $("wrN").value = n;
    if (S.taPilot && S.taPilot.cost_per_record !== undefined) $("wrTaPer").value = (+S.taPilot.cost_per_record).toFixed(6);
    const ft = expectedFullTexts() || (S.ftPilot && S.ftPilot.projection && S.ftPilot.projection.target_n);
    if (ft) $("wrFtN").value = ft;
    if (S.ftPilot && S.ftPilot.cost_per_record !== undefined) $("wrFtPer").value = (+S.ftPilot.cost_per_record).toFixed(5);
  }
  const ta = (+$("wrN").value || 0) * (+$("wrTaPer").value || 0);
  const ft = (+$("wrFtN").value || 0) * (+$("wrFtPer").value || 0);
  const runs = Math.max(1, +$("wrRuns").value || 1);
  const margin = 1 + (+$("wrMargin").value || 0) / 100;
  const total = (ta + ft) * runs * margin;
  $("wrOut").innerHTML = (ta || ft)
    ? `${money(total)}<span class="sub">title/abstract ${money(ta)} + full text ${money(ft)}${runs > 1 ? ` × ${runs} runs` : ""} + ${$("wrMargin").value || 0}% margin</span>`
    : `<span class="sub">Run a pilot or quick estimate, or type the numbers above.</span>`;
}
["wrN", "wrTaPer", "wrFtN", "wrFtPer", "wrMargin", "wrRuns"].forEach((id) => $(id).addEventListener("input", () => updateWholeReview(false)));

// --------------------------------------------------- import & deduplicate
S.lib = null; S.dd = null; S.ddSeparate = new Set();
const REASONS = { doi: "same DOI", "title+authors": "same title & authors", "isbn+title": "same ISBN & title", linked: "linked via another duplicate" };
function renderFormatsTable() {
  $("formatsTable").innerHTML = `<tr><th>Format</th><th>Extensions</th><th>Import</th><th>Export</th><th>Typical source</th></tr>` +
    (S.formats || []).map((f) => `<tr><td>${esc(f.title)}</td><td>${esc(f.ext.join(", "))}</td><td>${f.read ? "✓" : "–"}</td><td>${f.write ? "✓" : "–"}</td><td class="small">${esc(f.note || "")}</td></tr>`).join("");
}
$("libFiles").addEventListener("change", async (e) => {
  const files = [...e.target.files]; if (!files.length) return;
  const fd = new FormData(); files.forEach((f) => fd.append("files", f, f.name));
  if (S.lib) fd.append("library_id", S.lib.library_id);
  $("libTotal").textContent = `Reading ${files.length} file(s)…`;
  try {
    S.lib = await api("/api/library/import", { form: fd });
    S.dd = null; S.ddSeparate = new Set(); $("ddResults").innerHTML = "";
    renderLibFiles();
  } catch (err) { $("libTotal").textContent = ""; toast(err.message, true); }
  e.target.value = "";
});
function renderLibFiles() {
  const L = S.lib;
  $("libFilesWrap").classList.toggle("hidden", !L);
  $("libClear").classList.toggle("hidden", !L);
  $("ddRun").disabled = !L;
  if (!L) { $("libTotal").textContent = ""; return; }
  $("libFilesTable").innerHTML = `<tr><th>File</th><th>Format</th><th class="num">Records</th><th class="num">With DOI</th><th class="num">With abstract</th></tr>` +
    L.files.map((f) => `<tr><td>${esc(f.name)}</td><td>${esc(f.format_title)}</td><td class="num">${num(f.count)}</td><td class="num">${num(f.with_doi)}</td><td class="num">${num(f.with_abstract)}</td></tr>`).join("");
  $("libTotal").innerHTML = `<b>${num(L.n_refs)}</b> records from ${L.files.length} file(s).`;
}
$("libClear").addEventListener("click", async () => {
  if (S.lib) await api(`/api/library/${S.lib.library_id}/clear`, { method: "POST" }).catch(() => {});
  S.lib = null; S.dd = null; $("ddResults").innerHTML = ""; renderLibFiles();
});
$("ddRun").addEventListener("click", async () => {
  if (!S.lib) return;
  busy($("ddRun"), true, "Comparing records…");
  try {
    S.ddSeparate = new Set();
    S.dd = await api(`/api/library/${S.lib.library_id}/dedupe`, { body: {
      match_doi: $("ddDoi").checked, doi_sanity_check: $("ddDoiCheck").checked, match_isbn: $("ddIsbn").checked,
      strict_authors: $("ddStrict").checked, jaro_winkler_min: $("ddJw").value, levenshtein_max: $("ddLev").value } });
    renderDedupe();
  } catch (err) { toast(err.message, true); } finally { busy($("ddRun"), false); }
});
function recLine(r, role, extra = "") {
  return `<div class="dd-rec ${role}${S.ddSeparate.has(r.index) ? " separated" : ""}">
    <div>${role === "keep" ? `<span class="pill keep" title="Kept">✓</span>` : `<input type="checkbox" data-sep="${r.index}" title="Not a duplicate: keep this record" ${S.ddSeparate.has(r.index) ? "checked" : ""}>`}</div>
    <div><div class="t">${esc(r.title || "(no title)")}</div>
      <div class="m">${esc([r.authors, r.year, r.journal].filter(Boolean).join(" · "))}${r.doi ? ` · doi:${esc(r.doi)}` : ""}</div>
      <div class="m">From ${esc(r.source)} · row ${r.index + 1}${r.has_abstract ? "" : " · no abstract"}${extra}</div></div>
    <div>${role === "keep" ? `<span class="pill keep">kept</span>` : `<span class="pill">${esc(REASONS[r.reason] || r.reason)}</span>`}</div></div>`;
}
function renderDedupe(filter = "") {
  const d = S.dd; if (!d) return;
  const q = filter.toLowerCase();
  const groups = d.groups.filter((g) => !q || JSON.stringify(g).toLowerCase().includes(q));
  const reasons = Object.entries(d.by_reason).map(([k, v]) => `<span class="chip">${esc(REASONS[k] || k)} <b>${num(v)}</b></span>`).join("");
  $("ddResults").innerHTML = `<div class="card">
    <div class="stats">${stat("Imported", num(d.n_input))}${stat("Duplicates found", num(d.n_duplicates))}${stat("Unique records", num(d.n_unique))}${stat("Duplicate groups", num(d.groups.length))}</div>
    <div class="chips">${reasons || `<span class="muted small">No duplicates found.</span>`}</div>
    <div class="export-row" style="margin-top:12px">
      <select id="ddFormat">${writableFormats().map((f) => `<option value="${f.id}">${esc(f.title)}</option>`).join("")}</select>
      <a class="primary small-btn filebtn" id="ddExportUnique" href="#">Download unique records</a>
      <a class="secondary small-btn filebtn" id="ddExportReport" href="/api/library/${S.lib.library_id}/export?which=report">Duplicates report (CSV)</a>
      <button class="primary small-btn" id="ddToScreening" type="button">Screen the ${num(d.n_unique)} unique records →</button>
    </div>
  </div>
  <div class="card">
    <div class="row between"><h3>Review duplicate groups</h3><input id="ddFilter" placeholder="Search titles, authors, DOIs…" style="max-width:280px;margin:0" value="${esc(filter)}"></div>
    <p class="muted small">Tick a record to keep it as a separate study (not a duplicate). Counts and exports update straight away.${d.groups.length > 300 ? " Showing the first 300 matching groups." : ""}</p>
    <div class="dd-list">${groups.slice(0, 300).map((g) => `<div class="dd-group">${recLine(g.keep, "keep")}${g.duplicates.map((x) => recLine(x, "dup",
        Object.keys(x.conflicts).length ? ` · differs in: ${esc(Object.keys(x.conflicts).join(", "))}` : "")).join("")}</div>`).join("") || `<p class="muted">No groups to show.</p>`}
    ${d.kept_separate.length ? `<h3 style="margin-top:14px">Kept as separate studies</h3>` + d.kept_separate.map((r) => `<div class="dd-group">${recLine({ ...r, reason: "kept separate" }, "dup")}</div>`).join("") : ""}
    </div>
  </div>`;
  const upd = () => { $("ddExportUnique").href = `/api/library/${S.lib.library_id}/export?which=unique&format=${$("ddFormat").value}`; };
  $("ddFormat").addEventListener("change", upd); upd();
  $("ddFilter").addEventListener("input", (e) => { const v = e.target.value; clearTimeout(renderDedupe._t); renderDedupe._t = setTimeout(() => { renderDedupe(v); const f = $("ddFilter"); f.focus(); f.setSelectionRange(v.length, v.length); }, 250); });
  $("ddResults").querySelectorAll("[data-sep]").forEach((cb) => cb.addEventListener("change", async () => {
    const i = +cb.dataset.sep;
    if (cb.checked) S.ddSeparate.add(i); else S.ddSeparate.delete(i);
    try { S.dd = await api(`/api/library/${S.lib.library_id}/review`, { body: { keep_separate: [...S.ddSeparate] } }); renderDedupe($("ddFilter").value); }
    catch (err) { toast(err.message, true); }
  }));
  $("ddToScreening").addEventListener("click", async () => {
    try { setCsvUpload(await api(`/api/library/${S.lib.library_id}/to-screening`, { method: "POST" })); showTab("ta"); toast(`${num(S.csv.n_rows)} unique records ready to screen`); }
    catch (err) { toast(err.message, true); }
  });
}

// ------------------------------------------------------------------ runs
async function refreshRuns() {
  const r = await api("/api/jobs").catch(() => ({ jobs: [] }));
  const n = r.jobs.length;
  $("runsBadge").textContent = n; $("runsBadge").classList.toggle("hidden", !n);
  if (!n) return;
  $("runsList").innerHTML = `<div class="table-wrap"><table><thead><tr><th>Started</th><th>Type</th><th>Model</th><th>Status</th><th class="num">Progress</th><th class="num">Cost</th><th></th></tr></thead><tbody>` +
    r.jobs.map((j) => `<tr><td>${esc(j.id.slice(0, 15).replace(/^(\d{4})(\d{2})(\d{2})-(\d{2})(\d{2})(\d{2})/, "$1-$2-$3 $4:$5:$6"))}</td>
      <td>${j.pilot ? "Pilot · " : ""}${j.kind === "ta" ? "Title/abstract" : "Full text"}</td><td>${esc(j.model)}</td>
      <td><span class="status ${j.status}">${j.status}</span></td><td class="num">${num(j.done)}/${num(j.total)}</td><td class="num">${money(j.cost)}</td>
      <td><button class="secondary small-btn" data-open="${j.id}">Open</button></td></tr>`).join("") + `</tbody></table></div>`;
  $("runsList").querySelectorAll("[data-open]").forEach((b) => b.onclick = () => watchJob(b.dataset.open, "runDetail"));
}

// ------------------------------------------------------------- wiring
function bind() {
  $("provider").addEventListener("change", () => { persistModelFields(); onProvider(); });
  $("modelSelect").addEventListener("change", () => onModel());
  $("customModel").addEventListener("input", () => onModel());
  ["priceIn", "priceOut"].forEach((id) => $(id).addEventListener("change", savePriceFromInputs));
  ["apiKey", "baseUrl", "temperature", "effort", "effortFt", "maxTokens", "rememberKey"].forEach((id) => $(id).addEventListener("change", persistModelFields));
  $("ftDiff").addEventListener("change", () => { store.set("ftDiff", $("ftDiff").checked); updateRvNote(); });
  $("tier").addEventListener("change", () => { store.set("tier", $("tier").value); onModel(true); });
  $("resetPrices").addEventListener("click", () => { S.priceOverrides = {}; store.set("priceOverrides", {}); renderPriceTable(); onModel(true); toast("Prices reset"); });
  $("testBtn").addEventListener("click", async () => {
    persistModelFields(); busy($("testBtn"), true, "Testing…"); $("testResult").textContent = "";
    try {
      const r = await api("/api/test-connection", { body: modelPayload() });
      $("testResult").innerHTML = `<span class="dec-Include">Connected.</span> ${num(r.input_tokens)} in / ${num(r.output_tokens)} out tokens, ${money(r.cost)}.`;
    } catch (err) { $("testResult").innerHTML = `<span class="dec-Exclude">${esc(err.message)}</span>`; } finally { busy($("testBtn"), false); }
  });
  $("loadExample").addEventListener("click", () => {
    S.fw = EXAMPLE.framework; store.set("fw", S.fw); store.set("criteria", { ...store.get("criteria", {}), ...EXAMPLE.criteria }); renderFrameworks(); toast("Example criteria loaded");
  });
  $("customElements").addEventListener("input", () => { store.set("customElements", $("customElements").value); renderCriteriaFields(); });
  ["additionalCriteria", "missingThreshold", "exclKeywords", "minWords", "maxWords", "batchSize", "workers", "maxChars", "ftWorkers"].forEach((id) =>
    $(id).addEventListener("change", () => store.set("f." + id, $(id).value)));
  ["inclusive", "stripRefs"].forEach((id) => $(id).addEventListener("change", () => store.set("f." + id, $(id).checked)));

  $("taRun").addEventListener("click", () => { try { startJob("ta", taSettings(), "taJob", $("taRun")); } catch (e) { toast(e.message, true); } });
  $("ftRun").addEventListener("click", () => { try { startJob("ft", ftSettings(), "ftJob", $("ftRun")); } catch (e) { toast(e.message, true); } });
  $("taPilot").addEventListener("click", () => runPilot("ta", $("taPilot")));
  $("ftPilot").addEventListener("click", () => runPilot("ft", $("ftPilot")));
  $("taPilot2").addEventListener("click", () => runPilot("ta", $("taPilot2")));
  $("ftPilot2").addEventListener("click", () => runPilot("ft", $("ftPilot2")));
  $("taQuick").addEventListener("click", () => runQuick("ta", $("taQuick")));
  $("ftQuick").addEventListener("click", () => runQuick("ft", $("ftQuick")));
  $("taQuick2").addEventListener("click", () => runQuick("ta", $("taQuick2")));
  $("rvOn").addEventListener("change", () => { saveRv(); updateRvNote(); });
  $("taExample").addEventListener("click", () => loadExampleData("ta", $("taExample")));
  $("ftExample").addEventListener("click", () => loadExampleData("ft", $("ftExample")));
  document.querySelectorAll('input[name="rvConflict"], input[name="rvMode"]').forEach((r) => r.addEventListener("change", () => { saveRv(); updateRvNote(); }));
  $("ftQuick2").addEventListener("click", () => runQuick("ft", $("ftQuick2")));
}
function restoreFields(defaultKeywords) {
  const adv = store.get("adv", null);
  if (adv) { $("temperature").value = adv.temperature; $("effort").value = adv.effort; $("effortFt").value = adv.effortFt || "medium"; $("maxTokens").value = adv.maxTokens; }
  $("rememberKey").checked = store.get("rememberKey", false);
  $("exclKeywords").value = defaultKeywords.join(", ");
  ["additionalCriteria", "missingThreshold", "exclKeywords", "minWords", "maxWords", "batchSize", "workers", "maxChars", "ftWorkers"].forEach((id) => {
    const v = store.get("f." + id, null); if (v !== null) $(id).value = v;
  });
  ["inclusive", "stripRefs"].forEach((id) => { const v = store.get("f." + id, null); if (v !== null) $(id).checked = v; });
  $("customElements").value = store.get("customElements", "");
  $("pdfFolder").value = store.get("pdfFolder", "");
}

async function init() {
  const [cat, fw] = await Promise.all([api("/api/catalog"), api("/api/frameworks")]);
  S.catalog = cat; S.frameworks = fw.frameworks; S.formats = fw.formats || [];
  S.priceOverrides = store.get("priceOverrides", {});
  S.fw = store.get("fw", "PICOS"); if (!fwDef(S.fw)) S.fw = "PICOS";
  $("pricesAsOf").textContent = cat.prices_as_of;
  restoreFields(fw.default_exclusion_keywords);
  bind();
  const rv = rvState();
  $("rvOn").checked = !!rv.on;
  document.querySelector(`input[name="rvConflict"][value="${rv.conflict === "arbiter" ? "arbiter" : "include"}"]`).checked = true;
  document.querySelector(`input[name="rvMode"][value="${rv.mode === "check" ? "check" : "independent"}"]`).checked = true;
  $("ftDiff").checked = !!store.get("ftDiff", false);
  $("tier").value = store.get("tier", "default") === "flex" ? "flex" : "default";
  buildPicker("rv2"); buildPicker("arb"); buildPicker("ftm");
  fillProviders();
  updateRvNote();
  renderPriceTable();
  renderFrameworks();
  renderFormatsTable();
  updateWholeReview();
  bindHome();
  showTab(store.get("tab", "home"));
  refreshRuns();
}
init().catch((e) => toast("Could not start: " + e.message, true));

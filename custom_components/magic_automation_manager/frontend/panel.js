const DOMAIN = "magic_automation_manager";
const PATH = "magic-home";
const ELEMENT = "mam-magic-home";
const UUID_V4 = /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/;
const UNASSIGNED = Symbol("unassigned");

function transactionId() {
  if (typeof crypto.randomUUID === "function") return crypto.randomUUID();
  const bytes = crypto.getRandomValues(new Uint8Array(16));
  bytes[6] = (bytes[6] & 0x0f) | 0x40;
  bytes[8] = (bytes[8] & 0x3f) | 0x80;
  const hex = Array.from(bytes, (byte) => byte.toString(16).padStart(2, "0")).join("");
  return `${hex.slice(0, 8)}-${hex.slice(8, 12)}-${hex.slice(12, 16)}-${hex.slice(16, 20)}-${hex.slice(20)}`;
}

function validId(value) {
  return typeof value === "string" && UUID_V4.test(value);
}

function denied(error) {
  const code = error?.code ?? error?.error?.code ?? error;
  return code === 2 || ["unauthorized", "forbidden", "denied", "invalid_auth", "auth_invalid", "invalid_token", "not_admin"].includes(code);
}

function supportId(error, fallback) {
  const id = error?.transaction_id ?? error?.error?.transaction_id;
  return validId(id) ? id : fallback;
}

function release(unsubscribe) {
  if (typeof unsubscribe !== "function") return;
  try {
    // HA may already have closed the connection or removed the subscription.
    Promise.resolve(unsubscribe()).catch(() => {});
  } catch {
    // A closed transport has no remaining client-side work.
  }
}

function node(tag, className, text) {
  const element = document.createElement(tag);
  if (className) element.className = className;
  if (text !== undefined) element.textContent = text;
  return element;
}

function label(value, fallback) {
  return typeof value === "string" && value.trim() ? value : fallback;
}

function discoveryRows(data, id) {
  if (data?.transaction_id !== id || !Array.isArray(data.rows) ||
      data.status !== (data.rows.length ? "found" : "empty")) {
    throw new Error("Discovery unavailable");
  }
  const seen = new Set();
  for (const row of data.rows) {
    if (!row || ![row.id, row.display_name, row.model, row.firmware].every(
      (value) => typeof value === "string" && value.trim()
    ) || seen.has(row.id) || !["available", "unavailable", "conflict", "managed"].includes(row.status)) {
      throw new Error("Invalid discovery row");
    }
    seen.add(row.id);
  }
  return data.rows;
}

function discoveryCard(row, panel) {
  const item = node("li", "discovery-row");
  const details = node("div");
  details.append(
    node("strong", "", row.display_name),
    node("p", "identifier", `${row.model} · Firmware ${row.firmware}`)
  );
  const compatible = ["0.0.2-dev", "0.0.3-dev", "0.0.4-dev", "0.0.5-dev"].includes(row.firmware) && row.model === "MINI";
  const labels = {
    available: compatible ? "Available" : "Found", unavailable: "Unavailable",
    conflict: "Conflict", identity_conflict: "Identity conflict", managed: "Reported as managed elsewhere",
    adopted: "Adopted · Online", disconnected: "Disconnected", pending: "Adoption incomplete",
    revoked: "Access revoked", released: "Reset requested"
  };
  const hints = {
    revoked: "Reset this Magic Box manually if it has not returned to the welcome screen.",
    released: "Check that the Magic Box has returned to the welcome screen.",
    pending: "Retry with the original credentials or remove the pending link.",
    identity_conflict: "Resolve the conflicting network identities before reconnecting."
  };
  if (!compatible && row.status === "available") {
    details.append(node("p", "identifier", "Discovery only · Adoption requires compatible firmware."));
  } else if (hints[row.status]) {
    details.append(node("p", "identifier", hints[row.status]));
  }
  item.append(details, node("span", "count", labels[row.status]));
  const controls = node("div", "box-actions");
  function add(action, label) {
    const button = node("button", action, label);
    button.type = "button";
    button.setAttribute("aria-label", label + " " + row.display_name);
    button.addEventListener("click", () => panel._boxAction(row, action));
    controls.append(button);
  }
  if (row.status === "adopted" && ["0.0.3-dev", "0.0.4-dev", "0.0.5-dev"].includes(row.firmware)) add("configure", "Configure");
  if (row.status === "available" && compatible) add("adopt", "Adopt");
  if (["adopted", "disconnected", "identity_conflict"].includes(row.status)) add("rename", "Rename");
  if (row.status === "pending") add("retry", "Retry adoption");
  if (["adopted", "disconnected", "identity_conflict", "pending"].includes(row.status)) add("remove", "Remove");
  if (["released", "revoked"].includes(row.status)) add("confirm_reset", "Confirm reset");
  if (controls.childElementCount) item.append(controls);
  return item;
}

function discoveryVisible(panel, session) {
  return !!(
    session &&
    panel._active(session) &&
    session.subscribed &&
    session.connection &&
    session.connection.connected &&
    panel._section === "boxes" &&
    !document.hidden
  );
}

async function readDiscovery(panel, session, visit) {
  const id = transactionId();
  try {
    const data = await session.connection.sendMessagePromise({
      type: DOMAIN + "/discovery/list",
      transaction_id: id
    });
    if (panel._visit !== visit || !discoveryVisible(panel, session)) return;
    if (data?.transaction_id !== id) throw new Error("Invalid response");
    if (data.status === "blocked") {
      panel._showDiscovery(null);
      panel._ui["discovery-status"].textContent = "Saved relationships unavailable. Check Manager storage.";
      return;
    }
    const bindings = data.bindings ?? [];
    const states = ["adopted", "disconnected", "pending", "released", "revoked", "identity_conflict"];
    if (!Array.isArray(bindings) || bindings.some(row => !row || !states.includes(row.status) ||
        ![row.id, row.display_name, row.model, row.firmware].every(v => typeof v === "string" && v))) {
      throw new Error("Invalid inventory");
    }
    panel._showDiscovery(data.status === "degraded" ? null : discoveryRows(data, id), bindings);
  } catch (error) {
    if (!panel._active(session)) return;
    if (denied(error)) {
      panel._deny(id);
      return;
    }
    if (panel._visit === visit && discoveryVisible(panel, session)) {
      panel._showDiscovery(null);
    }
  }
}

function areaLabel(count) {
  return count === 1 ? "area" : "areas";
}

function climateLabel(count) {
  return count === 1 ? "climate entity" : "climate entities";
}

function validateSnapshot(snapshot, id) {
  if (snapshot?.transaction_id !== id || !Array.isArray(snapshot.areas) || !Array.isArray(snapshot.unassigned)) {
    throw new Error("Invalid inventory response");
  }
  const areas = new Set();
  const entities = new Set();
  const checkRows = (rows) => {
    if (!Array.isArray(rows)) throw new Error("Invalid climate collection");
    for (const row of rows) {
      if (typeof row?.entity_id !== "string" || !row.entity_id.startsWith("climate.") || row.domain !== "climate" || entities.has(row.entity_id)) {
        throw new Error("Invalid climate row");
      }
      entities.add(row.entity_id);
    }
  };
  for (const area of snapshot.areas) {
    if (typeof area?.id !== "string" || !area.id || areas.has(area.id)) {
      throw new Error("Invalid area");
    }
    areas.add(area.id);
    checkRows(area.climate);
  }
  checkRows(snapshot.unassigned);
  return entities.size;
}

function renderContext(host, beacon, onEdit, onRemove) {
  const status = beacon ? `UUID: ${beacon.uuid}, Major: ${beacon.major}, Minor: ${beacon.minor}` : "No beacon";
  const edit = node("button", "", beacon ? "Replace" : "Add beacon");
  edit.addEventListener("click", onEdit);
  host.replaceChildren(node("div", "", status), edit);
  if (beacon) {
    const remove = node("button", "", "Remove");
    remove.addEventListener("click", onRemove);
    host.append(remove);
  }
}

function normalizeBeaconUuid(value) {
  if (typeof value !== "string") return null;
  if (/^[0-9a-f]{32}$/i.test(value)) {
    return [value.slice(0, 8), value.slice(8, 12), value.slice(12, 16),
      value.slice(16, 20), value.slice(20)].join("-").toLowerCase();
  }
  return /^[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}$/i.test(value)
    ? value.toLowerCase() : null;
}

function readBeaconForm(form) {
  const uuid = normalizeBeaconUuid(form.elements.namedItem('uuid').value);
  const major = form.elements.namedItem('major').value;
  const minor = form.elements.namedItem('minor').value;

  const majorPattern = /^\d+$/;
  const minorPattern = /^\d+$/;

  form.elements.namedItem('uuid').setCustomValidity('');
  form.elements.namedItem('major').setCustomValidity('');
  form.elements.namedItem('minor').setCustomValidity('');

  if (uuid === null) {
    form.elements.namedItem('uuid').setCustomValidity('Invalid UUID format');
    form.reportValidity();
    form.elements.namedItem('uuid').focus();
    return null;
  }

  if (!majorPattern.test(major) || major < 0 || major > 65535) {
    form.elements.namedItem('major').setCustomValidity('Major must be a number between 0 and 65535');
    form.reportValidity();
    form.elements.namedItem('major').focus();
    return null;
  }

  if (!minorPattern.test(minor) || minor < 0 || minor > 65535) {
    form.elements.namedItem('minor').setCustomValidity('Minor must be a number between 0 and 65535');
    form.reportValidity();
    form.elements.namedItem('minor').focus();
    return null;
  }

  return {
    uuid,
    major: parseInt(major, 10),
    minor: parseInt(minor, 10)
  };
}

async function submitBeacon(send, op, areaId, revision, beacon) {
  const fields = {
    area_id: areaId,
    expected_revision: revision
  };

  if (op === 'add' || op === 'replace') {
    fields.beacon = beacon;
  }

  return await send(op, fields);
}

function confirmReplace(ask) {
  return ask("Replace this beacon?");
}

function confirmRemove(ask) {
  return ask("Remove this beacon association?");
}

function renderInstallationUuid(host, uuid, onCopy, onEdit) {
  const input = node("input", "readonly");
  input.value = uuid;
  input.readOnly = true;
  input.setAttribute("aria-label", "Installation UUID");
  const copyButton = (label, value) => {
    const button = node("button", "", label);
    button.addEventListener("click", () => {
      // Keep the selected format available for manual copying on HTTP.
      input.value = value;
      onCopy(input);
    });
    return button;
  };
  const copy = copyButton("Copy with hyphens", uuid);
  const compact = copyButton("Copy without hyphens", uuid.replaceAll("-", ""));
  const edit = node("button", "", "Edit");
  edit.addEventListener("click", () => onEdit());
  host.replaceChildren(node("h3", "", "Installation UUID"), input, copy, compact, edit);
}

function initialBeaconUuid(defaultUuid, linked) {
  if (linked) {
    return linked.uuid;
  } else {
    return defaultUuid;
  }
}

const template = document.createElement("template");
template.innerHTML = `
  <style>
    :host {
      --violet: #a78bfa;
      --ink: var(--primary-text-color, #202124);
      --muted: var(--secondary-text-color, var(--ink));
      --surface: var(--card-background-color, var(--ha-card-background, #fff));
      --line: var(--divider-color, #d9dce2);
      display: block;
      height: 100%;
      min-width: 0;
      overflow: auto;
      background: var(--primary-background-color, #f5f6f8);
      color: var(--ink);
      font: 400 1rem/1.5 var(--paper-font-body1_-_font-family, Roboto, sans-serif);
      overflow-wrap: anywhere;
    }
    *, *::before, *::after { box-sizing: border-box; }
    [hidden] { display: none !important; }
    .page {
      width: min(100%, 64rem);
      min-height: 100%;
      margin-inline: auto;
      padding: 1.25rem 1rem max(1rem, env(safe-area-inset-bottom));
      display: flex;
      flex-direction: column;
      gap: 1.25rem;
    }
    h1, h2, h3, p { margin: 0; }
    h1 { font-size: clamp(1.65rem, 5vw, 2.1rem); line-height: 1.2; letter-spacing: -.035em; }
    h2 { font-size: 1.12rem; line-height: 1.35; font-weight: 600; }
    h3 { font-size: 1.06rem; line-height: 1.4; font-weight: 600; }
    .brand, .heading, .totals, .notice { display: flex; align-items: center; flex-wrap: wrap; gap: .5rem; }
    .brand { margin-top: .4rem; color: var(--muted); font-size: .875rem; }
    .version, .count, .domain {
      display: inline-block;
      border: 1px solid var(--line);
      border-radius: 999px;
      padding: .12rem .55rem;
      font-size: .78rem;
      line-height: 1.5;
      font-variant-numeric: tabular-nums;
      color: var(--ink);
    }
    nav { display: flex; gap: .5rem; border-bottom: 1px solid var(--line); }
    button, summary {
      min-height: 48px;
      color: var(--ink);
      font: inherit;
      cursor: pointer;
      -webkit-tap-highlight-color: transparent;
      touch-action: manipulation;
    }
    button { border: 0; background: transparent; padding: .65rem 1rem; font-weight: 500; }
    nav button { position: relative; flex: 1; border-radius: .6rem .6rem 0 0; }
    nav button[aria-pressed="true"] { font-weight: 700; background: var(--surface); }
    nav button[aria-pressed="true"]::after {
      content: "";
      position: absolute;
      inset: auto .65rem -1px;
      height: 3px;
      border-radius: 3px;
      background: color-mix(in srgb, var(--violet) 78%, var(--ink));
    }
    button:focus-visible, summary:focus-visible {
      outline: 3px solid var(--primary-color, #4263a7);
      outline-offset: 2px;
    }
    @media (hover: hover) {
      button:hover, summary:hover { text-decoration: underline; text-underline-offset: .2em; }
    }
    main { flex: 1; min-width: 0; }
    .heading { margin-bottom: .85rem; }
    .card, details, .notice {
      background: var(--surface);
      border: 1px solid var(--line);
      border-radius: 1rem;
    }
    #discovery { margin-top: 1.75rem; }
    .box-actions { display: flex; flex-wrap: wrap; gap: .5rem; }
    .box-actions button { border-radius: .7rem; border: 1px solid var(--line); }
    #configuration { padding: 1rem; margin-top: 1rem; }
    .config-line { display: flex; flex-wrap: wrap; align-items: center; gap: .6rem; padding: .65rem 0; border-bottom: 1px solid var(--line); }
    .config-line label { display:flex; gap:.65rem; flex:1 1 13rem; overflow-wrap:anywhere; }
    .config-line input { accent-color: var(--violet); }
    .config-line small { color:var(--muted); }
    .config-line button { color:var(--violet); font-size:1.2rem; padding:.5rem; min-width:44px; }
    #configuration .box-actions { margin-top:1rem; }
    .box-actions .configure, .box-actions .adopt, .box-actions .retry { color: #21183c; background: var(--violet); }
    #box-feedback:not(:empty) { margin: .8rem 0; }
    #box-list, #discovery-list { list-style: none; margin: 0; padding: 0; }
    #discovery-status, .discovery-row { padding: 1rem 1.25rem; }
    .discovery-row { display: flex; flex-wrap: wrap; gap: .5rem 1rem; align-items: center; justify-content: space-between; }
    .discovery-row + .discovery-row { border-top: 1px solid var(--line); }
    .discovery-row > div { min-width: 0; }
    .empty { text-align: center; padding: 2.75rem 1rem; }
    .empty p, .floor, .identifier, .no-rows, footer, .support { color: var(--muted); font-size: .875rem; }
    .empty p { margin-top: .4rem; }
    .art { display: block; width: 7.5rem; max-width: 100%; margin: 0 auto 1.25rem; color: var(--violet); }
    .notice { padding: .85rem 1rem; justify-content: space-between; margin-bottom: 1rem; font-size: .925rem; }
    .notice-copy { min-width: 0; flex: 1 1 14rem; }
    .support { margin-top: .25rem; font-size: .8rem; }
    #retry { border: 1px solid var(--line); border-radius: .65rem; }
    .totals { gap: .6rem 1.5rem; margin-bottom: 1rem; font-size: .95rem; }
    .totals strong { font-size: 1.25rem; font-variant-numeric: tabular-nums; }
    #groups { display: grid; gap: .7rem; min-width: 0; grid-template-columns: minmax(0, 1fr); }
    details { min-width: 0; }
    summary { display: flex; align-items: center; gap: .75rem; padding: .9rem 1rem; border-radius: 1rem; list-style: none; }
    summary::-webkit-details-marker { display: none; }
    summary::before {
      content: "";
      width: .5rem;
      height: .5rem;
      flex: none;
      border-right: 2px solid currentColor;
      border-bottom: 2px solid currentColor;
      transform: rotate(-45deg);
    }
    details[open] summary::before { transform: rotate(45deg); }
    .group-title { flex: 1; min-width: 0; font-weight: 600; }
    .floor { display: block; font-weight: 400; }
    .count { flex: none; font-weight: 500; }
    .rows { margin: 0; padding: 0 1rem; list-style: none; }
    .row, .no-rows { border-top: 1px solid var(--line); padding: .85rem 0; }
    .row { display: flex; flex-wrap: wrap; gap: .5rem 1rem; align-items: center; }
    .entity { flex: 1 1 12rem; min-width: 0; }
    .identifier { display: block; font-family: var(--code-font-family, monospace); font-size: .8rem; margin-top: .2rem; }
    footer { text-align: center; padding: 1rem 0 .25rem; }
    .sr-only { position: absolute; width: 1px; height: 1px; padding: 0; margin: -1px; overflow: hidden; clip-path: inset(50%); white-space: normal; overflow-wrap: anywhere; border: 0; }
    @media (min-width: 40rem) {
      .page { padding: 2.25rem 2rem 1.5rem; gap: 1.5rem; }
      nav button { flex: 0 1 auto; min-width: 8rem; }
      .empty { padding-block: 4rem; }
      summary { padding: 1rem 1.25rem; }
      .rows { padding-inline: 1.25rem; }
    }
    @media (forced-colors: active) {
      nav button[aria-pressed="true"] { border-bottom: 3px solid ButtonText; }
      .art { color: CanvasText; }
    }
    .beacon-actions, .beacon-actions form, .context-status, #reservations {
      display: flex; align-items: center; gap: .55rem; flex-wrap: wrap; min-width: 0;
    }
    .beacon-actions { padding: 1rem; border-top: 1px solid var(--line); }
    .beacon-actions button, #reservations button, #retry-context {
      border: 1px solid var(--line); border-radius: .65rem; background: var(--surface);
    }
    .beacon-actions button:hover { background: color-mix(in srgb, var(--violet) 15%, var(--surface)); }
    .beacon-actions button:disabled { opacity: .55; cursor: wait; }
    .beacon-actions input {
      width: 100%; min-width: 0; padding: .75rem; min-height: 46px; font: inherit;
      border-radius: .55rem; border: 1px solid var(--line); color: var(--ink);
      background: var(--primary-background-color, #f5f6f8);
    }
    .beacon-actions input.readonly { flex: 1 1 23rem; font: .85rem monospace; }
    .beacon-actions label { flex: 1 1 7rem; min-width: 0; }
    .beacon-actions label:first-child { flex-basis: 100%; }
    .beacon-actions form { width: 100%; }
    .beacon-actions h3, .beacon-actions div { flex-basis: 100%; }
    .context-note, .context-status:not(:has(#feedback:empty)) { margin-top: .75rem; }
    .context-note, .context-status { font-size: .9rem; color: var(--muted); }
    #installation { border: 1px solid var(--line); border-radius: .85rem; margin-top: 1rem; }
    #installation:empty, .beacon-actions:empty, #reservations:empty { display:none; }
    #reservations { margin-top: .6rem; }
  </style>
  <div class="page">
    <header>
      <h1>Magic Home</h1>
      <div class="brand"><span id="product">Magic Automation Manager</span><span class="version" hidden></span></div>
    </header>
    <nav aria-label="Magic Home sections">
      <button type="button" id="boxes-tab" aria-pressed="true" aria-controls="boxes">Magic Boxes</button>
      <button type="button" id="areas-tab" aria-pressed="false" aria-controls="areas">Areas</button>
    </nav>
    <main>
      <div class="notice" hidden>
        <div class="notice-copy"><p id="message"></p><p class="support" hidden></p></div>
        <button type="button" id="retry" hidden>Retry</button>
      </div>
      <div id="announcement" class="sr-only" role="status" aria-live="polite" aria-atomic="true"></div>
      <section id="boxes" aria-labelledby="boxes-title">
        <div class="heading"><h2 id="boxes-title">Adopted Magic Boxes</h2><span class="count" id="box-count">0</span></div>
        <p id="box-feedback" role="status"></p>
        <ul class="card" id="box-list" hidden></ul>
        <section id="configuration" class="card" hidden></section>
        <div class="card empty" id="box-empty">
          <svg class="art" viewBox="0 0 120 108" fill="none" stroke="currentColor" stroke-width="2.3" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" focusable="false">
            <ellipse cx="60" cy="97" rx="36" ry="5" fill="currentColor" fill-opacity=".12" stroke="none"/>
            <path d="M25 48v31l35 17 35-17V48L60 64Z" fill="currentColor" fill-opacity=".07"/>
            <path d="M60 64v32M25 48l35-16 35 16M60 32v14"/>
            <path d="M25 48 12 35l35-15 13 12M95 48l13-13-35-15-13 12"/>
            <path d="M25 48 12 61l35 17 13-14 13 14 35-17-13-13" fill="currentColor" fill-opacity=".1"/>
            <path d="M60 5c0 8 3 11 10 11-7 0-10 3-10 11 0-8-3-11-10-11 7 0 10-3 10-11ZM92 7v12m-6-6h12M28 12v8m-4-4h8"/>
          </svg>
          <h3>No Magic Boxes adopted</h3>
          <p>Your adopted Magic Boxes will appear here.</p>
        </div>
        <section id="discovery" aria-labelledby="discovery-title" hidden>
          <div class="heading"><h2 id="discovery-title">Discovered Magic Boxes</h2></div>
          <p class="card" role="status" id="discovery-status"></p>
          <ul class="card" id="discovery-list" hidden></ul>
        </section>
      </section>
      <section id="areas" aria-labelledby="areas-title" hidden>
        <div class="heading"><h2 id="areas-title">Areas</h2></div>
        <div id="inventory" hidden>
          <div class="totals"><span><strong id="area-count"></strong> <span id="area-label">areas</span></span><span><strong id="climate-count"></strong> <span id="climate-label">climate entities</span></span></div>
          <div id="groups"></div>
          <div class="card empty" id="empty-inventory" hidden><h3>No areas or climate entities</h3><p>Home Assistant has no inventory to show yet.</p></div>
        </div>
      </section>
        <div id="reservations"></div>
      <div id="installation" class="beacon-actions"></div>
      <div class="context-status"><span id="feedback" role="status"></span>
        <button id="retry-context" type="button" hidden>Refresh beacons</button>
      </div>
      <p class="context-note">Paste or copy the installation UUID with or without hyphens. Removing this integration deletes its UUID, beacon associations and local Magic Box credentials. It does not reset your Magic Boxes. Home Assistant areas are preserved.</p>
    </main>
    <footer>Technology that feels like magic.</footer>
  </div>
`;

class MagicHome extends HTMLElement {
  constructor() {
    super();
    const root = this.attachShadow({ mode: "open" });
    root.append(template.content.cloneNode(true));
    this._ui = Object.fromEntries(Array.from(root.querySelectorAll("[id]"), (el) => [el.id, el]));
    this._ui["retry-context"].addEventListener("click", () => {
      if (this._session) this._readContext(this._session);
    });
    this._notice = root.querySelector(".notice");
    this._support = root.querySelector(".support");
    this._version = root.querySelector(".version");
    this._groups = new Map();
    this._expanded = new Set();
    this._section = "boxes";
    this._mounted = false;
    this._panelProvided = false;
    this._removed = false;
    this._blocked = false;
    this._visit = 0;
    this._visibility = () => this._resetDiscovery();
    this._generation = 0;
    this._connection = null;
    this._session = null;
    this._retry = null;
    this._ui["boxes-tab"].addEventListener("click", () => this._select("boxes"));
    this._ui["areas-tab"].addEventListener("click", () => this._select("areas"));
    this._ui.retry.addEventListener("click", () => {
      const retry = this._retry;
      if (!retry) return;
      this._ui[`${this._section}-tab`].focus();
      retry();
    });
  }

  set panel(value) {
    const previous = this._panel;
    this._panelProvided = true;
    this._panel = value;
    const config = value?.config;
    this._ui.product.textContent = label(config?.name, "Magic Automation Manager");
    const version = label(config?.version, "");
    this._version.textContent = version;
    this._version.hidden = !version;
    if (!value || (value.url_path && value.url_path !== PATH)) {
      this._remove();
      return;
    }
    if (this._removed && value !== previous) this._restore();
    this._sync();
  }

  get panel() { return this._panel; }

  set hass(value) {
    const previous = this._hass;
    this._hass = value;
    if (previous?.user?.id !== value?.user?.id && this._session) this._stop();
    const panels = value?.panels;
    if (panels && !Object.prototype.hasOwnProperty.call(panels, PATH)) {
      this._remove();
      return;
    }
    if (this._removed && panels?.[PATH] && panels[PATH] !== previous?.panels?.[PATH]) {
      this._restore();
    }
    if (value?.connection !== previous?.connection || (value?.user?.is_admin && !previous?.user?.is_admin)) {
      this._blocked = false;
    }
    this._sync();
  }

  get hass() { return this._hass; }

  connectedCallback() {
    if (this._mounted) return;
    this._mounted = true;
    document.addEventListener("visibilitychange", this._visibility);
    this._select("boxes");
    this._status("Loading inventory…");
    this._sync();
  }

  disconnectedCallback() {
    this._mounted = false;
    document.removeEventListener("visibilitychange", this._visibility);
    this._stop();
    this._expanded.clear();
  }

  _select(section) {
    const changed = this._section !== section;
    this._section = section;
    for (const name of ["boxes", "areas"]) {
      this._ui[name].hidden = name !== section;
      this._ui[`${name}-tab`].setAttribute("aria-pressed", String(name === section));
    }
    if (changed) this._resetDiscovery();
    if (changed && section === "areas" && this._session?.subscribed) {
      this._refresh(this._session, transactionId());
    }
  }

  async _configure(row) {
    const session = this._session;
    const host = this._ui.configuration;
    const visit = this._visit;
    const current = () => this._visit === visit && this._session === session &&
      discoveryVisible(this, session) && this._editing === row;
    this._editing = row;
    const close = () => {
      if (!current()) return;
      this._editing = null;
      host.replaceChildren();
      host.hidden = true;
    };
    const request = async fields => {
      const id = transactionId();
      const result = await session.connection.sendMessagePromise({
        type: DOMAIN + "/configuration", transaction_id: id, target: row.id, ...fields
      });
      if (result?.transaction_id !== id) throw new Error("Lost response");
      return result;
    };
    const button = (label, fn) => {
      const b = node("button", "", label);
      b.type = "button";
      b.addEventListener("click", fn);
      return b;
    };
    const status = node("p", "context-status", "Reading configuration…");
    status.setAttribute("role", "status");
    const title = node("h3", "", row.display_name);
    const list = node("div");
    const actions = node("div", "box-actions");
    const refresh = button("Refresh", () => this._configure(row));
    const cancel = button("Close", close);
    host.hidden = false;
    host.replaceChildren(title, status, list, actions);
    actions.append(cancel);
    const failed = error => {
      if (!current()) return;
      if (denied(error)) { this._deny(transactionId()); return; }
      status.textContent = "Could not confirm configuration. Check the Mini and refresh.";
      actions.replaceChildren(refresh, cancel);
    };
    try {
      const data = await request({});
      if (!current()) return;
      const selected = [...data.keys];
      const rows = new Map(data.rows.map(r => [r.id, r]));
      const describe = {empty:"Choose rooms and devices in display order.", pending:"Pending restart",
        applied:"Applied", failed:"Last update failed", changed:"Inventory changed. Review before applying."};
      status.textContent = (describe[data.phase] || "Unknown") + " · Active revision " + data.active;
      const paint = () => {
        list.replaceChildren();
        const all = [...selected, ...data.rows.filter(r => !selected.includes(r.id)).map(r => r.id)];
        for (const key of all) {
          const item = rows.get(key);
          const line = node("div", "config-line");
          const label = node("label");
          const tick = node("input");
          tick.type = "checkbox";
          const pos = selected.indexOf(key);
          tick.checked = pos >= 0;
          label.append(tick, node("span", "", item.room + " · " + item.label));
          const badge = node("small", "", item.beacon ? "iBeacon " + item.beacon.major + "/" + item.beacon.minor : "Manual");
          line.append(label, badge);
          tick.addEventListener("change", () => {
            if (tick.checked) selected.push(key);
            else selected.splice(pos, 1);
            paint();
          });
          if (pos >= 0) {
            for (const delta of [-1, 1]) {
              const next = pos + delta;
              const move = button(delta < 0 ? "↑" : "↓", () => {
                [selected[pos], selected[next]] = [selected[next], selected[pos]];
                paint();
              });
              move.setAttribute("aria-label", (delta < 0 ? "Move up " : "Move down ") + item.label);
              move.disabled = next < 0 || next >= selected.length;
              line.append(move);
            }
          }
          list.append(line);
        }
        if (!all.length) list.append(node("p", "", "No assigned climate entities available."));
      };
      paint();
      const apply = button("Apply", async () => {
        if (!current() || session.boxBusy) return;
        if (!window.confirm(selected.length ? "Apply configuration and restart this Mini?" :
          "Remove every assignment and restart this Mini?")) return;
        session.boxBusy = true;
        for (const control of host.querySelectorAll("input,button")) control.disabled = true;
        status.textContent = "Sending configuration…";
        try {
          const result = await request({keys: selected, stamp: data.stamp});
          if (!current()) return;
          status.textContent = "Revision " + result.revision + " pending. Waiting for the Mini…";
          for (let i = 0; i < 12 && current(); i++) {
            await new Promise(resolve => setTimeout(resolve, 3500));
            if (!current()) return;
            // Polling discovery must continue while the Mini reboots.
            session.boxBusy = false;
            this._pollDiscovery(session);
            try {
              const updated = await request({});
              if (!current()) return;
              if (updated.phase === "applied" && updated.active === result.revision) {
                status.textContent = "Applied · Active revision " + updated.active;
                return;
              }
              if (["changed", "failed"].includes(updated.phase)) {
                status.textContent = describe[updated.phase];
                return;
              }
            } catch (error) { if (denied(error)) throw error; }
          }
          if (current()) status.textContent = "Pending confirmation. Refresh after reconnection.";
        } catch (error) { failed(error); }
        finally {
          session.boxBusy = false;
          if (current()) {
            cancel.disabled = false;
            actions.replaceChildren(refresh, cancel);
            this._pollDiscovery(session);
          }
        }
      });
      apply.className = "adopt";
      actions.replaceChildren(apply, cancel);
    } catch (error) { failed(error); }
  }

  async _boxAction(row, action) {
    const session = this._session;
    if (!discoveryVisible(this, session) || session.boxBusy) return;
    const id = transactionId();
    if (action === "configure") return this._configure(row);
    this._editing = null;
    if (this._ui.configuration) this._ui.configuration.hidden = true;
    const request = {type: DOMAIN + "/adoption/action", transaction_id: id, target: row.id, action};
    if (action === "rename") {
      const name = window.prompt("Magic Box name", row.display_name)?.trim();
      if (!name || name === row.display_name) return;
      request.name = name;
    }
    if (action === "remove" && !window.confirm(
      "Remove " + row.display_name + "? This revokes access and asks the Magic Box to erase Wi-Fi and return to setup. If offline, reset it manually."
    )) return;
    if (action === "confirm_reset" && !window.confirm(
      "Have you verified the welcome screen on " + row.display_name + "? This clears the local reminder."
    )) return;
    const visit = ++this._visit;
    clearTimeout(this._pollTimer);
    session.boxBusy = true;
    const feedback = this._ui["box-feedback"];
    const messages = {adopt: "Adopting…", retry: "Verifying adoption…", rename: "Saving…",
      remove: "Revoking access…", confirm_reset: "Clearing reminder…"};
    feedback.textContent = messages[action];
    for (const b of this._ui.boxes.querySelectorAll(".box-actions button")) b.disabled = true;
    let message = "";
    try {
      const result = await session.connection.sendMessagePromise(request);
      if (result?.transaction_id !== id) throw new Error("Lost response");
    } catch (error) {
      if (this._active(session) && denied(error)) this._deny(id);
      message = action === "adopt" || action === "retry"
        ? "Adoption could not be confirmed. Check the device status."
        : "Change could not be confirmed. Check the device status.";
    } finally {
      session.boxBusy = false;
      if (discoveryVisible(this, session)) {
        if (this._visit === visit) feedback.textContent = message;
        this._boxView = null;
        this._pollDiscovery(session);
      }
    }
  }

  _showDiscovery(rows, bindings = []) {
    const view = JSON.stringify([rows === undefined, rows, bindings]);
    if (view === this._boxView) return;
    this._boxView = view;
    if (this._ui["box-list"]) {
      const bound = this._ui["box-list"];
      bound.replaceChildren(...bindings.map(row => discoveryCard(row, this)));
      bound.hidden = !bindings.length;
      this._ui["box-empty"].hidden = !!bindings.length;
      this._ui["box-count"].textContent = String(bindings.filter(
        row => ["adopted", "disconnected", "identity_conflict"].includes(row.status)
      ).length);
    }
    const list = this._ui["discovery-list"];
    const status = this._ui["discovery-status"];
    const message = rows === null ? "Discovery unavailable. Trying again…"
      : rows === undefined ? "Searching for Magic Boxes…"
      : rows.length ? "" : "No Magic Boxes found on the network.";
    list.replaceChildren(...(rows ?? []).map(row => discoveryCard(row, this)));
    list.hidden = !rows?.length;
    status.hidden = !message;
    if (status.textContent !== message) status.textContent = message;
  }

  _resetDiscovery() {
    this._editing = null;
    if (this._ui.configuration) {
      this._ui.configuration.replaceChildren();
      this._ui.configuration.hidden = true;
    }
    this._visit++;
    if (this._ui["box-feedback"]) this._ui["box-feedback"].textContent = "";
    clearTimeout(this._pollTimer);
    this._showDiscovery();
    const session = this._session;
    this._ui.discovery.hidden = !discoveryVisible(this, session);
    if (!this._ui.discovery.hidden) this._pollDiscovery(session);
  }

  async _pollDiscovery(session) {
    if (session.polling || session.boxBusy || !discoveryVisible(this, session)) return;
    const visit = this._visit;
    session.polling = true;
    try {
      await readDiscovery(this, session, visit);
    } finally {
      session.polling = false;
      if (discoveryVisible(this, session)) {
        // A tab visit that began during a pending request needs a fresh snapshot.
        if (this._visit !== visit) this._pollDiscovery(session);
        else this._pollTimer = setTimeout(() => this._pollDiscovery(session), 5000);
      }
    }
  }

  _status(message, id, retry) {
    this._retry = retry ?? null;
    this._notice.hidden = !message;
    this._ui.message.textContent = message;
    this._support.hidden = !validId(id);
    this._support.textContent = validId(id) ? `Support ID: ${id}` : "";
    this._ui.retry.hidden = !retry;
    this._ui.announcement.textContent = [message, this._support.textContent].filter(Boolean).join(" ");
  }

  _clear() {
    this._rememberGroups();
    this._groups.clear();
    this._ui.groups.replaceChildren();
    this._ui.inventory.hidden = true;
    this._ui["area-count"].textContent = "";
    this._ui["climate-count"].textContent = "";
    this._ui.areas.setAttribute("aria-busy", "false");
  }

  _remove(id) {
    this._removed = true;
    this._stop();
    this._expanded.clear();
    this._status("Magic Home is no longer available.", id);
  }

  _restore() {
    // Keep the current section on a live panel. A new mount selects Magic Boxes.
    this._removed = false;
    this._blocked = false;
  }

  _deny(id) {
    this._blocked = true;
    this._stop();
    this._expanded.clear();
    this._status("Administrator access is required. Sign in with an administrator account.", id);
  }

  _sync() {
    if (!this._mounted || this._removed) return;
    const hass = this._hass;
    const connection = hass?.connection;
    if (this._connection && this._connection !== connection) this._stop();
    if (hass?.user && hass.user.is_admin !== true) {
      this._deny();
      return;
    }
    if (!hass?.user || !connection) {
      if (this._connection) this._stop();
      this._status("Waiting for Home Assistant…");
      return;
    }
    if (this._blocked || (this._panelProvided && !this._panel) || this._connection === connection) return;
    this._connection = connection;
    const current = () => this._mounted && this._connection === connection;
    this._observers = {
      disconnected: () => {
        if (!current()) return;
        this._endSession();
        this._status("Connection interrupted. Waiting for Home Assistant…");
      },
      ready: () => {
        if (current() && !this._session) this._register(transactionId(), true);
      },
      "reconnect-error": (source, error) => {
        if (current() && denied(error ?? source)) this._deny();
      },
    };
    for (const [event, handler] of Object.entries(this._observers)) {
      connection.addEventListener(event, handler);
    }
    if (connection.connected) this._register(transactionId(), false);
    else this._status("Disconnected. Waiting for Home Assistant…");
  }

  _endSession() {
    this._generation++;
    const session = this._session;
    this._session = null;
    this._resetDiscovery();
    this._retry = null;
    this._clear();
    this._ui.installation.replaceChildren();
    this._ui.reservations.replaceChildren();
    this._contextStatus("");
    if (session) {
      session.context = null;
      session.draft = null;
      session.pending = null;
      release(session.unsubscribe);
      session.unsubscribe = null;
    }
  }

  _stop() {
    const connection = this._connection;
    this._connection = null;
    if (connection) {
      for (const [event, handler] of Object.entries(this._observers)) {
        connection.removeEventListener(event, handler);
      }
    }
    this._observers = null;
    this._endSession();
  }

  _active(session) {
    return this._mounted && this._session === session && session.generation === this._generation &&
      this._connection === session.connection && this._hass?.user?.is_admin === true && !this._removed && !this._blocked;
  }

  async _register(id, recovering) {
    const connection = this._connection;
    if (!connection || this._session || this._blocked || this._removed || !this._mounted) return;
    const session = {
      generation: ++this._generation,
      connection,
      subscribed: false,
      unsubscribe: null,
      reading: false,
      pending: null,
    };
    this._session = session;
    this._status(recovering ? "Reconnecting to Home Assistant…" : "Loading inventory…");
    this._ui.areas.setAttribute("aria-busy", "true");
    try {
      const unsubscribe = await connection.subscribeMessage(
        (event) => this._event(session, event),
        { type: `${DOMAIN}/subscribe`, transaction_id: id },
        { resubscribe: false },
      );
      if (!this._active(session)) {
        release(unsubscribe);
        return;
      }
      if (typeof unsubscribe !== "function") throw new Error("Subscription was not acknowledged");
      session.unsubscribe = unsubscribe;
      session.subscribed = true;
      this._resetDiscovery();
      const initialId = session.pending ?? transactionId();
      session.pending = null;
      this._refresh(session, initialId);
      this._readContext(session);
    } catch (error) {
      if (!this._active(session)) return;
      const support = supportId(error, id);
      if (denied(error)) {
        this._deny(support);
        return;
      }
      if (["unloaded", "not_loaded"].includes(error?.code)) {
        this._remove(support);
        return;
      }
      this._endSession();
      if (!connection.connected) {
        this._status("Connection interrupted. Waiting for Home Assistant…");
        return;
      }
      this._status("Could not subscribe to inventory changes.", support, () => {
        if (this._connection === connection) this._register(id, true);
      });
    }
  }

  _event(session, event) {
    if (!this._active(session)) return;
    const id = validId(event?.transaction_id) ? event.transaction_id : undefined;
    if (event?.type === "denied") {
      this._deny(id);
    } else if (event?.type === "unloaded") {
      this._remove(id);
    } else if (event?.type === "changed" && id) {
      if (session.subscribed) this._refresh(session, id);
      else session.pending = id;
    }
  }

  async _refresh(session, id) {
    if (!this._active(session) || !session.subscribed) return;
    if (session.reading) {
      session.pending = id;
      return;
    }
    session.reading = true;
    this._ui.areas.setAttribute("aria-busy", "true");
    this._status(this._ui.inventory.hidden ? "Loading inventory…" : "Refreshing inventory…");
    try {
      const snapshot = await session.connection.sendMessagePromise({
        type: `${DOMAIN}/inventory`,
        transaction_id: id,
      });
      if (!this._active(session) || session.pending) return;
      const count = validateSnapshot(snapshot, id);
      this._renderInventory(snapshot, count);
      if (session.context) this._paintContext(session);
      if (session.inventoryLoaded) this._readContext(session);
      session.inventoryLoaded = true;
      this._status("");
      this._ui.announcement.textContent = `Inventory updated. ${snapshot.areas.length} ${areaLabel(snapshot.areas.length)} and ${count} ${climateLabel(count)}.`;
    } catch (error) {
      if (!this._active(session)) return;
      const support = supportId(error, id);
      if (denied(error)) {
        this._deny(support);
        return;
      }
      if (["unloaded", "not_loaded"].includes(error?.code)) {
        this._remove(support);
        return;
      }
      if (session.pending) return;
      this._clear();
      this._status("Inventory is unavailable. Please try again.", support, () => this._refresh(session, id));
    } finally {
      if (this._active(session)) {
        session.reading = false;
        const next = session.pending;
        session.pending = null;
        if (next) this._refresh(session, next);
        else this._ui.areas.setAttribute("aria-busy", "false");
      }
    }
  }

_contextStatus(text, retry = false) {
    this._ui.feedback.textContent = text;
    this._ui["retry-context"].hidden = !retry;
  }

  async _readContext(session) {
    if (!this._active(session)) return false;
    const sequence = session.contextRead = (session.contextRead ?? 0) + 1;
    try {
      const data = await this._contextCall(session, "list", {});
      if (!this._active(session) || session.contextRead !== sequence) return false;
      if (!data || !Number.isInteger(data.revision) || typeof data.installation_uuid !== "string" ||
          !data.by_area || typeof data.by_area !== "object") throw new Error("Invalid snapshot");
      if (session.context && data.revision < session.context.revision) return false;
      session.context = data;
      this._contextStatus("");
      this._paintContext(session);
      return true;
    } catch (error) {
      if (!this._active(session)) return false;
      if (denied(error)) this._deny();
      else if (session.contextRead === sequence) {
        session.context = null;
        this._paintContext(session);
        this._contextStatus("Beacon information is unavailable.", true);
      }
      return false;
    }
  }

  async _contextCall(session, op, fields) {
    if (!this._active(session)) throw new Error("Inactive session");
    let timeout;
    try {
      return await Promise.race([
        session.connection.sendMessagePromise({
          type: `${DOMAIN}/context/${op}`, transaction_id: transactionId(), ...fields,
        }),
        new Promise((_, reject) => {
          timeout = setTimeout(() => reject(new Error("Request timed out")), 15000);
        }),
      ]);
    } finally {
      clearTimeout(timeout);
    }
  }

  _paintContext(session) {
    const data = session.context;
    const installation = this._ui.installation;
    const pending = this._ui.reservations;
    const focus = this.shadowRoot.activeElement;
    const hadFocus = focus?.closest(".beacon-actions");
    const button = focus?.textContent;
    if (!session.draft || session.draft.area !== null) {
      installation.replaceChildren();
      if (data) {
        renderInstallationUuid(installation, data.installation_uuid, async (input) => {
          try {
            await navigator.clipboard.writeText(input.value);
            if (this._active(session)) this._contextStatus("UUID copied.");
          } catch {
            if (!this._active(session)) return;
            input.focus();
            input.select();
            this._contextStatus("Select and copy the UUID manually.");
          }
        }, () => this._editContext(session, null, installation, null));
      }
    }
    pending.replaceChildren();
    const reserved = new Set(data?.pending ?? []);
    const remove = (area) => {
      if (!data || session.saving || session.draft || !confirmRemove((text) => window.confirm(text))) return;
      this._saveContext(session, "remove", area, data.revision, null);
    };
    for (const area of reserved) {
      const action = node("button", "", "Remove");
      action.addEventListener("click", () => remove(area));
      pending.append(node("span", "", `Pending association · ${area}`), action);
    }
    for (const [area, group] of this._groups) {
      if (area === UNASSIGNED) continue;
      let host = group.querySelector(".beacon-actions");
      if (!host) {
        host = node("div", "beacon-actions");
        group.append(host);
      }
      if (session.draft?.host === host) continue;
      host.replaceChildren();
      if (!data) continue;
      if (reserved.has(area)) {
        host.textContent = "Remove the pending association before assigning this area.";
        continue;
      }
      const linked = Object.hasOwn(data.by_area, area) ? data.by_area[area] : null;
      renderContext(host, linked, () => this._editContext(session, area, host, linked), () => remove(area));
    }
    if (hadFocus && !focus.isConnected && hadFocus.isConnected) {
      const buttons = Array.from(hadFocus.querySelectorAll("button"));
      (buttons.find((item) => item.textContent === button) ?? buttons[0])?.focus({ preventScroll: true });
    }
  }

  _editContext(session, area, host, linked) {
    if (!this._active(session) || session.saving || !session.context) return;
    if (session.draft) {
      session.draft.host.querySelector("input")?.focus();
      this._contextStatus("Save or cancel the current edit first.");
      return;
    }
    const draft = session.draft = {area, host, revision: session.context.revision};
    const form = node("form");
    form.noValidate = true;
    const field = (name, title, value) => {
      const label = node("label", "", title);
      const input = node("input");
      input.name = name;
      input.value = value;
      input.autocomplete = "off";
      input.spellcheck = false;
      if (name !== "uuid") input.inputMode = "numeric";
      input.addEventListener("input", () => input.setCustomValidity(""));
      label.append(input);
      form.append(label);
      return input;
    };
    const uuid = field("uuid", area === null ? "Installation UUID" : "UUID",
      initialBeaconUuid(session.context.installation_uuid, linked));
    if (area !== null) {
      field("major", "Major", linked?.major ?? "");
      field("minor", "Minor", linked?.minor ?? "");
    }
    const save = node("button", "", "Save");
    const cancel = node("button", "", "Cancel");
    cancel.type = "button";
    cancel.addEventListener("click", () => {
      if (session.saving) return;
      session.draft = null;
      this._contextStatus("");
      this._paintContext(session);
      host.querySelector("button")?.focus();
    });
    form.append(save, cancel);
    form.addEventListener("submit", (event) => {
      event.preventDefault();
      if (session.saving || !session.context || session.draft !== draft) return;
      const beacon = area === null ? null : readBeaconForm(form);
      if (area !== null && !beacon) return;
      const installationUuid = area === null ? normalizeBeaconUuid(uuid.value) : null;
      if (area === null && installationUuid === null) {
        uuid.setCustomValidity("Enter a valid UUID.");
        uuid.reportValidity();
        uuid.focus();
        return;
      }
      if (draft.revision !== session.context.revision) {
        draft.revision = session.context.revision;
        this._contextStatus("Settings changed. Review the values and save again.");
        return;
      }
      if (linked && !confirmReplace((text) => window.confirm(text))) return;
      const op = area === null ? "set_default_uuid" : linked ? "replace" : "add";
      this._saveContext(session, op, area, draft.revision, beacon ?? installationUuid);
    });
    host.replaceChildren(form);
    (form.elements.namedItem("major") ?? uuid).focus();
  }

  async _saveContext(session, op, area, revision, value) {
    if (!this._active(session) || session.saving) return;
    session.saving = true;
    const draft = session.draft;
    const toggle = (busy) => draft?.host.querySelectorAll("input,button").forEach(el => { el.disabled = busy; });
    toggle(true);
    this._contextStatus("Saving…");
    try {
      const send = (action, fields) => this._contextCall(session, action, fields);
      if (op === "set_default_uuid") {
        await send(op, {expected_revision: revision, installation_uuid: value});
      } else {
        await submitBeacon(send, op, area, revision, value);
      }
      if (!this._active(session)) return;
      session.draft = null;
      if (await this._readContext(session)) {
        this._contextStatus("Saved.");
        draft?.host.querySelector("button")?.focus({ preventScroll: true });
      } else if (this._active(session)) {
        this._contextStatus("Saved. Refresh beacon information.", true);
      }
    } catch (error) {
      if (!this._active(session)) return;
      if (denied(error)) {
        this._deny();
        return;
      }
      const code = error?.code ?? error?.error?.code;
      const messages = {
        beacon_in_use: "This beacon belongs to another area.",
        already_assigned: "This beacon is already assigned here.",
        area_occupied: "This area already has a beacon.",
        invalid_uuid: "Enter a valid UUID.",
        invalid_beacon: "Check the beacon values.",
        stale_revision: "Settings changed. Review and save again.",
      };
      if (!Object.hasOwn(messages, code) || code === "stale_revision") {
        if (!await this._readContext(session)) return;
        const latest = session.context;
        const binding = latest.by_area[area];
        const matches = op === "set_default_uuid" ? latest.installation_uuid === value :
          op === "remove" ? !binding :
          binding && binding.uuid === value.uuid && binding.major === value.major && binding.minor === value.minor;
        if (latest.revision > revision && matches && code !== "stale_revision") {
          session.draft = null;
          this._paintContext(session);
          this._contextStatus("Current settings verified.");
          draft?.host.querySelector("button")?.focus({ preventScroll: true });
          return;
        }
        if (draft) draft.revision = latest.revision;
      }
      this._contextStatus(Object.hasOwn(messages, code) ? messages[code] :
        "Save could not be confirmed. Check the current settings.");
    } finally {
      session.saving = false;
      toggle(false);
    }
  }

  _rememberGroups() {
    for (const [key, group] of this._groups) {
      if (group.open) this._expanded.add(key);
      else this._expanded.delete(key);
    }
  }

  _renderInventory(snapshot, count) {
    this._rememberGroups();
    const focused = this.shadowRoot.activeElement;
    const hadGroupFocus = this._ui.groups.contains(focused);
    const next = new Map();
    const update = (key, name, floor, rows) => {
      let group = this._groups.get(key);
      if (!group) {
        group = node("details");
        group.open = this._expanded.has(key);
        const summary = node("summary");
        summary.append(node("span", "group-title"), node("span", "count"));
        group.append(summary, node("ul", "rows"));
      }
      const title = group.querySelector(".group-title");
      title.textContent = name;
      if (floor) title.append(node("span", "floor", floor));
      const badge = group.querySelector(".count");
      badge.textContent = String(rows.length);
      badge.setAttribute("aria-label", `${rows.length} ${climateLabel(rows.length)}`);
      const content = document.createDocumentFragment();
      if (!rows.length) content.append(node("li", "no-rows", "No climate entities"));
      for (const row of rows) {
        const item = node("li", "row");
        const entity = node("div", "entity", label(row.name, row.entity_id));
        entity.append(node("span", "identifier", row.entity_id));
        item.append(entity, node("span", "domain", row.domain));
        content.append(item);
      }
      group.querySelector(".rows").replaceChildren(content);
      next.set(key, group);
    };
    for (const area of snapshot.areas) {
      update(area.id, label(area.name, area.id), label(area.floor_name, ""), area.climate);
    }
    if (snapshot.unassigned.length) update(UNASSIGNED, "Unassigned", "", snapshot.unassigned);
    for (const [key, group] of this._groups) {
      if (!next.has(key)) group.remove();
    }
    for (const key of this._expanded) {
      if (!next.has(key)) this._expanded.delete(key);
    }
    let cursor = this._ui.groups.firstElementChild;
    for (const group of next.values()) {
      if (group !== cursor) this._ui.groups.insertBefore(group, cursor);
      cursor = group.nextElementSibling;
    }
    this._groups = next;
    this._ui["area-label"].textContent = areaLabel(snapshot.areas.length);
    this._ui["climate-label"].textContent = climateLabel(count);
    this._ui["area-count"].textContent = String(snapshot.areas.length);
    this._ui["climate-count"].textContent = String(count);
    this._ui["empty-inventory"].hidden = next.size !== 0;
    this._ui.inventory.hidden = false;
    if (hadGroupFocus && this.shadowRoot.activeElement !== focused) {
      const target = focused.isConnected ? focused : this._ui["areas-tab"];
      target.focus({ preventScroll: true });
    }
  }
}

if (!customElements.get(ELEMENT)) customElements.define(ELEMENT, MagicHome);

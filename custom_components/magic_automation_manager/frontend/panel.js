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
        <div class="heading"><h2 id="boxes-title">Adopted Magic Boxes</h2><span class="count">0</span></div>
        <div class="card empty">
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
      </section>
      <section id="areas" aria-labelledby="areas-title" hidden>
        <div class="heading"><h2 id="areas-title">Areas</h2></div>
        <div id="inventory" hidden>
          <div class="totals"><span><strong id="area-count"></strong> <span id="area-label">areas</span></span><span><strong id="climate-count"></strong> <span id="climate-label">climate entities</span></span></div>
          <div id="groups"></div>
          <div class="card empty" id="empty-inventory" hidden><h3>No areas or climate entities</h3><p>Home Assistant has no inventory to show yet.</p></div>
        </div>
      </section>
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
    this._select("boxes");
    this._status("Loading inventory…");
    this._sync();
  }

  disconnectedCallback() {
    this._mounted = false;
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
    if (changed && section === "areas" && this._session?.subscribed) {
      this._refresh(this._session, transactionId());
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
    this._retry = null;
    this._clear();
    if (session) {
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
      const initialId = session.pending ?? transactionId();
      session.pending = null;
      this._refresh(session, initialId);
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

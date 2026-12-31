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

const PROFILE_FIRMWARE = new Set(["0.0.3-dev", "0.0.4-dev", "0.0.5-dev", "0.0.5", "0.0.6-dev", "1.0.0"]);
const ADOPTION_FIRMWARE = new Set(["0.0.2-dev", ...PROFILE_FIRMWARE]);

function healthPanel(data) {
  const section = node("div", "mini-health");
  const time = value => value ? new Date(value).toLocaleString(undefined, {
    month: "short", day: "numeric", hour: "2-digit", minute: "2-digit", second: "2-digit"
  }) : "Not confirmed";
  const notes = {
    discovery: "Check the Mini connection and device identity.",
    verification: "Could not verify the device. Check the pairing and connection.",
    sync: "Live sync interrupted. Check the applied configuration.",
    profile: "Profile mismatch. Review the room configuration."
  };
  const status = data.state === "stale" ? "Last known readings · Out of date"
    : data.state === "current" ? "Current readings" : "Device readings unavailable";
  section.append(node("strong", "health-title", status));
  if (data.failure) section.append(node("p", "health-note", notes[data.failure] || "Check the device."));
  else if (data.recovered) section.append(node("p", "health-note", "Recovered · " + time(data.recovered)));
  const grid = node("dl");
  function pair(label, value) {
    const cell = node("div");
    cell.append(node("dt", "", label), node("dd", "", value));
    grid.append(cell);
  }
  if (data.state !== "missing") {
    pair("Battery", data.battery >= 0 ? data.battery + "%" + (data.charging ? " · Charging" : " · Not charging") : "Unknown");
    pair("Wi-Fi", data.wifi ? "Connected" : "Disconnected");
    pair("Selected room", data.room || "Unknown");
    pair("Selection", data.manual ? "Manual" : "Automatic");
  }
  pair("Applied revision", data.revision === null ? "Not confirmed" : data.revision || "Not configured");
  pair("Manager revision", data.expected ?? "Not configured");
  pair("Last contact", time(data.contact));
  pair("Last sync", time(data.sync));
  section.append(grid);
  return section;
}

function discoveryCard(row, panel, expanded = null) {
  const item = node("li", "discovery-row");
  const details = node("div");
  if (expanded === null) details.append(node("strong", "", row.display_name));
  details.append(
    node("p", "identifier", `${row.model} · Firmware ${row.firmware}`)
  );
  const compatible = row.model === "MINI" && ADOPTION_FIRMWARE.has(row.firmware);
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
  const status = node("span", "count", labels[row.status]);
  let body = item;
  if (expanded === null) {
    item.append(details, status);
  } else {
    const box = node("details", "managed-box");
    box.open = expanded;
    box.addEventListener("toggle", () => {
      if (!box.open && box.isConnected && panel._editing?.id === row.id) {
        panel._editing = null;
        panel._ui.configuration.replaceChildren();
        panel._ui.configuration.hidden = true;
      }
    });
    const summary = node("summary");
    summary.append(node("strong", "group-title", row.display_name), status);
    body = node("div", "box-body");
    body.append(details);
    box.append(summary, body);
    item.append(box);
  }
  const controls = node("div", "box-actions");
  function add(action, label) {
    const button = node("button", action, label);
    button.type = "button";
    button.setAttribute("aria-label", label + " " + row.display_name);
    button.addEventListener("click", () => panel._boxAction(row, action));
    controls.append(button);
  }
  if (row.status === "adopted" && compatible && PROFILE_FIRMWARE.has(row.firmware)) add("configure", "Configure");
  if (["disconnected", "identity_conflict"].includes(row.status)) {
    add("lighting", "Legacy lighting access");
  }
  if (row.status === "available" && compatible) add("adopt", "Adopt");
  if (["adopted", "disconnected", "identity_conflict"].includes(row.status)) add("rename", "Rename");
  if (row.status === "pending") add("retry", "Retry adoption");
  if (["adopted", "disconnected", "identity_conflict", "pending"].includes(row.status)) add("remove", "Remove");
  if (["released", "revoked"].includes(row.status)) add("confirm_reset", "Confirm reset");
  if (controls.childElementCount) body.append(controls);
  if (row.diagnostics) body.append(healthPanel(row.diagnostics));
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
    const started = Date.now();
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
    const devices = bindings.map(row => {
      const diagnostics = data.diagnostics?.[row.id];
      if (!diagnostics) return row;
      const expires = Math.max(0, diagnostics.expires - Math.max(0, Date.now() - started));
      if (row.status === "adopted" && !expires) {
        return {...row, status: "disconnected", diagnostics: {...diagnostics, expires: 0,
          state: diagnostics.state === "missing" ? "missing" : "stale"}};
      }
      return {...row, diagnostics: {...diagnostics, expires}};
    });
    panel._showDiscovery(data.status === "degraded" ? null : discoveryRows(data, id), devices);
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

function brightnessEditor(row, save) {
  const box = node("details", "brightness");
  const summary = node("summary");
  const form = node("form");
  const lines = node("div");
  const status = node("p", "identifier");
  status.setAttribute("role", "status");
  summary.textContent = "Brightness Schedule";
  const add = node("button", "", "Add Schedule");
  const submit = node("button", "", "Save schedule");
  add.type = "button";
  submit.type = "submit";
  function addTime(value) {
    const line = node("div", "preset");
    function field(title, type, initial) {
      const label = node("label", "", title);
      const input = node("input");
      input.type = type;
      input.required = true;
      input.value = initial ?? "";
      label.append(input);
      line.append(label);
      return input;
    }
    const start = field("From", "time", value?.start);
    field("To", "time", value?.end);
    const level = field("Brightness (%)", "number", value?.percent);
    level.min = "1";
    level.max = "100";
    level.step = "1";
    const remove = node("button", "", "Remove");
    remove.type = "button";
    remove.onclick = () => { line.remove(); status.textContent = "Unsaved changes"; };
    line.append(remove);
    lines.append(line);
    if (!value) start.focus();
  }
  row.dimmer.rows.forEach(addTime);
  add.onclick = () => { addTime(); status.textContent = "Unsaved changes"; };
  form.oninput = () => { status.textContent = "Unsaved changes"; };
  form.onsubmit = async event => {
    event.preventDefault();
    if (submit.disabled || !form.reportValidity()) return;
    const rows = Array.from(lines.children, line => {
      const [start, end, level] = line.querySelectorAll("input");
      return {start: start.value, end: end.value, percent: level.valueAsNumber};
    });
    const busy = new Set();
    const minute = clock => Number(clock.slice(0, 2)) * 60 + Number(clock.slice(3));
    for (const row of rows) {
      let i = minute(row.start);
      do {
        if (busy.has(i)) {
          status.textContent = "Time ranges overlap. Check From and To.";
          return;
        }
        busy.add(i);
        i = (i + 1) % 1440;
      } while (i !== minute(row.end));
    }
    for (const field of form.elements) field.disabled = true;
    status.textContent = "Saving…";
    try {
      row.dimmer = await save(rows);
      lines.replaceChildren();
      row.dimmer.rows.forEach(addTime);
      status.textContent = rows.length ? "Schedule saved." : "Light default restored.";
    } catch {
      status.textContent = "Save not confirmed. Reopen Areas and check the schedule.";
    } finally {
      for (const field of form.elements) field.disabled = false;
    }
  };
  form.append(node("p", "identifier", "Tap ON to use the scheduled brightness. Drag to override. Times follow Home Assistant local time. Ranges can cross midnight. Matching times cover 24 hours. Outside a range, ON uses the light default."),
    lines, add, submit, status);
  box.append(summary, form);
  return box;
}

function areaLabel(count) {
  return count === 1 ? "area" : "areas";
}

function climateLabel(count) {
  return count === 1 ? "entity" : "entities";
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
    .brand a { color: var(--primary-text-color, inherit); padding: .4rem 0; margin-inline-start: auto; }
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
    .control-areas { display:grid; gap:.7rem; margin-top:.8rem; grid-template-columns:minmax(0,1fr); }
    .control-summary { font-size:.9rem; font-weight:600; }
    .control-line label { align-items:center; cursor:pointer; min-width:0; }
    .control-line input, .control-room input { width:1.2rem; height:1.2rem; flex:none; }
    .control-line:has(input:checked) strong { color:var(--primary-text-color, var(--ink)); }
    .control-changes { font-size:.9rem; color:var(--muted); }
    .control-changes:empty { display:none; }
    .control-room .count { font-variant-numeric:tabular-nums; }
    #configuration .box-actions { margin-top:1rem; }
    .box-actions .configure, .box-actions .adopt, .box-actions .retry { color: #21183c; background: var(--violet); }
    #box-feedback:not(:empty) { margin: .8rem 0; }
    #box-list, #discovery-list { list-style: none; margin: 0; padding: 0; }
    #discovery-status, .discovery-row { padding: 1rem 1.25rem; }
    .discovery-row { display: flex; flex-wrap: wrap; gap: .5rem 1rem; align-items: center; justify-content: space-between; }
    #box-list > li { display: block; padding: 0; }
    .managed-box { border: none; background: transparent; }
    .managed-box summary { flex-wrap: wrap; }
    .managed-box .group-title { overflow-wrap: anywhere; flex-basis: 7rem; }
    .managed-box .count { font-size: .875rem; color: var(--muted); }
    .box-body { display: grid; gap: .8rem; padding: 0 1rem 1rem; }
    .area-filters { display:flex; flex-wrap:wrap; gap:.4rem 1rem; margin:0 1rem .5rem; }
    .area-filters label { display:flex; gap:.4rem; align-items:center; min-height:2.5rem; cursor:pointer; }
    .area-filters input { width:1.1rem; height:1.1rem; accent-color:var(--primary-color,#6346b3); margin:0; }
    .brightness { flex:1 0 100%; border:none; background:transparent; min-width:0; }
    .brightness summary { cursor:pointer; padding:.4rem 0; color:var(--primary-color,#6441aa); }
    .brightness .preset { display:flex; align-items:end; gap:.55rem; flex-wrap:wrap; padding:.8rem 0; border-bottom:1px solid var(--line); }
    .preset label { display:grid; font-size:.85rem; gap:.25rem; flex:1 1 7rem; min-width:0; }
    .brightness input { min-width:0; width:100%; font-size:1rem; color:inherit; background:transparent; padding:.45rem; min-height:2.65rem; border:1px solid var(--line); border-radius:.5rem; }
    .brightness button { padding:.6rem; margin:.5rem .4rem 0 0; color:var(--primary-color,#6441aa); }
    .brightness button[type=submit] { background:var(--violet); color:#21183c; border-radius:.6rem; }
    .brightness p { font:inherit; font-size:.88rem; color:var(--muted); }
    .mini-health { flex: 1 0 100%; border-top: 1px solid var(--line); padding-top: .75rem; }
    .health-title { font-size: .9rem; }
    .health-note { margin-top: .35rem; font-size: .875rem; }
    .mini-health dl { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 8rem), 1fr)); gap: .8rem; margin: .8rem 0 0; }
    .mini-health dt { color: var(--muted); font-size: .8rem; }
    .mini-health dd { margin: .15rem 0 0; font-size: .9rem; overflow-wrap: anywhere; font-variant-numeric: tabular-nums; }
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
    details[open] > summary::before { transform: rotate(45deg); }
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
  #history { padding: 16px; overflow-wrap: anywhere; }
      #history summary { cursor: pointer; padding: 12px 0; }
      #history details { border-bottom: 1px solid var(--divider-color); }
      #historyOpen { margin-top: 12px; }
    </style>
  <div class="page">
    <header>
      <h1>Magic Home</h1>
      <div class="brand"><span id="product">Magic Automation Manager</span><span class="version" hidden></span><a href="https://github.com/mraquino007/magic-automation-manager-ha-release/issues/new/choose" target="_blank" rel="noopener noreferrer">Help &amp; Support</a></div>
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
          <button type="button" id="historyOpen">Update history</button>
          <section class="card" id="history" aria-label="Update history" hidden></section>
        </section>
      </section>
      <section id="areas" aria-labelledby="areas-title" hidden>
        <div class="heading"><h2 id="areas-title">Areas</h2></div>
        <div id="inventory" hidden>
          <div class="totals"><span><strong id="area-count"></strong> <span id="area-label">areas</span></span><span><strong id="climate-count"></strong> <span id="climate-label">climate entities</span></span></div>
          <div id="groups"></div>
          <div id="lighting" role="status"></div>
          <div class="card empty" id="empty-inventory" hidden><h3>No areas or entities</h3><p>Home Assistant has no inventory to show yet.</p></div>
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
    this._ui.historyOpen?.addEventListener("click", () => this._history());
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

  _firmwareActions(row, {current, session, actions, status, list, refresh, cancel, button, request}) {
      if (["0.0.6-dev", "1.0.0"].includes(row.firmware)) actions.append(button("Firmware", async () => {
        if (!current() || session.boxBusy) return;
        list.hidden = true;
        session.boxBusy = true;
        status.textContent = "Checking firmware and signed package…";
        try {
          const info = await request({firmware: "status"});
          if (!current()) return;
          actions.replaceChildren(refresh, cancel);
          const details = "Build " + info.active + " · Battery " + info.battery + "%";
          if (info.phase !== "available") {
            status.textContent = details + (info.phase === "current" ? " · Up to date" :
              info.battery < 10 ? " · Charge to at least 10%." : " · No compatible update.");
            return;
          }
          status.textContent = details + " · Signed update " + info.candidate + " available";
          const install = button("Confirm update", async () => {
            if (!current() || session.boxBusy || install.disabled) return;
            install.disabled = true;
            session.boxBusy = true;
            status.textContent = "Updating firmware and checking the restart…";
            actions.replaceChildren();
            try {
              const result = await request({firmware: "install", stamp: info.stamp});
              if (current()) status.textContent = result.phase === "applied" ?
                "Build " + result.active + " confirmed after restart." :
                "Update unconfirmed. Check firmware before retrying.";
            } catch (error) {
              if (denied(error)) this._deny(transactionId());
              else if (current()) status.textContent = "Update unconfirmed. Refresh and check firmware.";
            } finally {
              session.boxBusy = false;
              if (current()) actions.replaceChildren(refresh, cancel);
            }
          });
          actions.prepend(button("Update firmware", () => {
            if (!current() || session.boxBusy) return;
            status.textContent = row.display_name + " · Update build " + info.active +
              " to " + info.candidate + "? Keep the Mini powered through restart. " +
              "Unsaved edits will not be applied.";
            actions.replaceChildren(cancel, install);
            cancel.focus();
          }));
        } catch (error) {
          if (denied(error)) this._deny(transactionId());
          else if (current()) status.textContent = "Firmware update unavailable. Check device support and package.";
          if (current()) actions.replaceChildren(refresh, cancel);
        } finally { session.boxBusy = false; }
      }));
  }

  async _controls(row) {
    const session = this._session;
    const visit = this._visit;
    const host = this._ui.configuration;
    const editor = this._editing = {id: row.id};
    const current = () => this._editing === editor && this._visit === visit &&
      this._session === session && discoveryVisible(this, session);
    const button = (text, action, cls = "") => {
      const el = node("button", cls, text);
      el.type = "button";
      el.addEventListener("click", () => {
        if (current() && !session.boxBusy) return action();
      });
      return el;
    };
    const close = button("Close", () => {
      this._editing = null;
      host.hidden = true;
      host.replaceChildren();
    });
    const refresh = button("Refresh", () => this._controls(row));
    const title = node("h3", "", row.display_name + " · Controls");
    const status = node("p", "context-status", "Reading rooms and controls…");
    status.setAttribute("role", "status");
    const list = node("div", "control-areas");
    const actions = node("div", "box-actions");
    host.hidden = false;
    host.replaceChildren(title, status, list, actions);
    actions.append(close);
    host.scrollIntoView?.({block:"nearest"});

    const request = async (op, fields = {}) => {
      const id = transactionId();
      const result = await session.connection.sendMessagePromise({
        type: DOMAIN + "/controls/" + op, target: row.id, transaction_id: id, ...fields
      });
      if (result?.transaction_id !== id) throw new Error("Unconfirmed response");
      return result;
    };
    const failed = (error, publishing = false) => {
      if (!current()) return;
      if (denied(error)) { this._deny(transactionId()); return; }
      status.textContent = publishing
        ? "Publication not verified. Refresh to check the device before making changes."
        : "Controls unavailable. Check the connection and refresh.";
      actions.replaceChildren(refresh, close);
    };
    const complete = async result => {
      for (let i = 0; current() && result.phase === "pending" && i < 30; i++) {
        status.textContent = "Waiting for the Mini to restart and verify its controls…";
        await new Promise(resolve => setTimeout(resolve, 4000));
        if (!current()) return;
        try { result = await request("check"); }
        catch (error) { if (denied(error)) throw error; }
      }
      if (!current()) return;
      status.textContent = result.phase === "applied"
        ? "Published and synchronized · Revision " + result.revision
        : result.phase === "restored" ? "Previous controls restored. Review and try again."
        : "Publication not verified. Refresh to check the active revision.";
      actions.replaceChildren(refresh, close);
    };
    try {
      const view = await request("editor");
      if (!current()) return;
      if (view.phase === "pending") {
        await complete(view);
        return;
      }
      if (!["review", "legacy"].includes(view.phase)) throw new Error("Invalid review");
      const ready = view.phase === "review";
      const limits = view.limits;
      const missing = new Set(view.missing.map((_, i) => i));
      const areas = view.areas.map(area => ({
        ...area, order: [...area.selection], open: false
      }));
      const summary = node("p", "control-summary");
      const changes = node("div", "control-changes");
      const publish = button("Publish", async () => {
        if (publish.disabled) return;
        const selection = areas.flatMap(area => area.order);
        const contexts = areas.filter(area => area.context && !area.order.length).map(a => a.group);
        session.boxBusy = true;
        actions.replaceChildren();
        list.replaceChildren();
        status.textContent = "Publishing controls…";
        try {
          const result = await request("publish", {
            stamp: view.stamp, selection, contexts, removed: view.missing
          });
          await complete(result);
        } catch (error) { failed(error, true); }
        finally {
          session.boxBusy = false;
          if (current()) this._pollDiscovery(session);
        }
      }, "configure");
      const update = () => {
        const count = areas.reduce((n, a) => n + a.order.length, 0);
        const rooms = areas.filter(a => a.order.length || a.context).length;
        const exceeded = limits && (rooms > limits.rooms || count > limits.total ||
          areas.some(a => a.order.length > limits.per_room));
        const notes = [];
        for (const area of areas) {
          const previous = view.areas.find(a => a.id === area.id);
          const label = token => area.controls.find(c => c.token === token).entity_id;
          for (const key of area.order) {
            if (!area.selection.includes(key)) notes.push("Add · " + area.name + " · " + label(key));
          }
          for (const key of area.selection) {
            if (!area.order.includes(key)) notes.push("Remove · " + area.name + " · " + label(key));
          }
          if (area.order.length && area.selection.length &&
              area.order.join() !== area.selection.join()) {
            notes.push(area.name + " · New order · " + area.order.map(label).join(" → "));
          }
          if (previous.context !== area.context)
            notes.push((area.context ? "Include" : "Remove") + " beacon room · " + area.name);
        }
        view.missing.forEach((label, i) => {
          if (!missing.has(i)) notes.push("Remove unavailable · " + label);
        });
        if (!count) notes.push("Publishing this selection removes all controls.");
        summary.textContent = limits
          ? rooms + "/" + limits.rooms + " rooms · " + count + "/" + limits.total +
            " controls · Up to " + limits.per_room + " per room"
          : rooms + " rooms · " + count + " controls";
        changes.replaceChildren(...notes.map(text => node("p", "", text)));
        publish.disabled = !ready || !!exceeded || !!missing.size;
        status.textContent = !ready ? "Preview only. This firmware does not support unified publication."
          : missing.size ? "Resolve unavailable selections before publishing."
          : exceeded ? "Selection exceeds this device’s capacity. Reduce the selection."
          : "Choose controls in each room. Publishing replaces this Mini’s access and order.";
      };
      const render = () => {
        list.replaceChildren(summary);
        view.missing.forEach((label, i) => {
          if (!missing.has(i)) return;
          const line = node("div", "config-line");
          line.append(node("span", "", "Unavailable · " + label),
            button("Remove from selection", () => { missing.delete(i); render(); }));
          list.append(line);
        });
        for (const area of areas) {
          const section = node("details", "control-room");
          section.open = area.open;
          section.addEventListener("toggle", () => { if (section.isConnected) area.open = section.open; });
          const head = node("summary");
          const total = node("span", "count");
          head.append(node("span", "group-title", area.name), total);
          const rows = node("div", "rows");
          section.append(head, rows);
          const draw = focus => {
            rows.replaceChildren();
            total.textContent = area.order.length + " / " + area.controls.length;
            const selected = area.order.map(token => area.controls.find(c => c.token === token));
            const rest = area.controls.filter(c => !area.order.includes(c.token));
            if (!area.controls.length) rows.append(node("p", "no-rows", "No available controls"));
            if (area.beacon && !area.order.length) {
              const label = node("label", "config-line");
              const box = node("input");
              box.type = "checkbox";
              box.disabled = area.blocked;
              box.checked = area.context;
              box.addEventListener("change", () => { area.context = box.checked; update(); });
              label.append(box, node("span", "", "Include room for beacon navigation"));
              rows.append(label);
            }
            for (const control of [...selected, ...rest]) {
              const index = area.order.indexOf(control.token);
              const line = node("div", "config-line control-line");
              const label = node("label");
              const box = node("input");
              box.type = "checkbox";
              box.checked = index >= 0;
              box.disabled = !control.enabled;
              box.addEventListener("change", () => {
                if (box.checked) {
                  area.order.push(control.token);
                  area.context = false;
                } else area.order.splice(index, 1);
                draw(control.token);
              });
              const info = node("span", "entity");
              info.append(node("strong", "", (index >= 0 ? (index+1) + ". " : "") + control.name),
                node("small", "identifier", control.entity_id + (control.domain === "light" && control.actions === 7 ? " · Dimmer" : "")));
              if (!control.enabled) info.append(node("small", "", "Unavailable or incompatible"));
              label.append(box, info);
              line.append(label);
              if (index >= 0) {
                for (const delta of [-1,1]) {
                  const next = index + delta;
                  const move = button(delta < 0 ? "↑" : "↓", () => {
                    [area.order[index], area.order[next]] = [area.order[next], area.order[index]];
                    draw(control.token);
                  });
                  move.disabled = next < 0 || next >= area.order.length;
                  move.setAttribute("aria-label", (delta < 0 ? "Move up " : "Move down ") + control.entity_id);
                  line.append(move);
                }
              }
              rows.append(line);
              if (focus === control.token) box.focus();
            }
            if (focus) update();
          };
          list.append(section);
          draw();
        }
        list.append(changes);
        update();
      };
      render();
      actions.replaceChildren(publish, refresh, close);
      if (ready) {
        const firmwareRequest = async fields => {
          const id = transactionId();
          const result = await session.connection.sendMessagePromise({
            type: DOMAIN + "/configuration", transaction_id: id, target: row.id, ...fields
          });
          if (result?.transaction_id !== id) throw new Error("Unconfirmed response");
          return result;
        };
        this._firmwareActions(row, {current, session, actions, status, list, refresh,
          cancel: close, button, request: firmwareRequest});
      }
      if (!ready && view.legacy) {
        actions.append(button("Legacy configuration", () => this._configure(row)),
          button("Legacy lighting access", () => this._lightingAccess(row)));
      }
    } catch (error) { failed(error); }
  }

  async _lightingAccess(row) {
    const session = this._session;
    const host = this._ui.configuration;
    const visit = this._visit;
    const editor = this._editing = {id: row.id};
    const current = () => this._editing === editor && this._visit === visit &&
      this._session === session && discoveryVisible(this, session);
    const button = (label, fn) => {
      const b = node("button", "", label);
      b.type = "button";
      b.addEventListener("click", fn);
      return b;
    };
    const close = button("Close", () => {
      if (!current()) return;
      this._editing = null;
      host.replaceChildren();
      host.hidden = true;
    });
    const request = async fields => {
      const id = transactionId();
      const reply = await session.connection.sendMessagePromise({
        type: DOMAIN + "/lighting/access", target: row.id, transaction_id: id, ...fields
      });
      if (reply?.transaction_id !== id) throw new Error("Lost response");
      return reply;
    };
    const title = node("h3", "", row.display_name + " · Lighting access");
    const status = node("p", "context-status", "Reading permissions…");
    status.setAttribute("role", "status");
    const list = node("div");
    const actions = node("div", "box-actions");
    const refresh = button("Refresh", () => {
      if (current() && !session.boxBusy) return this._lightingAccess(row);
    });
    host.hidden = false;
    host.replaceChildren(title, status, list, actions);
    actions.replaceChildren(close);
    const failed = error => {
      if (!current()) return;
      if (denied(error)) return this._deny(transactionId());
      status.textContent = "Permission not confirmed. Refresh to check before trying again.";
      list.replaceChildren();
      actions.replaceChildren(refresh, close);
    };
    const review = (choice, revoke) => {
      if (!current() || session.boxBusy) return;
      const action = revoke ? "revoke" : "authorize";
      const fields = {action, token: choice.token, confirm: true};
      status.textContent = (revoke ? "Revoke" : "Allow") + " on/off access for " +
        row.display_name + " in " + (choice.area || choice.area_id) + "?";
      list.replaceChildren(node("p", "", choice.entity_id));
      const cancel = button("Cancel", () => {
        if (current() && !session.boxBusy) return this._lightingAccess(row);
      });
      const save = button(revoke ? "Confirm revocation" : "Confirm access", async () => {
        if (!current() || session.boxBusy || save.disabled) return;
        session.boxBusy = true;
        save.disabled = true;
        actions.replaceChildren();
        list.replaceChildren();
        status.textContent = "Saving permission…";
        try {
          const result = await request(fields);
          if (!current()) return;
          if (result.granted !== !revoke) throw new Error("Unexpected result");
          status.textContent = revoke ? "Lighting access revoked in Manager." :
            "Access saved. Open Configure → Control layout to check or publish lighting.";
          actions.replaceChildren(refresh, close);
        } catch (error) { failed(error); }
        finally { session.boxBusy = false; }
      });
      if (!revoke && choice.requires_designation) {
        const label = node("label", "config-line");
        const tick = node("input");
        tick.type = "checkbox";
        save.disabled = true;
        tick.addEventListener("change", () => {
          save.disabled = !tick.checked;
          fields.designate = tick.checked;
        });
        label.append(tick, node("span", "", "I confirm this switch controls a light."));
        list.append(label);
      }
      actions.replaceChildren(cancel, save);
      cancel.focus();
    };
    try {
      const data = await request({action: "review"});
      if (!current()) return;
      actions.replaceChildren(refresh, close);
      if (data.current) {
        status.textContent = "Authorized in Manager · " + (data.current.area || data.current.area_id) +
          " · " + data.current.entity_id;
        list.append(button("Revoke lighting access", () => review(data.current, true)));
        return;
      }
      status.textContent = data.choices.length ?
        "Choose one output. Lighting follows Climate in a shared room." :
        "No eligible outputs. Check the connection, room profile and entity availability.";
      for (const choice of data.choices) {
        const line = node("div", "config-line");
        const name = node("div", "entity", choice.area + " · " + choice.name);
        name.append(node("span", "identifier", choice.entity_id));
        const select = button("Review", () => review(choice, false));
        select.setAttribute("aria-label", "Review " + choice.entity_id);
        line.append(name, select);
        list.append(line);
      }
    } catch (error) { failed(error); }
  }

  async _lightingInventory() {
    const session = this._session;
    const host = this._ui.lighting;
    const visit = this._visit;
    const id = this._lightingRequest = transactionId();
    const active = () => session && this._session === session && this._active(session) &&
      session.subscribed && session.connection.connected && this._section === "areas" &&
      !document.hidden && this._visit === visit && this._lightingRequest === id;
    if (!active()) return;
    try {
      const data = await session.connection.sendMessagePromise({
        type: DOMAIN + "/lighting/list", transaction_id: id
      });
      if (!active()) return;
      if (data?.transaction_id !== id || !Array.isArray(data.rows)) throw new Error();
      host.replaceChildren();
      return data.rows;
    } catch (error) {
      if (!active()) return;
      if (denied(error)) this._deny(id);
      else host.replaceChildren(node("p", "", "Lighting unavailable. Reopen Areas to retry."));
    }
  }

  async _saveBrightness(row, rows, session) {
    const active = () => session && this._active(session) && session.subscribed &&
      session.connection.connected && this._section === "areas" && !document.hidden;
    if (!active()) throw new Error();
    const tx = transactionId();
    const result = await session.connection.sendMessagePromise({
      type: DOMAIN + "/lighting/presets", transaction_id: tx, entity_id: row.entity_id,
      stamp: row.dimmer.stamp, rows
    });
    if (!active() || result?.transaction_id !== tx || !Array.isArray(result.dimmer?.rows)) throw new Error();
    return result.dimmer;
  }

  async _history() {
    const session = this._session;
    const visit = this._visit;
    const host = this._ui.history;
    const id = this._historyRequest = transactionId();
    const active = () => this._historyRequest === id && this._visit === visit &&
      this._session === session && discoveryVisible(this, session);
    if (!active()) return;
    host.hidden = false;
    host.replaceChildren(node("p", "", "Checking history…"));
    const close = () => {
      this._historyRequest = null;
      host.replaceChildren();
      host.hidden = true;
    };
    const button = (label, fn) => {
      const control = node("button", "", label);
      control.type = "button";
      control.addEventListener("click", fn);
      return control;
    };
    try {
      const data = await session.connection.sendMessagePromise({
        type: DOMAIN + "/audit/list", transaction_id: id
      });
      if (!active()) return;
      if (data?.transaction_id !== id || !Array.isArray(data.events)) throw new Error();
      const events = data.events;
      const render = start => {
        if (!active()) return;
        const end = Math.min(events.length, start + 20);
        host.replaceChildren(node("p", "", events.length ?
          (start + 1) + "–" + end + " of " + events.length + " events · Newest first" :
          "No lifecycle events recorded."));
        host.append(button("Close history", close));
        for (const e of events.slice(start, end)) {
          const row = node("details");
          const title = new Date(e.time).toLocaleString() + " · " + e.action + " · " + e.outcome;
          row.append(node("summary", "", title + (e.observed != null ? " · " + e.observed : "")));
          row.append(node("p", "", (e.name || "Administrator") + " · " + e.actor));
          row.append(node("p", "", "Device " + e.device + " · Transaction " + e.transaction));
          for (const key of ["prior", "candidate", "requested", "observed", "profile", "component",
                             "previous", "added", "removed", "reordered", "confirmed"]) {
            if (e[key] != null) row.append(node("p", "", key + " · " + String(e[key])));
          }
          host.append(row);
        }
        if (start) host.append(button("Newer", () => render(start - 20)));
        if (end < events.length) host.append(button("Older", () => render(end)));
      };
      render(0);
    } catch {
      if (active()) host.replaceChildren(node("p", "", "History could not be verified."),
        button("Close history", close));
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
        if (data.phase === "applied" && JSON.stringify(data.keys) === JSON.stringify(selected)) {
          status.textContent = "No changes. The Mini will stay online.";
          return;
        }
        const names = keys => keys.map(k => rows.get(k).room + " · " + rows.get(k).label).join(", ") || "None";
        if (!window.confirm(row.display_name + "\nCurrent: " + names(data.keys) + "\nProposed: " +
          names(selected) + "\nNew controls need permission. Removed controls lose access. Restart this Mini?")) return;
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
      const display = button("Control layout", async () => {
        if (!current() || session.boxBusy) return;
        if (JSON.stringify(selected) !== JSON.stringify(data.keys)) {
          status.textContent = "Apply room edits or refresh before reviewing the layout.";
          return;
        }
        session.boxBusy = true;
        list.replaceChildren();
        actions.replaceChildren();
        status.textContent = "Checking layout support…";
        const read = () => request({display:"status"});
        const show = (info, expected = null) => {
          const labels = {amber:"Amber", standard:"Standard", lighting:"Standard + lighting", unknown:"Unrecognized"};
          const from = labels[info.display] + " · Layout revision " + info.revision;
          const lamp = info.lighting && info.output;
          const fixture = lamp ? lamp.area + " · " + lamp.entity_id : "";
          let outcome = info.phase === "fallback" ? "Recovered" : "Active";
          if (expected) {
            const exact = info.phase === "applied" && info.display === expected.display &&
              info.revision === expected.revision && info.epoch === expected.revision;
            outcome = exact ? "Confirmed after restart" :
              info.phase === "fallback" ? "Update failed. Recovered" : "Requested layout not confirmed. Active";
          }
          status.textContent = outcome + " · " + from;
          list.replaceChildren(node("p", "", "Rooms and timers stay unchanged."));
          if (lamp) {
            list.append(node("p", "", "Lighting access · " + fixture),
              node("p", "identifier", "Lighting follows Climate in a shared room."));
          } else if (info.display === "lighting") {
            list.append(node("p", "", "Lighting layout installed. No eligible lighting output."));
          } else {
            list.append(node("p", "identifier", "Lighting requires an available authorized output and a compatible Mini."));
          }
          const send = async target => {
            if (!current() || session.boxBusy) return;
            session.boxBusy = true;
            actions.replaceChildren();
            list.replaceChildren();
            status.textContent = "Publishing layout…";
            try {
              const result = await request({display:target, stamp:info.stamp});
              if (!current()) return;
              if (result.display !== target || result.revision !== info.epoch + 1) throw new Error();
              status.textContent = "Waiting for confirmation after restart…";
              for (let i = 0; i < 18 && current(); i++) {
                await new Promise(resolve => setTimeout(resolve, 4000));
                if (!current()) return;
                try {
                  const next = await read();
                  if (!current()) return;
                  if (next.epoch >= result.revision) {
                    show(next, result);
                    return;
                  }
                } catch (error) { if (denied(error)) throw error; }
              }
              if (current()) {
                status.textContent = "Unconfirmed. Refresh to check the active layout before retrying.";
                actions.replaceChildren(refresh, cancel);
              }
            } catch (error) { failed(error); }
            finally {
              session.boxBusy = false;
              if (current()) this._pollDiscovery(session);
            }
          };
          const publish = target => button("Publish " + labels[target], () => {
            if (!current() || session.boxBusy) return;
            const back = button("Cancel", () => show(info));
            status.textContent = row.display_name + " · " + from + " → " + labels[target];
            list.replaceChildren(node("p", "", "Publish and restart this Mini?"));
            if (target === "lighting") list.append(node("p", "", fixture));
            else if (info.display === "lighting") list.append(node("p", "",
              "This removes the lighting control from the screen. Manage access separately."));
            actions.replaceChildren(back, button("Confirm publication", () => send(target)));
            back.focus();
          });
          actions.replaceChildren(refresh, cancel);
          if (info.display === "standard") actions.prepend(publish("amber"));
          else actions.prepend(publish("standard"));
          if (lamp && info.display !== "lighting") actions.prepend(publish("lighting"));
        };
        try {
          const info = await read();
          if (current()) show(info);
        } catch (error) {
          failed(error);
          if (current()) status.textContent = "Layout unavailable. Check firmware and connection.";
        } finally { session.boxBusy = false; }
      });
      actions.replaceChildren(apply, cancel);
      this._firmwareActions(row, {current, session, actions, status, list, refresh, cancel, button, request});
      if (data.phase === "applied" && data.keys.some(k => !rows.get(k)?.context_only)) actions.append(display);

    } catch (error) { failed(error); }
  }

  async _boxAction(row, action) {
    const session = this._session;
    if (!discoveryVisible(this, session) || session.boxBusy) return;
    const id = transactionId();
    if (action === "lighting") return this._lightingAccess(row);
    if (action === "configure") return this._controls(row);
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
        this._boxView = this._boundStructure = null;
        this._pollDiscovery(session);
      }
    }
  }

  _showDiscovery(rows, bindings = []) {
    clearTimeout(this._healthExpiry);
    const fresh = bindings.filter(row => row.status === "adopted" && row.diagnostics?.expires > 0);
    if (fresh.length) {
      const remaining = Math.min(...fresh.map(row => row.diagnostics.expires));
      this._healthExpiry = setTimeout(() => {
        this._showDiscovery(rows, bindings.map(row => {
          if (!fresh.includes(row)) return row;
          const left = row.diagnostics.expires - remaining;
          if (left > 0) return {...row, diagnostics: {...row.diagnostics, expires: left}};
          return {...row, status: "disconnected", diagnostics: {...row.diagnostics, expires: 0, state: row.diagnostics.state === "missing" ? "missing" : "stale"}};
        }));
      }, remaining);
    }
    const view = JSON.stringify([rows === undefined, rows, bindings]);
    if (view === this._boxView) return;
    this._boxView = view;
    if (this._ui["box-list"]) {
      const bound = this._ui["box-list"];
      // Preserve focus on action buttons during routine telemetry refreshes.
      const structure = JSON.stringify(bindings.map(({diagnostics, ...row}) => [row, !!diagnostics]));
      if (structure !== this._boundStructure) {
        if (this._editing && !bindings.some(row => row.id === this._editing.id)) {
          this._editing = null;
          this._ui.configuration.replaceChildren();
          this._ui.configuration.hidden = true;
        }
        const open = new Set((this._boundIds || []).filter(
          (_, i) => bound.children[i]?.children[0]?.open
        ));
        bound.replaceChildren(...bindings.map(row => discoveryCard(row, this, open.has(row.id))));
        this._boundIds = bindings.map(row => row.id);
        this._boundStructure = structure;
      } else {
        bindings.forEach((row, i) => {
          if (row.diagnostics) bound.children[i].querySelector(".mini-health").replaceWith(healthPanel(row.diagnostics));
        });
      }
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
    this._lightingRequest = null;
    this._ui.lighting?.replaceChildren();
    this._historyRequest = null;
    if (this._ui.history) {
      this._ui.history.replaceChildren();
      this._ui.history.hidden = true;
    }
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
    if (session.polling || !discoveryVisible(this, session)) return;
    clearTimeout(this._pollTimer);
    if (session.boxBusy) {
      // A firmware transfer may span multiple intervals. Never lose the next poll.
      this._pollTimer = setTimeout(() => this._pollDiscovery(session), 1000);
      return;
    }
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
      const climates = validateSnapshot(snapshot, id);
      const lights = this._section === "areas" ? await this._lightingInventory() : [];
      if (!this._active(session) || session.pending) return;
      const count = this._renderInventory(snapshot, climates, lights);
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

  _renderInventory(snapshot, count, lights = []) {
    const outputs = new Map();
    for (const row of lights) {
      if (!["light", "switch"].includes(row.domain)) continue;
      if (!outputs.has(row.area_id)) outputs.set(row.area_id, []);
      outputs.get(row.area_id).push(row);
    }
    this._rememberGroups();
    const focused = this.shadowRoot.activeElement;
    const hadGroupFocus = this._ui.groups.contains(focused);
    const next = new Map();
    const update = (key, name, floor, rows) => {
      const extra = outputs.get(key) || [];
      rows = [...rows, ...extra];
      count += extra.length;
      let group = this._groups.get(key);
      if (!group) {
        group = node("details");
        group.open = this._expanded.has(key);
        const summary = node("summary");
        summary.append(node("span", "group-title"), node("span", "count"));
        group.append(summary);
        if (key !== UNASSIGNED) {
          const filters = node("div", "area-filters");
          filters.setAttribute("role", "group");
          filters.setAttribute("aria-label", "Filter visible entities");
          for (const type of ["Climate", "Light", "Switch"]) {
            const label = node("label");
            const input = node("input");
            input.type = "checkbox";
            input.checked = true;
            input.value = type.toLowerCase();
            input.addEventListener("change", () => group.filterRows());
            label.append(input, type);
            filters.append(label);
          }
          group.append(filters);
        }
        group.append(node("ul", "rows"));
      }
      const title = group.querySelector(".group-title");
      title.textContent = name;
      if (floor) title.append(node("span", "floor", floor));
      const badge = group.querySelector(".count");
      const list = group.querySelector(".rows");
      const previous = new Map(Array.from(list.children, item => [item.dataset.entity, item]));
      const content = document.createDocumentFragment();
      for (const row of rows) {
        const old = previous.get(row.entity_id);
        const identity = JSON.stringify([row.name, row.domain, row.dimmer?.stamp]);
        if (old && old.identity === identity) {
          content.append(old);
          continue;
        }
        const item = node("li", "row");
        item.identity = identity;
        item.dataset.entity = row.entity_id;
        item.dataset.domain = row.domain;
        const entity = node("div", "entity", label(row.name, row.entity_id));
        entity.append(node("span", "identifier", row.entity_id));
        const kind = row.requires_designation ? "Switch · Requires lighting designation" :
          row.dimmer ? "Light · Dimmer" : row.domain === "light" ? "Light" : "Climate";
        item.append(entity, node("span", "domain", kind));
        if (row.dimmer) {
          const session = this._session;
          const editor = brightnessEditor(row, values => this._saveBrightness(row, values, session));
          editor.open = !!old?.querySelector(".brightness")?.open;
          item.append(editor);
        }
        content.append(item);
      }
      const empty = node("li", "no-rows", rows.length ? "No entities match these filters." : "No supported entities");
      content.append(empty);
      list.replaceChildren(content);
      group.filterRows = () => {
        const hidden = new Set(Array.from(group.querySelectorAll(".area-filters input:not(:checked)"), el => el.value));
        let shown = 0;
        for (const item of list.querySelectorAll(".row")) {
          item.hidden = hidden.has(item.dataset.domain);
          if (!item.hidden) shown++;
        }
        empty.hidden = shown > 0;
        badge.textContent = shown === rows.length ? String(shown) : shown + " / " + rows.length;
        badge.setAttribute("aria-label", shown + " visible of " + rows.length);
      };
      group.filterRows();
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
    return count;
  }
}

if (!customElements.get(ELEMENT)) customElements.define(ELEMENT, MagicHome);

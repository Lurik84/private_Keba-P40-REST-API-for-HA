const whole = new Intl.NumberFormat("de-DE", { maximumFractionDigits: 0 });
const decimal = new Intl.NumberFormat("de-DE", { maximumFractionDigits: 2 });
const powerUnits = new Map([["mW", .001], ["W", 1], ["kW", 1000], ["MW", 1000000]]);

function powerInWatts(entity) {
  const raw = entity?.state;
  const scale = powerUnits.get(entity?.attributes?.unit_of_measurement?.trim());
  if (!raw?.trim() || !scale) return null;
  const watts = Number(raw) * scale;
  return Number.isFinite(watts) ? watts : null;
}

function formatPower(watts) {
  if (watts === null) return "–";
  return Math.abs(watts) >= 1000
    ? `${decimal.format(watts / 1000)} kW`
    : `${whole.format(watts)} W`;
}

function setText(element, text) {
  if (element.textContent !== text) element.textContent = text;
}

const cardTemplate = document.createElement("template");
cardTemplate.innerHTML = `
  <style>
    :host { display: block; container-type: inline-size; }
    ha-card {
      display: block;
      padding: clamp(14px, 3cqw, 28px);
      color: var(--primary-text-color, #1a2e3b);
      background: var(--ha-card-background, var(--card-background-color, #fff));
      border: var(--ha-card-border-width, 1px) solid var(--ha-card-border-color, var(--line));
      border-radius: var(--ha-card-border-radius, 14px);
      --muted: var(--secondary-text-color, #506371);
      --line: var(--divider-color, #d6e0e5);
      --surface: var(--secondary-background-color, #f1f5f7);
      --solar: #d39a2e;
      --grid: #4a8cc7;
      --house: #8877cd;
      --charge: #2a9c83;
    }
    * { box-sizing: border-box; }
    header {
      display: flex; flex-wrap: wrap; align-items: flex-start;
      justify-content: space-between; gap: 12px; margin-bottom: 14px;
    }
    h2 { font-size: clamp(1.25rem, 3cqw, 1.65rem); line-height: 1.2; margin: 0; }
    p { margin: 0; }
    .subtle { color: var(--muted); font-size: .85rem; }
    .status { margin-top: 4px; overflow-wrap: anywhere; }
    button, select, input { font: inherit; color: inherit; }
    button, select, input {
      border: 1px solid var(--line); background: var(--surface);
      border-radius: 9px; min-height: 40px; padding: 6px 10px;
    }
    button:not([disabled]), select:not([disabled]), summary { cursor: pointer; }
    button:disabled, select:disabled, input:disabled { opacity: .53; }
    :is(button, select, input, summary):focus-visible {
      outline: 2px solid var(--primary-color, #2a9c83); outline-offset: 2px;
    }
    .layout { display: flex; flex-wrap: wrap; gap: 4px; border-radius: 10px; }
    .layout button { min-height: 34px; font-size: .85rem; }
    .layout [aria-pressed=true] {
      border-color: var(--primary-color, #2a9c83);
      background: color-mix(in srgb, var(--primary-color, #2a9c83) 16%, var(--surface));
    }
    .map {
      display: grid;
      --connector-height: 17px;
      grid-template-columns: minmax(0, 1.12fr) minmax(12px, .31fr) repeat(2, minmax(0, .5fr))
        minmax(12px, .31fr) minmax(0, 1.12fr);
      grid-template-areas:
        ". . . . . pv"
        ". . . . . solarwire"
        "grid gridwire gridwire housewire housewire house"
        ". . . . . ."
        ". . wallbox wallbox . .";
      grid-template-rows: auto var(--connector-height) auto var(--connector-height) auto;
      align-items: center;
      padding: clamp(8px, 2cqw, 20px);
      border: 1px solid var(--line);
      border-radius: 14px;
      background: radial-gradient(circle, var(--line) 1px, transparent 1px) 0 0 / 15px 15px;
    }
    .node {
      display: grid; gap: 3px; align-self: stretch; justify-content: start; align-content: center;
      min-width: 0; min-height: 84px; border: 1px solid var(--line);
      border-top: 3px solid var(--tone); border-radius: 11px;
      padding: clamp(6px, 1.6cqw, 13px);
      background: var(--ha-card-background, var(--card-background-color, #fff));
      overflow-wrap: anywhere;
    }
    .node[data-node=pv] { grid-area: pv; --tone: var(--solar); }
    .node[data-node=grid] { grid-area: grid; --tone: var(--grid); }
    .node[data-node=house] { grid-area: house; --tone: var(--house); }
    .node[data-node=wallbox] { grid-area: wallbox; --tone: var(--charge); }
    .node-title {
      display: flex; align-items: center; gap: 5px;
      color: var(--muted); font-size: clamp(.72rem, 1.6cqw, .88rem); font-weight: 600;
    }
    ha-icon { color: var(--tone); flex: 0 0 auto; --mdc-icon-size: 17px; width: 17px; height: 17px; }
    .power {
      font-size: clamp(.94rem, 3.2cqw, 1.6rem); font-weight: 700;
      white-space: nowrap; font-variant-numeric: tabular-nums; letter-spacing: -.025em;
    }
    .node-note { color: var(--muted); font-size: clamp(.65rem, 1.5cqw, .83rem); line-height: 1.32; }
    .junction {
      grid-column: 3 / 5; grid-row: 3; align-self: center; justify-self: center; z-index: 1;
      width: 16px; height: 16px; display: grid; place-items: center;
      border-radius: 50%; border: 2px solid var(--grid);
      background: var(--ha-card-background, var(--card-background-color, #fff));
    }
    .junction::after { content: ""; width: 5px; height: 5px; border-radius: 50%; background: var(--grid); }
    .wire {
      --angle: 90deg; --motion: 22px 0;
      height: 4px; min-width: 0; align-self: center; background: var(--line);
      border-radius: 2px;
    }
    .wire[data-wire=grid] { grid-area: gridwire; --tone: var(--grid); }
    .wire[data-wire=house] { grid-area: housewire; --tone: var(--house); }
    .wire[data-wire=pv] { grid-area: solarwire; --tone: var(--solar); }
    .wire[data-wire=charge] {
      grid-column: 3 / 5; grid-row: 3 / 5; --tone: var(--charge);
      clip-path: inset(calc(50% - var(--connector-height) / 2) 0 0 0);
    }
    .wire.vertical {
      --angle: 180deg; --motion: 0 22px;
      width: 4px; height: 100%; justify-self: center;
    }
    .wire[data-direction=forward], .wire[data-direction=reverse] {
      background-image: repeating-linear-gradient(var(--angle), var(--tone) 0 8px, transparent 8px 22px);
      animation: transfer 1.15s linear infinite;
    }
    .wire[data-direction=reverse] { animation-direction: reverse; }
    @keyframes transfer { to { background-position: var(--motion); } }
    .map[data-layout=compact] {
      grid-template: "pv grid house wallbox" auto / repeat(4, minmax(0, 1fr));
      gap: 8px; background: var(--surface);
    }
    .map[data-layout=compact] :is(.wire, .junction) { display: none; }
    .context { margin: 10px 0 0; display: grid; gap: 4px; }
    .controls {
      margin-top: 14px; padding-top: 14px; border-top: 1px solid var(--line); display: grid; gap: 10px;
    }
    .main-controls, .advanced-controls { display: flex; flex-wrap: wrap; align-items: end; gap: 10px; }
    form, label { margin: 0; }
    label { display: grid; gap: 4px; font-size: .85rem; }
    form { display: flex; gap: 6px; align-items: end; }
    form input { width: 104px; }
    .primary {
      color: var(--text-primary-color, #fff);
      background: #186e5d; border-color: #186e5d;
    }
    .metrics {
      display: flex; flex-wrap: wrap; gap: 6px 16px; padding: 0; margin: 0;
      color: var(--muted); font-size: .85rem;
    }
    .metrics div { display: flex; gap: 5px; }
    .metrics dd { margin: 0; color: var(--primary-text-color, #1a2e3b); font-weight: 600; }
    summary { width: fit-content; padding: 7px 0; }
    .message { color: var(--muted); min-height: 1.1em; }
    select { max-width: min(250px, 80cqw); }
    [hidden] { display: none !important; }
    @container (max-width: 510px) {
      .map[data-layout=compact] { grid-template: "pv grid" auto "house wallbox" auto / repeat(2, minmax(0, 1fr)); }
      .map { --connector-height: 13px; }
      .node-title ha-icon { display: none; }
    }
    @media (prefers-reduced-motion: reduce) {
      .wire { animation: none !important; }
    }
  </style>
  <ha-card>
    <header>
      <div>
        <h2>Energie &amp; Laden</h2>
        <p class="status subtle" data-text="control">Wallbox wird geladen …</p>
      </div>
      <div class="layout" aria-label="Ansicht">
        <button type="button" data-layout="map" aria-pressed="true">Energiefluss</button>
        <button type="button" data-layout="compact" aria-pressed="false">Kompakt</button>
      </div>
    </header>
    <div class="map" data-layout="map" role="group" aria-label="Stromfluss zwischen PV, Netz, Haus und Wallbox">
      <div class="node" data-node="pv">
        <span class="node-title"><ha-icon icon="mdi:solar-power" aria-hidden="true"></ha-icon>PV</span>
        <strong class="power" data-text="pv">–</strong>
        <span class="node-note" data-text="pv_note">Erzeugung</span>
      </div>
      <div class="node" data-node="grid">
        <span class="node-title"><ha-icon icon="mdi:transmission-tower" aria-hidden="true"></ha-icon>Hauptzähler</span>
        <strong class="power" data-text="grid">–</strong>
        <span class="node-note" data-text="grid_note">Netzanschluss</span>
      </div>
      <div class="node" data-node="house">
        <span class="node-title"><ha-icon icon="mdi:home-lightning-bolt-outline" aria-hidden="true"></ha-icon>EMMA · Haus</span>
        <strong class="power" data-text="house">–</strong>
        <span class="node-note" data-text="house_note">Hausverbrauch</span>
      </div>
      <div class="node" data-node="wallbox">
        <span class="node-title"><ha-icon icon="mdi:ev-station" aria-hidden="true"></ha-icon>Wallbox</span>
        <strong class="power" data-text="wallbox">–</strong>
        <span class="node-note" data-text="wallbox_note">Ladeleistung</span>
      </div>
      <div class="junction" role="img" aria-label="Abzweig zwischen Hauptzähler, Haus und Wallbox"></div>
      <div class="wire" data-wire="grid" aria-hidden="true"></div>
      <div class="wire" data-wire="house" aria-hidden="true"></div>
      <div class="wire vertical" data-wire="pv" aria-hidden="true"></div>
      <div class="wire vertical" data-wire="charge" aria-hidden="true"></div>
    </div>
    <div class="context subtle">
      <p data-text="branch"></p>
      <p data-text="sources"></p>
    </div>
    <div class="controls">
      <dl class="metrics">
        <div><dt>Aktive Phasen</dt><dd data-text="phases">–</dd></div>
        <div><dt>Sitzungsenergie</dt><dd data-text="session_energy">–</dd></div>
        <div><dt>Angebotener Strom</dt><dd data-text="offered_current">–</dd></div>
      </dl>
      <div class="main-controls">
        <label>Lademodus<select data-choice="mode"></select></label>
        <form data-number="limit">
          <label>Ladegrenze (W)<input type="number" inputmode="numeric" required></label>
          <button type="submit" class="primary">Setzen</button>
        </form>
        <button type="button" data-button="pause">Pausieren</button>
        <button type="button" data-button="resume">Fortsetzen</button>
      </div>
      <details>
        <summary>Phasen, Strom und RFID</summary>
        <div class="advanced-controls">
          <label>Phasenwahl<select data-choice="phase"></select></label>
          <form data-number="current">
            <label>Stromlimit (mA)<input type="number" inputmode="numeric" required></label>
            <button type="submit">Setzen</button>
          </form>
          <button type="button" data-button="start">Laden starten</button>
          <button type="button" data-button="stop">Laden stoppen</button>
          <label>RFID-Testkarte<select data-choice="rfid_card"></select></label>
          <button type="button" data-button="rfid_start">RFID-Start testen</button>
        </div>
        <p class="context subtle" data-text="phase_detail"></p>
      </details>
      <p class="message subtle" role="status" hidden></p>
    </div>
  </ha-card>
`;

class KebaEnergyFlow extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" }).append(cardTemplate.content.cloneNode(true));
    const root = this.shadowRoot;
    this.labels = Object.fromEntries([...root.querySelectorAll("[data-text]")].map(node => [node.dataset.text, node]));
    this.wires = [...root.querySelectorAll("[data-wire]")];
    this.buttons = [...root.querySelectorAll("[data-button]")];
    this.selects = [...root.querySelectorAll("[data-choice]")];
    this.forms = [...root.querySelectorAll("[data-number]")];
    this.message = root.querySelector(".message");

    const layouts = [...root.querySelectorAll("button[data-layout]")];
    for (const button of layouts) {
      button.addEventListener("click", () => {
        root.querySelector(".map").dataset.layout = button.dataset.layout;
        for (const layout of layouts) layout.setAttribute("aria-pressed", String(layout === button));
      });
    }
    for (const form of this.forms) {
      const input = form.querySelector("input");
      input.addEventListener("input", () => { input.dataset.edited = "true"; });
      form.addEventListener("submit", event => {
        event.preventDefault();
        const value = input.valueAsNumber;
        if (Number.isFinite(value)) this.call(form.dataset.number, "set_value", { value });
      });
    }
    for (const select of this.selects) {
      select.addEventListener("change", () => {
        if (select.value) this.call(select.dataset.choice, "select_option", { option: select.value });
      });
    }
    for (const button of this.buttons) {
      button.addEventListener("click", () => this.call(button.dataset.button, "press"));
    }
  }

  setConfig(config) {
    this.config = config;
    this.renderValues();
  }

  set hass(hass) {
    this.ha = hass;
    this.renderValues();
  }

  getCardSize() {
    return 8;
  }

  entity(key) {
    return this.ha?.states[this.config?.entities?.[key]];
  }

  entityText(key) {
    const entity = this.entity(key);
    if (!entity || ["unknown", "unavailable"].includes(entity.state)) return "–";
    const unit = entity.attributes?.unit_of_measurement;
    const number = Number(entity.state);
    return unit && Number.isFinite(number) ? `${decimal.format(number)} ${unit}` : entity.state;
  }

  available(entity) {
    return Boolean(entity && entity.state !== "unavailable");
  }

  async call(key, service, parameters = {}) {
    const entityId = this.config?.entities?.[key];
    if (this.pending || !entityId || !this.available(this.entity(key))) return;
    this.pending = true;
    this.message.hidden = false;
    setText(this.message, "Befehl wird ausgeführt …");
    try {
      this.renderValues();
      await this.ha.callService(entityId.split(".")[0], service, { entity_id: entityId, ...parameters });
      if (service === "set_value") {
        const input = this.forms.find(form => form.dataset.number === key)?.querySelector("input");
        if (input) delete input.dataset.edited;
      }
      this.message.hidden = true;
    } catch (error) {
      setText(this.message, error?.message || "Die Wallbox konnte den Befehl nicht ausführen.");
    } finally {
      this.pending = false;
      this.renderValues();
    }
  }

  renderValues() {
    if (!this.config || !this.ha) return;
    const sources = this.config.sources || {};
    const pv = powerInWatts(this.ha.states[sources.pv]);
    const gridReading = powerInWatts(this.ha.states[sources.grid]);
    const grid = gridReading === null ? null : gridReading * (sources.grid_import_positive === false ? -1 : 1);
    const house = powerInWatts(this.ha.states[sources.house]);
    const wallbox = powerInWatts(this.entity("power"));
    // At the split, grid import equals the combined net draw of the two branches.
    const houseBranch = grid === null || wallbox === null ? null : grid - wallbox;
    const sourceNote = (source, value, label) => !source ? "Sensor auswählen" : value === null ? "Kein Leistungswert" : label;
    const gridLabel = grid > 0 ? "Netzbezug" : grid < 0 ? "Netzeinspeisung" : "Ausgeglichen";
    const status = this.entityText("control");
    const labels = {
      control: status === "–" ? "Wallbox-Status nicht verfügbar" : status,
      pv: formatPower(pv),
      pv_note: sourceNote(sources.pv, pv, "PV-Wirkleistung"),
      grid: formatPower(grid === null ? null : Math.abs(grid)),
      grid_note: sourceNote(sources.grid, grid, gridLabel),
      house: formatPower(house),
      house_note: sourceNote(sources.house, house, "Hausverbrauch"),
      wallbox: formatPower(wallbox),
      wallbox_note: this.entity("session")?.state === "on" ? "Sitzung offen" : "Ladeleistung",
      branch: houseBranch === null ? "" : `Hauszweig rechnerisch · ${formatPower(Math.abs(houseBranch))} ${houseBranch < 0 ? "zum Abzweig" : "zum Haus"}`,
      sources: [sources.pv, sources.grid, sources.house].every(Boolean)
        ? "Netzeinspeisung kann auch aus dem Speicher kommen."
        : "PV, Hauptzähler und EMMA unter KEBA P40 → Konfigurieren auswählen.",
      phases: this.entityText("phases"),
      session_energy: this.entityText("session_energy"),
      offered_current: this.entityText("offered_current"),
      phase_detail: `Auswahl ${this.entityText("phase_selection")} · L1 ${this.entityText("current_l1")} · L2 ${this.entityText("current_l2")} · L3 ${this.entityText("current_l3")}`,
    };
    for (const [key, value] of Object.entries(labels)) {
      setText(this.labels[key], value);
      this.labels[key].hidden = !value;
    }
    const flows = { pv: pv > 0 ? pv : null, grid, house: houseBranch, charge: wallbox > 0 ? wallbox : null };
    for (const wire of this.wires) {
      const watts = flows[wire.dataset.wire];
      wire.dataset.direction = watts > 50 ? "forward" : watts < -50 ? "reverse" : "idle";
    }

    for (const button of this.buttons) {
      button.disabled = this.pending || !this.available(this.entity(button.dataset.button));
    }
    for (const select of this.selects) {
      const entity = this.entity(select.dataset.choice);
      const options = entity?.attributes?.options || [];
      const choices = ["", ...options];
      if (select.options.length !== choices.length ||
          choices.some((value, index) => select.options[index]?.value !== value)) {
        select.replaceChildren(...choices.map(value => new Option(value || "Auswählen", value)));
      }
      select.value = options.includes(entity?.state) ? entity.state : "";
      select.disabled = this.pending || !this.available(entity) || !options.length;
    }
    for (const form of this.forms) {
      const entity = this.entity(form.dataset.number);
      const input = form.querySelector("input");
      const button = form.querySelector("button");
      const attributes = entity?.attributes || {};
      input.min = attributes.min ?? 0;
      input.max = attributes.max ?? "";
      input.step = attributes.step ?? 1;
      if (this.shadowRoot.activeElement !== input && !input.dataset.edited) {
        input.value = entity?.state === "unknown" || !this.available(entity) ? "" : entity.state;
      }
      input.disabled = button.disabled = this.pending || !this.available(entity);
    }
  }
}

if (!customElements.get("keba-energy-flow")) customElements.define("keba-energy-flow", KebaEnergyFlow);

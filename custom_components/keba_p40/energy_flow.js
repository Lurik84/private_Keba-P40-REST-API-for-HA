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
      --fork-gap: clamp(8px, 2.4cqw, 20px);
      --card: var(--ha-card-background, var(--card-background-color, #fff));
      padding: clamp(10px, 2.5cqw, 22px);
      border: 1px solid var(--line);
      border-radius: 16px;
      background: color-mix(in srgb, var(--surface) 75%, var(--card));
    }
    .meter {
      --tone: var(--grid);
      display: grid; grid-template-columns: auto minmax(0, 1fr) auto; align-items: center;
      gap: clamp(6px, 1.6cqw, 14px); margin-inline: auto;
      width: min(100%, 420px); padding: clamp(8px, 2cqw, 14px);
      border: 1px solid var(--line); border-radius: 12px; background: var(--card);
    }
    .meter-value { text-align: right; }
    .title { display: block; font-size: clamp(.82rem, 2cqw, 1rem); font-weight: 650; }
    .muted { color: var(--muted); font-size: clamp(.7rem, 1.65cqw, .85rem); line-height: 1.25; }
    .power {
      display: block; font-size: clamp(.94rem, 3.2cqw, 1.5rem); font-weight: 700;
      font-variant-numeric: tabular-nums; letter-spacing: -.025em; overflow-wrap: anywhere;
    }
    .symbol {
      display: grid; place-items: center; flex: 0 0 auto;
      width: clamp(24px, 5cqw, 38px); height: clamp(24px, 5cqw, 38px);
      border-radius: 8px; background: color-mix(in srgb, var(--tone) 15%, var(--card));
    }
    ha-icon { color: var(--tone); --mdc-icon-size: 19px; width: 19px; height: 19px; }
    .distribution {
      position: relative; height: 26px; width: calc(50% + var(--fork-gap) / 2);
      display: grid; justify-items: center; margin-inline: auto;
      border-bottom: 4px solid var(--line);
    }
    .junction {
      position: absolute; bottom: -7px; left: calc(50% - 5px); z-index: 1;
      width: 10px; height: 10px; border-radius: 50%;
      border: 2px solid var(--grid); background: var(--card);
    }
    .branches { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: var(--fork-gap); }
    .branch-track { display: grid; justify-items: center; height: 24px; }
    .wire { width: 4px; height: 100%; background: var(--line); }
    .wire[data-wire=grid] { --tone: var(--grid); }
    .wire[data-wire=house] { --tone: var(--house); }
    .wire[data-wire=charge] { --tone: var(--charge); }
    .wire[data-direction=forward], .wire[data-direction=reverse] {
      background-image: repeating-linear-gradient(180deg, var(--tone) 0 7px, transparent 7px 15px);
      animation: transfer .9s linear infinite;
    }
    .wire[data-direction=reverse] { animation-direction: reverse; }
    @keyframes transfer { to { background-position: 0 15px; } }
    .branch { display: grid; grid-template-rows: auto 1fr; min-width: 0; }
    .branch--emma { --tone: var(--house); }
    .branch--wallbox { --tone: var(--charge); }
    .branch-card {
      align-content: start; display: grid; gap: clamp(7px, 1.8cqw, 14px);
      min-width: 0; padding: clamp(8px, 2cqw, 16px); border: 1px solid var(--line);
      border-top: 3px solid var(--tone); border-radius: 12px;
      background: color-mix(in srgb, var(--tone) 6%, var(--card));
    }
    .branch-header { display: flex; align-items: flex-start; gap: 8px; }
    .branch-header h3 { margin: 0; }
    .branch-flux { margin-top: 4px; }
    .source-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 6px; }
    .tile {
      display: grid; gap: 2px; min-width: 0;
      padding: clamp(5px, 1.55cqw, 10px); border: 1px solid var(--line);
      border-radius: 8px; background: var(--card);
    }
    .tile--pv { --tone: var(--solar); }
    .tile-title, .battery { display: flex; align-items: center; gap: 5px; }
    .tile-title ha-icon, .battery ha-icon { --mdc-icon-size: 15px; width: 15px; height: 15px; }
    .battery { padding-inline: 5px; }
    .charge-summary { display: grid; gap: 5px; }
    .charge-summary .power { font-size: clamp(1.25rem, 5cqw, 2.15rem); line-height: 1.12; }
    .map[data-layout=compact] :is(.distribution, .branch-track) { display: none; }
    .map[data-layout=compact] .branches { margin-top: var(--fork-gap); }
    .map[data-layout=compact] .branch { grid-template-rows: 1fr; }
    .map[data-layout=compact] .meter { width: 100%; }
    .context { margin: 10px 0 0; display: grid; gap: 4px; }
    .allocation { margin-top: 16px; }
    .split-labels { display: flex; flex-wrap: wrap; justify-content: space-between; gap: 5px 12px; }
    .split-labels strong { font-size: .92rem; font-variant-numeric: tabular-nums; }
    .split-labels strong::before {
      content: ""; display: inline-block; width: 9px; height: 9px;
      margin-right: 6px; border-radius: 50%; background: var(--solar);
    }
    .split-labels strong:last-child::before { background: var(--grid); }
    .allocation-track { margin-top: 7px; height: 8px; border-radius: 8px; background: var(--line); }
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
    @container (max-width: 485px) {
      .source-grid { grid-template-columns: 1fr; }
      .branch-header { display: grid; gap: 5px; }
      .branch-header .symbol { display: none; }
      .branch-card .metrics { display: grid; gap: 6px; font-size: .75rem; }
      .branch-card .metrics div { display: grid; gap: 0; min-width: 0; overflow-wrap: anywhere; }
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
    <div class="map" data-layout="map" role="group" aria-label="Hauptzähler mit separaten Abgängen für Huawei EMMA und KEBA">
      <div class="meter">
        <span class="symbol"><ha-icon icon="mdi:transmission-tower" aria-hidden="true"></ha-icon></span>
        <div>
          <span class="title">Hauptzähler</span>
          <span class="muted">Netzanschluss</span>
        </div>
        <div class="meter-value">
          <strong class="power" data-text="grid">–</strong>
          <span class="muted" data-text="grid_note">Netzanschluss</span>
        </div>
      </div>
      <div class="distribution" aria-hidden="true">
        <span class="wire" data-wire="grid"></span>
        <span class="junction"></span>
      </div>
      <div class="branches">
        <section class="branch branch--emma" aria-labelledby="emma-branch">
          <div class="branch-track" aria-hidden="true"><span class="wire" data-wire="house"></span></div>
          <div class="branch-card">
            <div class="branch-header">
              <span class="symbol"><ha-icon icon="mdi:home-lightning-bolt-outline" aria-hidden="true"></ha-icon></span>
              <div>
                <h3 class="title" id="emma-branch">Huawei EMMA</h3>
                <p class="muted">Hauszweig</p>
                <p class="muted branch-flux" data-text="branch"></p>
              </div>
            </div>
            <div class="source-grid">
              <div class="tile tile--pv">
                <span class="tile-title muted"><ha-icon icon="mdi:solar-power" aria-hidden="true"></ha-icon>PV</span>
                <strong class="power" data-text="pv">–</strong>
                <span class="muted" data-text="pv_note">Wirkleistung</span>
              </div>
              <div class="tile">
                <span class="tile-title muted"><ha-icon icon="mdi:home-outline" aria-hidden="true"></ha-icon>Haus</span>
                <strong class="power" data-text="house">–</strong>
                <span class="muted" data-text="house_note">Verbrauch</span>
              </div>
            </div>
            <div class="battery muted"><ha-icon icon="mdi:battery-outline" aria-hidden="true"></ha-icon>Hausspeicher</div>
          </div>
        </section>
        <section class="branch branch--wallbox" aria-labelledby="wallbox-branch">
          <div class="branch-track" aria-hidden="true"><span class="wire" data-wire="charge"></span></div>
          <div class="branch-card">
            <div class="branch-header">
              <span class="symbol"><ha-icon icon="mdi:ev-station" aria-hidden="true"></ha-icon></span>
              <div>
                <h3 class="title" id="wallbox-branch">KEBA Wallbox</h3>
                <p class="muted">Separater Abgang</p>
              </div>
            </div>
            <div class="charge-summary">
              <strong class="power" data-text="wallbox">–</strong>
              <span class="muted" data-text="wallbox_note">Ladeleistung</span>
            </div>
            <dl class="metrics">
              <div><dt>Aktive Phasen</dt><dd data-text="phases">–</dd></div>
              <div><dt>Sitzungsenergie</dt><dd data-text="session_energy">–</dd></div>
              <div><dt>Angebotener Strom</dt><dd data-text="offered_current">–</dd></div>
            </dl>
          </div>
        </section>
      </div>
    </div>
    <div class="allocation">
      <div class="split-labels">
        <strong data-text="pv_power"></strong>
        <strong data-text="grid_power"></strong>
      </div>
      <div class="allocation-track" aria-hidden="true"></div>
    </div>
    <p class="context subtle" data-text="sources"></p>
    <div class="controls">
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
    this.allocation = root.querySelector(".allocation-track");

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
      input.addEventListener("blur", () => {
        if (!input.dataset.edited) this.renderValues();
      });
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
    this.watched = [
      ...Object.values(config.entities || {}),
      config.sources?.pv, config.sources?.grid, config.sources?.house,
    ].filter(Boolean);
    this.lastValues = null;
    this.renderValues();
  }

  set hass(hass) {
    // Keep the latest HA connection, but skip DOM work for unrelated sensors.
    this.ha = hass;
    if (!this.watched) return;
    if (this.lastValues && this.watched.every((id, i) => this.lastValues[i] === hass.states[id])) return;
    this.lastValues = this.watched.map(id => hass.states[id]);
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
    const share = Number(this.entity("pv_percent")?.state);
    const percent = Number.isFinite(share) && share >= 0 && share <= 100 ? share : null;
    this.allocation.style.background = percent === null ? "" :
      `linear-gradient(90deg, var(--solar) ${percent}%, var(--grid) ${percent}%)`;
    // At the split, grid import equals the combined net draw of the two branches.
    const houseBranch = grid === null || wallbox === null ? null : grid - wallbox;
    const sourceNote = (source, value, label) => !source ? "Sensor auswählen" : value === null ? "Kein Leistungswert" : label;
    const gridLabel = grid > 0 ? "Netzbezug" : grid < 0 ? "Netzeinspeisung" : "Ausgeglichen";
    const status = this.entityText("control");
    const labels = {
      pv_power: `PV-Ladung ${formatPower(powerInWatts(this.entity("pv_power")))}` +
        (percent === null ? "" : ` · ${decimal.format(percent)} %`),
      grid_power: `Netzladung ${formatPower(powerInWatts(this.entity("grid_power")))}`,
      control: status === "–" ? "Wallbox-Status nicht verfügbar" : status,
      pv: formatPower(pv),
      pv_note: sourceNote(sources.pv, pv, "Wirkleistung"),
      grid: formatPower(grid === null ? null : Math.abs(grid)),
      grid_note: sourceNote(sources.grid, grid, gridLabel),
      house: formatPower(house),
      house_note: sourceNote(sources.house, house, "Verbrauch"),
      wallbox: formatPower(wallbox),
      wallbox_note: this.entity("session")?.state === "on" ? "Sitzung offen" : "Ladeleistung",
      branch: houseBranch === null ? "" : houseBranch === 0 ? "0 W · ausgeglichen" :
        `${formatPower(Math.abs(houseBranch))} ${houseBranch < 0 ? "zum Abzweig" : "zum Haus"} · berechnet`,
      sources: [sources.pv, sources.grid, sources.house].every(Boolean)
        ? ""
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
    const flows = { grid, house: houseBranch, charge: wallbox > 0 ? wallbox : null };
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

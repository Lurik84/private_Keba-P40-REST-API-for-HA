const format = (value, digits = 1) =>
  value == null ? "–" : new Intl.NumberFormat("de-DE", { maximumFractionDigits: digits }).format(value);

const date = (value) => value
  ? new Intl.DateTimeFormat("de-DE", { dateStyle: "short", timeStyle: "short" }).format(new Date(value))
  : "–";

const duration = (seconds) => seconds == null ? "–" : `${format(seconds / 60, 0)} min`;

function node(tag, label, parent) {
  const element = document.createElement(tag);
  if (label != null) element.textContent = label;
  if (parent) parent.append(element);
  return element;
}

class KebaSessionChart extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._resize = new ResizeObserver(() => this.draw());
  }

  setConfig(config) {
    this.config = config;
    this.render();
  }

  set hass(hass) {
    if (!this.config) return;
    const metrics = hass.states[this.config.entity];
    const history = hass.states[this.config.history_entity];
    if (metrics === this.metrics && history === this.history) return;
    this.metrics = metrics;
    this.history = history;
    this.render();
  }

  disconnectedCallback() {
    this._resize.disconnect();
  }

  connectedCallback() {
    if (this.canvas) this._resize.observe(this.canvas);
  }

  getCardSize() {
    return this.config?.view === "completed" ? 7 : 6;
  }

  render() {
    this._resize.disconnect();
    this.canvas = undefined;
    this.shadowRoot.replaceChildren();
    const style = node("style", null, this.shadowRoot);
    style.textContent = `
      ha-card { padding: 18px; }
      h2 { font-size: 1.15rem; margin: 0 0 12px; }
      p { color: var(--secondary-text-color); margin: 8px 0; }
      .stats { display: grid; grid-template-columns: repeat(auto-fit,minmax(110px,1fr)); gap: 8px; }
      .stat { border-radius: 8px; background: var(--secondary-background-color); padding: 8px; }
      .stat span { color: var(--secondary-text-color); font-size: .8rem; display: block; }
      .stat strong { font-size: 1.1rem; }
      .bars { display: grid; gap: 6px; margin-bottom: 14px; }
      .bar { width: 100%; padding: 4px; display: grid; grid-template-columns: minmax(100px,160px) 1fr 62px; align-items: center; gap: 8px; text-align: left; background: none; color: var(--primary-text-color); border: 0; cursor: pointer; }
      .bar[aria-pressed=true] { background: var(--secondary-background-color); border-radius: 6px; }
      .track { height: 12px; border-radius: 5px; background: var(--divider-color); }
      .fill { height: 100%; border-radius: 5px; background: var(--primary-color); }
      .bar > span:last-child { text-align: right; font-variant-numeric: tabular-nums; }
      canvas { display: block; width: 100%; height: 200px; margin-top: 8px; }
      .legend { display: flex; flex-wrap: wrap; gap: 14px; font-size: .82rem; margin: 10px 0 0; }
      .legend span::before { content: ''; display: inline-block; vertical-align: middle; width: 14px; margin-right: 6px; border-top: 3px solid var(--primary-color); }
      .legend span:nth-child(2)::before { border-color: #b97819; border-top-style: dashed; }
      .legend span:nth-child(3)::before { border-color: #857cc1; border-top-style: dotted; }
      .detail { min-height: 1.25em; font-size: .85rem; }
    `;
    const card = node("ha-card", null, this.shadowRoot);
    const completed = this.config?.view === "completed";
    node("h2", completed ? "Energie je Ladevorgang" : "Laufende Sitzung", card);
    const source = completed ? this.history : this.metrics;
    if (!source || ["unknown", "unavailable"].includes(source.state)) {
      node("p", completed ? "Die Ladehistorie ist derzeit nicht verfügbar." :
        "Der Sitzungsstatus ist derzeit nicht verfügbar.", card);
      return;
    }
    const attributes = this.history?.attributes ?? {};
    const metrics = this.metrics?.attributes ?? {};
    let curve;
    let session;
    if (completed) {
      const rows = attributes.sessions ?? [];
      if (!rows.length) {
        node("p", "Sobald die Ladehistorie verfügbar ist, erscheinen hier die kWh pro Sitzung.", card);
        return;
      }
      session = rows.find((row) => row.id === this.selectedId) ?? rows[0];
      const bars = node("div", null, card);
      bars.className = "bars";
      const maximum = Math.max(1, ...rows.map((row) => row.energy_kwh ?? 0));
      for (const row of rows) {
        const bar = node("button", null, bars);
        bar.className = "bar";
        bar.setAttribute("aria-label", `Sitzung ${row.id ?? "unbekannt"}, ${format(row.energy_kwh)} kWh auswählen`);
        bar.setAttribute("aria-pressed", row === session);
        bar.addEventListener("click", () => { this.selectedId = row.id; this.render(); });
        node("span", date(row.start), bar);
        const track = node("span", null, bar);
        track.className = "track";
        const fill = node("div", null, track);
        fill.className = "fill";
        fill.style.width = `${100 * (row.energy_kwh ?? 0) / maximum}%`;
        node("span", `${format(row.energy_kwh)} kWh`, bar);
      }
      node("h2", `Sitzung ${session.id ?? "–"} · ${date(session.start)}`, card);
      curve = metrics.completed_curves?.[String(session.id)];
    } else {
      curve = metrics.active_curve;
      if (!curve && this.metrics?.state !== "Laufend") {
        node("p", "Gerade läuft kein Ladevorgang.", card);
        return;
      }
    }

    const stats = node("div", null, card);
    stats.className = "stats";
    const stat = (title, value) => {
      const item = node("div", null, stats);
      item.className = "stat";
      node("span", title, item);
      node("strong", value, item);
    };
    if (completed) {
      stat("Energie laut KEBA", `${format(session.energy_kwh, 2)} kWh`);
      stat("Ø ganze Sitzung", `${format(session.average_kw, 2)} kW`);
    } else if (curve) {
      stat("Seit Aufzeichnungsbeginn", `${format(curve.observed_energy_kwh, 2)} kWh`);
    }
    if (!curve) {
      node("p", "Für diese Sitzung liegen keine lokal aufgezeichneten Leistungswerte vor.", card);
      return;
    }
    if (curve.energy) {
      const e = curve.energy;
      stat("PV-Ladung", `${format(e.pv_kwh, 3)} kWh`);
      stat("Netzladung", `${format(e.grid_kwh, 3)} kWh`);
      if (e.unknown_kwh) stat("Nicht zugeordnet", `${format(e.unknown_kwh, 3)} kWh`);
      if (e.pv_percent != null) stat("PV-Anteil", `${format(e.pv_percent)} %`);
      if (e.benefit_eur != null) stat("PV-Mehrertrag", `${format(e.benefit_eur, 2)} €`);
      if (e.unpriced_pv_kwh) node("p", `${format(e.unpriced_pv_kwh, 3)} kWh PV ohne DKV-Tarif.`, card);
      if (curve.meter_warning) node("p", "Zählerstand und Sitzungsenergie weichen ab. Bitte Werte prüfen.", card);
    }
    stat("Ladezeit (geschätzt)", duration(curve.charging_s));
    stat("Pause (geschätzt)", duration(curve.paused_s));
    stat("Ø beim Laden", `${format(curve.charging_average_kw, 2)} kW`);
    stat("Höchster Messwert", `${format(curve.peak_kw, 2)} kW`);
    if (curve.points.length < 2) {
      node("p", "Die Leistungskurve erscheint mit den nächsten Messpunkten.", card);
      return;
    }

    this.points = curve.points;
    const legend = node("div", null, card);
    legend.className = "legend";
    node("span", "Gemessene Leistung", legend);
    node("span", "Nominales Limit", legend);
    node("span", "Wechsel aktiver Phasen", legend);
    this.canvas = node("canvas", null, card);
    this.canvas.setAttribute("role", "img");
    this.canvas.setAttribute("aria-label", "Leistungs- und Phasenverlauf dieser Ladesitzung");
    this.detail = node("p", "", card);
    this.detail.className = "detail";
    this.canvas.addEventListener("pointermove", (event) => {
      const bounds = this.canvas.getBoundingClientRect();
      const fraction = Math.min(1, Math.max(0, (event.clientX - bounds.left - 37) / (bounds.width - 49)));
      const wanted = this.points[0][0] + fraction * (this.points.at(-1)[0] - this.points[0][0]);
      const point = this.points.reduce((best, item) =>
        Math.abs(item[0] - wanted) < Math.abs(best[0] - wanted) ? item : best);
      this.detail.textContent = `${date(point[0] * 1000)} · Ist ${format(point[1], 2)} kW · Limit ${format(point[2], 2)} kW · Phasen ${format(point[3], 0)}`;
    });
    this._resize.observe(this.canvas);
    this.draw();
  }

  draw() {
    if (!this.canvas) return;
    const w = this.canvas.clientWidth;
    const h = this.canvas.clientHeight;
    if (w < 70 || h < 50) return;
    const pixelRatio = window.devicePixelRatio || 1;
    this.canvas.width = w * pixelRatio;
    this.canvas.height = h * pixelRatio;
    const ctx = this.canvas.getContext("2d");
    ctx.scale(pixelRatio, pixelRatio);
    const [left, right, top, bottom] = [37, w - 12, 12, h - 24];
    const start = this.points[0][0];
    const span = Math.max(1, this.points.at(-1)[0] - start);
    const max = Math.max(1, Math.ceil(Math.max(...this.points.flatMap((p) => [p[1] ?? 0, p[2] ?? 0]))));
    const x = (t) => left + (t - start) / span * (right - left);
    const y = (v) => bottom - v / max * (bottom - top);
    const css = getComputedStyle(this);
    ctx.font = "11px sans-serif";
    ctx.fillStyle = css.color || "#666";
    ctx.strokeStyle = css.getPropertyValue("--divider-color").trim() || "#ccc";
    for (let tick = 0; tick <= 4; tick++) {
      const value = max * tick / 4;
      ctx.fillText(format(value) + (tick === 4 ? " kW" : ""), 0, y(value) + 3);
      ctx.beginPath(); ctx.moveTo(left, y(value)); ctx.lineTo(right, y(value)); ctx.stroke();
    }
    ctx.fillText("0", left, h - 4);
    ctx.textAlign = "right";
    ctx.fillText(duration(span), right, h - 4);
    ctx.textAlign = "left";

    ctx.strokeStyle = "#857cc1";
    ctx.setLineDash([2, 4]);
    let previousPhases;
    let previousSegment;
    for (const [t, , , phases, segment] of this.points) {
      if (phases == null) continue;
      if (previousPhases != null && previousPhases !== phases && previousSegment === segment) {
        ctx.beginPath(); ctx.moveTo(x(t), top); ctx.lineTo(x(t), bottom); ctx.stroke();
      }
      previousPhases = phases;
      previousSegment = segment;
    }

    const line = (index, color, dash) => {
      ctx.strokeStyle = color;
      ctx.lineWidth = 2;
      ctx.setLineDash(dash);
      ctx.beginPath();
      let previous;
      for (const point of this.points) {
        const value = point[index];
        if (value == null) { previous = undefined; continue; }
        if (previous && previous[4] === point[4]) ctx.lineTo(x(point[0]), y(value));
        else ctx.moveTo(x(point[0]), y(value));
        previous = point;
      }
      ctx.stroke();
    };
    line(2, "#b97819", [5, 4]);
    line(1, css.getPropertyValue("--primary-color").trim() || "#008cab", []);
  }
}

if (!customElements.get("keba-session-chart")) {
  customElements.define("keba-session-chart", KebaSessionChart);
}

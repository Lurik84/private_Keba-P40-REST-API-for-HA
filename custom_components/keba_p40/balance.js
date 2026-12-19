/** Local KEBA energy reports. All financial values come from the HA ledger. */
const balanceTemplate = document.createElement("template");
balanceTemplate.innerHTML = `
<style>
  :host { display:block; container-type:inline-size; }
  * { box-sizing:border-box; }
  ha-card {
    display:block; max-width:950px; margin:auto; padding:clamp(15px,4cqw,34px);
    --paper:var(--ha-card-background,var(--card-background-color,#fff));
    --soft:var(--secondary-background-color,#f3f6f7); --line:var(--divider-color,#d7e1e4);
    --muted:var(--secondary-text-color,#526672); --pv:#e7ad35; --grid:#468bc9;
    --missing:#929ca7; --green:#188575;
    background:var(--paper); color:var(--primary-text-color,#152e38);
    font-variant-numeric:tabular-nums; line-height:1.4;
  }
  h2,h3,p,dl,dd { margin:0; }
  h2 { font-size:clamp(1.3rem,4cqw,1.65rem); letter-spacing:-.02em; }
  h3 { font-size:1.03rem; }
  p,dt,.muted { color:var(--muted); font-size:.87rem; }
  header,.row,nav,.legend { display:flex; flex-wrap:wrap; align-items:center; gap:8px; }
  header,.row,.legend { justify-content:space-between; }
  button,select { color:inherit; font:inherit; font-size:.9rem; min-height:38px; padding:6px 12px;
    background:var(--paper); border:1px solid var(--line); border-radius:9px; cursor:pointer; }
  button[aria-pressed=true] { border-color:var(--green); background:color-mix(in srgb,var(--green) 12%,var(--paper)); font-weight:650; }
  button:focus-visible,select:focus-visible { outline:2px solid var(--green); outline-offset:2px; }
  nav { gap:5px; }
  .period { margin:22px 0 14px; }
  .period strong { font-size:1.4rem; }
  .split { display:flex; width:100%; overflow:hidden; background:var(--line); height:16px; border-radius:8px; }
  .split i { height:100%; }
  .pv { background:var(--pv); } .grid { background:var(--grid); } .unknown { background:var(--missing); }
  .legend { margin-top:12px; align-items:flex-start; gap:12px; }
  .legend dt::before { content:''; width:9px; height:9px; border-radius:50%; display:inline-block; margin-right:6px; background:var(--pv); }
  .legend div:nth-child(2) dt::before { background:var(--grid); }
  .legend div:nth-child(3) dt::before { background:var(--missing); }
  dd { font-weight:650; font-size:clamp(1.02rem,3cqw,1.25rem); }
  .money { margin:24px 0 14px; padding:clamp(13px,3cqw,22px); border-radius:14px;
    background:color-mix(in srgb,var(--green) 7%,var(--paper)); border:1px solid color-mix(in srgb,var(--green) 25%,var(--paper)); }
  .money strong { font-size:clamp(1.65rem,6cqw,2.1rem); }
  .money .row + .row { margin-top:10px; font-size:.94rem; }
  .money .row:first-child { border-bottom:1px solid var(--line); padding-bottom:12px; }
  .notice { margin-top:8px; }
  .rates { display:grid; gap:5px; margin:9px 0; }
  .rates p { padding:8px 10px; background:var(--soft); border-radius:8px; }
  footer { margin-top:20px; border-top:1px solid var(--line); padding-top:14px; }
  [hidden] { display:none !important; }
  @container(max-width:440px) {
    .legend div:last-of-type { flex-basis:100%; }
    .money .row { font-size:.89rem; } .money .row:first-child { display:grid; gap:2px; }
    .period { margin-top:16px; } .legend { gap:8px; }
    .row b { margin-left:auto; }
  }
</style>
<ha-card>
  <header>
    <div><h2>Energiebilanz</h2><p data-id="status"></p></div>
    <nav aria-label="Zeitraum">
      <button data-period="month" aria-pressed="true">Monat</button>
      <button data-period="year" aria-pressed="false">Jahr</button>
    </nav>
  </header>
  <section>
    <div class="row period">
      <select aria-label="Zeitraum auswählen"></select>
      <strong data-id="total"></strong>
    </div>
    <div class="split" aria-hidden="true"><i class="pv"></i><i class="grid"></i><i class="unknown"></i></div>
    <dl class="legend">
      <div><dt data-id="share">PV-Ladung</dt><dd data-id="pv"></dd></div>
      <div><dt>Netzladung</dt><dd data-id="grid"></dd></div>
      <div><dt>Nicht zugeordnet</dt><dd data-id="unknown"></dd></div>
    </dl>
    <p class="notice" data-id="coverage"></p>
    <div class="money">
      <div class="row"><h3>Mehrertrag gegenüber Einspeisung</h3><strong data-id="profit"></strong></div>
      <div class="row"><span>DKV für PV-Ladung</span><b data-id="dkv"></b></div>
      <div class="row"><span>Entgangene Einspeisevergütung</span><b data-id="feed"></b></div>
      <p class="notice" data-id="unpriced"></p>
    </div>
    <h3>Tarife im Zeitraum</h3>
    <div class="rates"></div>
    <p data-id="current"></p>
    <footer><p>Schätzung aus Hauptzähler und KEBA-Zähler. Netzladung und nicht zugeordnete Energie bleiben beim Mehrertrag außen vor. Die DKV-Abrechnung ist maßgeblich.</p></footer>
  </section>
</ha-card>`;

const amount = new Intl.NumberFormat("de-DE", {maximumFractionDigits: 3});
const cash = new Intl.NumberFormat("de-DE", {style: "currency", currency: "EUR"});
const kwh = value => `${amount.format(value)} kWh`;
const euros = value => value == null ? "–" : cash.format(value);
const rate = (dkv, feed) =>
  `DKV ${dkv == null ? "offen" : amount.format(dkv) + " ct/kWh"} · Einspeisung ${amount.format(feed)} ct/kWh`;

class KebaBalance extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({mode:"open"}).append(balanceTemplate.content.cloneNode(true));
    this.period = "month";
    this.selector = this.shadowRoot.querySelector("select");
    this.selector.addEventListener("change", () => { this.selected = this.selector.value; this.render(); });
    this.buttons = this.shadowRoot.querySelectorAll("button");
    for (const button of this.buttons) {
      button.addEventListener("click", () => {
        this.period = button.dataset.period;
        this.selected = null;
        this.render();
      });
    }
  }

  setConfig(config) {
    this.config = config;
    this.selected = null;
    this.render();
  }

  set hass(hass) {
    const id = this.config?.entity;
    const entity = hass.states[id];
    this.ha = hass;
    if (entity !== this.entity) this.render();
  }

  getCardSize() { return 9; }

  render() {
    const root = this.shadowRoot;
    const text = (id, value) => {
      const field = root.querySelector(`[data-id="${id}"]`);
      field.textContent = value;
      field.hidden = !value;
    };
    this.entity = this.ha?.states[this.config?.entity];
    const attrs = this.entity?.attributes;
    const books = attrs?.[this.period + "s"];
    const available = !!books && !["unknown", "unavailable"].includes(this.entity?.state);
    root.querySelector("section").hidden = !available;
    text("status", available ? this.entity.state : "Die Energiebilanz ist vorübergehend nicht verfügbar.");
    if (!available) return;
    for (const button of this.buttons) {
      button.setAttribute("aria-pressed", String(this.period === button.dataset.period));
    }
    const keys = Object.keys(books).sort().reverse();
    const key = keys.includes(this.selected) ? this.selected : attrs[this.period];
    if (this.selector.options.length !== keys.length ||
        keys.some((entry, i) => entry !== this.selector.options[i].value)) {
      this.selector.replaceChildren(...keys.map(entry => {
        const [year, month] = entry.split("-");
        return new Option(month ? new Date(+year, +month-1, 1).toLocaleDateString("de-DE", {month:"long",year:"numeric"}) : year, entry);
      }));
    }
    this.selector.value = key;
    const data = books[key];
    if (!data) return;
    text("total", kwh(data.total_kwh));
    text("share", data.pv_percent == null ? "PV-Ladung" : `PV · ${amount.format(data.pv_percent)} %`);
    for (const type of ["pv","grid","unknown"]) {
      const value = data[type + "_kwh"];
      text(type, kwh(value));
      root.querySelector("." + type).style.width = `${data.total_kwh ? 100 * value / data.total_kwh : 0}%`;
    }
    text("coverage", !data.total_kwh ? "Für diesen Zeitraum liegt noch keine gemessene Ladeenergie vor." :
      data.unknown_kwh ? "Unvollständige Messreihe. Der PV-Anteil in Prozent bleibt offen." : "");
    text("profit", euros(data.benefit_eur));
    text("dkv", euros(data.dkv_eur));
    text("feed", euros(data.feed_eur));
    text("unpriced", data.unpriced_pv_kwh ? `${kwh(data.unpriced_pv_kwh)} PV ohne DKV-Preis sind nicht im Mehrertrag enthalten.` : "");
    root.querySelector(".rates").replaceChildren(...data.tariffs.map(tariff => {
      const row = document.createElement("p");
      row.textContent = `${kwh(tariff.pv_kwh)} PV · ${rate(tariff.dkv_ct, tariff.feed_ct)}`;
      return row;
    }));
    text("current", attrs.dkv_ct == null ? "DKV-Rückvergütung unter KEBA P40 → Konfigurieren in ct/kWh eintragen." :
      `Aktuell · ${rate(attrs.dkv_ct, attrs.feed_ct)}`);
  }
}
if (!customElements.get("keba-balance")) customElements.define("keba-balance", KebaBalance);

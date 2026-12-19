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

// Plug, authorization and actual power are separate KEBA signals.
function vehicleStatus(plug, session, charging, state, control) {
  const progress = control?.attributes?.vorgang;
  if (["OFFLINE", "UNAVAILABLE", "unavailable"].includes(state)) return ["fault", "Wallbox nicht erreichbar"];
  if (state?.includes("ERROR")) return ["fault", "Wallbox meldet Fehler", state];
  if (plug === "off") return ["empty", "Kein Fahrzeug verbunden", progress];
  if (progress) return ["pending", progress];
  if (session === "off" && plug === "on" && control?.attributes?.sitzung_beendet) {
    return ["stopped", "Laden gestoppt", "Sitzung beendet"];
  }
  if (state === "SUSPENDED") return ["paused", "Laden pausiert"];
  if (control?.state === "Ladepause angefordert") return ["pending", control.state];
  if (charging === "on") return ["charging", "Laden läuft"];
  if (session === "on") return ["started", "Sitzung gestartet",
    charging === "off" ? "Wartet auf Leistung" : "Ladeleistung unbekannt"];
  if (session === "off" && plug === "on") {
    if (control?.attributes?.sitzung_beendet == null) return ["ready", "Keine offene Sitzung"];
    return ["ready", "Noch nicht gestartet", "Keine offene Sitzung"];
  }
  return ["unknown", "Ladestatus unbekannt"];
}

function batteryPercent(entity) {
  if (entity?.attributes?.unit_of_measurement?.trim() !== "%" || !entity.state?.trim()) return null;
  const percent = Number(entity.state);
  return Number.isFinite(percent) && percent >= 0 && percent <= 100 ? percent : null;
}

function batteryPower(entity) {
  // Separate directional sensors can use a negative sign for discharge.
  const watts = powerInWatts(entity);
  return watts === null ? null : Math.abs(watts);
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
    }
    * { box-sizing: border-box; }
    header {
      display: flex; flex-wrap: wrap; align-items: flex-start;
      justify-content: space-between; gap: 12px; margin-bottom: 14px;
    }
    h2 { font-size: clamp(1.25rem, 3cqw, 1.65rem); line-height: 1.2; margin: 0; }
    p { margin: 0; }
    .subtle { color: var(--muted); font-size: .85rem; }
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
    ha-card { max-width: 1160px; margin-inline: auto; }
    header { align-items: center; }
    .map {
      --signal: #6991ab;
      border-radius: 17px; overflow: hidden;
      background: var(--surface);
      font-variant-numeric: tabular-nums;
    }
    .map[data-state=charging] { --signal: #1eb98a; }
    .map[data-state=paused], .map[data-state=pending] { --signal: #eca62e; }
    .map[data-state=fault] { --signal: #e6685c; }
    .map[data-state=ready], .map[data-state=started] { --signal: #488bd0; }
    .summary, .readings { display: flex; padding: clamp(12px, 2cqw, 22px); gap: 12px; }
    .summary { align-items: center; justify-content: space-between; }
    .summary b, .summary strong { font-size: clamp(1.13rem, 3cqw, 1.65rem); line-height: 1.28; }
    .summary strong { font-size: clamp(1.4rem, 3.8cqw, 2rem); white-space: nowrap; }
    .summary span, .readings span { display: block; font-size: .85rem; color: var(--muted); }
    .summary .power { text-align: right; }
    .summary .connection { display: flex; align-items: center; gap: .45em; }
    .connection::before {
      content: ""; flex: 0 0 .72em; height: .72em; border-radius: 50%; background: var(--signal);
    }
    .landscape { position: relative; }
    .landscape svg { width: 100%; display: block; }
    .map:not([data-night]) .night, .map[data-night] .day { display: none; }
    .map[data-night] .windows { fill: #ffcb75; }
    .map[data-night] .clouds { opacity: .14; }
    .map[data-night] .scenery { filter: brightness(.66) saturate(.8); }
    .led { stroke: var(--signal); }
    .fill { transform-origin: 50% 100%; transform-box: fill-box; transition: transform .45s; }
    .map:not([data-plug=on]) .vehicle, .map:not([data-plug=off]) :is(.parking, .loose),
    .map:not([data-storage]) :is(.storage-art, .storage),
    .map[data-layout=compact] :is(.landscape, .readings) { display: none; }
    .map[data-plug=unknown] .led { stroke: #a4bbc8; }
    [data-wire] { fill: none; stroke-width: 5; stroke-linecap: round; }
    [data-wire=house] { stroke: #fbd675; }
    [data-wire=grid] { stroke: #82ceff; }
    [data-wire=cable], [data-wire=charge], [data-wire=storage] { stroke: #59f6ce; }
    [data-wire][data-direction=idle], [data-wire]:not([data-direction]) { stroke: none; }
    [data-wire]:is([data-direction=forward], [data-direction=reverse]) {
      stroke-dasharray: 9 21; animation: transfer .85s linear infinite;
    }
    [data-wire][data-direction=reverse] { animation-direction: reverse; }
    @keyframes transfer { to { stroke-dashoffset: -30; } }
    .substation {
      position: absolute; left: 47%; top: 90%; transform: translateY(-50%);
      color: #fff; display: flex; align-items: center; gap: .65em; line-height: 1.15;
      font-size: clamp(.78rem, 2.2cqw, 1.12rem);
    }
    .substation span { color: #d6eaf2; }
    .substation .meter-name { position: absolute; right: calc(100% + 7.5cqw); }
    .readings { flex-wrap: wrap; }
    .readings > div { flex: 1 1 auto; min-width: 0; }
    .readings strong { font-size: clamp(1rem, 2.5cqw, 1.35rem); }
    .readings .storage { border-left: 1px solid var(--line); padding-left: 2cqw; }
    .readings small { color: var(--muted); display: block; margin-top: 2px; font-size: .8rem; }
    .storage small { display: flex; flex-wrap: wrap; gap: 0 14px; }
    .storage small span { font-size: inherit; }
    .capacity { display: inline-block; vertical-align: middle; width: 54px; margin-left: .5em;
      height: 7px; background: var(--line); border-radius: 5px; overflow: hidden; }
    .capacity i { height: 100%; background: #26b18b; display: block; }
    .metrics { display: flex; flex-wrap: wrap; gap: 4px 20px; margin-top: 12px; }
    .metrics b { color: var(--primary-text-color, #1a2e3b); }
    .map[data-layout=compact] + .metrics { display: none; }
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
    [data-button=stop] { margin-left: auto; border-color: #bb7266; }
    summary { width: fit-content; padding: 7px 0; }
    .message { color: var(--muted); min-height: 1.1em; }
    select { max-width: min(250px, 80cqw); }
    [hidden] { display: none !important; }
    @container (max-width: 625px) {
      .readings { display: grid; grid-template-columns: 1fr 1.35fr; }
      .readings .storage { grid-column: 1/-1; border: 0; border-top: 1px solid var(--line); padding: 9px 0 0; }
      .storage > span { display: inline; margin-right: .55em; }
      .substation { display: grid; gap: 0; left: 48%; top: 90%; font-size: .79rem; }
      .substation .meter-name { top: 50%; transform: translateY(-50%); right: calc(100% + 9cqw); }
      .metrics { column-gap: 12px; }
      .summary span { font-size: .76rem; }
      .controls label { min-width: 0; }
    }
    @container (max-width: 425px) {
      header { gap: 8px; }
      .substation { font-size: .72rem; left: 58%; }
      .substation .meter-name { right: calc(100% + 19cqw); }
      .summary { gap: 6px; }
      .summary b { font-size: 1rem; }
      .summary strong { font-size: 1.18rem; }
      .summary .power { min-width: 83px; }
      .readings small { font-size: .74rem; }
      .metrics { font-size: .78rem; }
      [data-button=stop] { margin-left: 0; }
    }
    @container (max-width: 360px) {
      .substation { font-size: .65rem; }
      .summary { padding: 10px 8px; }
    }
    @media (prefers-reduced-motion: reduce) {
      [data-wire] { animation: none !important; }
      .fill { transition: none; }
    }
  </style>
  <ha-card>
    <header>
      <h2>Energie &amp; Laden</h2>
      <div class="layout" role="group" aria-label="Ansicht">
        <button type="button" data-layout="map" aria-pressed="true">Energiefluss</button>
        <button type="button" data-layout="compact" aria-pressed="false">Kompakt</button>
      </div>
    </header>
    <div class="map" data-layout="map" data-plug="unknown" role="group" aria-label="KEBA und Haus mit getrennten Abgängen">
      <div class="summary">
        <div role="status">
          <span class="connection" data-text="plug">Verbindung unbekannt</span>
          <b data-text="control">Status wird geladen …</b>
          <span data-text="detail"></span>
        </div>
        <div class="power"><span>KEBA Wallbox</span><strong data-text="wallbox">–</strong></div>
      </div>
      <div class="landscape">
        <svg viewBox="0 0 1000 414" aria-hidden="true" focusable="false">
          <defs>
            <linearGradient id="sky" x2="0" y2="1">
              <stop stop-color="#98d6ef"/><stop offset=".68" stop-color="#fff5d5"/>
            </linearGradient>
            <linearGradient id="dusk" x2="0" y2="1">
              <stop stop-color="#142440"/><stop offset=".62" stop-color="#596a9b"/>
            </linearGradient>
            <linearGradient id="trees" x2=".3" y2="1">
              <stop stop-color="#6cba91"/><stop offset="1" stop-color="#296e70"/>
            </linearGradient>
            <linearGradient id="glass" x2=".4" y2="1">
              <stop stop-color="#396980"/><stop offset="1" stop-color="#9adbd9"/>
            </linearGradient>
            <linearGradient id="cells" x2=".8" y2="1">
              <stop stop-color="#517eaf"/><stop offset=".55" stop-color="#27507f"/><stop offset="1" stop-color="#183559"/>
            </linearGradient>
            <linearGradient id="car" x2="0" y2="1">
              <stop stop-color="#80e2e8"/><stop offset=".42" stop-color="#1cb7cb"/>
              <stop offset=".56" stop-color="#0793aa"/><stop offset=".9" stop-color="#06607e"/>
            </linearGradient>
            <linearGradient id="tarmac" x2="0" y2="1">
              <stop stop-color="#a1b7bb"/><stop offset="1" stop-color="#637e89"/>
            </linearGradient>
            <linearGradient id="soil" x2="0" y2="1">
              <stop stop-color="#274959"/><stop offset="1" stop-color="#122e42"/>
            </linearGradient>
            <g id="tree">
              <path d="M-22 0Q-48-3-31-49L-11-106Q0-130 11-106L34-40Q45-5 20 0Z" fill="url(#trees)"/>
              <path d="M0 19V-68M0-12l18-20M0-32l-14-14" fill="none" stroke="#29676a" stroke-width="5" stroke-linecap="round"/>
            </g>
            <g id="tire">
              <circle r="29" fill="#16293a"/><circle r="19" fill="#afc7d2"/>
              <circle r="15" fill="#365064"/>
              <path d="M0-16V16M-14-8L14 8M-14 8L14-8" stroke="#d3e2e9" stroke-width="5"/>
              <circle r="6" fill="#203849"/>
            </g>
          </defs>
          <path fill="url(#sky)" d="M0 0H1000V290H0Z"/>
          <g class="day" transform="translate(775 77)" fill="#fff4ba">
            <circle r="69" opacity=".23"/><circle r="48" opacity=".48"/><circle r="33" fill="#ffd069"/>
          </g>
          <g class="night">
            <path fill="url(#dusk)" d="M0 0H1000V290H0Z"/>
            <circle cx="775" cy="72" r="52" fill="#d9e7ff" opacity=".08"/>
            <path fill="#ffefc9" d="M785 42a32 32 0 10 20 44 31 31 0 01-20-44Z"/>
            <path d="M148 33h.1M278 46h.1M327 23h.1M424 60h.1M416 111h.1M497 33h.1M555 111h.1M611 24h.1M687 102h.1M709 56h.1M837 27h.1M862 91h.1M943 69h.1"
              stroke="#fff4da" stroke-linecap="round" stroke-width="4"/>
          </g>
          <path class="clouds" fill="#fff" opacity=".8" d="M20 64q2-16 32-16a27 27 0 0150-6q26-7 32 11q21-2 23 11Z
            M488 92q4-14 23-12a29 29 0 0156-9q22-7 30 9q20-2 26 12Z
            M871 52q4-13 25-11a23 23 0 0143-4q36-4 38 15Z"/>
          <path class="day" d="M394 50q11 0 16 8q5-8 16-8m19-14q8 0 12 6q4-6 12-6m174 35q8 0 12 6q4-6 12-6"
            stroke="#578ca4" stroke-width="3" stroke-linecap="round" fill="none"/>
          <g class="scenery">
          <path fill="#9cc5bc" d="M0 140Q90 179 220 165T423 135Q513 117 640 174Q810 210 1000 99V265H0Z"/>
          <path fill="#80b7a5" d="M0 133Q123 161 258 201T611 169Q777 115 1000 205V274H0Z"/>
          <path fill="#599e8a" d="M0 181Q270 99 681 216Q792 243 1000 152V274H0Z"/>
          <path fill="#93c789" d="M0 223Q447 209 1000 235V318H0Z"/>
          <use href="#tree" transform="translate(44 224) scale(1.23)"/>
          <use href="#tree" transform="translate(91 236) scale(.8)"/>
          <use href="#tree" transform="translate(489 222) scale(1.09)"/>
          <use href="#tree" transform="translate(526 228) scale(.63)"/>
          <use href="#tree" transform="translate(914 220) scale(.83)"/>
          <use href="#tree" transform="translate(967 220) scale(1.31)"/>
          <path fill="#438976" d="M0 247v-39q24-18 37 10q30-11 38 29ZM399 243q23-40 45-18q21-34 47-3q28-5 27 21ZM850 245q0-24 34-28q30-32 58 2q30-32 58-19v45Z"/>

          <!-- Residential branch: rooftop PV, house and optional storage. -->
          <path fill="#559f78" d="M0 264l92-16 352 12 59 37H0Z"/>
          <path d="M100 149l95-75 96 75v118H100Z" fill="#fff9e9"/>
          <path d="M291 149h145v118H291Z" fill="#eed8b9"/>
          <path d="M291 149h145v22H291Z" fill="#d0bfae"/>
          <path d="M100 164l95-74 96 74" stroke="#e8dccb" stroke-width="12" fill="none"/>
          <path d="M193 65H365l91 88H289Z" fill="#28455c"/>
          <path d="M291 155h165M82 155l112-91 98 91" stroke="#16384c" stroke-width="11" stroke-linejoin="round" fill="none"/>
          <g transform="translate(216 74) skewX(46)" stroke="#aacfe2" fill="none">
            <rect width="137" height="67" fill="url(#cells)" stroke-width="2"/>
            <path d="M27 0v67M54 0v67M81 0v67M108 0v67M0 22H137M0 44H137"/>
            <path d="M17 0h26L25 67H0ZM75 0h11L68 67H57Z" fill="white" opacity=".14" stroke="none"/>
          </g>
          <g class="windows" stroke="#385469" stroke-width="5" fill="url(#glass)">
            <rect x="163" y="126" width="62" height="37"/><rect x="121" y="190" width="71" height="56"/>
            <rect x="316" y="190" width="97" height="56"/>
            <path d="M194 126v37M156 190v56M348 190v56M381 190v56"/>
          </g>
          <path fill="#fff" opacity=".19" d="M124 193h28l-28 34ZM163 225l23-30v21l-23 27ZM322 193h22l-22 37ZM354 235l22-39v22l-17 23h-5Z"/>
          <path d="M213 185h52v82h-52Z" fill="#995f44"/><path d="M221 188h35v79h-35Z" fill="#c98251"/>
          <path d="M230 189v78m15-78v78" stroke="#a66648" stroke-width="2"/>
          <path d="M254 219v19" stroke="#193949" stroke-width="4" stroke-linecap="round"/>
          <path d="M201 264h75v7h-75Z" fill="#526769"/><path d="M201 271h75l23 32H169Z" fill="#d0d5c6"/>
          <path d="M396 271q3-27 21-24q16-22 32-1q33-11 38 25ZM0 274q0-16 23-16q19-19 39 5l39-11 12 22Z" fill="#317462"/>
          </g>
          <g class="storage-art">
            <rect x="62" y="194" width="51" height="83" rx="8" fill="#244657"/>
            <rect x="65" y="196" width="43" height="77" rx="6" fill="#f3f9f8"/>
            <rect x="74" y="210" width="25" height="50" rx="3" fill="#b9d1da"/>
            <rect x="74" y="210" width="25" height="50" rx="3" fill="#20ba90" class="fill"/>
            <path d="M89 220l-11 17h8l-3 13 12-18h-8Z" fill="#fff"/>
            <path d="M79 205h15" stroke="#2f5368" stroke-width="3"/>
            <path d="M88 277v8q0 8 8 8h26q9 0 9-9v-17" stroke="#215763" stroke-width="7" fill="none"/>
            <path data-wire="storage" d="M131 267v17q0 9-9 9H96q-8 0-8-8v-8"/>
          </g>

          <!-- Separate parking bay, charger and vehicle. -->
          <path class="scenery" d="M556 238H1000V314H475Z" fill="url(#tarmac)"/>
          <path d="M632 249l-34 45h363l-21-45M596 250l-34 44" fill="none" stroke="#e6f4f4" stroke-width="4"/>
          <g class="parking">
            <rect x="765" y="191" width="7" height="58" fill="#466171"/>
            <rect x="744" y="147" width="49" height="52" rx="6" fill="#307aaa" stroke="white" stroke-width="4"/>
            <path d="M761 188v-29h10a9 9 0 010 18h-10" stroke="white" stroke-width="6" fill="none"/>
          </g>
          <ellipse cx="565" cy="279" rx="46" ry="7" fill="#24465a" opacity=".48"/>
          <path d="M543 277h40M563 273v-76" stroke="#243e51" stroke-width="16"/>
          <rect x="534" y="156" width="59" height="79" rx="15" fill="#233c4e"/>
          <rect x="535" y="155" width="52" height="75" rx="13" fill="#f2f7f8"/>
          <rect x="542" y="162" width="38" height="49" rx="8" fill="#244457"/>
          <path d="M564 169l-12 17h9l-3 16 13-21h-9Z" fill="#f8ffff"/>
          <path class="led" d="M553 221h17" stroke-linecap="round" stroke-width="5"/>
          <path class="loose" d="M589 197c34 0 26 71 8 66s-4-37-4-42" fill="none" stroke="#16394a" stroke-width="7"/>
          <g class="vehicle">
            <ellipse cx="786" cy="280" rx="165" ry="11" fill="#233f54" opacity=".55"/>
            <path fill="#183848" d="M636 249l27-23h241l31 33-52 10H671Z"/>
            <path d="M626 249l6-20q4-10 23-15l47-11 53-34q11-7 32-7h66q21 0 29 9l42 35 12 9 6 36-9 10h-20a36 36 0 00-72 0H730a36 36 0 00-72 0l-30-4Z"
              fill="url(#car)" stroke="#16465a" stroke-width="3" stroke-linejoin="round"/>
            <path d="M722 204l40-29q8-5 25-5h64q17 0 23 6l32 28Z" fill="#194358" stroke="#e2f5fc" stroke-width="3"/>
            <path d="M736 200l30-22q5-3 17-3l-5 25Zm54-25h42l4 25h-51Zm49 0h15q12 0 16 4l21 21h-47Z" fill="url(#glass)"/>
            <path d="M757 200l19-24h6l-18 24Zm44 0 16-25h10l-16 25Z" fill="white" opacity=".3"/>
            <path d="M729 214v18l8 23h92l16-34-4-13m-59 0-2 46" fill="none" stroke="#046883" stroke-width="2"/>
            <path d="M756 219h14m46 0h14" stroke="#153c4f" stroke-width="4" stroke-linecap="round"/>
            <path d="M635 228l29-5-8 11-23 2Z" fill="#fff2b0"/>
            <path d="M908 213l26 4 3 12-21-5Z" fill="#fc5d58"/>
            <path d="M627 246h25M920 247h20M735 259h101" stroke="#113649" stroke-width="6"/>
            <rect x="721" y="197" width="22" height="12" rx="6" fill="#09536b"/>
            <use href="#tire" x="694" y="255"/><use href="#tire" x="877" y="255"/>
            <circle cx="675" cy="217" r="8" fill="#183849" stroke="#d5faff" stroke-width="3"/>
            <path d="M589 197C622 197 583 277 632 276S639 217 675 217" fill="none" stroke="#193549" stroke-width="9"/>
            <path data-wire="cable" d="M589 197C622 197 583 277 632 276S639 217 675 217"/>
          </g>

          <!-- The main meter precedes BOTH branches. -->
          <path d="M0 306H1000V414H0Z" fill="url(#soil)"/>
          <path d="M0 305H1000" stroke="#486679" stroke-width="6"/>
          <g fill="none" stroke="#132f40" stroke-width="12" stroke-linejoin="round">
            <path d="M434 414V335H240V268M434 335H563V277"/>
          </g>
          <g fill="none" stroke="#618395" stroke-width="5" stroke-linejoin="round">
            <path d="M434 414V335H240V268M434 335H563V277"/>
          </g>
          <path data-wire="house" d="M434 335H240V268"/>
          <path data-wire="charge" d="M434 335H563V277"/>
          <path data-wire="grid" d="M434 414V335"/>
          <circle cx="434" cy="335" r="8" fill="#edf8ff" stroke="#355571" stroke-width="4"/>
          <g transform="translate(413 349)">
            <rect width="42" height="49" rx="7" fill="#dbedee" stroke="#102c43" stroke-width="3"/>
            <rect x="7" y="8" width="28" height="14" rx="2" fill="#294960"/>
            <path d="M11 16h4m2 0h4m2 0h4m2 0h2" stroke="#86f7d8" stroke-width="5"/>
            <circle cx="14" cy="33" r="5" fill="#5495af"/><circle cx="29" cy="33" r="3" fill="#26b585"/>
          </g>
        </svg>
        <div class="substation">
          <span class="meter-name">Hauptzähler</span>
          <span data-text="grid_note"></span>
          <strong data-text="grid">–</strong>
        </div>
      </div>
      <div class="readings">
        <div><span>PV-Anlage</span><strong data-text="pv">–</strong><small>Wirkleistung</small></div>
        <div><span>Haus · EMMA</span><strong data-text="house">–</strong><small data-text="branch"></small></div>
        <div class="storage">
          <span>Hausspeicher</span>
          <strong data-text="soc">–</strong><div class="capacity" aria-hidden="true"><i></i></div>
          <small><span data-text="charge"></span><span data-text="discharge"></span></small>
        </div>
      </div>
    </div>
    <div class="metrics subtle">
      <span>Sitzung <b data-text="session_energy">–</b></span>
      <span>Aktive Phasen <b data-text="phases">–</b></span>
      <span>Angebotener Strom <b data-text="offered_current">–</b></span>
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
        <button type="button" data-button="stop">Laden stoppen</button>
      </div>
      <div class="main-controls">
        <label>RFID-Karte<select data-choice="rfid_card"></select></label>
        <button type="button" data-button="rfid_start">RFID-Start (Test)</button>
      </div>
      <details>
        <summary>Phasen und Strom</summary>
        <div class="advanced-controls">
          <label>Phasenwahl<select data-choice="phase"></select></label>
          <form data-number="current">
            <label>Stromlimit (mA)<input type="number" inputmode="numeric" required></label>
            <button type="submit">Setzen</button>
          </form>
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
    this.map = root.querySelector(".map");
    this.fill = root.querySelector(".fill");
    this.capacity = root.querySelector(".capacity");
    this.wires = [...root.querySelectorAll("[data-wire]")];
    this.buttons = [...root.querySelectorAll("[data-button]")];
    this.selects = [...root.querySelectorAll("[data-choice]")];
    this.forms = [...root.querySelectorAll("[data-number]")];
    this.message = root.querySelector(".message");
    this.allocation = root.querySelector(".allocation-track");

    const layouts = [...root.querySelectorAll("button[data-layout]")];
    for (const button of layouts) {
      button.addEventListener("click", () => {
        this.map.dataset.layout = button.dataset.layout;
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
      "sun.sun", ...Object.values(config.entities || {}),
      ...Object.values(config.sources || {}).filter(value => typeof value === "string"),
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
    const plug = this.entity("plug")?.state;
    const [status, caption, detail] = vehicleStatus(
      plug, this.entity("session")?.state, this.entity("charging")?.state,
      this.entity("state")?.state, this.entity("control")
    );
    this.map.dataset.plug = ["on", "off"].includes(plug) ? plug : "unknown";
    this.map.dataset.state = status;
    this.map.toggleAttribute("data-night", this.ha.states["sun.sun"]?.state === "below_horizon");

    const soc = batteryPercent(this.ha.states[sources.battery_soc]);
    const charge = batteryPower(this.ha.states[sources.battery_charge]);
    const discharge = batteryPower(this.ha.states[sources.battery_discharge]);
    const configured = Boolean(sources.battery_soc || sources.battery_charge || sources.battery_discharge);
    this.map.toggleAttribute("data-storage", configured);
    this.fill.style.transform = `scaleY(${(soc ?? 0) / 100})`;
    this.capacity.hidden = soc === null;
    this.capacity.firstElementChild.style.width = `${soc ?? 0}%`;
    const gridLabel = grid === null ? "" : grid > 0 ? "Bezug" : grid < 0 ? "Einspeisung" : "Ausgeglichen";
    const labels = {
      pv_power: `PV-Ladung ${formatPower(powerInWatts(this.entity("pv_power")))}` +
        (percent === null ? "" : ` · ${decimal.format(percent)} %`),
      grid_power: `Netzladung ${formatPower(powerInWatts(this.entity("grid_power")))}`,
      plug: plug === "on" ? "Fahrzeug verbunden" : plug === "off" ? "Stecker getrennt" : "Verbindung unbekannt",
      control: caption,
      detail: detail || "",
      pv: formatPower(pv),
      grid: formatPower(grid === null ? null : Math.abs(grid)),
      grid_note: gridLabel,
      house: formatPower(house),
      wallbox: formatPower(wallbox),
      soc: sources.battery_soc ? (soc === null ? "–" : `${decimal.format(soc)} %`) : "",
      charge: sources.battery_charge ? `Laden ${formatPower(charge)}` : "",
      discharge: sources.battery_discharge ? `Entladen ${formatPower(discharge)}` : "",
      branch: houseBranch === null ? "" : houseBranch === 0 ? "Zweig ausgeglichen" :
        `${formatPower(Math.abs(houseBranch))} ${houseBranch < 0 ? "zum Abzweig" : "zum Haus"}`,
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
    const live = status === "charging" && wallbox > 0 ? wallbox : null;
    // A missing configured reading is unknown. A single directional sensor
    // can still show its own flow when the other one is not configured.
    const storage = (sources.battery_charge && charge === null) ||
      (sources.battery_discharge && discharge === null) ? null : (charge ?? 0) - (discharge ?? 0);
    const flows = { grid, house: houseBranch, charge: live, cable: live, storage };
    for (const wire of this.wires) {
      const watts = flows[wire.dataset.wire];
      wire.dataset.direction = watts > 50 ? "forward" : watts < -50 ? "reverse" : "idle";
    }

    for (const button of this.buttons) {
      const key = button.dataset.button;
      const startBlocked = key === "rfid_start" && (plug === "off" || this.entity("session")?.state === "on");
      button.disabled = this.pending || startBlocked || !this.available(this.entity(key));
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

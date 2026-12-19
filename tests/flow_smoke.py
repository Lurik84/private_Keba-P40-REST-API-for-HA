"""Render the actual KEBA flow card with simulated HA entities and service calls."""

from pathlib import Path
import shutil
import sys

from playwright.sync_api import sync_playwright
import yaml

ROOT = Path(__file__).resolve().parents[1]
ASSETS = ROOT / "custom_components" / "keba_p40"
CARD = yaml.safe_load((ASSETS / "dashboard.yaml").read_text())["views"][0]["cards"][0]["cards"][0]
SETUP = """
config => {
  const flow = document.querySelector("keba-energy-flow");
  const sources = Object.fromEntries(
    ["grid", "pv", "house", "battery_soc", "battery_charge", "battery_discharge"]
      .map(key => [key, "sensor." + key])
  );
  flow.setConfig({...config, sources});
  window.calls = [];
  const states = {};
  const ids = {...config.entities, ...sources, sun: "sun.sun"};
  window.update = changes => {
    for (const [key, [state, unit, attrs]] of Object.entries(changes)) {
      if (!ids[key]) throw Error(key);
      states[ids[key]] = {state: String(state), attributes: {unit_of_measurement: unit, ...attrs}};
    }
    flow.hass = {states, callService: async (...args) => window.calls.push(args)};
  };
  window.update({
    grid: [-1860,"W"], pv: [8.1,"kW"], house: [850,"W"], battery_soc: [84,"%"],
    battery_charge: [1.25,"kW"], battery_discharge: [0,"W"],
    power: [4.14,"kW"], grid_power: [0,"W"], pv_power: [4140,"W"], pv_percent: [100,"%"],
    plug: ["on"], charging: ["on"], state: ["CHARGING"], session: ["on"], control: ["Lädt"],
    phases: [3], offered_current: [6,"A"], session_energy: [12.42,"kWh"],
    current_l1: [6,"A"], current_l2: [6,"A"], current_l3: [6,"A"],
    phase_selection: ["3-phasig"], phase: ["3-phasig", null, {options:["1-phasig","3-phasig"]}],
    mode: ["PV-Laden", null, {options:["PV-Laden","Direktladen"]}],
    current: [6000,"mA",{min:6000,max:16000,step:500}], limit: [4140,"W",{min:0,max:11040}],
    rfid_card: ["DKV · Dienstwagen",null,{options:["DKV · Dienstwagen","Zweitkarte"]}],
    pause: ["unknown"], resume: ["unavailable"], stop: ["unknown"], rfid_start: ["unknown"]
  });
}
"""


def check(browser, width):
    page = browser.new_page(
        viewport={"width": width, "height": 1300}, color_scheme="dark" if width == 390 else "light"
    )
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.set_content("""<!doctype html><meta charset="utf-8"><style>
    :root{color-scheme:light dark;--primary-text-color:light-dark(#152b34,#e6f4f4);
    --secondary-text-color:light-dark(#506270,#b2c4cd);--card-background-color:light-dark(#fff,#202c33);
    --secondary-background-color:light-dark(#eef4f7,#293841);--divider-color:light-dark(#dce5ed,#43515c)}
    body{font:16px/1.45 system-ui;color:var(--primary-text-color);background:var(--secondary-background-color)}
    </style><keba-energy-flow></keba-energy-flow>""")
    page.add_script_tag(content=(ASSETS / "energy_flow.js").read_text(), type="module")
    page.wait_for_function("() => !!customElements.get('keba-energy-flow')")
    page.evaluate(SETUP, CARD)
    card = page.locator("keba-energy-flow")

    def change(**data):
        page.evaluate("updates=>window.update(updates)", data)

    def verify(code):
        assert card.locator(".map").get_attribute("data-state") == code
        assert card.locator("ha-card, .map, .summary, .readings, .controls").evaluate_all(
            "nodes=>nodes.every(el=>el.scrollWidth<=el.clientWidth+1)"
        )

    def wire(name):
        return card.locator(f"[data-wire={name}]").get_attribute("data-direction")

    def capture(name):
        if "--capture" in sys.argv:
            card.screenshot(path=str(ROOT / "dashboards" / f"keba-p40-{name}.png"))

    verify("charging")
    assert card.locator(".vehicle").is_visible()
    assert card.locator(".parking").is_hidden()
    assert card.locator("[data-text=soc]").inner_text() == "84 %"
    assert card.locator("[data-text=charge]").inner_text() == "Laden 1,25 kW"
    assert wire("storage") == wire("cable") == wire("charge") == "forward"
    assert wire("house") == wire("grid") == "reverse"
    assert card.locator("[data-button=start]").count() == 0
    assert card.locator("[data-button=rfid_start]").is_disabled()
    assert card.locator(".night").is_hidden()
    assert card.locator("[data-wire=cable]").evaluate("el=>getComputedStyle(el).animationName") == "transfer"
    if width == 1040:
        capture("haus")
    page.emulate_media(reduced_motion="reduce")
    assert card.locator("[data-wire=grid]").evaluate("el=>getComputedStyle(el).animationName") == "none"
    change(battery_charge=[0, "W"], battery_discharge=[-850, "W"], battery_soc=[0, "%"])
    assert wire("storage") == "reverse"
    assert card.locator("[data-text=soc]").inner_text() == "0 %"
    assert card.locator("[data-text=discharge]").inner_text() == "Entladen 850 W"
    change(battery_charge=["unavailable", "W"], battery_soc=[120, "%"])
    assert wire("storage") == "idle"
    assert card.locator("[data-text=soc]").inner_text() == "–"
    change(battery_soc=[42, "kWh"])
    assert card.locator(".capacity").is_hidden()
    change(sun=["below_horizon"], battery_soc=[42, "%"], battery_charge=[0, "W"], pv=[0, "W"], grid=[0, "W"],
           power=[0, "W"], pv_power=[0, "W"], pv_percent=["unknown"], phases=[0], offered_current=[0, "A"],
           limit=[0, "W"], charging=["off"], state=["SUSPENDED"], control=["Laden pausiert"], resume=["unknown"])
    verify("paused")
    assert card.locator(".night").is_visible()
    assert wire("cable") == wire("charge") == "idle"
    if width == 390:
        capture("pause-mobil")
    height = card.bounding_box()["height"]
    card.locator("button[data-layout=compact]").click()
    assert card.locator(".landscape").is_hidden()
    assert card.locator(".readings").is_hidden()
    assert card.bounding_box()["height"] < height - 100
    assert card.locator("[data-button=resume]").is_enabled()
    if width == 1040:
        capture("kurz")
    card.locator("button[data-layout=map]").click()
    change(state=["READY_FOR_CHARGING"], control=["Bereit"])
    verify("started")
    change(control=["Schaltet auf 1 Phase um", None, {"vorgang": "Schaltet auf 1 Phase um"}])
    verify("pending")
    change(session=["off"], control=["Bereit", None, {"sitzung_beendet": True}])
    verify("stopped")
    change(plug=["off"], control=["Bereit"], resume=["unavailable"], session_energy=["unknown"])
    verify("empty")
    assert card.locator(".vehicle").is_hidden()
    assert card.locator(".parking").is_visible()
    assert card.locator("[data-button=rfid_start]").is_disabled()
    if width == 768:
        capture("parkplatz")
    change(plug=["on"], control=["Bereit", None, {"sitzung_beendet": False}])
    verify("ready")
    assert card.locator("[data-text=control]").inner_text() == "Noch nicht gestartet"
    change(control=["Bereit", None, {"sitzung_beendet": None}])
    assert card.locator("[data-text=control]").inner_text() == "Keine offene Sitzung"
    assert page.evaluate("window.calls") == []
    card.locator("[data-choice=rfid_card]").select_option("Zweitkarte")
    card.locator("[data-button=rfid_start]").click()
    assert page.evaluate("window.calls") == [
        ["select", "select_option", {"entity_id": CARD["entities"]["rfid_card"], "option": "Zweitkarte"}],
        ["button", "press", {"entity_id": CARD["entities"]["rfid_start"]}],
    ]
    change(plug=["unknown"], session=["unknown"], charging=["unknown"], state=["unknown"])
    verify("unknown")
    assert card.locator(".parking").is_hidden()
    change(state=["unavailable"])
    verify("fault")
    card.evaluate("el=>el.setConfig({...el.config,sources:{}})")
    assert card.locator(".storage").is_hidden()
    assert card.locator(".storage-art").is_hidden()
    assert not errors, errors
    print(width, "px: connection, sessions, flows, storage, motion, compact view and RFID OK")
    page.close()


if __name__ == "__main__":
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=shutil.which("chromium"))
        for size in (1040, 390, 320, 768):
            check(browser, size)
        browser.close()

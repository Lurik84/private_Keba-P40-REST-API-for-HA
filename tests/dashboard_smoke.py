"""Run the shipped dashboard components in Chromium against simulated HA states."""

from pathlib import Path
import shutil
import sys
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
ASSETS = ROOT / "custom_components" / "keba_p40"
SCRIPT = """
const data = {
  total_kwh: 126, pv_kwh: 88.2, grid_kwh: 37.8, unknown_kwh: 0, pv_percent:70,
  dkv_eur:26.46,feed_eur:7.056,benefit_eur:19.404,unpriced_pv_kwh:0,
  tariffs:[{dkv_ct:30,feed_ct:8,pv_kwh:88.2}]
};
const report = document.querySelector("keba-balance");
report.setConfig({entity:"sensor.balance"});
report.hass={states:{"sensor.balance":{state:"Erfassung aktiv",attributes:{
  month:"2026-06",year:"2026",dkv_ct:30,feed_ct:8,
  months:{"2026-06":data, "2026-05":{...data,total_kwh:130,unknown_kwh:4,pv_percent:null}},
  years:{"2026":{...data,benefit_eur:38.808,total_kwh:256,grid_kwh:75.6,pv_kwh:176.4,
    unknown_kwh:4,pv_percent:null,dkv_eur:52.92,feed_eur:14.112}}
}}}};
const flow = document.querySelector("keba-energy-flow");
flow.setConfig({entities:{pv_power:"pv",grid_power:"grid",pv_percent:"pct",power:"power"}});
flow.hass={states:{pv:{state:"2000",attributes:{unit_of_measurement:"W"}},
    grid:{state:"1000",attributes:{unit_of_measurement:"W"}},pct:{state:"66.7"},
    power:{state:"3",attributes:{unit_of_measurement:"kW"}}}};
const chart = document.querySelector("keba-session-chart");
chart.setConfig({entity:"metrics",history_entity:"history",view:"completed"});
chart.hass={states:{history:{state:"1",attributes:{sessions:[{id:7,energy_kwh:126}]}},
    metrics:{state:"Bereit",attributes:{completed_curves:{"7":{energy:data,points:[]}}}}}};
"""


def check(browser, width):
    page = browser.new_page(
        viewport={"width": width, "height": 1200}, color_scheme="dark" if width == 384 else "light"
    )
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.set_content("""<!doctype html><meta charset="utf-8"><style>
    :root{color-scheme:light dark;--primary-text-color:light-dark(#152b34,#e6f4f4);
    --secondary-text-color:light-dark(#506270,#b2c4cd);--card-background-color:light-dark(#fff,#202c33);
    --secondary-background-color:light-dark(#eef4f7,#293841);--divider-color:light-dark(#dce5ed,#43515c)}
    body{font:16px/1.45 system-ui;color:var(--primary-text-color);background:var(--secondary-background-color)}
    ha-card{display:block;border:1px solid var(--divider-color);border-radius:16px;overflow:hidden}
    </style><keba-balance></keba-balance><keba-energy-flow></keba-energy-flow><keba-session-chart></keba-session-chart>""")
    for filename in ("balance.js", "energy_flow.js", "session_chart.js"):
        page.add_script_tag(content=(ASSETS / filename).read_text(), type="module")
    page.wait_for_function("() => !!customElements.get('keba-session-chart')")
    page.evaluate("()=>{" + SCRIPT + "}")
    report = page.locator("keba-balance")
    assert report.locator("[data-id=profit]").inner_text().startswith("19,40")
    assert "70 %" in report.locator("[data-id=share]").inner_text()
    assert report.locator(".split .pv").evaluate("el=>el.style.width") == "70%"
    assert report.locator("ha-card").evaluate("el=>el.scrollWidth<=el.clientWidth+1")
    assert "66,7 %" in page.locator("[data-text=pv_power]").inner_text()
    assert "1 kW" in page.locator("[data-text=grid_power]").inner_text()
    assert "88,2 kWh" in page.locator("keba-session-chart .stats").inner_text()
    if "--capture" in sys.argv and width == 768:
        report.screenshot(path=str(ROOT / "dashboards" / "keba-p40-bilanz.png"))
    report.locator("select").select_option("2026-05")
    assert "Unvollständige" in report.locator("[data-id=coverage]").inner_text()
    report.locator("button[data-period=year]").click()
    assert report.locator("[data-id=profit]").inner_text().startswith("38,81")
    report.locator("button[data-period=month]").click()
    assert report.locator("select").input_value() == "2026-06"
    report.evaluate('el=>el.hass={states:{"sensor.balance":{state:"unavailable"}}}')
    assert report.locator("section").is_hidden()
    assert not errors, errors
    print(width, "px: live allocation, completed session, month/year, missing data OK")
    page.close()


if __name__ == "__main__":
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=shutil.which("chromium"))
        for size in (320, 384, 768, 1180):
            check(browser, size)
        browser.close()

"""Generate fixtures with GBOS_LAYOUT_DIR set and go test -count=1 -run TestWorkspaceStates."""
import os
from pathlib import Path
from playwright.sync_api import sync_playwright

root = Path(os.environ["GBOS_LAYOUT_DIR"])
with sync_playwright() as p:
    browser = p.chromium.launch(executable_path=os.getenv("CHROME_BIN"), args=["--disable-gpu"])
    for w, h in [(1080, 660), (813, 378), (390, 610), (320, 540)]:
        page = browser.new_page(viewport={"width": w, "height": h}, color_scheme="dark" if w < 900 else "light")
        page.set_default_timeout(3000)
        page.add_init_script("window.gbosDesktop=true")
        errors = []
        page.on("pageerror", lambda e: errors.append(e))
        page.route("**/*", lambda r: r.fulfill(path="workbench.js", content_type="text/javascript")
                   if "workbench" in r.request.url else r.fulfill(path=root / (state+".html"), content_type="text/html"))
        for state in ["running", "share", "idle"]:
            page.goto("http://localhost/test")
            assert page.locator(".storageNav").is_visible()
            assert page.evaluate("[...document.querySelectorAll('main,.bar')].every(el=>el.scrollWidth<=el.clientWidth+1)"), (w,state)
            if state == "running":
                assert page.locator(".resources b").all_text_contents() == ["26.4%", "3156 MiB", "8.4", "2.6"]
            if state == "share":
                assert page.locator("#trialTerminal").is_visible()
        page.locator(".shortcuts [data-panel]").click()
        assert page.locator("#hardware").evaluate("el=>el.scrollWidth<=el.clientWidth+1")
        cpu = page.locator("#hardware [name=cpu]")
        old = cpu.input_value()
        cpu.fill("7")
        assert page.locator("#discardConfig").is_visible()
        page.locator('[data-jump=devices]').click()
        assert page.locator("#devices[open]").count()
        page.locator("#discardConfig").click()
        assert cpu.input_value() == old
        assert page.locator("#discardConfig").is_hidden()
        page.locator("#smoothPointer").click()
        assert page.locator("#discardConfig").is_visible()
        page.evaluate("document.addEventListener('submit',e=>{e.preventDefault();window.saved=e.submitter.value})")
        page.keyboard.press("Control+s")
        assert page.evaluate("window.saved") == "save"
        page.keyboard.press("Escape")
        assert page.locator(".shortcuts a:focus").count()
        assert not errors, errors
        page.close()
        print("pass", w, h)

from pathlib import Path
from playwright.sync_api import sync_playwright
import os
html=(Path(os.environ['GBOS_LAYOUT_DIR'])/'0.html').read_text()
with sync_playwright() as p:
    b=p.chromium.launch(executable_path=os.getenv('CHROME_BIN'))
    page=b.new_page(viewport={'width':1280,'height':650})
    page.set_default_timeout(3500)
    page.route('**/*',lambda r:r.fulfill(path='workbench.js',content_type='text/javascript') if 'workbench' in r.request.url else r.fulfill(body=html,content_type='text/html'))
    page.goto('http://localhost/test')
    page.locator('a[data-panel=hardware]:visible').first.click()
    page.locator('#smoothPointer').click()
    assert page.locator('#hardware select[name=screen]').input_value()=='1280x720'
    assert page.locator('#hardware [name=tablet]').is_checked()
    assert not page.locator('#hardware [name=microphone]').is_checked()
    assert not page.locator('#hardware [name=cameraid]').input_value()
    print('Preset enabled, no media access by default')
    b.close()

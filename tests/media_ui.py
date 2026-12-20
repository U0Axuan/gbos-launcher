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
    page.evaluate("""window.fetch=async()=>new Response(JSON.stringify([{id:'1234:ABCD',kind:'cameraid',label:'Webcam'},{id:'2234:1234',kind:'bluetoothid',label:'Bluetooth'}]))""")
    page.locator('#hardware [name=cameraid]').evaluate('e=>e.closest("details").open=true')
    page.locator('#detectUSB').click()
    page.locator('#usbItems button').first.click()
    page.locator('#usbItems button').last.click()
    assert page.locator('[name=cameraid]').input_value()=='1234:ABCD'
    assert page.locator('[name=bluetoothid]').input_value()=='2234:1234'
    print('Camera and Bluetooth selection passed')
    b.close()

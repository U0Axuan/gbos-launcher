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
    page.locator("#discardConfig").click()
    page.evaluate("""window.fetch=async()=>new Response(JSON.stringify({backend:'Missing',devices:[{physical:1,id:'17EF:482F',kind:'cameraid',label:'Lenovo 500 IR Camera',driver:'usbvideo'},{physical:1,id:'17EF:482F',kind:'cameraid',label:'Lenovo 500 RGB Camera',driver:'usbvideo'},{physical:1,id:'8087:0032',kind:'bluetoothid',label:'Bluetooth',driver:'BTHUSB'}]}))""")
    page.locator('#hardware [name=cameraid]').evaluate('e=>e.closest("details").open=true')
    page.locator('#detectUSB').click()
    page.locator('#usbItems button').first.click()
    assert page.locator('#usbItems button').count()==2
    assert '复合设备' in page.inner_text('#usbItems') and '可能无法接管' in page.inner_text('#usbItems')
    page.locator('#usbItems button').last.click()
    assert page.locator('[name=cameraid]').input_value()=='17EF:482F'
    assert page.locator('[name=bluetoothid]').input_value()=='8087:0032'
    page.locator("#discardConfig").click()
    assert not page.locator('[name=cameraid]').input_value()
    assert not page.locator('[name=bluetoothid]').input_value()
    assert page.locator("#discardConfig").is_hidden()
    print('Camera and Bluetooth selection passed')
    b.close()

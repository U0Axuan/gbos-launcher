from pathlib import Path
from playwright.sync_api import sync_playwright
import os
html=(Path(os.environ['GBOS_LAYOUT_DIR'])/'tools.html').read_text()
with sync_playwright() as p:
    b=p.chromium.launch(executable_path=os.getenv('CHROME_BIN'))
    page=b.new_page()
    page.route('**/*',lambda r:r.fulfill(path='workbench.js',content_type='text/javascript') if 'workbench' in r.request.url else r.fulfill(body=html,content_type='text/html'))
    page.add_init_script("""window.confirm=()=>true;window.fetch=async (url,opt)=>opt.method==='POST'?new Promise(r=>{window.install=url;window.done=r}):new Response(window.original)""")
    page.goto('http://localhost/test?tab=folders')
    page.evaluate('html=>window.original=html',html)
    page.locator('#installTools').click()
    assert 'mode=tools' in page.evaluate('install')
    def poll():
        page.evaluate("window.dispatchEvent(new CustomEvent('gbos-visibility',{detail:false}))")
        page.wait_for_timeout(400)
    poll()
    assert '正在' in page.inner_text('#direct p')
    page.evaluate("done(new Response('签名冲突',{status:502}))")
    poll()
    assert '签名冲突' in page.inner_text('#direct p')
    print('Guest Tools status survives refresh')
    b.close()

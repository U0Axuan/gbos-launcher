"""Set GBOS_LAYOUT_DIR and run go test -run TestLiveLayout before this check."""
from pathlib import Path
from playwright.sync_api import sync_playwright
import os
root=Path(os.environ['GBOS_LAYOUT_DIR']).resolve()
with sync_playwright() as p:
    b=p.chromium.launch(executable_path=os.getenv('CHROME_BIN'),args=['--disable-gpu'])
    for w,h in [(1280,650),(960,490),(813,378),(390,600)]:
        page=b.new_page(viewport={'width':w,'height':h},color_scheme='dark' if w<900 else 'light')
        page.add_init_script('window.gbosDesktop=true;window.fetch=async()=>new Response(window.fixture)')
        page.route('**/*',lambda r:r.fulfill(path='workbench.js',content_type='text/javascript') if 'workbench' in r.request.url else r.fulfill(path=root/'1.html',content_type='text/html'))
        page.goto('http://localhost/test')
        page.locator('.bar [data-panel=activity]').click()
        page.evaluate('window.bars=[...document.querySelectorAll("progress")]')
        def boxes():
            return page.evaluate("""()=>['.bar>.btn','.bar>.btn svg','footer','#progress progress','.machine progress','.transfer a','#progress form button'].map(s=>{
            const el=document.querySelector(s);if(!el)return null;
            const {x,y,width,height}=el.getBoundingClientRect();return [x,y,width,height].map(Math.round)})""")
        baseline=boxes()
        for i in [2,3,4,5,6,0]:
            page.evaluate("""async html=>{window.fixture=html;window.dispatchEvent(new CustomEvent("gbos-visibility",{detail:false}));}""",(root/f'{i}.html').read_text())
            page.wait_for_function("""()=>{const d=new DOMParser().parseFromString(fixture,'text/html');return document.getElementById('progress').textContent===d.getElementById('progress').textContent}""",timeout=4000)
            current=boxes()
            n={0:3,5:6,6:5}.get(i,7)
            if current[:n]!=baseline[:n]: print('shift',w,i,baseline,current);raise AssertionError()
            if i: assert page.evaluate('bars.every(el=>el.isConnected)')
            if i==2: assert page.evaluate('bars.every(el=>el.value===10)')
            if i==3: assert page.locator('#progress button').first.inner_text()=='继续下载'
            assert page.evaluate("""()=>[...document.querySelectorAll('.bar,footer,.panel:not([hidden]),main')].every(e=>e.scrollWidth<=e.clientWidth+1)"""),(w,i)
        print('pass',w,h)
        page.close()

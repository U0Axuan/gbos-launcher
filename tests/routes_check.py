"""Sample public mirrors only. No custom URL or local data is sent."""
import concurrent.futures, urllib.request,sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import manager as m
def check(url):
    try:
        req=urllib.request.Request(url,headers={'Range':'bytes=0-4095','User-Agent':'GBOS-Launcher'})
        with urllib.request.urlopen(req,timeout=16) as r:
            print(r.status,r.read(4).hex(),url)
    except Exception as e:
        print(str(e)[:60],url)
urls=[m.RECOVERY,m.RECOVERY.replace('.com/','.cn/'),m.QEMU_URL]
urls.extend('https://download.fydeos.io/v23.2/FydeOS_for_PC_'+k+'_v23.2-com.bin.zip' for k in ('apu','iris'))
urls.extend(u for label,u in m.github_routes('https://github.com/'+m.REPO+'/archive/'+m.PIN+'.zip',False))
urls.extend(u for label,u in m.debian_mirrors(m.GPU_PACKAGES['busybox-static'][0]))
urls.extend('https://'+h+'/3.13.12/python-3.13.12-embed-amd64.zip' for h in ['mirrors.huaweicloud.com/python','www.python.org/ftp/python'])
urls.extend(m.RECOVERY.replace('dl.google.com',h) for h in ['redirector.gvt1.com/edgedl','dl.google.com/dl','dl-ssl.google.com','dl.google.cn'])
urls.extend('https://'+h+'/https://github.com/'+m.REPO+'/archive/'+m.PIN+'.zip' for h in ['ghfast.cc','ghproxy.net','gh-proxy.net','gh.llkk.cc'])
with concurrent.futures.ThreadPoolExecutor(6) as workers:
    list(workers.map(check,urls))

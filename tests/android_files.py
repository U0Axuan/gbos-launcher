"""Check the APK against a disposable host share in the Android emulator."""
from pathlib import Path
import subprocess, os, time, re
import xml.etree.ElementTree as ET
from urllib.parse import quote

def adb(*args):
    return subprocess.check_output(['adb', 'shell', *args], text=True, timeout=25).strip()

def find(label):
    for _ in range(6):
        time.sleep(1)
        adb('uiautomator','dump','/sdcard/screen.xml')
        root=ET.fromstring(adb('cat','/sdcard/screen.xml'))
        for node in root.iter('node'):
            if label in node.attrib['text'] or label==node.attrib['class']:
                x,y,r,b=map(int,re.findall(r'\d+',node.attrib['bounds']))
                return str((x+r)//2),str((y+b)//2)
    print(adb('logcat','-d','-t','80','AndroidRuntime:E','*:S')[-1000:])
    raise AssertionError(label)

adb('am','start','-W','-n','io.gbos.tools/.Tools')
adb('input','tap',*find('android.widget.EditText'))
adb('input','text',Path(os.environ['GBOS_EMULATOR_TEST']).read_text())
adb('input','keyevent','111')
adb('input','tap',*find('配对电脑'))
find('已配对')
print('paired')
base='content://io.gbos.tools.host/document/'
def listing(doc):
    return adb('content','query','--uri',base+quote(doc,safe='')+'/children')
root=listing('pc')
print(root)
doc=re.search(r'pc/[0-9a-f]{64}',root).group()
assert 'guest.txt' in listing(doc)
assert adb('content','read','--uri',base+quote(doc+'/guest.txt',safe=''))=='hello-guest'
adb('am','force-stop','io.gbos.tools')
assert 'guest.txt' in listing(doc)
print('provider enumerated, read, and reconnected')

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

adb('am','start','-W','-n','io.gbos.companion/.Tools')
adb('input','tap',*find('android.widget.EditText'))
adb('input','text',Path(os.environ['GBOS_EMULATOR_TEST']).read_text())
adb('input','keyevent','111')
adb('input','tap',*find('配对电脑'))
find('已配对')
print('paired')
subprocess.run(['adb','install','-r','assets/GBOS-Guest-Tools.apk'],check=True)
adb('am','start','-W','-n','io.gbos.companion/.Tools')
find('已配对')
find('Android 可见摄像头')
print('0.5 to 0.6 pairing retained')
adb('pm','grant','io.gbos.companion','android.permission.RECORD_AUDIO')
adb('input','tap',*find('测试麦克风'))
time.sleep(4)
adb('uiautomator','dump','/sdcard/screen.xml')
labels=[n.attrib['text'] for n in ET.fromstring(adb('cat','/sdcard/screen.xml')).iter('node')]
result=next((x for x in labels if x.startswith(('收到 ','设备已打开','无法打开录音','未找到可用的 48','读取录音失败','录音设备未就绪'))),None)
assert result,labels
print('Microphone UI completed',result)

base='content://io.gbos.companion.host/document/'
def listing(doc):
    return adb('content','query','--uri',base+quote(doc,safe='')+'/children')
root=listing('pc')
print(root)
doc=re.search(r'pc/[0-9a-f]{64}',root).group()
assert 'guest.txt' in listing(doc)
assert adb('content','read','--uri',base+quote(doc+'/guest.txt',safe=''))=='hello-guest'
adb('am','force-stop','io.gbos.companion')
assert 'guest.txt' in listing(doc)
print('provider enumerated, read, and reconnected')

# Exercise the production transfer on a normal (non-root) Android shell.
import sys,tempfile
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import vmops
subprocess.run(['adb','unroot'],check=True)
subprocess.run(['adb','wait-for-device'],check=True,timeout=25)
serial=subprocess.check_output(['adb','get-serialno'],text=True).strip()
assert serial.startswith('emulator-')
with tempfile.TemporaryDirectory() as d:
    inbox=Path(d)
    subprocess.run(['adb','-s',serial,'uninstall','io.gbos.companion'],check=True)
    (inbox/'request').write_text('11\ntools\nGBOS-Guest-Tools.apk')
    (inbox/'payload').write_bytes(Path('assets/GBOS-Guest-Tools.apk').read_bytes())
    import base64,threading
    vmops.GBOS_TOOLS_B64=base64.b64encode((inbox/'payload').read_bytes()).decode()
    note=vmops.sync_guest('adb',serial,threading.Event())
    print(note)
    assert '已同步' in note,note
    assert '已是最新' in vmops.sync_guest('adb',serial,threading.Event())
    assert 'package:' in adb('pm','path','io.gbos.tools')
    print('Legacy coexistence and idempotent update verified')
    for i in range(2):
        result=vmops.direct_file('adb',serial,inbox,11)
        print(result)
        assert result.startswith('Guest Tools 已安装并打开'),result
    (inbox/'request').write_text('11\nreport\nreport')
    report=vmops.direct_file('adb',serial,inbox,11)
    assert 'Android 诊断' in report and '0 已安装' in report and 'x86_64' in report,report
    print('Android diagnostics verified')
    (inbox/'request').write_text('11\npush\n中文 测试.txt')
    for data in (b'GBOS one',b'GBOS two'):
        (inbox/'payload').write_bytes(data)
        result=vmops.direct_file('adb',serial,inbox,11)
        print(result)
        assert result.startswith('已校验'),result
        assert adb('cat', "'"+result.splitlines()[-1]+"'").encode()==data
    assert adb('cat', "'/storage/emulated/0/Download/GBOS/中文 测试.txt'")=='GBOS one'
print('Two Android downloads verified')

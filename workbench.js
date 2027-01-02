'use strict';
(() => {
  const byId = id => document.getElementById(id);
  const body = document.body;
  if (window.gbosDesktop) body.classList.add('native');
  function previewDisplay() {
    const mode = document.querySelector('#hardware select[name=screen]');
    const hint = byId('resolution');
    if (!mode || !hint) return;
    const full = document.querySelector('#hardware [name=full]').checked;
    const auto = mode.value === 'auto';
    const size = auto ? (full ? hint.dataset.full : hint.dataset.window) : mode.value;
    const capped=mode.form.elements.virgl720?.checked && !mode.form.elements.softwaregpu?.checked &&
        size.split('x').some((n,i)=>Number(n)>[1280,720][i]);
    hint.textContent = capped?'VirGL 限制 · 1280x720，下次启动生效':(auto ? '自动适配 · ' : '固定分辨率 · ') + size + (full ? ' · 全屏' : ' · 窗口') + '，下次启动生效';
  }
  previewDisplay();
  document.addEventListener('change', e => {
    if (e.target.matches('#hardware [name=full],#hardware [name=screen],#hardware [name=virgl720],#hardware [name=softwaregpu]')) previewDisplay();
  });
  const panels = Array.from(document.querySelectorAll('.panel'));
  const shade = byId('shade');
  const bar = document.querySelector('.bar');
  const main = document.querySelector('main');
  bar.querySelector('nav .on')?.setAttribute('aria-current','page');
  for (const group of document.querySelectorAll('nav,.sub')) {
    group.addEventListener('keydown', e => {
      if (e.altKey || e.ctrlKey || e.metaKey || !['ArrowLeft','ArrowRight','ArrowUp','ArrowDown','Home','End'].includes(e.key)) return;
      const links = [...group.querySelectorAll('a')].filter(a=>a.offsetWidth);
      const i = links.indexOf(e.target);
      if (i < 0) return;
      e.preventDefault();
      const next = e.key === 'Home' ? 0 : e.key === 'End' ? links.length-1 :
        (i + (['ArrowRight','ArrowDown'].includes(e.key) ? 1 : -1) + links.length) % links.length;
      links[next].focus();
    });
  }
  function showFrame(){
    const img=document.querySelector('#activity:not([hidden]) img[data-frame]');
    if(img && !document.hidden && !img.hasAttribute('src'))img.src=img.dataset.src;
  }
  const hardware = byId('hardware');
  function updateConfigNote(e) {
    const form = e.target.closest('#config > form');
    if (!form) return;
    const dirty = Array.from(form.querySelectorAll('input,select')).some(el => {
      if (el.type === 'checkbox') return el.checked !== el.defaultChecked;
      if (el.tagName === 'SELECT') {
        const initial = Array.from(el.options).findIndex(option => option.defaultSelected);
        return el.selectedIndex !== Math.max(0,initial);
      }
      return el.value !== el.defaultValue || el.validity.badInput;
    });
    const note = byId('configNote');
    note.textContent = dirty ? '尚未保存' : '下次安装或启动生效';
    note.classList.toggle('dirty',dirty);
    byId('discardConfig').hidden = !dirty;
  }
  hardware.addEventListener('input',updateConfigNote);
  hardware.addEventListener('change',updateConfigNote);
  hardware.addEventListener('click',e => {
    const dest = e.target.dataset.jump;
    if (dest) {
      const target = byId(dest);
      if (target.matches('details')) target.open = true;
      target.scrollIntoView({block:'start'});
      target.querySelector('summary,input:enabled,select:enabled,button:enabled')?.focus({preventScroll:true});
    }
    if (e.target.id === 'discardConfig') {
      const form = e.target.form;
      form.reset();
      byId('usbItems')?.replaceChildren();
      if (byId('undoPlan')) byId('undoPlan').hidden = true;
      if (byId('planNote')) byId('planNote').textContent = '';
      if (byId('smoothPointer')) byId('smoothPointer').textContent = '应用流畅预设 · 720p + 绝对指针';
      previewDisplay();
      updateConfigNote(e);
      form.querySelector('[value=save]').focus();
    }
  });
  document.addEventListener('keydown',e => {
    if (hardware.hidden || !e.ctrlKey || e.key.toLowerCase() !== 's') return;
    e.preventDefault();
    const save = hardware.querySelector('button[value=save]:enabled');
    if (save && !e.repeat) save.form.requestSubmit(save);
  });
  let opener;
  function show(name) {
    for (const p of panels) p.hidden = p.id !== name;
    shade.hidden = !name;
    showFrame();
    document.querySelector("footer").inert = bar.inert = main.inert = !!name;
    if (name) byId(name).querySelector('[data-close]').focus({preventScroll:true});
    else if (opener?.isConnected) opener.focus({preventScroll:true});
    if (['settings','tasks'].includes(body.dataset.tab)) {
      history.replaceState(null,'',location.pathname);
      body.dataset.tab = '';
    }
  }
  shade.addEventListener('click', () => show());
  const initial = panels.find(p => !p.hidden);
  if (initial) {
    opener = bar.querySelector('nav .on');
    show(initial.id);
  }
  document.addEventListener('click', e => {
    const a = e.target.closest('a[data-panel],a[data-close]');
    if (!a || e.ctrlKey || e.metaKey || e.shiftKey || e.altKey) return;
    e.preventDefault();
    if (a.dataset.panel) opener = a;
    show(a.dataset.panel);
  });
  document.addEventListener('keydown', e => {
    if (e.key === 'Escape' && panels.some(p => !p.hidden)) show();
  });

  // Replace only live regions. Keep editable fields and the user's reading position.
  // Keep native progress animations and pressed buttons alive across polls.
  // Restrict this to read-only transfer regions, never user-edited forms.
  function refreshTransfer(old,next) {
    if (old.isEqualNode(next)) return;
    if (old.nodeType === Node.TEXT_NODE) {
      old.data = next.data;
      return;
    }
    if (old.nodeType !== Node.ELEMENT_NODE) return;
    for (const key of old.getAttributeNames())
      if (!next.hasAttribute(key)) old.removeAttribute(key);
    for (const attr of next.attributes)
      if (old.getAttribute(attr.name) !== attr.value) old.setAttribute(attr.name,attr.value);
    const children = [...next.childNodes];
    children.forEach((child,i) => {
      const current = old.childNodes[i];
      if (!current) old.append(child);
      else if (current.nodeName !== child.nodeName) current.replaceWith(child);
      else refreshTransfer(current,child);
    });
    while (old.childNodes.length > children.length) old.lastChild.remove();
  }
  // Keep the actual submit target between pointerdown and click, even if a poll finishes.
  let pressing=null;
  document.addEventListener('pointerdown',e=>{pressing=e.target.closest('form button');},true);
  for(const event of ['pointerup','pointercancel','blur']) window.addEventListener(event,()=>{pressing=null;},event!=='blur');
  // Compare just the children. The live container can have local UI attributes.
  function sameChildren(a,b) {
    let x=a.firstChild, y=b.firstChild;
    while (x && y) {
      if (!x.isEqualNode(y)) return false;
      x=x.nextSibling;
      y=y.nextSibling;
    }
    return x===y;
  }
  function patch(doc,id) {
    const old = byId(id), next = doc.getElementById(id);
    if (!old || !next || (pressing && old.contains(pressing) && body.dataset.vm===doc.body.dataset.vm && ['progress','summary'].includes(id)) || sameChildren(old,next)) return;
    if (old.contains(document.activeElement) && document.activeElement.matches('input,textarea,select')) return;
    if (['summary','progress','liveState'].includes(id) && body.dataset.vm === '0' &&
        doc.body.dataset.vm === '0' && body.dataset.busy === 'true' && doc.body.dataset.busy === 'true') {
      refreshTransfer(old,next);
      return;
    }
    if(id==='pairState'){
      const current=old.querySelector('#direct'), incoming=next.querySelector('#direct');
      if(current && incoming && current.action===incoming.action){
        if(pressing && current.contains(pressing))return;
        incoming.replaceWith(current);
      }
    }
    const opened = [...old.querySelectorAll('details')].map(el => el.open);
    const top = old.querySelector('pre')?.scrollTop;
    const active = old.contains(document.activeElement) ? document.activeElement : null;
    const focusables = 'button,a,summary';
    const index = [...old.querySelectorAll(focusables)].indexOf(active);
    old.replaceChildren(...next.childNodes);
    old.querySelectorAll('details').forEach((el,i) => el.open = !!opened[i]);
    if (top && old.querySelector('pre')) old.querySelector('pre').scrollTop = top;
    const target = old.querySelectorAll(focusables)[index];
    if (target && active && target.textContent === active.textContent) target.focus({preventScroll:true});
  }
  let timer, suspended = false, fetching = false;
  function schedule(delay) {
    clearTimeout(timer);
    if (body.dataset.poll && !suspended && !document.hidden && !fetching) timer = setTimeout(tick,delay);
  }
  function resume() {schedule(0);}
  window.addEventListener('gbos-visibility', e => {suspended = e.detail; resume();});
  document.addEventListener('visibilitychange', resume);
  async function tick() {
    if (suspended || document.hidden || fetching) return;
    fetching = true;
    try {
      const res = await fetch(location.href,{cache:'no-store'});
      if (!res.ok) throw Error();
      const doc = new DOMParser().parseFromString(await res.text(),'text/html');
      if (!doc.getElementById('screen')) throw Error();
      const before = body.dataset, after = doc.body.dataset;
      const ready = before.probing !== after.probing && ['', 'settings','tasks'].includes(before.tab);
      const change = ready || (before.direct !== after.direct && ['share','folders'].includes(before.tab)) || before.busy !== after.busy || before.vm !== after.vm;
      const expired = before.tab === 'share' && byId('screen').dataset.sharing !== doc.getElementById('screen').dataset.sharing;
      const sessionChanged = before.tab === 'folders' && byId('screen').dataset.session !== doc.getElementById('screen').dataset.session;
      if (change || sessionChanged || expired || before.tab === 'maintenance') {
        if (expired || before.tab === 'folders') {
          // Revoke stale controls on shutdown. Keep an unsent folder path, never a password.
          const field = byId('folder');
          const draft = field?.value;
          const pos = field === document.activeElement && field ? [field.selectionStart,field.selectionEnd] : null;
          if (pos || byId('screen').contains(document.activeElement)) document.activeElement.blur();
          patch(doc,'screen');
          Object.assign(byId('screen').dataset,doc.getElementById('screen').dataset);
          if (sessionChanged) byId('screen').querySelectorAll('details').forEach(d => d.open = false);
          if (byId('folder') && draft != null) {
            byId('folder').value = draft;
            if (pos) { byId('folder').focus({preventScroll:true}); byId('folder').setSelectionRange(...pos); }
          }
        } else patch(doc,'screen');
      }
      else if (before.busy === 'true') patch(doc,'summary');
      if (before.busy !== after.busy) {patch(doc,'config'); previewDisplay();}
      for (const key of ['syncState','syncStatus','inbox','dataUsage','probeResult','liveState','traffic','pairState','signal','progress','logs','history','routes']) patch(doc,key);
      showFrame();
      byId('exit').disabled = after.busy === 'true';
      Object.assign(before,after);
      byId('offline').hidden = true;
    } catch {
      byId('offline').hidden = false;
    } finally {
      fetching = false;
      schedule(body.dataset.probing === 'true' ? 500 : 2000);
    }
  }
  schedule(body.dataset.probing === 'true' ? 500 : 2000);
  window.addEventListener('pageshow',e => { if (e.persisted) location.reload(); });
})();

document.addEventListener('click',async e=>{
  if (!e.target.matches('[data-copy-text]')) return;
  const box=e.target.closest('section').querySelector('textarea');
  box.select();
  try {await navigator.clipboard.writeText(box.value);e.target.textContent='已复制';}
  catch {e.target.textContent='请按 Ctrl+C';}
});
for(const type of ['dragover','drop']) document.addEventListener(type,e=>{
  const direct = document.querySelector('#direct input');
  const relay = document.querySelector('form:not(#direct) input[type=file][name=file]');
  const target = direct && (!relay || !e.target.closest('form:not(#direct)')) ? direct : relay;
  if(!target || !e.dataTransfer.types.includes('Files'))return;
  e.preventDefault();
  if(type==='drop'){
    const items=e.dataTransfer.files;
    if(items.length!==1||items[0].size>32*1024*1024){alert('每次限一个 32 MiB 以内的文件');return;}
    target.files=items;
    if(target.form.id==='direct')target.dispatchEvent(new Event('change',{bubbles:true}));else target.form.requestSubmit();
  }
});

// Inspect only frames requested by the user. Black pixels do not prove a hang.
let darkSince=0, darkSession='';
document.addEventListener('load',e=>{
  const img=e.target;
  if(!img.matches?.('img[data-frame]'))return;
  const session=img.dataset.frame;
  if(session!==darkSession){darkSince=0;darkSession=session;}
  const canvas=document.createElement('canvas');
  canvas.width=48;canvas.height=27;
  const ctx=canvas.getContext('2d',{willReadFrequently:true});
  ctx.drawImage(img,0,0,48,27);
  const samples=ctx.getImageData(0,0,48,27).data;
  const blank=!samples.some((v,i)=>i%4!==3 && v>18);
  if(!blank){darkSince=0;return;}
  if(!darkSince)darkSince=Date.now();
  if(Date.now()-darkSince>30000){
    const warning=document.createElement('p');
    warning.textContent='预览持续黑屏超过 30 秒。请先尝试唤醒屏幕，再检查启动阶段和串口日志。';
    img.after(warning);
  }
},true);
document.addEventListener('paste',e=>{
  const input=document.querySelector('form:not(#direct) input[type=file][name=file]');
  const image=e.clipboardData?.files?.[0];
  if(!input || !image?.type.startsWith('image/'))return;
  e.preventDefault();
  if(image.size>32*1024*1024){alert('图片超过 32 MiB');return;}
  const files=new DataTransfer();files.items.add(image);input.files=files.files;
});
document.addEventListener('click',async e=>{
  const b=e.target;
  if(!b.matches('[data-clip-image]'))return;
  try {
    const response=await fetch(b.dataset.clipImage);
    if(!response.ok)throw Error();
    const data=await response.blob();
    await navigator.clipboard.write([new ClipboardItem({'image/png':data.slice(0,data.size,'image/png')})]);
    b.textContent='已复制图片';
  }catch{b.textContent='复制失败，请下载文件';}
});

(() => {
  const dialog = document.getElementById('createVM');
  if (!dialog) return;
  const form = dialog.querySelector('form');
  const {source,image} = form.elements;
  const os = document.getElementById('vmOS');
  function update() {
    const fyde = os.value === 'fyde';
    const local = fyde && source.value === 'local';
    document.getElementById('fydeOptions').hidden = source.disabled = !fyde;
    document.getElementById('newHint').hidden = fyde;
    document.getElementById('newData').hidden = form.elements.newsize.disabled = fyde;
    document.getElementById('rawLocal').hidden = image.disabled = !local;
    document.getElementById('rawOnline').hidden = image.required = local;
  }
  form.addEventListener('change',update);
  document.addEventListener('click', async e => {
    if (['addVM','editImage'].includes(e.target.id)) {
      const edit = e.target.id === 'editImage';
      const name = form.elements.namedItem('name');
      const action = form.querySelector('button[name=act]');
      name.disabled = name.closest('label').hidden = os.disabled = os.closest('label').hidden = edit;
      form.elements.instance.value = e.target.dataset.id || '';
      action.value = edit ? 'machine-image' : 'machine-new';
      action.textContent = edit ? '保存来源' : '创建虚拟机';
      document.getElementById('createTitle').textContent = edit ? '更换启动镜像' : '新建虚拟机';
      document.getElementById('vmActionHint').textContent = edit ? '原镜像保留在本机' : '创建后切换至新实例';
      if(edit) {
        os.value='fyde';
        const path=e.target.dataset.image;
        source.value=path.startsWith('official:') ? path : 'local';
        image.value=source.value==='local' ? path : '';
      } else if(dialog.dataset.edit==='yes') {
        form.reset();
      }
      dialog.dataset.edit=edit?'yes':'no';
      update();
      dialog.showModal();
    }
    if (e.target.id === 'cancelVM') dialog.close();
    if (e.target.id !== 'pickRaw') return;
    const b = e.target;
    b.disabled = true;
    try {
      const r = await fetch(form.action,{method:'POST',body:new URLSearchParams({act:'pick-image'})});
      if (!r.ok) throw Error();
      const path = await r.text();
      if (path) image.value = path;
    } catch { b.textContent='浏览失败，请输入路径'; image.focus(); }
    finally { b.disabled=false; }
  });
  document.querySelector('.vmstrip [aria-current]')?.scrollIntoView({block:'nearest',inline:'nearest'});
})();
document.addEventListener('change',e=>{
  if(e.target.matches('#direct input')){
    document.getElementById('installAPK').disabled=!/\.apk$/i.test(e.target.files[0]?.name || '');
  }
});
document.addEventListener('click',e=>{
  if(e.target.matches('#speedPlan,#undoPlan,[data-reuse-run]')){
    const form=document.querySelector('#hardware #config form');
    const undo=document.getElementById('undoPlan');
    if(!form || !undo || form.querySelector('fieldset:disabled'))return;
    const fields=form.elements, restore=e.target===undo;
    const next=e.target.dataset;
    const screen=next.screen || (fields.tcg.checked?'960x540':'1280x720');
    if(!Array.from(fields.screen.options).some(o=>o.value===screen))return;
    if(!restore && undo.hidden)Object.assign(undo.dataset,{cpu:fields.cpu.value,ram:fields.ram.value,screen:fields.screen.value});
    fields.cpu.value=next.cpu;
    fields.ram.value=next.ram;
    fields.screen.value=screen;
    fields.screen.dispatchEvent(new Event('change',{bubbles:true}));
    undo.hidden=restore;
    document.getElementById('planNote').textContent=restore?'已恢复填入前的参数':'已填入参数，检查后请保存';
    fields.cpu.focus();
    return;
  }
  if(e.target.id!=='smoothPointer')return;
  const form=e.target.form;
  form.elements.screen.value='1280x720';
  form.elements.tablet.checked=true;
  form.elements.full.checked=false;
  form.elements.screen.dispatchEvent(new Event('change',{bubbles:true}));
  e.target.textContent='已选择 720p 和绝对指针，请保存配置';
});
document.addEventListener('submit',async e=>{
  const form=e.target;
  if(form.id!=='direct')return;
  e.preventDefault();
  if(form.dataset.sending)return;
  const f=form.querySelector('input')?.files[0], status=form.querySelector('p');
  const terminal=e.submitter?.id==='androidConsole';
  const trial=['trialTerminal','trialRoyale'].includes(e.submitter?.id)?e.submitter.id:'';
  const inspect=["frames","foreground"].includes(e.submitter?.id)?e.submitter.id:"";
  const report=!!inspect||!!trial||e.submitter?.id==='androidReport';
  if(trial&&!confirm('请先保存工作。将关闭并重新打开'+(trial==='trialTerminal'?' Linux 终端':'皇室战争')+'，等待 10 秒后读取本次崩溃摘要。不会清除应用数据。'))return;
  if(report)form.querySelector('#saveReport').hidden=true;
  const tools=e.submitter?.id==='installTools';
  if(tools&&!confirm('为当前 Android 用户安装并打开 Guest Tools 0.6？不会自动卸载旧版。'))return;
  if(!terminal&&!tools&&!report&&(!f || f.size>32*1024*1024 || !f.size)){status.textContent='请选择非空且不超过 32 MiB 的文件';return;}
  const install=e.submitter?.id==='installAPK';
  if(install&&!confirm('确定安装 '+f.name+' 到当前虚拟机？请仅安装可信来源应用。'))return;
  const data=terminal||tools||report?null:new FormData(form);
  form.dataset.sending='yes';
  status.textContent=inspect==='frames'?'正在采样，请保持前台游戏画面运动…':inspect?'正在检查当前应用 ABI 和图形环境…':terminal?'正在打开 Android 命令行…':trial?'正在重新启动应用并检查本次崩溃…':report?'正在读取设备和最近崩溃摘要…':tools?'正在为当前用户安装并打开 Guest Tools，请查看虚拟机内的提示…':install?'正在安装…':'正在传输并校验 Android 文件…';
  try{
    const r=await fetch(form.action+'&mode='+(terminal?'console':report?(inspect||trial||'report'):tools?'tools':install?'install':'push'),{method:'POST',body:data});
    status.textContent=(r.ok||tools?'':'未确认成功 · ')+await r.text();status.style.whiteSpace="pre-wrap";status.style.overflowWrap="anywhere";status.style.userSelect="text";
    if(report && r.ok){const save=form.querySelector('#saveReport');save.hidden=false;save.dataset.report=status.textContent;}
  }catch{status.textContent='连接中断，请检查客体后再重试';}
  finally{delete form.dataset.sending;}
});
document.addEventListener('click',async e=>{
  const b=e.target;
  if(b.id==='saveReport' && b.dataset.report){
    const a=document.createElement('a');
    a.href=URL.createObjectURL(new Blob([b.dataset.report],{type:'text/plain;charset=utf-8'}));
    a.download='GBOS-diagnostics.txt';a.click();setTimeout(()=>URL.revokeObjectURL(a.href),30000);
  }
  if(b.id!=='detectUSB')return;
  const box=document.querySelector('#usbItems');
  b.disabled=true;box.textContent='正在查找已连接的 USB 设备…';
  try{
    const url=new URL(b.form.action);url.searchParams.set('ui','usb-inventory');
    const r=await fetch(url,{method:'POST'});
    if(!r.ok)throw Error();
    const {devices,backend}=await r.json();
    box.textContent=devices.length?'选中后需保存并重启虚拟机。':'没有找到可识别的 USB 摄像头或蓝牙适配器';
    const summary=document.createElement('p');
    summary.textContent='UsbDk · '+({Missing:'未检测到',Running:'驱动正在运行',Stopped:'驱动未运行'}[backend]||'状态未知');
    box.append(summary);
    const visible=new Set();
    for(const item of devices){
      if(!['cameraid','bluetoothid'].includes(item.kind))continue;
      const key=item.kind+item.id;
      if(visible.has(key))continue;
      visible.add(key);
      const group=devices.filter(x=>x.id===item.id && x.kind===item.kind);
      const label=group.map(x=>x.label).join(' / ');
      const drivers=[...new Set(group.map(x=>x.driver).filter(Boolean))].join(', ');
      const button=document.createElement('button');button.type='button';
      button.textContent=label+' · '+item.id;
      const note=document.createElement('small');note.style.display='block';
      note.textContent='驱动 '+(drivers||'未知')+(group.length>1?' · 复合设备整机透传，包含全部接口':'');
      if(item.physical!==1 || devices.some(x=>x.id===item.id && x.kind!==item.kind)){
        button.disabled=true;note.textContent+=' · 无法唯一定位物理设备';
      }
      if(backend==='Missing' && /usbvideo|bthusb/i.test(drivers)){
        note.textContent+=' · Windows 原生驱动，QEMU 可能无法接管。请勿直接替换系统驱动。';
      }
      box.append(note);
      button.onclick=()=>{
        const input=b.form.elements[item.kind];
        input.value=item.id;
        input.dispatchEvent(new Event('change',{bubbles:true}));
        button.textContent='已填入 '+label+' · '+item.id;
      };
      box.append(button);
    }
  }catch{box.textContent='无法读取设备，请手动填写 VID:PID';}
  finally{b.disabled=false;}
});

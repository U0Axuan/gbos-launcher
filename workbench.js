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
    hint.textContent = (auto ? '自动适配 · ' : '固定分辨率 · ') + size + (full ? ' · 全屏' : ' · 窗口') + '，下次启动生效';
  }
  previewDisplay();
  document.addEventListener('change', e => {
    if (e.target.matches('#hardware [name=full],#hardware [name=screen]')) previewDisplay();
  });
  const panels = Array.from(document.querySelectorAll('.panel'));
  const shade = byId('shade');
  const bar = document.querySelector('.bar');
  const main = document.querySelector('main');
  bar.querySelector('nav .on')?.setAttribute('aria-current','page');
  for (const group of document.querySelectorAll('nav,.sub')) {
    group.addEventListener('keydown', e => {
      if (e.altKey || e.ctrlKey || e.metaKey || !['ArrowLeft','ArrowRight','Home','End'].includes(e.key)) return;
      const links = [...group.querySelectorAll('a')];
      const i = links.indexOf(e.target);
      if (i < 0) return;
      e.preventDefault();
      const next = e.key === 'Home' ? 0 : e.key === 'End' ? links.length-1 :
        (i + (e.key === 'ArrowRight' ? 1 : -1) + links.length) % links.length;
      links[next].focus();
    });
  }
  let opener;
  function show(name) {
    for (const p of panels) p.hidden = p.id !== name;
    shade.hidden = !name;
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
  function patch(doc,id) {
    const old = byId(id), next = doc.getElementById(id);
    if (!old || !next || old.innerHTML === next.innerHTML) return;
    if (old.contains(document.activeElement) && document.activeElement.matches('input,textarea,select')) return;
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
      const change = ready || before.busy !== after.busy || before.vm !== after.vm;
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
      for (const key of ['probeResult','liveState','traffic','signal','progress','logs','history','routes']) patch(doc,key);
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
  const target=document.querySelector('input[type=file][name=file]');
  if(!target || !e.dataTransfer.types.includes('Files'))return;
  e.preventDefault();
  if(type==='drop'){
    const items=e.dataTransfer.files;
    if(items.length!==1||items[0].size>32*1024*1024){alert('每次限一个 32 MiB 以内的文件');return;}
    target.files=items;
    target.closest('form').requestSubmit();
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
  const input=document.querySelector('input[type=file][name=file]');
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

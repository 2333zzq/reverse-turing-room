export const $ = (sel, node=document) => node.querySelector(sel);
export const $$ = (sel, node=document) => [...node.querySelectorAll(sel)];
export const pad = n => String(n).padStart(2, '0');
export const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({
  '&':'&amp;', '<':'&lt;', '>':'&gt;', '"':'&quot;', "'":'&#39;'
})[c]);
export const len = s => Array.from(String(s ?? '')).filter(ch => !/[\p{P}\s]/u.test(ch)).length;
export const labelTime = iso => new Date(iso).toLocaleString('zh-CN', {hour12:false});
export const names = {astra:'Astra (GPT)', deepseek:'DeepSeek', claude:'Claude', gemini:'Gemini', minimax:'MiniMax', qwen:'通义千问', human:'特别模型'};
export const roles = Object.keys(names);
export const brand = role => role === 'human' ? icon('secret',28) :
  `<img class="model-mark" src="/ui/assets/marks/${role==='astra'?'openai':esc(role)}.svg" alt="">`;
export const options = (values, current) => Object.entries(values).map(([value, name])=>
  `<option value="${esc(value)}" ${String(current) === value?'selected':''}>${esc(name)}</option>`).join('');
export const seat = n => `<span class="number">${pad(n)}</span>`;
export const svg = (body,size=18,cl='') => `<svg aria-hidden="true" width="${size}" height="${size}" class="${cl}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round">${body}</svg>`;
const shapes = {
  eavesdrop:'<path d="M3 16v-4a9 9 0 0 1 18 0v4M3 14a2 2 0 0 1 2-2h2v9H5a2 2 0 0 1-2-2zm18 0a2 2 0 0 0-2-2h-2v9h2a2 2 0 0 0 2-2z"/>',
  eye:'<path d="M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7S2 12 2 12Z"/><circle cx="12" cy="12" r="3"/>',
  fog:'<path d="M3 8V4h4m10 0h4v4m0 8v4h-4M7 20H3v-4M5 12q7-9 14 0-7 9-14 0"/><circle cx="12" cy="12" r="1.8"/>',
  film:'<rect x="3" y="4" width="18" height="16" rx="1"/><path d="m10 9 5 3-5 3ZM6 4v16M18 4v16M3 9h3m-3 6h3m12-6h3m-3 6h3"/>',
  config:'<path d="M3 6h6m4 0h8M3 12h11m4 0h3M3 18h3m4 0h11"/><circle cx="11" cy="6" r="2"/><circle cx="16" cy="12" r="2"/><circle cx="8" cy="18" r="2"/>',
  lock:'<rect x="5" y="10" width="14" height="11" rx="2"/><path d="M8 10V7a4 4 0 0 1 8 0v3m-4 5v2"/>',
  unlock:'<rect x="5" y="10" width="14" height="11" rx="2"/><path d="M8 10V7a4 4 0 0 1 8-1m-4 9v2"/>',
  copy:'<rect x="8" y="8" width="12" height="13" rx="2"/><path d="M16 5V3H4v13h1"/>',
  close:'<path d="m6 6 12 12M6 18 18 6"/>',
  next:'<path d="m9 5 7 7-7 7"/>',prev:'<path d="m15 5-7 7 7 7"/>',
  arrow:'<path d="M3 12h17m-6-6 6 6-6 6"/>',
  back:'<path d="M4 12h17M10 6l-6 6 6 6"/>',
  muted:'<path d="M3 9v6h4l5 4V5L7 9zm13 1 5 5m-5 0 5-5"/>',
  sound:'<path d="M3 9v6h4l5 4V5L7 9zm13-1q4 4 0 8m3-11q7 7 0 14"/>',
  screen:'<path d="M3 9V4h5m8 0h5v5m0 6v5h-5m-8 0H3v-5"/>',
  small:'<path d="M3 9h6V3m6 0v6h6m0 6h-6v6m-6 0v-6H3"/>',
  secret:'<path d="M3 14c1-8 17-8 18 0l-2 4H5Zm1-4 3-6h10l3 6M8 13l2 1m6-1-2 1M9 21h6"/>',
  bot:'<path d="M12 3v4m-2-4h4M3 10h2m14 0h2M3 16h2m14 0h2M9 12v2m6-2v2M8 20v1m8-1v1"/><rect x="5" y="7" width="14" height="12" rx="3"/>',
  help:'<circle cx="12" cy="12" r="9"/><path d="M9 9a3 3 0 1 1 5 2.2c-1 .8-2 1-2 2.5m0 3v.1"/>',
  hash:'<path d="M10 3 6 21M18 3l-4 18M4 9h17M3 15h17"/>',
  check:'<path d="m4 12 5 5L20 6"/>',
  chat:'<path d="M4 4h16a1 1 0 0 1 1 1v11a1 1 0 0 1-1 1H9l-6 4V5Z"/><path d="M7 9h10m-10 4h6"/>',
  users:'<path d="M3 20q1-6 7-6t7 6m-1-6q4 .3 5 6M16 5a3 3 0 1 1 0 6"/><circle cx="10" cy="8" r="3.5"/>',
  pulse:'<path d="M2 12h5l3-8 4 16 3-8h5"/>',
  letter:'<rect x="2" y="5" width="20" height="14" rx="2"/><path d="m3 7 9 6 9-6"/>',
  target:'<circle cx="12" cy="12" r="8"/><circle cx="12" cy="12" r="3"/><path d="M12 2v3m0 14v3M2 12h3m14 0h3"/>',
  save:'<path d="M4 3h12l4 4v14H4Zm3 0v6h9V3m-8 18v-8h8v8"/>',
  download:'<path d="M12 3v12m5-5-5 5-5-5M4 15v5h16v-5"/>',
  play:'<path d="m7 4 13 8-13 8Z" fill="currentColor"/>',
  pause:'<path d="M7 5v14m10-14v14" stroke-width="4"/>',
  shield:'<path d="m12 2 8 4v6q0 6-8 10-8-4-8-10V6Zm-4 10 3 3 5-6"/>',
  chip:'<rect x="5" y="5" width="14" height="14" rx="2"/><path d="M9 2v3m6-3v3M9 19v3m6-3v3M2 9h3m-3 6h3m14-6h3m-3 6h3M9 9h6v6H9Z"/>',
  send:'<path d="m3 4 18 8-18 8 3-8Zm3 8h15"/>',
  exit:'<path d="M11 4H4v16h7M9 12h12m-5-5 5 5-5 5"/>',
  refresh:'<path d="M20 7V3m0 4h-5M4 17v4m0-4h5M20 7A9 9 0 0 0 4 9m0 8a9 9 0 0 0 16-2"/>',
  warning:'<path d="m12 3 10 17H2Zm0 6v5m0 3v.1"/>',
  bolt:'<path d="M14 2 4 14h7l-1 8 10-13h-7Z"/>',
};
export function icon(name, size=18) {return svg(shapes[name]||'',size,'icon')}
export function toast(text, error=false) {
  const n=document.createElement('div');
  n.className='toast'+(error?' error':'');n.textContent=text;
  $('#toasts').append(n);
  setTimeout(()=>n.remove(),error?6000:2600);
}
export function modal(title,body,cls='') {
  const d=$('#modal');
  d.className=cls;
  d.innerHTML=`<div class="modal-top"><h2 id="modal-title">${esc(title)}</h2><button class="iconbtn" data-dismiss aria-label="关闭">${icon('close',22)}</button></div><div class="modal-body">${body}</div>`;
  d.onclick=e=>{if(e.target.closest('[data-dismiss]')||e.target===d)d.close()};
  if(!d.open)d.showModal();
  return d;
}
export async function copy(text) {
  try{await navigator.clipboard.writeText(text);toast('已复制到剪贴板')}
  catch{modal('复制内容',`<textarea readonly rows="6">${esc(text)}</textarea>`);$('#modal textarea').select()}
}

const key=new URLSearchParams(location.hash.slice(1)).get('key');
if(key){sessionStorage.setItem('studio-key',key);history.replaceState(null,'',location.pathname)}
export const keyPresent=!!sessionStorage.getItem('studio-key');
export async function api(path,method='GET',data=null) {
  const headers={};
  if(!path.startsWith('/api/fog/'))headers['X-Studio-Key']=sessionStorage.getItem('studio-key')||'';
  if(data!==null)headers['Content-Type']='application/json';
  const req={headers,method,cache:'no-store',credentials:'same-origin'};
  if(data!==null)req.body=JSON.stringify(data);
  const res=await fetch(path,req).catch(()=>{throw new Error('本地主机连接中断，请检查启动窗口。')});
  if(!res.ok) {
    const value=await res.json().catch(()=>({}));
    const err=new Error(value.message||'请求失败');
    err.code=value.error||'HTTP_'+res.status;throw err;
  }
  return path.includes('/export/')?res.blob():res.json();
}
export function showError(err){
  toast((err.code?err.code+' · ':'')+err.message,true)
}
export async function runButton(button,fn) {
  if(button?.disabled)return;
  if(button)button.disabled=true;
  try{return await fn()}catch(e){showError(e)}
  finally{if(button)button.disabled=false}
}
let ctx;
export const sound={on:false, tone(note=625,time=.095){
  if(!this.on||!ctx)return;
  const o=ctx.createOscillator(),v=ctx.createGain();
  o.type='sine';o.frequency.setValueAtTime(note,ctx.currentTime);
  o.frequency.exponentialRampToValueAtTime(note*.75,ctx.currentTime+time);
  v.gain.setValueAtTime(.035,ctx.currentTime);v.gain.exponentialRampToValueAtTime(.0001,ctx.currentTime+time);
  o.connect(v).connect(ctx.destination);o.start();o.stop(ctx.currentTime+time);
},toggle(){
  ctx=ctx||new AudioContext();ctx.resume();this.on=!this.on;this.tone()
}};
export function autoCount(root) {
  $$('[data-max]',root).forEach(el=>{
    function sync(){
      let used=len(el.value),max=Number(el.dataset.max),n=el.closest('.field').querySelector('.count');
      n.textContent=used+' / '+max;
      n.classList.toggle('warn',used>max);
      el.setCustomValidity(used>max?'超出字数上限':'');
    }
    el.addEventListener('input',sync);sync();
  });
}
export const field = (name,label,limit,hint,rows=2)=>`<label class="field"><span>${label}<em class="count"></em></span>
<textarea rows="${rows}" name="${name}" data-max="${limit}" placeholder="${esc(hint)}" required></textarea></label>`;
export const empty = (title, message, symbol='lock')=>`<div class="empty"><div>${icon(symbol,38)}</div><h2>${esc(title)}</h2><p>${esc(message)}</p></div>`;

export const targetLabel = value=>value===null?'弃票':value+'号';
export function pollTable(ballots,title,counts=null){
  const votes=new Map(ballots.map(row=>[row.seat,row.target]));
  const ids=[1,2,3,4,5,6,7];
  return `<div class="public-votes"><div class="divider">${esc(title)}</div>
    <div class="ballot-table"><span>席位</span>${ids.map(n=>`<b>${n}号</b>`).join('')}
      <span>投给</span>${ids.map(n=>votes.has(n)?`<strong class="${votes.get(n)===null?'passed':''}">${targetLabel(votes.get(n))}</strong>`:'<span title="台上无投票权">—</span>').join('')}
      ${counts?`<span>得票</span>${ids.map(n=>`<b class="${counts[n]&&counts[n]===Math.max(...Object.values(counts))?'warn':''}">${counts[n]}</b>`).join('')}`:''}
    </div></div>`;
}
export function intercepted(wire){
  if(!wire.conversations.length)return `<p class="wire-empty">${esc(wire.text)}</p>`;
  return wire.conversations.map(room=>`<div class="wire-room">
    <div class="divider">${room.seats.join(' 号　／　')} 号</div>
    ${room.messages.map(m=>`<div class="wire-line ${m.seat===wire.target?'targeted':''}"><b>${m.seat}号</b><p>${esc(m.text)}</p></div>`).join('')}
  </div>`).join('');
}

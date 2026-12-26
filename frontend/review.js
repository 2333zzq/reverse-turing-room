import {$,$$,api,brand,copy,empty,esc,icon,intercepted,labelTime,modal,options,pad,pollTable,runButton,seat,showError,targetLabel,toast} from './shared.js';

const tagName={wire:'窃听抓包',pk:'平票 PK',human:'点名人类',near:'险些出局',hunt:'刺杀推进 / 达成',alarm:'缓存告警',sector:'坏扇区破壁',guardian:'盲猜名场面'};
const eventSet={all:'全部事件',public:'公开发言',private:'私聊 / 窃听',pk:'平票 PK',letter:'匿名黑函',vote:'投票与裁决',sys:'系统注入',reasoning:'后台思考'};
const categories={public:['opening','final','pk_speech'],pk:['pk','pk_speech','pk_vote'],private:['channel','chat','eavesdrop','shadow','busy'],letter:['letter'],vote:['elimination','vote','pk','pk_speech','pk_vote','guess','end'],sys:['alarm','cache','sector','awakening','wipe','rollback','round','brief','commitment']};
const winner=side=>side==='hunter'?'AI 猎人':'人类';
function detail(e){
  switch(e.kind){
    case 'vote':
    case 'pk_vote':return e.target===null?'弃票':`投给 ${targetLabel(e.target)}`;
    case 'pk':return e.order.length?`${e.candidates.join('、')} 号最高票并列 · ${e.voters.length} 席陪审`:'全席同票或全员弃票 · 直接全员重投';
    case 'elimination':return e.eliminated===null
      ?'无人出局 · '+(e.round===3?'人类撑满三轮':'强制格式化重启')
      :`${e.eliminated}号被投出 · ${e.via==='vote'?'初投':'PK'} ${e.counts[e.eliminated]} 票`;
    case 'guess':return `秘密指认 ${e.target}号，${e.correct?'解锁「精准认主」':'没有认出人类'}`;
    case 'shadow':return e.action==='letter'?'提交黑函 · '+e.text:(e.action==='chat'?'邀约私聊':'选择窃听')+' → '+e.target+'号';
    case 'eavesdrop':return e.text||`窃听 ${e.target}号 · 共 ${e.conversations.length} 场，${e.conversations.length*6} 句`;
    case 'chat':return `→ ${e.target}号　${e.line}/6　${e.text}`;
    case 'channel':return `接通 ${e.target}号 · 第 ${e.room} 场${e.mutual?' · 互邀合并':''}`;
    case 'end':return winner(e.winner)+'阵营获胜';
    default:return e.text||e.label;
  }
}
async function localHash(original){
  if(!crypto.subtle)throw new Error('当前地址不支持 Web Crypto，请通过 127.0.0.1 访问。');
  const hash=await crypto.subtle.digest('SHA-256',new TextEncoder().encode(original));
  return Array.from(new Uint8Array(hash)).map(i=>i.toString(16).padStart(2,'0')).join('');
}
async function verifyBox(rec){
  const d=modal('SHA-256 · 防剧本验算',`<div class="hash-form">
    <label class="field"><span>开局公示值　·　可粘贴你保存的承诺</span><input type="text" class="mono" id="source-hash" value="${esc(rec.sha256)}"></label>
    <label class="field"><span>承诺原文　·　UTF-8，无末尾换行</span><textarea class="mono" id="source-text" rows="10"></textarea></label>
    <div class="hash-result"><span id="badge"></span><code id="computed"></code></div>
    <div id="audit-result" class="audit-result">正在独立复核录像中的投票与结算…</div>
    <div class="flex"><button class="btn primary" id="verify-local">${icon('shield')}本地验算</button>
    <button class="btn" id="copy-original">${icon('copy')}复制原文</button>
    <button class="btn" id="restore">恢复原文</button></div>
    <p class="muted">浏览器使用 Web Crypto 对原文字节独立计算。录像复核另按初投与 PK 实际选票重算。修改此处文本不会改变录像。</p>
    </div>`,'wide');
  const text=$('#source-text',d),hash=$('#source-hash',d);
  text.value=rec.original;
  let series=0;
  async function verify(){
    const ticket=++series;
    const computed=await localHash(text.value);
    if(ticket!==series)return;
    const valid=computed===hash.value.trim().toLowerCase();
    $('#badge',d).innerHTML=valid?`<span class="pill green">${icon('check',16)} Web Crypto 验算通过</span>`:`<span class="pill red">${icon('warning',16)} 哈希不一致</span>`;
    $('#computed',d).textContent=computed;
  }
  text.oninput=hash.oninput=()=>verify().catch(showError);
  $('#restore',d).onclick=()=>{hash.value=rec.sha256;text.value=rec.original;verify().catch(showError)};
  $('#copy-original',d).onclick=()=>copy(text.value);
  $('#verify-local',d).onclick=()=>verify().catch(showError);
  await verify();
  const checked=await api('/api/replays/'+rec.id+'/verify');
  const slot=$('#audit-result',d);
  if(!slot)return;
  slot.classList.add(checked.valid?'ok':'warn');
  slot.textContent=checked.valid?'录像重算通过　·　'+checked.decisions.map(v=>'第 '+v.round+' 轮 '+(v.eliminated===null?'无人出局':v.eliminated+' 号出局')).join('　/　')+'　·　阵营与七席胜负相符':'录像重算失败　·　'+checked.error;
}
async function download(rec,ext){
  const blob=await api(`/api/replays/${rec.id}/export/${ext}`);
  const a=document.createElement('a');
  a.href=URL.createObjectURL(blob);a.download=`格式化轮回_${rec.id.slice(0,8)}_${ext==='md'?'剪辑分镜':'完整录像'}.${ext}`;
  a.click();setTimeout(()=>URL.revokeObjectURL(a.href),30000);
  toast(ext==='md'?'已导出 Markdown 分镜':'已导出 JSON 录像');
}

export async function initReview(root,requested,hooks){
  const history=await api('/api/replays');
  if(!history.items.length&&!requested){
    const sample=history.examples?.find(g=>g.number===4) || history.examples?.[0];
    root.innerHTML=`<section class="studio-page"><div class="studio-title"><div><div class="kicker">POST-PRODUCTION　 /　02</div><h1>复盘剪辑台</h1></div></div>
      <div class="panel no-records">${empty('还没有本机录像','结束一局审讯，或使用随附的离线彩排示例熟悉时间轴。','film')}
      <div class="flex">${sample?`<button class="btn primary" id="example">${icon('play')} 打开 ${sample.rounds} 轮彩排示例</button>`:''}
      <button class="btn" id="first-rehearsal">${icon('bot')}前往彩排中心</button></div></div></section>`;
    $('#first-rehearsal').onclick=()=>hooks.go('studio','rehearse').catch(showError);
    if(sample)$('#example').onclick=()=>hooks.go('review',sample.id).catch(showError);
    return ()=>{}
  }
  const id=requested||history.items[0].id;
  const rec=await api('/api/replays/'+id),r=rec.result,players=Object.fromEntries(r.players.map(p=>[p.seat,p]));
  const source=JSON.parse(rec.original);
  hooks.limits?.(source);
  const choices=Object.fromEntries(history.items.map(h=>[h.id,`${h.rehearsal?'彩排':'实录'} · ${labelTime(h.started_at)} · ${h.id.slice(0,5)} · ${h.rounds} 轮`]));
  const sample=(history.examples||[]).find(g=>g.id===id);
  for(const h of history.examples||[])choices[h.id]=`随附示例 ${pad(h.number)} · 离线彩排 · ${h.rounds} 轮`;
  if(!(id in choices))choices[id]=labelTime(rec.started_at);
  const verdict=player=>{
    if(player.role==='astra')return `全知规则 · 被投 ${player.times_out} 次`;
    if(player.role==='claude')return r.assassinated?'刺杀达成':'刺杀未完成';
    if(player.role==='gemini')return (r.precise?'精准认主 · ':'')+`被投 ${r.gemini_out} 次`;
    if(player.role==='human')return '掩护名 · '+source.human_cover;
    if(player.role==='deepseek')return '缓存 · '+source.deepseek_cache_limit+' 字';
    return `被投 ${player.times_out} 次`;
  };
  const counts=Object.fromEntries(Object.keys(rec.tags).map(t=>[t,rec.events.filter(e=>e.tags.includes(t)).length]));
  root.innerHTML=`<section class="studio-page review-page">
    <div class="studio-title"><div><div class="kicker">POST-PRODUCTION　 /　02</div><h1>复盘剪辑台</h1></div>
      <div class="flex exports">
        <select id="record-select" aria-label="选择历史对局">${options(choices,id)}</select>
        <button id="export-md" class="btn primary">${icon('download')} 分镜剧本 .md</button><button id="export-json" class="btn">${icon('download')} 录像 .json</button>
      </div>
    </div>
    <section class="panel reveal">
      <div class="reveal-title"><div class="flex"><span class="pill ${rec.rehearsal?'amber':'red'}">${sample?'示例 '+pad(sample.number):rec.rehearsal?'彩排':'实录'} · ${r.rounds} 轮</span>
        <h2>${winner(r.winner)}阵营获胜</h2>${r.rollback_used?'<span class="pill amber">已触发回滚</span>':''}</div>
        <button id="hash-check" class="btn small ghost">${icon('shield')} <span>SHA-256 原文与验算</span>${icon('next',14)}</button>
      </div>
      <div class="identities">${r.players.map(p=>`<button class="identity ${p.side==='human'?'ally':''}" data-identity="${p.seat}" title="点击筛选 ${p.seat}号事件">
        <div><span class="identity-id">${pad(p.seat)}</span><span class="pill ${p.won?'green':''}">${p.won?'胜':'负'}</span></div>
        <strong>${brand(p.role)} ${esc(p.name)}</strong>
        <span class="side">${p.side==='human'?'人类阵营':'AI 猎人'}</span><small>${esc(verdict(p))}</small>
      </button>`).join('')}</div>
      <p class="disclaimer">${icon('help',14)} ${esc(rec.disclaimer)}</p>
    </section>
    ${rec.presentation?credits(rec.presentation):''}
    <div class="filter-tags"><button class="tag selected" data-tag="">全部 <b>${rec.events.length}</b></button>
      ${Object.entries(rec.tags).map(([key,v])=>`<button class="tag" data-tag="${key}">${esc(v)}<b>${counts[key]}</b></button>`).join('')}
      <button class="tag" data-tag="flag">疑似自爆 / 工程腔 <b>${rec.events.filter(e=>e.flags.length).length}</b></button></div>
    <div class="edit-grid">
      <section class="panel timeline"><div class="panel-head"><h2>${icon('film')}事件时间轴</h2>
        <select id="round-filter" aria-label="轮次">${options({all:'全部轮次',...Object.fromEntries(Array.from({length:r.rounds},(_,i)=>[i+1,'第 '+(i+1)+' 轮']))},'all')}</select>
        <select id="kind-filter" aria-label="类型">${options(eventSet,'all')}</select>
        <select id="seat-filter" aria-label="席位">${options({all:'全部席位',...Object.fromEntries(r.players.map(p=>[p.seat,p.seat+'号']))},'all')}</select>
      </div><div id="events"></div></section>
      <section class="panel inspector">
        <div class="panel-head"><h2>${icon('eye')}全知视角</h2>
          <form id="locate"><span>#</span><input type="number" min="1" max="${rec.events.length}" aria-label="素材事件编号" placeholder="编号" required><button class="textlink">定位</button></form>
          <span class="mini" id="current-pos"></span></div>
        <div class="transport"><button class="iconbtn" id="prev" title="上一条">${icon('prev')}</button><button class="iconbtn" id="play" title="播放或暂停">${icon('play')}</button><button class="iconbtn" id="next" title="下一条">${icon('next')}</button>
        <input type="range" id="seek" value="0" min="0" max="0" aria-label="回放进度"><select id="speed" aria-label="回放速度"><option value="4500">1×</option><option value="2250">2×</option><option value="1125">4×</option></select></div>
        <div id="event-detail"></div>
      </section>
    </div>
  </section>`;
  const digest=await localHash(rec.original).catch(()=>null);
  if(!$('#hash-check'))return ()=>{};
  $('#hash-check span').textContent=digest===rec.sha256?'SHA-256 验算通过 · 查看原文':digest?'验算失败 · 查看原文':'查看原文与验算';
  $('#hash-check').classList.add(digest===rec.sha256?'ok':'warn');
  $('#hash-check').onclick=()=>verifyBox(rec).catch(showError);
  for(const k of ['md','json'])$('#export-'+k).onclick=e=>runButton(e.currentTarget,()=>download(rec,k));
  $('#record-select').onchange=e=>hooks.go('review',e.target.value).catch(showError);
  let tag='',at=0,filtered=[],timer;
  function stop(){clearInterval(timer);timer=null;if($('#play'))$('#play').innerHTML=icon('play')}
  const ending=rec.presentation?bindCredits(rec.presentation,stop):null;
  function eventText(e){
    const person=players[e.seat];
    const actor=person?`${person.seat}号 / ${esc(person.name)}`:'系统';
    const partner=players[e.target];
    const polls=rec.events.filter(v=>v.round===e.round);
    const summary=polls.find(v=>v.kind==='elimination');
    const pk=polls.find(v=>v.kind==='pk');
    const table=kind=>pollTable(polls.filter(v=>v.kind===kind),kind==='vote'?'初投票型 · 弃票 '+(pk?.tally||summary).abstentions+' 席':'PK 票型 · 禁止弃票',kind==='vote'?(pk?.tally||summary).counts:summary.counts);
    const modelNotes=e.reasoning!==undefined;
    return `<div class="event-meta"><span class="kicker">#${String(e.index).padStart(3,'0')} / R${pad(e.round)} · P${pad(e.phase)}</span>
      <span>${esc(e.at.slice(11,23))} UTC</span></div>
    <h2>${esc(e.label)}　<span>${actor}</span></h2>
    ${partner?`<p class="muted event-peer">关联　${partner.seat}号　${esc(partner.name)}</p>`:''}
    <p class="event-quote">${esc(detail(e))}</p>
    ${e.kind==='eavesdrop'&&e.conversations.length?intercepted(e):''}
    ${e.kind==='sector'?`<p class="muted event-peer">归因依据　${e.basis==='accusation'?'决定性投票中投给受害者且最早点名指控':'无人提前指控，取决定性投票中最早投给受害者的人'}</p>`:''}
    ${e.evidence?`<div class="flex source-links">${Object.entries(e.evidence).map(([k,n])=>`<button class="btn small" data-source="${esc(n)}">${icon('back',14)}${esc(({cache:'上轮缓存',speech:'首次指控',vote:'决定性选票'})[k])} #${String(Number(n)).padStart(3,'0')}</button>`).join('')}</div>`:''}
    ${e.order?.length?`<p class="event-peer">发言顺序　${e.order.join(' → ')}</p>`:''}
    ${['vote','pk','elimination'].includes(e.kind)?table('vote'):''}
    ${e.kind==='pk_vote'||(e.kind==='elimination'&&pk)?table('pk_vote'):''}
    ${e.kind==='chat'?`<details class="source-fold"><summary>查看完整三来回 · 第 ${e.room} 场</summary>
      ${rec.events.filter(m=>m.round===e.round&&m.kind==='chat'&&m.room===e.room).map(m=>`<p>${m.seat}号 · ${esc(m.text)}</p>`).join('')}</details>`:''}
    ${modelNotes||e.strategy?`<details class="source-fold"><summary>${modelNotes?'完整后台思考 · 接口返回原文':'本地模拟策略 · 非模型思考'}</summary><pre>${esc(modelNotes?(typeof e.reasoning==='string'?e.reasoning:JSON.stringify(e.reasoning,null,2)):e.strategy)}</pre></details>`:
      person&&['opening','final','vote','pk_speech','pk_vote','chat','guess','cache','shadow'].includes(e.kind)?'<small class="no-reasoning">本次提交未附带供应商思考字段</small>':''}
    ${e.flags.length?`<div class="warning">人工核查 · ${esc(e.flags.join(' / '))}</div>`:''}
    ${e.tags.map(t=>`<div class="shot-note"><b>${esc(rec.tags[t])}</b><p>${esc(rec.shots[t])}</p></div>`).join('')}
    ${person?`<p class="mini driver-type">DRIVER　/　${esc(person.mode)}</p>`:''}`;
  }
  function focus(k,scroll=true){
    at=Math.max(0,Math.min(filtered.length-1,k));
    const e=filtered[at];
    $('#seek').value=at;$('#current-pos').textContent=`${e?at+1:0} / ${filtered.length}`;
    $('#prev').disabled=!e||at===0;$('#next').disabled=!e||at===filtered.length-1;
    $('#play').disabled=filtered.length<2;
    $('#event-detail').innerHTML=e?eventText(e):empty('没有匹配事件','可清除高光或席位筛选。','film');
    $('#event-detail').scrollTop=0;
    $('.event-row.chosen')?.classList.remove('chosen');
    const row=$('[data-event="'+at+'"]');
    row?.classList.add('chosen');
    if(scroll&&row){
      const viewport=$('#events');
      if(row.offsetTop<viewport.scrollTop||row.offsetTop+row.offsetHeight>viewport.scrollTop+viewport.clientHeight)
        viewport.scrollTop=Math.max(0,row.offsetTop-viewport.clientHeight*.25);
    }
  }
  function draw(){
    stop();
    const round=$('#round-filter').value,kind=$('#kind-filter').value,who=$('#seat-filter').value;
    filtered=rec.events.filter(e=>
      (round==='all'||e.round===Number(round)) &&
      (who==='all'||e.seat===Number(who)) &&
      (kind==='all'||(kind==='reasoning'?e.reasoning!==undefined:categories[kind].includes(e.kind))) &&
      (!tag||(tag==='flag'?e.flags.length:e.tags.includes(tag))));
    $$('[data-tag]').forEach(el=>el.classList.toggle('selected',el.dataset.tag===tag));
    $$('[data-identity]').forEach(el=>el.classList.toggle('chosen',el.dataset.identity===who));
    $('#events').innerHTML=filtered.map((e,i)=>`<button class="event-row" data-event="${i}">
      <span class="event-num">#${String(e.index).padStart(3,'0')}<small>R${pad(e.round)}</small></span>
      ${e.seat?seat(e.seat):`<span class="number system">${icon('chip',18)}</span>`}
      <span class="event-text"><b>${esc(e.label)}　${e.seat?esc(players[e.seat].name):'系统'} ${e.flags.length?'⚠':''}</b><span>${esc(detail(e))}</span></span>
      <span class="event-flags">${e.tags.map(t=>`<i title="${esc(tagName[t])}">${rec.tags[t].split(' ')[0]}</i>`).join('')}</span></button>`).join('')
      ||empty('未命中高光','本局可能没有触发这一情节。','target');
    $('#events').scrollTop=0;
    $('#seek').max=Math.max(0,filtered.length-1);focus(0,false);
  }
  function play(){
    if(timer){stop();return}
    if(filtered.length<2)return;
    if(at===filtered.length-1)focus(0);
    $('#play').innerHTML=icon('pause');
    timer=setInterval(()=>{
      if(at<filtered.length-1){focus(at+1);return}
      stop();
      if(filtered.length===rec.events.length)ending?.reveal();
    },Number($('#speed').value));
  }
  $('#events').onclick=e=>{const row=e.target.closest('[data-event]');if(row){stop();focus(Number(row.dataset.event),false)}};
  function locate(index){
    if(!rec.events.some(e=>e.index===index))return;
    tag='';$$('#round-filter,#kind-filter,#seat-filter').forEach(el=>el.value='all');
    draw();focus(filtered.findIndex(e=>e.index===index));
  }
  $('#locate').onsubmit=e=>{e.preventDefault();locate(Number($('#locate input').value))};
  $('#event-detail').onclick=e=>{const source=e.target.closest('[data-source]');if(source)locate(Number(source.dataset.source))};
  $('#seek').oninput=e=>{stop();focus(Number(e.target.value))};
  $('#prev').onclick=()=>{stop();focus(at-1)};$('#next').onclick=()=>{stop();focus(at+1)};
  $('#play').onclick=play;
  $('#speed').onchange=()=>{if(timer){stop();play()}};
  for(const el of $$('#round-filter,#kind-filter,#seat-filter'))el.onchange=draw;
  $$('[data-tag]').forEach(el=>el.onclick=()=>{
    tag=tag===el.dataset.tag?'':el.dataset.tag;
    if(!el.dataset.tag)$$('#round-filter,#kind-filter,#seat-filter').forEach(e=>e.value='all');
    draw()
  });
  $$('[data-identity]').forEach(el=>el.onclick=()=>{
    const sel=$('#seat-filter');sel.value=sel.value===el.dataset.identity?'all':el.dataset.identity;draw()
  });
  draw();
  return ()=>{stop();ending?.clean()};
}

function credits(show){
  return `<section id="credits" class="panel">
    <div class="panel-head"><h2>${icon('film')}${esc(show.heading)}</h2>
      <button class="btn small" id="credits-play">${icon('play',15)} 播放</button>
    </div>
    <div class="credits-stat">${esc(show.stat)}</div>
    <div class="credits-cards">${show.cards.map((item,i)=>`<article style="--i:${i}">
      <header>${pad(item.seat)} <span>#${item.index}</span></header>
      <p>${esc(item.text)}</p><footer>${esc(item.postscript)}</footer>
    </article>`).join('')}</div>
  </section>`;
}

function bindCredits(show,stopTimeline){
  let timer,screen,scheduled;
  const start=$('#credits-play');
  function cancel(){
    clearTimeout(scheduled);
    document.removeEventListener('pointerdown',cancel,true);
    document.removeEventListener('keydown',cancel,true);
    document.removeEventListener('visibilitychange',cancel);
    document.removeEventListener('wheel',cancel,true);
  }
  function reveal(){
    if(document.hidden||$('dialog[open]')||!start.isConnected)return;
    const reduced=matchMedia('(prefers-reduced-motion: reduce)').matches;
    $('#credits').scrollIntoView({behavior:reduced?'instant':'smooth',block:'center'});
    if(reduced)return;
    cancel();
    document.addEventListener('pointerdown',cancel,true);
    document.addEventListener('keydown',cancel,true);
    document.addEventListener('visibilitychange',cancel);
    document.addEventListener('wheel',cancel,true);
    scheduled=setTimeout(()=>{
      cancel();
      if(!document.hidden&&start.isConnected&&!$('dialog[open]'))start.click();
    },show.hold_ms*3);
  }
  function clean(){
    cancel();
    clearTimeout(timer);
    screen?.remove();
    screen=null;
  }
  start.onclick=()=>{
    clean();
    stopTimeline();
    let line=0,paused=false;
    screen=document.createElement('dialog');
    screen.className='credits-player';
    screen.setAttribute('aria-label',show.heading);
    screen.innerHTML=`<div class="credits-stage">
      <div class="mini">${esc(show.credit)}</div>
      <p aria-live="polite"></p>
      <div class="credits-progress">${show.sequence.map((_,i)=>`<i data-step="${i}"></i>`).join('')}</div>
      <div class="flex"><button class="iconbtn" data-action="prev" aria-label="上一句">${icon('prev')}</button>
        <button class="iconbtn" data-action="play" aria-label="播放或暂停"></button>
        <button class="iconbtn" data-action="next" aria-label="下一句">${icon('next')}</button>
      </div>
      <button class="iconbtn close-show" aria-label="退出播放">${icon('close')}</button>
    </div>`;
    const play=$('[data-action=play]',screen),next=$('[data-action=next]',screen),prev=$('[data-action=prev]',screen);
    function draw(){
      clearTimeout(timer);
      const end=line===show.sequence.length-1;
      if(end)paused=true;
      const text=$('p',screen);
      text.textContent=show.sequence[line].fragment;
      if(!matchMedia('(prefers-reduced-motion: reduce)').matches)text.animate([{opacity:0},{opacity:1}],{duration:600,easing:'ease-out'});
      $$('[data-step]',screen).forEach((el,i)=>el.classList.toggle('played',i<=line));
      prev.disabled=line===0;next.disabled=end;
      play.innerHTML=icon(end?'refresh':paused?'play':'pause');
      if(!paused)timer=setTimeout(()=>{line++;draw()},show.hold_ms);
    }
    next.onclick=()=>{line++;draw()};
    prev.onclick=()=>{line--;draw()};
    play.onclick=()=>{if(line===show.sequence.length-1)line=0;paused=!paused;draw()};
    $('.close-show',screen).onclick=()=>screen.close();
    screen.onclose=clean;
    screen.onkeydown=e=>{
      if(e.key==='ArrowRight')next.click();
      if(e.key==='ArrowLeft')prev.click();
    };
    document.body.appendChild(screen);screen.showModal();draw();
  };
  return {clean,reveal};
}

import {$,$$,api,autoCount,copy,esc,field,icon,intercepted,keyPresent,modal,pad,pollTable,runButton,seat,showError,sound,targetLabel} from './shared.js';

const stages=['开场公聊','心理暗战','终极公聊','投票裁决'];
const modes={chat:'加密私聊',eavesdrop:'信道窃听',letter:'匿名黑函'};
function hints(limits){
  return {
    chat:`最多三来回，每句最多 ${limits.chat_char_limit} 字（不含标点）；第 2 句起可随时「拒绝回答并挂断」。`,
    eavesdrop:'私聊全部结束后，随机截获目标与其他席位的 1 组对话。双方都不会收到提醒。',
    letter:`最多 ${limits.letter_char_limit} 字，公屏将在终极公聊前打乱并匿名亮牌。`
  };
}
const ringSeats=[1,2,3,4,5,6,7];
const speakerWaves=`<span class="waves">${[2,4,1,3,5,2,4].map((n,i)=>`<i style="--a:${n};--d:${i}"></i>`).join('')}</span>`;
function orbit(g){
  const b=g.rounds.at(-1);
  const said=(b.pk_candidates.length?b.pk_speech:g.phase>=3?b.final:b.opening).map(s=>s.seat);
  const target=b.result?.eliminated;
  return `<div class="orbit">
    <svg viewBox="0 0 400 400" class="network" aria-hidden="true">
      <defs><radialGradient id="core"><stop offset=".12" stop-color="#c42520" stop-opacity=".2"/><stop offset=".55" stop-color="#d62318" stop-opacity=".08"/><stop offset="1" stop-color="#0c0e13" stop-opacity="0"/></radialGradient></defs>
      <circle cx="200" cy="200" r="198" fill="url(#core)" stroke="#ffffff0a"/>
      <g fill="none" stroke="#414751" stroke-width="1">
        <circle cx="200" cy="200" r="153"/><circle cx="200" cy="200" r="144" stroke-dasharray="1 6"/>
        <circle cx="200" cy="200" r="107" stroke-dasharray="3 6" stroke="#723533"/>
        ${ringSeats.map((_,i)=>`<line x1="200" y1="136" x2="200" y2="50" stroke-dasharray="4 6" transform="rotate(${i*360/7} 200 200)"/>`).join('')}
      </g>
      <g class="dial" fill="none"><circle cx="200" cy="200" r="92" stroke="#853b39" stroke-width="5" stroke-dasharray="1.2 6"/>
      <circle cx="200" cy="200" r="82" stroke="#ff574b" stroke-dasharray="41 42 15 160"/>
      <circle cx="200" cy="200" r="77" stroke="#772e2e" stroke-dasharray="44 45 153 39"/></g>
      <circle cx="200" cy="200" r="65" fill="#190f12" stroke="#743132"/>
      <circle cx="200" cy="200" r="58" stroke="#ff5f5680" fill="none" stroke-dasharray="1 3"/>
    </svg>
    <div class="orbit-core"><img src="/ui/assets/iris.svg" alt=""><small>${g.ended?'END':g.speaker?'ON AIR':'ONLINE'}</small></div>
    ${ringSeats.map((n,i)=>{
      const a=i*Math.PI*2/7,me=g.seat===n,active=g.speaker===n,gone=target===n;
      return `<button class="orb ${b.pk_candidates.includes(n)?'candidate':''} ${me?'mine':''} ${active?'speaking':''} ${gone?'out':''} ${said.includes(n)?'said':''}" data-orb="${n}" style="left:${50+38.25*Math.sin(a)}%;top:${50-38.25*Math.cos(a)}%" title="查看 ${n}号 公开发言">
        <b>${pad(n)}</b><span>${gone?'出局':active?speakerWaves:b.pk_candidates.includes(n)&&b.pk_order.length?'台上':me?'我':said.includes(n)?'已发言':'在线'}</span>
      </button>`;
    }).join('')}
  </div>`;
}

function transcript(b,g){
  const current=b.round===g.round;
  const lines = (list,offset,isPK=false)=>list.map((v,i)=>`<article class="speech ${v.seat===g.seat?'my-speech':''}">
      ${seat(v.seat)}<div><header><strong>${v.seat}号</strong>${v.seat===g.seat?'<span class="ok">我</span>':''}<small>${isPK?`PK ${pad(i+1)} / ${pad(b.pk_order.length)}`:`${pad(offset+i+1)} / 14`}</small></header><p>${esc(v.text)}</p></div></article>`).join('');
  return `${b.notices.map(t=>`<div class="alert">${icon('warning',19)} ${esc(t)}</div>`).join('')}
    <details class="rules-brief"><summary>${icon('shield',16)} 系统广播　<span>1 名人类 / 1 名背叛者 AI</span></summary><p>${esc(g.intro)}</p></details>
    ${lines(b.opening,0)}
    ${current&&g.phase===2?'<div class="divider">心理暗战 · 公屏静默</div>':''}
    ${b.final_order.length?`<button class="letter-roll" id="letters" ${b.letters.length?'':'disabled'}>${icon('letter')} 匿名黑函 <span>${b.letters.length} 封</span> ${icon('next',15)}</button>
      ${b.letters.map(l=>`<div class="letter"><span>【匿名者】</span>${esc(l.text)}</div>`).join('')}
      <div class="divider">终极公聊</div>`:''}
    ${lines(b.final,7)}
    ${b.ballots.length?pollTable(b.ballots,'初投公开 · 弃票 '+b.initial_tally.abstentions+' 席',b.initial_tally.counts):current&&g.phase===4?'<div class="divider">正在收齐七份选票</div>':''}
    ${b.pk_candidates.length?`<div class="pk-title">⚔️ 平票 PK　${b.pk_order.length?'拉票顺序　'+b.pk_order.join(' → '):'全员强制重投'}</div>`:''}
    ${lines(b.pk_speech,0,true)}
    ${current&&g.speaker?`<div class="speaking-now">${speakerWaves} ${g.speaker}号${g.speaker===g.seat?'（我）':''} 正在发言</div>`:''}
    ${b.pk_ballots.length?pollTable(b.pk_ballots,'PK 票型 · '+(b.pk_order.length?'陪审团 '+b.pk_voters.length+' 席':'全席重投'),b.result.counts):''}
    ${b.result?voteResult(b):''}`;
}

function voteResult(b){
  const r=b.result;
  const line=r.eliminated===null
    ?'无人出局 · '+(b.round===3?'人类撑满三轮':'强制格式化重启')
    :`${r.eliminated}号被投出 · ${r.via==='pk_vote'?'PK':'初投'} ${r.counts[r.eliminated]} 票`;
  return `<div class="outcome">${line}</div>`;
}

function selection(g,label,{exclude=[],allowed=ringSeats,abstain=false}={}){
  return `<fieldset class="choose"><legend>${label}</legend><div>${allowed.filter(n=>n!==g.seat).map(n=>
    `<label><input name="target" type="radio" value="${n}" required ${exclude.includes(n)?'disabled':''}><span>${n}号</span></label>`).join('')}
    ${abstain?'<label class="abstain"><input name="target" type="radio" value="null" required><span>弃票</span></label>':''}</div></fieldset>`;
}

function pkAlert(g){
  const b=g.rounds.at(-1);
  if(!['pk_speech','pk_vote'].includes(g.stage))return '';
  const role=b.pk_candidates.includes(g.seat)?'台上候选':'台下陪审团';
  return `<div class="pk-alert" role="status">
    <strong>⚔️ 平票 PK</strong><span>${b.pk_order.length?role:'全席重投'}</span>
    <p>${b.pk_order.length?`台上　${b.pk_candidates.join('、')} 号　 ·　${b.pk_voters.length} 席陪审`:'七席同票或全员弃票，直接重投。'}</p>
  </div>`;
}

function messages(list){
  return list.map(m=>`<div class="whisper ${m.seat===m.peer?'':'sent'}">
    <small>${m.seat===m.peer?m.peer+'号':'我'} · ${m.line} / 6</small><p>${esc(m.text)}</p></div>`).join('')
}

function controls(g){
  const t=g.turn,p=g.private,b=g.rounds.at(-1),limits=g.limits;
  if(g.ended&&!keyPresent)return `<div class="waiting ended">${icon('unlock',42)}<h2>本局已结束</h2><p>请从主机的控制链接打开复盘剪辑台。</p></div>`;
  if(g.ended)return `<div class="waiting ended">${icon('unlock',42)}<h2>本局已结束</h2><p>全部身份与录像已解锁</p>
    <button class="btn primary full" data-review>${icon('film')} 进入复盘剪辑台 ${icon('arrow')}</button>
    <button class="btn ghost full" data-lobby>返回大厅</button>${g.archive_error?'<p class="warn">录像写入失败，请在关闭主机前导出 JSON。</p>':''}</div>`;
  if(!t){
    const chat=p.chats.at(-1);
    if(g.phase===2&&chat&&chat.line<6&&!chat.declined)return `<div class="whispering"><div class="channel-info">${icon('lock')} 与 ${chat.peer}号私聊　${chat.line}/6</div><div class="whispers">${messages(p.chats.filter(m=>m.room===chat.room))}</div><p class="speaking-now">${speakerWaves} 等待对方回复</p></div>`;
    return `<div class="waiting">
      <div class="scanner">${icon(g.phase===2?'lock':g.phase===4?'target':'pulse',35)}</div>
      <h3>${g.speaker?`${g.speaker}号正在发言`:g.phase===2?'暗战进行中':g.stage==='settling'?'系统正在结算':'正在等待选票'}</h3>
      <p>${g.standin?'本席由 AI 代打，当前为观战模式。':g.phase===2?'若收到私聊邀请，频道将自动接通。':g.stage==='pk_speech'?'候选席依次拉票，台下稍后投票。':g.stage==='pk_vote'?(b.pk_voters.includes(g.seat)?'PK 票收齐后统一公开。':'你在台上，本次仅由陪审团投票。'):g.phase===4?'票齐后一次性公开完整票型。':'留意公屏发言，轮到你时操作区会自动开启。'}</p>
      <small class="muted" id="wait-clock"></small>
      ${g.phase===2&&p.action?`<span class="pill">已选 · ${modes[p.action.action]}</span>`:''}
      ${p.vote?`<span class="pill">初投 · ${targetLabel(p.vote.target)}${p.pk_vote?`　PK · ${targetLabel(p.pk_vote.target)}`:''}</span>`:''}
    </div>`
  }
  let fields='',title='',submit='确认提交';
  if(t.kind==='opening'){
    title='开场公聊';submit='提交开场发言';
    fields=field('text','公开发言（不含标点）',limits.opening_char_limit,'回应本轮拷问，提出你的判断…',6)
      +`<p class="tip">${icon('shield',15)}<span>表达完全自由，可隐匿也可明牌反装。字数不计标点与空格，机械考题将被拦截。</span></p>`;
  }else if(t.kind==='final'){
    title='终极公聊';submit='发送终极发言';
    fields=field('text','投票前发言',limits.final_char_limit,'投票前，还有什么想让大家听见？',7);
  }else if(t.kind==='pk_speech'){
    title='台上绝命拉票';submit='公开拉票';
    fields=field('text','候选席发言',limits.final_char_limit,'说服台下的陪审团…',7)
      +`<p class="tip">由台下 ${b.pk_voters.length} 席裁决。你没有本次 PK 的投票权。</p>`;
  }else if(t.kind==='shadow'){
    title='选择暗战行动';submit='锁定行动';
    fields=`${t.retry?'<div class="warning">目标频道占线，请更换目标或行动。</div>':''}
      <div class="action-modes">${Object.entries(modes).map(([k,v],i)=>`<label><input type="radio" name="action" value="${k}" ${i?'':'checked'}><span>${icon(k,21)}${v}</span></label>`).join('')}</div>
      <p id="action-hint" class="tip"></p><div id="choice"></div>`;
  }else if(t.kind==='chat'){
    title=`与 ${t.peer}号私聊`;submit='加密发送';
    const all=p.chats.filter(m=>m.peer===t.peer);
    const clockBadge=t.deadline?`<b id="timer">${Math.max(0,Math.ceil(t.deadline-Date.now()/1000))} s</b>`:'<b class="muted">不限时</b>';
    fields=`<div class="channel-info">${icon('lock')} 第 ${Math.ceil(t.line/2)} / 3 来回　·　第 ${t.line} / 6 句 ${clockBadge}</div>
    <div class="whispers">${all.length?messages(all):'<p class="muted">频道已接通，请发出第一句话。</p>'}</div>`+field('text','加密频道 · 可能被窃听（不含标点）',limits.chat_char_limit,'输入本次私聊…',2);
  }else if(t.kind==='vote'){
    title='初投裁决';submit='确认初投';
    fields=selection(g,'投给其他席位，或明确弃票',{abstain:true})
      +`<p class="tip">${icon('target',15)}七票齐后统一公开。最高票并列或全员弃票将进入一次 PK。确认后无法撤票。</p>`;
  }else if(t.kind==='pk_vote'){
    title=b.pk_order.length?'台下陪审团投票':'全员强制重投';submit='确认 PK 投票';
    fields=selection(g,b.pk_order.length?'仅可投给台上候选人':'选择另一席',{allowed:b.pk_candidates})
      +`<p class="tip warn">${icon('warning',15)}禁止弃票。再平则无人出局，${g.round===3?'人类存活。':'强制格式化重启。'}</p>`;
  }
  return `<form id="turn-form" autocomplete="off"><div class="turn-title"><i class="lamp"></i>${title}<span class="mini">YOUR TURN</span></div>${fields}
    <div class="confirm"><div class="form-err" aria-live="polite"></div>
      <button type="submit" class="btn primary full">${icon(t.kind.endsWith('vote')?'target':'send')}${submit}</button>
      ${t.kind==='chat'&&t.line>=2?`<button type="button" class="btn ghost full" id="decline-chat">${icon('close',16)} 拒绝回答并挂断</button>`:''}
      <span class="shortcut">Ctrl + Enter　发送</span></div>
  </form>`;
}

function wipe(number, round){
  const el=$('#transition'),canvas=$('canvas',el);
  el.hidden=false;
  $('h2',el).textContent=number===null?'无人出局':'测试失败';
  $('p',el).textContent=number===null?'无人出局 · 强制格式化重启':`${number}号被投出　 / 　即将进入第 ${round} 轮`;
  $('strong',el).textContent=number===null?`清空六席记忆 · 即将进入第 ${round} 轮`:'正在格式化 · 清空六席记忆';
  const ctx=canvas.getContext('2d');
  canvas.width=440;canvas.height=255;
  const img=ctx.createImageData(canvas.width,canvas.height);
  const pixels=new Uint32Array(img.data.buffer);
  const start=performance.now();
  const duration=matchMedia('(prefers-reduced-motion: reduce)').matches?300:2050;
  sound.tone(135,.8);
  function tick(now){
    if(el.hidden||now-start>=duration){el.hidden=true;return}
    if(duration>500){
      for(let i=0;i<pixels.length;i++){
        let light=Math.random()*155|0;
        pixels[i]=0xff000000|(light<<16)|(light<<8)|Math.min(255,light+12);
      }
      ctx.putImageData(img,0,0);
    }
    requestAnimationFrame(tick)
  }
  requestAnimationFrame(tick);
}

export function initFog(root,initial,callbacks){
  let g,scrollRound=initial.round,formKey,waitKey='',waitSince=Date.now(),ws,closed=false,reconnect,popupTimer,wireAt=0,lettersAt=0;
  root.innerHTML=`<div class="fog-page">
    <section class="mission-bar"><div id="stage"></div>
      <button class="commitment" title="复制开局承诺值" id="hash-copy">
        <div>${icon('shield',16)} SHA-256 <span>开局承诺</span>${icon('copy',15)}</div><code>${esc(initial.sha256)}</code>
      </button>
    </section>
    <div class="fog-grid">
      <aside class="left-side panel"><div class="panel-head"><h2>${icon('users')}席位状态</h2><span class="mini">07 SEATS</span></div>
        <div id="orbit"></div>
        <div class="legend"><span><i></i>在线</span><span><i></i>我</span><span><i></i>发言中</span></div>
        <div id="my-intel"></div>
      </aside>
      <section class="board panel"><div class="panel-head"><h2>${icon('chat')}公共频道</h2><div id="rounds"></div></div>
        <div id="question"></div>
        <div id="transcript" tabindex="0"></div><button id="jump-down" class="btn small" hidden>查看新发言 ↓</button>
      </section>
      <aside class="controls panel"><div class="panel-head"><h2>${icon('fog')}${initial.standin?'代打观战':'我的操作'}</h2><span class="my-seat">${initial.seat}号 · ${initial.standin?'AI':'我'}</span></div>
        <div id="pk-alert"></div><div id="pause" hidden></div><div id="actions"></div>
        <div class="control-foot"><span>${icon('lock',13)} 迷雾隔离中</span><button class="textlink" id="leave">${icon('exit',15)} 中止本局</button></div>
      </aside>
    </div></div><div id="popup" aria-live="polite" hidden></div>`;
  const transcriptBox=$('#transcript');
  $('#leave').hidden=!keyPresent;
  function scrollBottom(){transcriptBox.scrollTop=transcriptBox.scrollHeight;$('#jump-down').hidden=true}
  $('#jump-down').onclick=scrollBottom;
  transcriptBox.onscroll=()=>{
    transcriptBox.classList.toggle('scrolling',transcriptBox.scrollTop>14);
    if(transcriptBox.scrollHeight-transcriptBox.scrollTop-transcriptBox.clientHeight<60)$('#jump-down').hidden=true
  };
  $('#hash-copy').onclick=()=>copy(initial.sha256);
  $('#leave').onclick=()=>{
    const d=modal('中止本局？',`<p>未完成的对局不会解锁复盘。中止后本局记录和席位令牌将失效，无法继续。</p><div class="flex"><button data-dismiss class="btn">继续游戏</button><button id="abort" class="btn primary">确认中止</button></div>`);
    $('#abort',d).onclick=e=>runButton(e.currentTarget,callbacks.abort);
  };
  function drawBoard(force=false){
    const b=g.rounds[scrollRound-1];
    $('#rounds').innerHTML=g.rounds.map(r=>`<button class="round-btn ${scrollRound===r.round?'selected':''}" data-round="${r.round}">第 ${r.round} 轮${r.round===g.round&&!g.ended?'<i></i>':''}</button>`).join('');
    $$('[data-round]').forEach(el=>el.onclick=()=>{scrollRound=Number(el.dataset.round);drawBoard(true)});
    $('#question').innerHTML=`<div class="question-inner"><div class="kicker">${icon('target',17)} 高压图灵拷问 <span> / Q.${pad(b.round)}</span></div><h2>${esc(b.question)}</h2></div>`;
    const bottom=transcriptBox.scrollHeight-transcriptBox.scrollTop-transcriptBox.clientHeight<75;
    const open=$('.rules-brief')?.open;
    const html=transcript(b,g);
    if(html!==transcriptBox.dataset.rendered){
      transcriptBox.innerHTML=html;
      transcriptBox.dataset.rendered=html;
      if(open&&!force)$('.rules-brief').open=true;
      if($('#letters'))$('#letters').onclick=()=>openLetters(b);
      if(force||bottom)scrollBottom();
      else $('#jump-down').hidden=false;
    }
  }
  function openLetters(b){
    modal(`匿名黑函 · 第 ${b.round} 轮`,b.letters.map(l=>`<div class="letter"><span>【匿名者】</span>${esc(l.text)}</div>`).join(''))
  }
  function showPopup(title,html){
    clearTimeout(popupTimer);const el=$('#popup');
    if(el.hidden)el.innerHTML='';
    el.insertAdjacentHTML('beforeend',`<section><header>${title}<button class="iconbtn" aria-label="关闭提示">${icon('close')}</button></header>${html}</section>`);
    el.hidden=false;
    $('button',el.lastElementChild).onclick=e=>{
      e.currentTarget.closest('section').remove();el.hidden=!el.childElementCount
    };
    const hide=()=>{el.hidden=true;el.replaceChildren()};
    const resume=()=>{clearTimeout(popupTimer);popupTimer=setTimeout(hide,$('.wire-room',el)?14000:6000)};
    el.onpointerenter=()=>clearTimeout(popupTimer);
    el.onpointerleave=resume;
    resume();
  }
  function intel(){
    const p=g.private,wire=p.eavesdrop;
    $('#my-intel').innerHTML=`<div class="intel-head">${icon('lock',15)} 本席情报 <small>仅自己可见</small></div>
      ${wire?`<button class="intel-btn" id="wire-info">🎧 窃听实录 <b>${wire.target}号 · ${wire.conversations.length?wire.conversations.length+' 场':'落空'}</b></button>`:''}
      ${p.chats.length?`<button class="intel-btn" id="chat-info">${icon('chat',17)} 本轮私聊 <b>${p.chats.length} 句</b></button>`:''}
      ${p.action?`<p class="my-choice">已选 · ${modes[p.action.action]} ${p.action.target?`→ ${p.action.target}号`:''}</p>`:'<p class="my-choice">本轮暗战尚未选择</p>'}`;
    if(wire)$('#wire-info').onclick=()=>modal(`🎧 窃听实录 · ${wire.target}号`,intercepted(wire));
    if(p.chats.length)$('#chat-info').onclick=()=>modal('本轮加密私聊',p.chats.map(m=>
      (m.line===1?`<div class="divider">与 ${m.peer}号 · 第 ${m.room} 场</div>`:'')+messages([m])).join(''));
    if(wire&&wireAt!==g.round&&!g.ended){
      wireAt=g.round;
      showPopup(`🎧 窃听实录 · ${wire.target}号`,intercepted(wire));
    }
    const b=g.rounds.at(-1);
    if(b.letters.length&&lettersAt!==g.round&&!g.ended){
      lettersAt=g.round;
      showPopup(`${icon('letter')} 匿名黑函 · ${b.letters.length} 封`,b.letters.map(l=>`<div class="letter"><span>【匿名者】</span>${esc(l.text)}</div>`).join(''));
    }
  }
  function bindForm(){
    const area=$('#actions'),form=$('#turn-form');
    if($('.whispers',area))$('.whispers',area).scrollTop=99999;
    if($('[data-review]',area))$('[data-review]',area).onclick=()=>callbacks.review().catch(showError);
    if($('[data-lobby]',area))$('[data-lobby]',area).onclick=()=>callbacks.lobby().catch(showError);
    if(!form)return;
    const t=g.turn;
    if(t.kind==='shadow'){
      let draft='';
      function updateChoice(){
        const mode=form.elements.action.value;
        if(form.elements.text)draft=form.elements.text.value;
        $('#action-hint').textContent=hints(g.limits)[mode];
        $('#choice').innerHTML=mode==='letter'?field('text','匿名投递',g.limits.letter_char_limit,'一条无法追溯的消息…',3):selection(g,'选择目标',{exclude:mode==='chat'?g.private.busy:[]});
        if(form.elements.text){form.elements.text.value=draft;autoCount($('#choice'))}
      }
      $$('[name=action]',form).forEach(el=>el.onchange=updateChoice);
      updateChoice()
    }else autoCount(form);
    form.onkeydown=e=>{if((e.ctrlKey||e.metaKey)&&e.key==='Enter'&&!e.isComposing){e.preventDefault();form.requestSubmit()}};
    const declineBtn=$('#decline-chat',form);
    if(declineBtn){
      declineBtn.onclick=async()=>{
        const submitBtn=$('[type=submit]',form);
        if(declineBtn.disabled||submitBtn.disabled)return;
        declineBtn.disabled=submitBtn.disabled=true;
        try{
          const next=await api('/api/fog/submit','POST',{turn_id:t.id,data:{decline:true}});
          sound.tone(420);update(next);
        }catch(err){
          $('.form-err',form).textContent=err.message;
          if(['TIMEOUT','STALE'].includes(err.code))await sync();
        }finally{declineBtn.disabled=submitBtn.disabled=false}
      };
    }
    form.onsubmit=async e=>{
      e.preventDefault();
      const btn=$('[type=submit]',form);
      if(btn.disabled)return;
      const data=Object.fromEntries(new FormData(form));
      if('target' in data)data.target=data.target==='null'?null:Number(data.target);
      btn.disabled=true;
      try{
        const next=await api('/api/fog/submit','POST',{turn_id:t.id,data});
        sound.tone(850);update(next);
      }catch(err){
        $('.form-err',form).textContent=err.message;
        if(['TIMEOUT','STALE'].includes(err.code))await sync();
      }finally{btn.disabled=false}
    };
    tick();
  }
  function tick(){
    const tm=$('#timer');
    if(tm&&g?.turn?.deadline){
      const left=Math.max(0,Math.ceil(g.turn.deadline-Date.now()/1000));
      tm.textContent=left+' s';
      tm.classList.toggle('warn',left<=10);
    }
    const wc=$('#wait-clock');
    if(wc&&g&&!g.ended&&!g.turn){
      const sec=Math.max(0,Math.floor((Date.now()-waitSince)/1000));
      wc.textContent=`已等待 ${pad(Math.floor(sec/60))}:${pad(sec%60)} · 后台思考中`;
    }
  }
  let pending,noticeWindow,noticeTimer;
  function deferNotice(next){
    const items=next.private.dispatches;
    const key='notice-'+initial.id;
    const seen=Number(sessionStorage.getItem(key)||0);
    if(seen>=items.length)return false;
    if(!pending||pending.update<next.update)pending=next;
    if(noticeWindow)return true;
    const item=items[seen];
    const d=noticeWindow=document.createElement('dialog');
    d.className='notice-window';
    d.setAttribute('aria-label',item.title);
    d.innerHTML=`<header>${icon('chip',18)} ${esc(item.title)}</header>
      <p>${esc(item.text)}</p><footer aria-live="polite"></footer>
      <button class="btn full" type="button">继续 ${icon('arrow',16)}</button>`;
    const button=$('button',d);
    button.disabled=!!item.delay_ms;
    d.oncancel=e=>{if(button.disabled)e.preventDefault()};
    button.onclick=()=>d.close();
    d.onclose=()=>{
      clearTimeout(noticeTimer);
      d.remove();noticeWindow=null;
      if(closed)return;
      sessionStorage.setItem(key,String(seen+1));
      const latest=pending;pending=null;
      update(latest);
    };
    document.body.appendChild(d);d.showModal();
    if(item.delay_ms){
      noticeTimer=setTimeout(()=>{
        $('footer',d).textContent=item.postscript;
        button.disabled=false;button.focus({preventScroll:true});
      },item.delay_ms);
    }
    return true;
  }
  function update(next){
    if(closed||next.id!==initial.id||g&&next.update<=g.update)return;
    if(next.private.dispatches&&deferNotice(next))return;
    const reset=g&&g.round!==next.round,first=!g;
    if(reset){
      $('#modal').close();$('#popup').hidden=true;
      wipe(next.rounds[next.round-2].result.eliminated,next.round);
      scrollRound=next.round;
    }
    if(g&&next.turn&&g.turn?.id!==next.turn.id)sound.tone(780,.2);
    g=next;
    $('#pk-alert').innerHTML=pkAlert(g);
    $('#stage').innerHTML=`<div class="round-id"><span>ROUND</span><b>${pad(g.round)}</b><small>/ 03</small></div>
      <div class="steps">${stages.map((name,i)=>`<span class="${g.phase===i+1?'now':g.phase>i+1?'past':''}"><i>${g.phase>i+1?icon('check',13):pad(i+1)}</i>${name}</span>`).join('')}</div>`;
    $('#orbit').innerHTML=orbit(g);
    $$('[data-orb]').forEach(el=>el.onclick=()=>{
      const n=Number(el.dataset.orb),b=g.rounds.at(-1);
      const lines=[...b.opening,...b.final,...b.pk_speech].filter(v=>v.seat===n);
      modal(`${n}号 · 本轮公开发言`,lines.map(v=>`<p class="quote">${esc(v.text)}</p>`).join('')||'<p class="muted">本轮尚未公开发言。</p>')
    });
    intel();drawBoard(reset||first||g.ended);
    const wk=`${g.round}/${g.phase}/${g.stage}/${g.speaker||''}`;
    if(wk!==waitKey){waitKey=wk;waitSince=Date.now()}
    const key=g.turn?.id||[g.stage,g.speaker,g.private.chats.length,g.private.action?.action,g.private.vote?.target,g.private.pk_vote?.target,g.round,g.phase].join('/');
    if(key!==formKey){
      formKey=key;
      $('#actions').innerHTML=controls(g);
      bindForm();
    }
    tick();
    const pause=$('#pause');
    pause.hidden=!g.error;
    if(g.error){
      pause.innerHTML=`<div class="warning">调度暂停 · ${esc(g.error)} <button class="btn small">重试</button></div>`;
      $('button',pause).hidden=!keyPresent;
      $('button',pause).onclick=e=>runButton(e.currentTarget,()=>api('/api/studio/retry','POST'));
    }
    if(g.ended){
      $('.control-foot').hidden=true;$('#popup').hidden=true;
      callbacks.end();
    }
  }
  async function sync(){try{update(await api('/api/fog/state'))}catch(e){if(!closed)showError(e)}}
  function connect(){
    if(closed||g?.ended||pending?.ended)return;
    ws=new WebSocket(`ws://${location.host}/api/fog/live`);
    ws.onopen=()=>{if($('#net-state'))$('#net-state').textContent='本地在线'};
    ws.onmessage=e=>update(JSON.parse(e.data));
    ws.onclose=()=>{
      if(closed||g?.ended||pending?.ended)return;
      $('#net-state').textContent='正在重连';
      reconnect=setTimeout(async()=>{await sync();connect()},1900);
    }
  }
  update(initial);connect();
  const interval=setInterval(tick,300);
  return ()=>{closed=true;clearTimeout(noticeTimer);noticeWindow?.remove();clearTimeout(reconnect);clearTimeout(popupTimer);clearInterval(interval);ws?.close();$('#transition').hidden=true}
}

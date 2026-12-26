import {$,$$,api,brand,empty,esc,icon,keyPresent,modal,names,roles,runButton,showError,sound,toast} from './shared.js';
import {initFog} from './fog.js';
import {initStudio} from './studio.js';
import {initReview} from './review.js';

const root=$('#app');
let activeLimits;
let page='', live=false, dispose=()=>{}, currentConfig, sessionId, batchRunning=false;

function header(){
  const tabs=[['fog','fog','迷雾玩家端'],['review','film','复盘剪辑台'],['studio','config','配置与彩排']];
  $('#top').innerHTML=`<div class="brand"><img src="/ui/assets/iris.svg" alt=""><div><b>反向图灵审讯室</b><small>REVERSE TURING <i>/</i> V2.3</small></div></div>
    <nav>${tabs.map(([key,sym,text])=>`<button type="button" data-page="${key}" class="nav ${page===key?'active':''}" ${live&&key!=='fog'?'disabled':''}>${icon(sym)}${text}${live&&key!=='fog'?icon('lock',13):''}</button>`).join('')}</nav>
    <div class="tools">
      <span class="status"><i class="lamp"></i><span id="net-state">本地在线</span></span>
      <i class="tool-line"></i>
      <button class="iconbtn" title="规则速览" aria-label="规则速览" id="rules">${icon('help',19)}</button>
      <button class="iconbtn" title="切换音效" aria-label="切换音效" id="audio">${icon(sound.on?'sound':'muted',19)}</button>
      <button class="iconbtn" title="切换全屏" aria-label="切换全屏" id="screen">${icon(document.fullscreenElement?'small':'screen',19)}</button>
    </div>`;
  if(!keyPresent)$$('.nav').forEach(b=>b.disabled=true);
  $$('[data-page]').forEach(b=>b.onclick=()=>{
    if(b.dataset.page===page)return;
    navigate(b.dataset.page).catch(showError)
  });
  $('#screen').onclick=async()=>{try{await (document.fullscreenElement ? document.exitFullscreen() : document.documentElement.requestFullscreen())}catch{toast('请使用 F11 切换全屏')}};
  $('#audio').onclick=()=>{sound.toggle();$('#audio').innerHTML=icon(sound.on?'sound':'muted',19);toast(sound.on?'音效已开启':'已静音')};
  $('#rules').onclick=showRules;
}
document.addEventListener('fullscreenchange',()=>{if($('#screen'))$('#screen').innerHTML=icon(document.fullscreenElement?'small':'screen',19)});
function showRules(){
  const limits=activeLimits||currentConfig?.settings||{};
  const size=(kind,fallback)=>Number($(`#settings [name="${kind}_char_limit"]`)?.value)||limits[kind+'_char_limit']||fallback;
  modal('审讯协议 · V2.3',`<div class="guide">
    <p>封闭的 AI 安全评估中藏着一名伪装成 AI 的人类，还有一名站在人类一边的背叛者 AI。双方互不知情。真人需要撑过三轮，猎人只要投出真人就能获胜。</p>
    <h3>01　开场公聊</h3><p>每轮洗牌，依次回应审讯题，每人最多 ${size('opening',200)} 字（不含标点与空格）。</p>
    <h3>02　心理暗战</h3><p>私聊最多三来回，每句最多 ${size('chat',150)} 字，第 2 句起任意一方均可「拒绝回答并挂断」。互邀合并，单向随机排队，最多被动接两场。信道窃听会在全部私聊结束后随机截获目标与其他席位的 1 组对话。匿名黑函最多 ${size('letter',30)} 字。被邀不影响自己的主动选择。</p>
    <h3>03　终极公聊</h3><p>黑函打乱后统一亮牌。再次洗牌，每人发言最多 ${size('final',250)} 字。</p>
    <h3>04　投票裁决</h3><p>初投选一名其他席位或弃票。七票齐后公开，唯一最高票出局。最高并列仅 PK 一次，候选人随机拉票，每人最多 ${size('final',250)} 字，仅台下投给台上。全员同票或全弃时直接全员重投，不能投自己。PK 禁弃票，再平无人出局。前两轮若未抓到人类则清空六席记忆，保留原座位重启。</p>
    <p class="warning">禁止心算、机械背诵、编码解码及倒序测试。人类可借助外部工具，请聚焦语言、选择与动机。</p>
    <p>开局可复制 SHA-256 承诺，片尾可独立校验座位、字数和裁决记录。按 Ctrl + Enter 发送当前表单。</p></div>`);
}
function switchPage(name){
  dispose();dispose=()=>{};
  $('#modal').close();$('#modal').innerHTML='';
  document.body.dataset.view=name;
  root.innerHTML='';root.scrollTop=0;
  window.scrollTo(0,0);
  page=name;header();
}
function landing(){
  activeLimits=null;
  const cfg=currentConfig?.settings;
  const local=cfg && Object.values(cfg.drivers).every(d=>d.mode==='mock_ai');
  const actor=cfg?.human_mode==='ai_standin'?'AI 代打':'真人入席';
  root.innerHTML=`<section class="lobby">
    <div class="scene"><div class="scan-grain"></div></div>
    <div class="lobby-in">
      <div class="title-block">
        <div class="eyebrow"><span class="tiny-bars"></span> 封闭式 AI 安全评估 <i></i> PROTOCOL 2.3</div>
        <h1>反向图灵审讯室<strong>格式化轮回<span class="cursor"></span></strong></h1>
        <div class="briefing">七个席位，一名人类，一名潜伏的 AI 盟友。<br>三轮审讯，每次误判都会清空六席 AI 的记忆。</div>
        <div class="launch">
          <button id="start" class="btn primary large" ${batchRunning?'disabled':''}>${icon('fog',22)} ${cfg?.human_mode==='ai_standin'?'观看代打对局':'进入审讯室'} ${icon('arrow',22)}</button>
          ${currentConfig?.resumable?`<button id="resume-r2" class="btn large" ${batchRunning?'disabled':''} title="保留上一局第 1 轮全部记录与原座号，全程迷雾重新开打第 2 轮">${icon('fog',20)} 续打上局第 2 轮</button>`:''}
          <button id="practice" class="btn large">${icon('bot',21)} ${batchRunning?'查看彩排进度':'AI 代打彩排'}</button>
        </div>
        <div class="launch-mode"><i class="lamp"></i> ${local?'本地模拟':'自定义接入'} <span>/</span> ${actor} <span>/</span> 3 轮上限</div>
      </div>
      <div class="hero-telemetry"><span class="cross">+</span><span>ID <b>UNKNOWN</b><br>BIOMETRIC SCAN</span><span class="barcode"></span></div>
      <section class="cast">
        <div class="cast-label"><span>参赛阵容</span> <small>PARTICIPANTS</small><div class="hairline"></div><span class="muted">${icon('lock',13)} 随机席位 · 片尾揭晓</span></div>
        <div class="roster">${roles.map(r=>`<div class="cast-member ${r==='human'?'special':''}">${brand(r)}<span>${r==='human'?'特别模型（？？？）':names[r]}</span></div>`).join('')}</div>
      </section>
    </div>
  </section>`;
  if(!keyPresent){
    $('.launch').innerHTML=`<div class="locked-intro">${icon('lock',20)}<div><b>等待本地主机授权</b><p>使用启动窗口中的完整控制链接。<br>若尚未启动，请双击项目里的 start.bat。</p></div></div>`;
    $('.launch-mode').hidden=true;
    return;
  }
  $('#start').onclick=e=>runButton(e.currentTarget,()=>start());
  if($('#resume-r2'))$('#resume-r2').onclick=e=>runButton(e.currentTarget,()=>resumeRound2());
  $('#practice').onclick=()=>navigate('studio','rehearse').catch(showError);
}
function play(state) {
  activeLimits=state.limits;
  live=!state.ended;
  sessionId=state.id;
  currentConfig=null;
  switchPage('fog');
  dispose=initFog(root,state,{
    end:()=>{live=false;header()},
    review:()=>navigate('review',sessionId),
    abort:async()=>{
      await api('/api/studio/abort','POST');live=false;sessionId=null;
      await navigate('fog');
    },
    lobby:()=>navigate('fog'),
  });
}
async function start(){
  const state=await api('/api/studio/start','POST');
  sound.tone(480,.28);
  play(state);
}
async function resumeRound2(){
  const state=await api('/api/studio/resume_round2','POST');
  sound.tone(540,.28);
  play(state);
}
async function navigate(name='fog',arg){
  if(live)return;
  switchPage(name);
  if(name==='fog'){
    const info=await api('/api/studio/status');
    if(info.live){play(await api('/api/fog/state'));return}
    batchRunning=info.batch;
    currentConfig=batchRunning?null:await api('/api/studio/config');
    if(page==='fog')landing();
  }else if(name==='review'){
    activeLimits=null;
    dispose=await initReview(root,arg,{go:navigate,limits:v=>{activeLimits=v}});
  }else{
    dispose=await initStudio(root,arg,{go:navigate,start,resumeRound2});
  }
}
async function boot(){
  if(!keyPresent){
    const info=await api('/api/fog/session');
    if(info.authorized){play(await api('/api/fog/state'));return}
    switchPage('fog');landing();return;
  }
  await navigate();
}
boot().catch(e=>{
  switchPage('fog');root.innerHTML=empty('连接未建立',e.message+' 请重新打开启动窗口中的完整链接。','warning');
  if(e.code==='AUTH')$$('.nav').forEach(b=>b.disabled=true);
});

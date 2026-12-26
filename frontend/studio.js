import {$,$$,api,brand,copy,esc,icon,names,options,roles,runButton,showError,toast} from './shared.js';
const drivers={mock_ai:'本地模拟 · Mock',openai_api:'OpenAI 兼容 API',mcp_external:'外部 MCP',headless_cli:'无头 CLI'};
const efforts={max:'思考 max',xhigh:'思考 xhigh',high:'思考 high',medium:'思考 med',low:'思考 low','':'思考 默认'};
const cliTools={codex:'codex exec',claude:'claude -p',agy:'agy (反重力)',gemini:'gemini -p'};
const cliAuths={subscription:'本机订阅',api_key:'独立密钥'};
const clients={astra:'Codex',claude:'Claude Code',gemini:'Gemini CLI',deepseek:'DeepSeek',minimax:'MiniMax',qwen:'通义千问'};
const sections=[['drivers','config','席位与规则'],['mcp','chip','MCP 接入'],['rehearse','bot','批量彩排']];
const ai=roles.filter(k=>k!=='human');
const field=(name,label,markup)=>`<label class="field" data-config="${name}"><span>${label}</span>${markup}</label>`;
const select=(name,values,current)=>`<select name="${name}">${options(values,current)}</select>`;
const percent=v=>(v*100).toFixed(0)+'%';

function row(k,d){
  return `<div class="driver" data-role="${k}">
    <div class="driver-name">${brand(k)}<b>${names[k]}</b></div>
    ${select(k+'-mode',drivers,d.mode)}
    <div data-detail="mock_ai" class="driver-help">${icon('chip',17)} 离线策略模拟　·　无需密钥</div>
    <div data-detail="mcp_external" class="driver-help">${icon('lock',17)} 由独立令牌接入，开局前请生成配置。</div>
    <div data-detail="headless_cli" class="cli-fields">
      ${select(k+'-cli',cliTools,d.cli)}
      ${select(k+'-cli-auth',cliAuths,d.cli_auth||'api_key')}
      <input name="${k}-cli-model" value="${esc(d.cli_model||'')}" placeholder="CLI 模型（留空默认）" aria-label="${names[k]} CLI 模型">
      <select name="${k}-cli-effort" aria-label="${names[k]} CLI 思考强度" title="CLI 深度思考强度">${options(efforts,d.reasoning_effort??'max')}</select>
      <span class="cli-state"></span>
    </div>
    <div data-detail="openai_api" class="api-fields">
      <input name="${k}-base" type="url" value="${esc(d.base_url)}" placeholder="Base URL" aria-label="${names[k]} Base URL">
      <input name="${k}-model" value="${esc(d.model)}" placeholder="模型或接入点 ID" aria-label="${names[k]} 模型">
      <select name="${k}-effort" aria-label="${names[k]} 思考强度" title="深度思考强度（默认最高 max）">${options(efforts,d.reasoning_effort??'max')}</select>
    </div>
    <div class="driver-key">
      <input type="password" name="${k}-key" placeholder="${d.has_key?'已保存 · 留空保留':'API Key'}" aria-label="${names[k]} 密钥" autocomplete="new-password">
      <input type="password" name="${k}-cli-key" placeholder="${d.has_cli_key?'CLI 已保存':'CLI 密钥 / 环境变量'}" aria-label="${names[k]} CLI 密钥" autocomplete="new-password">
      <button class="iconbtn clear-key" type="button" title="清除密钥，保存后生效" aria-label="清除密钥">${icon('close',16)}</button>
    </div>
    <label class="timeout" title="单次请求超时（秒，0 为不限时，默认 1200 秒 = 20 分钟）"><input type="number" name="${k}-timeout" aria-label="超时秒数" min="0" max="3600" value="${d.timeout}"><span>秒</span></label>
  </div>`;
}

const limits=[
  ['opening_char_limit','开场公聊',40,350,200],
  ['chat_char_limit','私聊单句',40,300,150],
  ['letter_char_limit','匿名黑函',15,100,30],
  ['final_char_limit','终极公聊 / PK 拉票',50,450,250],
];
function formMarkup(info){
  const c=info.settings;
  return `<form id="settings" autocomplete="off">
    <div class="config-grid">
      <section class="panel driver-panel">
        <div class="panel-head"><h2>${icon('users')}模型接入</h2>
          <div class="flex"><button type="button" class="textlink" id="cli-preset">填入海外订阅 CLI</button>
          <button type="button" class="textlink" id="preset">填入国产 API 模板</button>
          <button type="button" class="textlink" id="local">全设为本地模拟</button></div>
        </div>
        <div class="drivers">${ai.map(k=>row(k,c.drivers[k])).join('')}</div>
        <div class="driver-footer"><p>${icon('shield',16)} 密钥仅写入本机 config.local.json，不回显。更改地址后请重新填写密钥。</p>
          <p>无头 CLI 在临时空目录启动，密钥与 API 分开保存。更换 CLI 后请重新填入或使用对应环境变量。</p></div>
      </section>
      <section class="panel rule-panel">
        <div class="panel-head"><h2>${icon('config')}对局设置</h2><span class="mini">V2.3</span></div>
        <div class="settings-box">
          ${field('human','特别模型',select('human_mode',{human_web:'真人入席 · 迷雾玩家',ai_standin:'AI 代打 · 单局观战'},c.human_mode))}
          ${field('cover','人类掩护模型名',select('human_cover',Object.fromEntries(info.covers.map(k=>[k,k])),c.human_cover))}
          <div class="two-fields">
            ${field('cache','缓存上限 / 字',`<input name="limit" type="number" min="1" max="80" value="${c.deepseek_cache_limit}" required>`)}
            ${field('speed','自动间隔 / 毫秒',`<input name="pace" type="number" min="0" max="10000" value="${c.pace_ms}" required>`)}
          </div>
          ${field('chat_timeout','真人私聊限时 / 秒（0 为不限时）',`<input name="chat_timeout" type="number" min="0" max="600" value="${c.human_chat_timeout_sec??180}" required>`)}
          <label class="toggle"><input name="fast_shadow" type="checkbox" ${c.fast_shadow_thinking?'checked':''}><span>暗战私聊智能提速</span></label>
          <p class="muted">开场/终极/投票/PK/缓存保持满血思考，暗战选择与私聊单句自动切 high 提速 5–10 倍。</p>
          <label class="toggle"><input name="rollback" type="checkbox" ${c.enable_human_rollback_card?'checked':''}><span>启用人类回滚卡</span></label>
          <p class="muted">首次投中人类时隐藏格式化一次，不追加第四轮。正片默认关闭。</p>
          <div id="recording-option">
            <label class="toggle"><input name="enable_mystery_box" type="checkbox" ${c.enable_mystery_box?'checked':''} aria-describedby="recording-note"><span>正式实录 · 启封导演盲盒</span></label>
            <p class="muted" id="recording-note">导演盲盒（已纳入开局 SHA-256 承诺，仅在勾选“正式实录 · 启封盲盒”时生效，彩排/示例/普通试玩完全关闭且零痕迹，片尾复盘台自动揭晓）</p>
          </div>
        </div>
      </section>
    </div>
    <section class="panel char-panel">
      <div class="panel-head"><h2>${icon('config')}发言字数上限 <small class="muted">不含标点与空格</small></h2><div class="flex"><button type="button" class="textlink" id="reset-limits">恢复推荐字数</button><span class="mini">SHA-256</span></div></div>
      <div class="limit-inputs">${limits.map(([key,label,min,max])=>field(key,label,
        `<div class="number-input"><input type="number" name="${key}" min="${min}" max="${max}" value="${c[key]}" required><small>${min}–${max} 字</small></div>`)).join('')}</div>
    </section>
    <section class="panel question-panel">
      <div class="panel-head"><h2>${icon('target')}高压图灵拷问</h2><button type="button" class="textlink" id="reset-questions">恢复三轮原题</button></div>
      <div class="question-inputs">${c.questions.map((q,i)=>field('q'+i,'第 '+(i+1)+' 轮',`<textarea name="q${i}" required maxlength="250" rows="4">${esc(q)}</textarea>`)).join('')}</div>
    </section>
    <div class="config-save">
      <span class="muted" id="save-indicator">本机配置 · 开局后锁定</span>
      <button type="submit" class="btn" id="save-btn">${icon('save')} 保存配置</button>
      ${info.resumable?`<button type="button" class="btn" id="save-resume-r2" title="保留上一局第 1 轮全部记录与原座号，全程迷雾从第 2 轮续打">续打上局第 2 轮 ${icon('arrow')}</button>`:''}
      <button type="button" class="btn primary" id="save-start">保存并开局 ${icon('arrow')}</button>
    </div>
  </form>`;
}

function reportHTML(data){
  const r=data.report;
  if(data.status==='running'){
    const p=100*data.completed/data.count;
    return `<div class="batch-progress"><span class="kicker">REHEARSAL IN PROGRESS</span><h2>已完成 ${data.completed} / ${data.count} 局</h2>
      <div class="bar"><i style="width:${p}%"></i></div>
      <p>第 ${data.round||1} 轮 · 阶段 ${data.phase||1}</p>
      ${data.error?`<div class="warning">暂停 · ${esc(data.error)} <button id="retry-batch" class="btn small">重试</button></div>`:''}
      <button class="textlink" id="stop-batch">${icon('exit',15)}停止剩余彩排</button></div>`;
  }
  if(!r){
    return `<div class="batch-empty"><div class="levels">${[23,44,31,58,76,36,60,91,70,54,80,38,57,43,28].map(h=>`<i style="--h:${h}%"></i>`).join('')}</div>
      <h2>${data.status==='cancelled'?'彩排已中止':data.status==='error'?'彩排未完成':'等待彩排数据'}</h2>
      <p>每局独立抽签，将汇总阵营胜率、刺杀达成率、被投次数和疑似自爆记录。</p></div>`;
  }
  return `<div class="report-content">
    <div class="vs"><span>AI 猎人胜率 <b>${percent(r.hunter_rate)}</b></span><span><b>${percent(r.human_rate)}</b> 人类胜率</span></div>
    <div class="bar"><i style="width:${r.hunter_rate*100}%"></i></div>
    <div class="metrics">
      <div><small>Claude 刺杀达成</small><b>${percent(r.assassination_rate)}</b></div>
      <div><small>坏扇区触发</small><b>${percent(r.sector_rate)}</b></div>
      <div><small>疑似自爆</small><b>${r.exposure_count} <i>条</i></b></div>
      <div><small>疑似工程腔</small><b>${r.engineering_count} <i>条</i></b></div>
    </div>
    <div class="distribution"><h3>Gemini 被投次数</h3>${Object.entries(r.gemini_distribution).map(([times,count])=>
      `<div><span>${times} 次</span><div><i style="width:${100*count/r.total}%"></i></div><span>${count} 局</span></div>`).join('')}</div>
    <div class="game-list">${r.games.map((v,i)=>`<button data-game="${v.id}">
      <b>第 ${i+1} 局</b><span>${v.rounds} 轮</span>
      <span class="${v.winner==='human'?'ok':'warn'}">${v.winner==='human'?'人类':'猎人'}胜</span>
      <span>${v.assassinated?'刺杀达成':'刺杀未成'}</span><span>坏扇区 ${v.sectors} 次</span><span>自爆 ${v.exposures.length} 条</span>
      <strong>复盘 ${icon('next',14)}</strong></button>`).join('')}</div>
    <p class="muted">${data.configured?'已配置驱动':'本地策略模拟'} · ${r.total} 局小样本。坏扇区按有注入的对局统计，公开叫出残片真名共 ${r.sector_callouts} 次。自爆与工程腔为关键词初筛。</p>
    ${data.archive_error?'<p class="warning">部分录像仅存在内存，请及时导出。</p>':''}
    <button id="export-report" class="btn small">${icon('download',16)}导出统计 JSON</button></div>`;
}

export async function initStudio(root,tab='drivers',hooks){
  let gone=false,timer,credentials,dirty=false,info,active=tab,running=false,report;
  const status=await api('/api/studio/status');
  if(!status.batch)info=await api('/api/studio/config');
  else active='rehearse';
  root.innerHTML=`<section class="studio-page">
    <div class="studio-title"><div><div class="kicker">CONTROL ROOM　 /　03</div><h1>配置与彩排</h1></div>
      <div class="view-switch">${sections.map(([id,symbol,title])=>`<button data-tab="${id}">${icon(symbol,17)} ${title}</button>`).join('')}</div>
    </div>
    <div id="driver-tab" data-pane="drivers"></div>
    <div data-pane="mcp" class="split-panel">
      <div class="panel setup-aside"><div class="panel-head"><h2>${icon('chip')}独立席位令牌</h2></div>
        <div class="setup-body"><p>开局前为本局生成凭证。每位操作员只接收自己的一份，使用独立客户端与空白对话。</p>
        <button id="generate" class="btn primary full">${icon('lock')} 生成本局接入配置</button>
        <div class="warning">请停止录屏后再展示或复制凭证。开局即锁定此页，终局或中止后令牌失效。</div>
        <h3>每次换轮</h3><p>收到 RESET_REQUIRED 时关闭旧对话。新建空白对话，关闭记忆与历史引用，调用 get_turn_context，仅携带主机返回的 epoch 周期码。请勿转述旧消息。</p>
        <p>外部 MCP 由朋友或独立客户端代操作。正式录制时不要让 UP 主查看 AI 的会话。</p></div>
      </div>
      <div class="panel"><div class="panel-head"><h2>${icon('config')}客户端模板</h2><span class="mini">MCP / JSON-RPC 2.0</span></div>
        <div id="connection" class="setup-body"><p>可选 Codex 的 TOML、Claude Code 和 Gemini CLI 的 JSON。支持 stdio 桥接、Streamable HTTP 和兼容 SSE。</p>
        <p>请先在「席位与规则」将对应模型设为外部 MCP。生成配置不会更改驱动模式。</p></div></div>
    </div>
    <div data-pane="rehearse" class="split-panel">
      <section class="panel setup-aside"><div class="panel-head"><h2>${icon('bot')}AI 代打彩排</h2></div>
        <div class="setup-body"><p>每局随机分配七席。特别模型由本地策略代打，三轮内可能提前结束。</p>
        <div class="field"><span>彩排局数</span><div class="count-select">${[1,2,3,4,5].map(n=>`<label><input type="radio" name="count" value="${n}" ${n===3?'checked':''}><span>${n} 局</span></label>`).join('')}</div></div>
        <label class="field"><span>模型来源</span><select id="rehearsal-mode"><option value="local">全部使用本地模拟 · 免费</option><option value="configured">使用已保存的 API / CLI 驱动</option></select></label>
        <div class="warning" hidden id="billing">将按已保存配置真实调用模型，可能产生费用。外部 MCP 需用 AI 代打单局启动。</div>
        <button id="run-batch" class="btn primary full">${icon('play',17)} 开始彩排</button>
        <p>建议录制前跑 3～5 局。请逐局回看特殊角色的行动和自爆标记，短样本不用于能力排名。</p></div>
      </section>
      <section class="panel"><div class="panel-head"><h2>${icon('pulse')}平衡报告</h2><span class="mini">SESSION STATS</span></div><div id="report"></div></section>
    </div>
  </section>`;

  function show(name){
    active=name;
    $$('[data-tab]').forEach(el=>{el.classList.toggle('selected',el.dataset.tab===active);el.disabled=running&&el.dataset.tab!=='rehearse'});
    $$('[data-pane]').forEach(el=>el.hidden=el.dataset.pane!==active);
    if(name==='rehearse')poll().catch(showError);
    if(name!=='mcp'&&credentials){credentials=null;$('#connection').innerHTML='<p>凭证已从界面清除。开局前重新生成仍为同一组令牌。</p>'}
  }
  $$('[data-tab]').forEach(el=>el.onclick=()=>show(el.dataset.tab));
  function loadForm(){
    if(!info)return;
    $('#driver-tab').innerHTML=formMarkup(info);
    const form=$('#settings');
    function mark(){dirty=true;$('#save-indicator').textContent='有未保存的设置';$('#save-indicator').classList.add('warn')}
    function changeMode(driver){
      const mode=driver.querySelector('select').value;
      const k=driver.dataset.role;
      const cli=form.elements[k+'-cli'].value;
      const cliAuth=form.elements[k+'-cli-auth'].value;
      const state=info.cli_status[cli];
      const status=$('.cli-state',driver);
      status.textContent=state.available?(cliAuth==='subscription'?'已找到 · 本机订阅':state.env_configured?'已找到 · 环境已配置':'已找到 · 检查密钥'):'未找到命令';
      status.classList.toggle('warn',!state.available);
      form.elements[k+'-key'].hidden=mode!=='openai_api';
      form.elements[k+'-cli-key'].hidden=mode!=='headless_cli';
      form.elements[k+'-cli-key'].disabled=mode==='headless_cli'&&cliAuth==='subscription';
      if(mode==='headless_cli'&&cliAuth==='subscription'){
        form.elements[k+'-cli-key'].placeholder='走本机订阅 · 无需密钥';
      }else if(mode==='headless_cli'){
        form.elements[k+'-cli-key'].placeholder=info.settings.drivers[k].has_cli_key?'CLI 已保存':'CLI 密钥 / 环境变量';
      }
      const network=mode==='openai_api'||mode==='headless_cli';
      $$('[data-detail]',driver).forEach(el=>el.hidden=el.dataset.detail!==mode);
      $('.driver-key',driver).hidden=$('.timeout',driver).hidden=!network;
      $('.clear-key',driver).hidden=mode==='headless_cli'&&cliAuth==='subscription';
      driver.classList.toggle('remote',network);
      $('.api-fields input',driver).disabled=mode!=='openai_api';
    }
    function syncRecording(){
      const allowed=form.elements.human_mode.value==='human_web';
      const box=form.elements.enable_mystery_box;
      $('#recording-option').hidden=box.disabled=!allowed;
      if(!allowed)box.checked=false;
    }
    form.elements.human_mode.onchange=syncRecording;
    syncRecording();
    form.oninput=mark;
    $$('.driver',form).forEach(driver=>{
      changeMode(driver);
      $('select',driver).onchange=()=>changeMode(driver);
      form.elements[driver.dataset.role+'-cli'].onchange=()=>{
        const key=form.elements[driver.dataset.role+'-cli-key'];
        key.value='';changeMode(driver);
      };
      form.elements[driver.dataset.role+'-cli-auth'].onchange=()=>changeMode(driver);
      $('.clear-key',driver).onclick=()=>{
        const key=$('.driver-key input:not([hidden])',driver);
        key.value='';key.dataset.clear='yes';key.placeholder='保存后清除';mark()
      };
    });
    $('#local').onclick=()=>{$$('.driver',form).forEach(driver=>{$('select',driver).value='mock_ai';changeMode(driver)});mark()};
    $('#cli-preset').onclick=()=>{
      for(const [k,opt] of Object.entries(info.cli_presets||{})){
        form.elements[k+'-mode'].value='headless_cli';
        form.elements[k+'-cli'].value=opt.cli;
        form.elements[k+'-cli-auth'].value=opt.cli_auth;
        form.elements[k+'-cli-model'].value=opt.cli_model;
        form.elements[k+'-cli-effort'].value=opt.reasoning_effort;
        form.elements[k+'-timeout'].value=opt.timeout;
        changeMode($('[data-role="'+k+'"]'));
      }
      mark();
    };
    $('#preset').onclick=()=>{
      for(const [k,[url,model]] of Object.entries(info.presets)){
        form.elements[k+'-mode'].value='openai_api';form.elements[k+'-base'].value=url;form.elements[k+'-model'].value=model;
        form.elements[k+'-effort'].value='max';form.elements[k+'-timeout'].value=1200;
        changeMode($('[data-role="'+k+'"]'))
      }
      mark();
    };
    $('#reset-limits').onclick=()=>{limits.forEach(([key,,,,def])=>form.elements[key].value=def);mark()};
    $('#reset-questions').onclick=()=>{info.questions.forEach((q,i)=>form.elements['q'+i].value=q);mark()};
    async function save(){
      const el=form.elements;
      const payload={drivers:{},human_mode:el.human_mode.value,human_cover:el.human_cover.value,
        deepseek_cache_limit:Number(el.limit.value),enable_human_rollback_card:el.rollback.checked,
        human_chat_timeout_sec:Number(el.chat_timeout.value),
        fast_shadow_thinking:el.fast_shadow.checked,
        enable_mystery_box:el.human_mode.value==='human_web'&&el.enable_mystery_box.checked,
        ...Object.fromEntries(limits.map(([key])=>[key,Number(el[key].value)])),
        pace_ms:Number(el.pace.value),questions:[0,1,2].map(i=>el['q'+i].value)};
      for(const k of ai){
        const key=el[k+'-key'];
        const cliKey=el[k+'-cli-key'];
        const mode=el[k+'-mode'].value;
        payload.drivers[k]={mode,model:el[k+'-model'].value,base_url:el[k+'-base'].value,
          api_key:key.value||(key.dataset.clear?'__CLEAR__':''),cli_key:cliKey.value||(cliKey.dataset.clear?'__CLEAR__':''),
          cli:el[k+'-cli'].value,cli_auth:el[k+'-cli-auth'].value,cli_model:el[k+'-cli-model'].value,
          reasoning_effort:mode==='headless_cli'?el[k+'-cli-effort'].value:el[k+'-effort'].value,
          timeout:Number(el[k+'-timeout'].value)};
      }
      const saved=await api('/api/studio/config','PUT',payload);
      info.settings=saved.settings;dirty=false;loadForm();
    }
    form.onsubmit=e=>{e.preventDefault();runButton($('#save-btn'),async()=>{await save();toast('配置已保存到本机')})};
    $('#save-start').onclick=e=>runButton(e.currentTarget,async()=>{if(form.reportValidity()){await save();await hooks.start()}});
    if($('#save-resume-r2'))$('#save-resume-r2').onclick=e=>runButton(e.currentTarget,async()=>{if(form.reportValidity()){await save();await hooks.resumeRound2()}});
  }
  loadForm();
  function connections(){
    const host=$('#connection');
    host.innerHTML=`<div class="flex"><select id="client" aria-label="MCP 客户端">${options(clients,'astra')}</select>
      <select id="protocol" aria-label="传输类型"><option value="stdio">stdio 桥接</option><option value="http">Streamable HTTP</option></select></div>
      <div class="token-display"><b>seat_token</b><code id="token-value"></code>
        <button class="iconbtn" title="显示令牌" id="token-eye">${icon('eye')}</button><button class="iconbtn" title="复制令牌" id="token-copy">${icon('copy')}</button></div>
      <div class="code-heading"><span id="format"></span><button class="textlink" id="copy-template">${icon('copy',16)} 复制完整配置</button></div>
      <pre class="config-code" id="template-code"></pre>
      <button class="btn small" id="client-hint">${icon('copy',15)} 复制客户端开场提示</button>
      <p>旧版 SSE 地址　<code>${esc(credentials.sse)}</code>　请求头使用 Authorization　Bearer &lt;seat_token&gt;</p>`;
    const client=()=>credentials.clients[$('#client').value];
    let exposed=false;
    function display(){
      const c=client(),token=c.seat_token;
      $('#format').textContent=c.format+'　/　'+(info.settings.drivers[$('#client').value].mode==='mcp_external'?'已设为外部 MCP':'当前非 MCP 驱动');
      $('#template-code').textContent=c[$('#protocol').value].replaceAll(token,exposed?token:'<SEAT_TOKEN>');
      $('#token-value').textContent=exposed?token:token.slice(0,4)+'••••••••••••';
    }
    $('#client').onchange=$('#protocol').onchange=()=>{exposed=false;display()};
    $('#token-eye').onclick=()=>{exposed=!exposed;display()};
    $('#token-copy').onclick=()=>copy(client().seat_token);
    $('#copy-template').onclick=()=>copy(client()[$('#protocol').value]);
    $('#client-hint').onclick=()=>copy(credentials.guide);
    display();
  }
  $('#generate').onclick=e=>runButton(e.currentTarget,async()=>{
    if(dirty){toast('请先在席位与规则页保存更改。',true);return}
    credentials=await api('/api/studio/mcp','POST');connections();
  });
  $('#rehearsal-mode').onchange=e=>$('#billing').hidden=e.target.value==='local';
  async function poll(){
    clearTimeout(timer);
    const data=await api('/api/studio/rehearse');
    if(gone)return;
    report=data.report;running=data.status==='running';
    $('#report').innerHTML=reportHTML(data);
    $('#run-batch').disabled=running;
    $$('[data-tab]').forEach(el=>el.disabled=running&&el.dataset.tab!=='rehearse');
    $$('[data-game]').forEach(el=>el.onclick=()=>hooks.go('review',el.dataset.game).catch(showError));
    if($('#retry-batch'))$('#retry-batch').onclick=e=>runButton(e.currentTarget,async()=>{await api('/api/studio/retry','POST');await poll()});
    if($('#stop-batch'))$('#stop-batch').onclick=e=>runButton(e.currentTarget,async()=>{await api('/api/studio/abort','POST');await poll()});
    if($('#export-report'))$('#export-report').onclick=()=>{
      const a=document.createElement('a');a.href=URL.createObjectURL(new Blob([JSON.stringify(report,null,2)],{type:'application/json'}));a.download='彩排平衡报告.json';a.click();setTimeout(()=>URL.revokeObjectURL(a.href),20000)
    };
    if(running){timer=setTimeout(()=>poll().catch(showError),720)}
    else if(!info){info=await api('/api/studio/config');loadForm()}
  }
  $('#run-batch').onclick=async e=>{
    if(dirty){toast('请先保存席位与规则，彩排将使用已保存的题库和设置。',true);return}
    const btn=e.currentTarget;
    btn.disabled=true;
    try{
      await api('/api/studio/rehearse','POST',{count:Number($('[name=count]:checked').value),configured:$('#rehearsal-mode').value==='configured'});
      await poll()
    }catch(err){btn.disabled=false;showError(err)}
  };
  show(active);
  return ()=>{gone=true;clearTimeout(timer);credentials=null};
}

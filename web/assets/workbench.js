let page='projects', reportView=null, monitorKey='', cursor=0, polling=false, visualSignature='', views=[];
let hiddenViews=new Set();
function navigate(next) {
  page=next;
  document.querySelectorAll('[data-panel]').forEach(panel=>panel.hidden=panel.dataset.panel!==next);
  document.querySelectorAll('[data-page]').forEach(button=>{
    if (button.dataset.page===next) button.setAttribute('aria-current','page');
    else button.removeAttribute('aria-current');
  });
  window.scrollTo(0,0);
  if(next==='progress' && current) $('feed').scrollTop=$('feed').scrollHeight;
  if(next==='projects') research.list();
  if(next==='reports') captureReport();
  if(next==='progress') poll();
}
document.querySelectorAll('[data-page]').forEach(b=>b.onclick=()=>navigate(b.dataset.page));
function readLocal(key,fallback) {
  try { return JSON.parse(localStorage.getItem('visionlab:'+key)) ?? fallback; } catch { return fallback; }
}
document.querySelectorAll('[data-close]').forEach(b=>b.onclick=()=>$(b.dataset.close).close());
let providers={};
async function loadPorts() {
  try {
    const ports=await workspaceAPI.contracts();
    providers=ports;
    for(const [key,p] of Object.entries(ports)) {
      const details=el('details','','tool');
      const status=p.available?'已接入':'待接入';
      details.append(el('summary',p.label+' · '+status),el('pre',[p.method+' '+p.url,'输入　'+p.inputs,'输出　'+p.outputs].join('\n')));
      $('ports').append(details);
      if(['tools.search','tools.register','skills.install','experiments.sandbox'].includes(key)){
        const block=el('div','','tool');block.append(el('b',p.label),el('p',{
          'tools.search':'主 Agent 发现工具缺口后，请求授权检索。',
          'tools.register':'发现合适候选后，单独确认来源、版本与权限。',
          'skills.install':'通过版本化清单接入任务方法、评测器和证据视图。',
          'experiments.sandbox':'缺少可复用工具或要求原创推理时，提交隔离试跑。'
        }[key],'muted'),el('small',status,'state'));$('tools-list').append(block);
      }
    }
  } catch(e) { $('connection').textContent='连接异常'; $('ports').textContent=$('tools-list').textContent=e.message; }
}
function renderProgress(v) {
  $('allowed-tools').textContent='当前任务允许的动作 · '+v.skill.allowed.map(a=>names[a] || a).join('、');
  const skill=v.skill, spec=skill.limits;
  const replay=spec.mode==='replay';
  for(const id of ['question','tag','assessment','evidence','log-toggle']) $(id).hidden=false;
  for(const id of ['preview','provenance','training']) $(id).hidden=!replay;
  if(replay) loadReference().catch(error=>{ $('chart').textContent=error.message; });
  $('tag').textContent=modes[spec.mode];
  metadata(['版本 '+skill.version,'运行 '+skill.task.slice(0,8),'已用 '+(spec.max_actions-skill.remaining)+' / '+spec.max_actions+' 次动作']);
  $('performance').hidden=!comparison;
  $('analysis').hidden=!comparison && !replay;
  const criterion=spec.criterion==='each'?'每个种子':'配对均值';
  const objective=spec.objective==='building'?'建筑 IoU':'四类 mIoU';
  $('question').textContent=['paired','replay'].includes(spec.mode)
    ? objective+' 均值须提升。按'+criterion+'判定，天空 IoU 最多下降 '+spec.max_drop_pp+' 个百分点。'
    : spec.request;
  $('path').replaceChildren();
  trail('任务已确认',modes[spec.mode]+' · '+skill.allowed.length+' 项可用检查');
  for(const event of v.timeline) {
    const detail=event.reflection===v.decision?'已记录逐图检查结果。':event.reflection;
    trail(names[event.action] || event.action,detail);
  }
  $('assessment').classList.toggle('caution',['hold','paused'].includes(v.state));
  $('status').textContent=v.options.length?'下一步 · '+names[v.options[0]]:v.decision;
  $('note').textContent=v.options.length?v.next_checks[v.options[0]][1]:'';
  $('runner').hidden=!v.options.length || !$('log-panel').hidden;
  $('allowance').textContent='剩余 '+skill.remaining+' 次动作';
  $('next').replaceChildren();
  $('suggestions').replaceChildren();
  if(!v.options.length){
    if(replay && v.state==='hold') referenceActions();
    else nextAction('查看实验报告',()=>navigate('reports'));
  }
  suggestion('查看证据',()=>$('evidence').scrollIntoView({behavior:'smooth'}));
  if(comparison && !replay) suggestion('种子差异',()=>$('inspect').click());
  if(replay && v.state!=='hold') suggestion('调整判据',()=>openSetup('replay'));
  if(!$('feed').hidden) $('feed').scrollTop=$('feed').scrollHeight;
  if(page==='reports') captureReport();
  if(monitorKey!==v.skill.task+':'+v.skill.version) {
    resetMonitor(); monitorKey=v.skill.task+':'+v.skill.version;
  }
  if(page==='progress') poll();
}
function resetMonitor() {
  consentSignature='';$('consents').hidden=true;$('requests').replaceChildren();
  $('monitor-error').textContent=''; cursor=0; monitorKey=''; views=[]; visualSignature=''; hiddenViews=new Set();
  $('act-log').textContent='等待本任务的决策记录。';drawViews();
}
function resetProgress() {
  $('allowed-tools').textContent='打开研究运行后可查看该任务允许的动作。';
  resetMonitor();
  reportView=null;
  $('full-report').hidden=true;
}
function drawViews(){
  const grid=$('visuals'),picker=$('view-picker');clearPlots(grid);picker.replaceChildren();
  $('live').hidden=!views.length;
  if(!views.length){grid.append(el('p','暂无训练采样或可视化帧。','muted'));return;}
  for(const view of views){
    const label=el('label',''),check=document.createElement('input');check.type='checkbox';check.checked=!hiddenViews.has(view.key);
    check.onchange=()=>{if(check.checked)hiddenViews.delete(view.key);else hiddenViews.add(view.key);drawViews();};
    label.append(check,document.createTextNode(' '+view.title));picker.append(label);
    if(!check.checked)continue;
    const fig=el('figure','');fig.append(el('figcaption',view.title));
    if(view.kind==='image'){const img=el('img','');img.alt=view.title;img.src=view.url;fig.append(img,el('small','第 '+view.step+' 步'));}
    if(view.kind==='series') drawCurve(fig,view.rows);
    grid.append(fig);
  }
  if(!grid.children.length) grid.append(el('p','请选择一个监控视图。','muted'));
}
$('columns').onchange=e=>$('visuals').dataset.layout=e.target.value;
let consentSignature='';
async function loadConsents(skill,key) {
  if(!providers['tools.requests']?.available)return;
  const scope={task:skill.task,version:skill.version};
  const result=await workspaceAPI.invoke('tools.requests',scope);
  if(monitorKey!==key)return;
  const requests=result.requests.filter(r=>['tools.search','tools.register'].includes(r.operation));
  const signature=JSON.stringify(requests);
  if(signature===consentSignature)return;
  consentSignature=signature;
  $('consents').hidden=!requests.length;$('requests').replaceChildren();
  for(const request of requests){
    const box=el('section','','tool'),status=el('p','','muted');
    box.append(el('h3',providers[request.operation].label),el('p',request.purpose),el('p',request.scope));
    if(request.source)box.append(el('small',[request.source,request.revision].filter(Boolean).join(' · ')));
    const choices=el('div','','actions');
    for(const [label,consent] of [['同意',true],['拒绝',false]]){
      const button=el('button',label);button.disabled=!providers[request.operation].available;
      button.onclick=async()=>{
        for(const b of choices.children)b.disabled=true;
        try{
          await workspaceAPI.invoke(request.operation,{...scope,request_id:request.id,consent});
          status.textContent='已记录决定，等待 Harness 更新。';
        }catch(error){status.textContent=error.message;for(const b of choices.children)b.disabled=false;}
      };
      choices.append(button);
    }
    box.append(choices,status);$('requests').append(box);
  }
}
async function poll(){
  if(polling || !current || page!=='progress' || document.hidden)return;
  const key=monitorKey,s=current.skill;polling=true;
  try{
    const [decisionResult,visualResult,consentsResult]=await Promise.allSettled([workspaceAPI.decisions(s.task,s.version,cursor),workspaceAPI.visuals(s.task,s.version),loadConsents(s,key)]);
    if(key!==monitorKey)return;
    const events=decisionResult.status==='fulfilled'?decisionResult.value:[];
    const log=$('act-log'),panel=$('log-panel'),follow=panel.scrollHeight-panel.clientHeight-panel.scrollTop<10;
    if(!cursor)log.textContent=events.length?'':'等待本任务的决策记录。';
    for(const event of events){
      if(event.id<=cursor)continue;
      const row=el('div','','record');
      row.append(el('time',new Date(event.time).toLocaleString()),el('b',({decision:'决策完成',succeeded:'Act 执行成功',failed:'Act 执行失败'})[event.phase]),el('small',(names[event.action] || event.action)+' · '+event.attempt.slice(0,8)));
      if(event.analysis)row.append(el('p',event.analysis));if(event.decision)row.append(el('p',event.decision));if(event.error)row.append(el('p',event.error));
      log.append(row);cursor=event.id;
    }
    while(log.children.length>500)log.firstElementChild.remove();
    if(follow)panel.scrollTop=panel.scrollHeight;
    const visuals=visualResult.status==='fulfilled'?visualResult.value:views;
    const signature=JSON.stringify(visuals);
    if(signature!==visualSignature){views=visuals;visualSignature=signature;drawViews();}
    $('monitor-error').textContent=[decisionResult,visualResult,consentsResult].filter(r=>r.status==='rejected').map(r=>r.reason.message).join(' · ');
  }catch(e){if(key===monitorKey)$('monitor-error').textContent='同步失败，稍后重试。'+e.message;}
  finally{polling=false;}
}
setInterval(poll,1500);

function captureReport(){
  reportView=current?structuredClone(current):null;
  const box=$('brief-report');box.replaceChildren();$('full-report').hidden=true;
  if(!reportView){
    $('downloads').hidden=true;
    $('source').hidden=true;
    if(research.active()) {research.report(box);return;}
    if(!comparison){research.emptyReport(box);return;}
    $('downloads').hidden=false;
    $('source').hidden=true;
    $('report').href='#report';
    reportView={reference:true,comparison,question:$('question').textContent,decision:$('note').textContent};
    box.append(el('h3','建筑语义分割 · 历史回放'),el('p',reportView.question),
      metricTable(comparison),el('p',reportView.decision));
    return;
  }
  const v=reportView;
  box.append(el('p',v.skill.limits.request),el('small','任务版本 '+v.skill.version+' · 截至第 '+v.timeline.length+' 步','muted'));
  const list=el('ol','');for(const e of v.timeline)list.append(el('li',(names[e.action] || e.action)+' · '+e.reflection));
  box.append(list);
  if(v.decision!==v.timeline.at(-1)?.reflection) box.append(el('p',v.decision));
  box.append(el('p',v.options.length?'待验证：'+v.options.map(a=>names[a]||a).join('、'):'本轮已结束。','muted'));
}
function snapshotText(v){
  return [v.skill.limits.request,'任务 '+v.skill.task+' · 版本 '+v.skill.version,'已完成动作 '+v.timeline.length,
    v.decision, ...v.timeline.flatMap(e=>['',e.ordinal+' · '+(names[e.action]||e.action),e.hypothesis,e.prediction,e.reflection,'证据 '+e.id]),
    '', '任务条件',JSON.stringify(v.skill.limits,null,2)].join('\n');
}
async function fullText(v){
  if(v.reference){
    const rows=Object.entries(metricsLabels).map(([key,label])=>{
      const m=v.comparison.metrics[key];
      return label+' '+percent(m.baseline)+' → '+percent(m.candidate)+'，变化 '+points(m.delta)+' 个百分点';
    });
    return ['VisionLab · 建筑语义分割 · 历史确认集','多图编码器 4/4 → 8/8',v.question,
      ...rows,v.decision,'证据摘要 '+v.comparison.evidence].join('\n');
  }
  const query=new URLSearchParams({version:v.skill.version,completed:v.timeline.length});
  const r=await fetch('/api/tasks/'+encodeURIComponent(v.skill.task)+'/report?'+query);
  if(r.status===409)return snapshotText(v);
  if(!r.ok)throw Error('报告读取失败，请稍后重试。');return r.text();
}
function download(text,type,name){
  const a=el('a','');a.href=URL.createObjectURL(new Blob([text],{type}));a.download=name;a.click();setTimeout(()=>URL.revokeObjectURL(a.href),1500);
}
async function getFull(save){
  const v=reportView;if(!v)return;
  try{const text=await fullText(v);if(v!==reportView)return;
    if(save)download(text,'text/plain','report-'+(v.skill?.task || 'reference')+'.txt');
    else{$('full-report').textContent=text;$('full-report').hidden=false;}
  }catch(e){$('full-report').textContent=e.message;$('full-report').hidden=false;}
}
$('full').onclick=()=>getFull(false);
$('report').onclick=e=>{e.preventDefault();getFull(true);};
$('export').onclick=()=>{if(reportView)download(JSON.stringify(reportView,null,2),'application/json','research-'+(reportView.skill?.task || 'reference')+'.json');};

function localAnswer(text){
  if(/下一步|建议|原因|判断|结论/.test(text)) return [$('status').textContent,$('note').textContent].join('。');
  if(/预算|额度|剩余/.test(text)) return current?'剩余 '+current.skill.remaining+' 次动作。':'历史示例只读，不消耗动作额度。';
  if(/种子|最差|退步/.test(text) && comparison){
    return '天空 IoU 变化（百分点）\n'+comparison.seeds.map((seed,i)=>
      '种子 '+seed+'   '+points(comparison.metrics.sky.by_seed[i])).join('\n');
  }
  if(/指标|成绩|结果|天空|建筑|iou|对比/i.test(text) && comparison) {
    return Object.entries(metricsLabels).map(([key,label])=>{
      const m=comparison.metrics[key];
      return label+'   '+percent(m.baseline)+' → '+percent(m.candidate);
    }).join('\n');
  }
  return '当前使用本地规则。可输入「下一步」「查看证据」「查看报告」或「剩余预算」。有配对数据时还可以查询「指标」和「种子差异」。';
}
$('message').onkeydown=e=>{
  if(e.key==='Enter' && !e.shiftKey && !e.isComposing){
    e.preventDefault();
    $('chat').requestSubmit();
  }
};
$('chat').onsubmit=e=>{
  e.preventDefault();
  const text=$('message').value.trim();
  if(!text)return;
  $('message').value='';
  if(/介入|接管|报告|简报/.test(text)){navigate('reports');return;}
  if(/查看证据/.test(text)){$('evidence').scrollIntoView();return;}
  if(text==='逐图诊断'&&!busy&&(!current || current.skill.limits.mode==='replay')){openSetup('diagnosis');return;}
  showLog(false);
  $('conversation').append(el('p',text,'ask'),el('p',localAnswer(text),'answer'));
  if(!$('feed').hidden) $('feed').scrollTop=$('feed').scrollHeight;
};
loadPorts();
catalog();
research.initialize();

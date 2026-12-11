const pages = {projects:'我的研究项目',progress:'研究进展',evidence:'实验与证据',reports:'实验报告',settings:'模型与工具'};
let page='projects', reportView=null, editing=null, monitorKey='', cursor=0, polling=false, visualSignature='', views=[];
let hiddenViews=new Set();
function navigate(next) {
  page=next;
  document.querySelectorAll('[data-panel]').forEach(panel=>panel.hidden=panel.dataset.panel!==next);
  document.querySelectorAll('[data-page]').forEach(button=>{
    if (button.dataset.page===next) button.setAttribute('aria-current','page');
    else button.removeAttribute('aria-current');
  });
  $('crumb').textContent=pages[next];
  if(next==='reports') captureReport();
  if(next==='progress') poll();
}
document.querySelectorAll('[data-page]').forEach(b=>b.onclick=()=>navigate(b.dataset.page));
function readLocal(key,fallback) {
  try { return JSON.parse(localStorage.getItem('visionlab:'+key)) ?? fallback; } catch { return fallback; }
}
function saveLocal(key,value) { localStorage.setItem('visionlab:'+key,JSON.stringify(value)); }
function briefs() {return readLocal('briefs',[]);}
function editBrief(item) {
  editing=item?.id || null;
  $('brief-form').reset(); $('brief-error').textContent='';
  for(const field of $('brief-form').elements) if(field.name) field.value=item?.[field.name] || '';
  $('brief-editor').showModal();
}
function listBriefs() {
  const target=$('brief-list'); target.replaceChildren();
  const items=briefs();
  if(!items.length) {
    const empty=el('div','','project-empty'), stages=el('div','','path');
    empty.append(el('h3','建立第一份研究任务书'),el('p','记录研究问题、仓库和数据版本，并约定什么证据足以验收结果。'));
    for(const text of ['研究资产','开放问题','复验条件']) stages.append(el('span',text));
    empty.append(stages); target.append(empty);
  }
  for(const item of items) {
    const btn=el('button','','brief-entry');
    btn.append(el('strong',item.name),el('small',item.question),el('small','草稿 · '+new Date(item.updated).toLocaleString()));
    btn.onclick=()=>editBrief(item); target.append(btn);
  }
}
$('new').onclick=()=>editBrief(null);
document.querySelectorAll('[data-close]').forEach(b=>b.onclick=()=>$(b.dataset.close).close());
$('brief-form').onsubmit=e=>{
  e.preventDefault(); const data=Object.fromEntries(new FormData(e.target));
  if(!data.name.trim() || !data.question.trim()) { $('brief-error').textContent='请填写项目名称和研究问题。'; return; }
  const item={...data,id:editing || crypto.randomUUID(),updated:Date.now()};
  try {saveLocal('briefs',[item,...briefs().filter(b=>b.id!==item.id)]);listBriefs();$('brief-editor').close();}
  catch { $('brief-error').textContent='浏览器未能保存，请检查存储空间或权限。'; }
};

const stages={clarify:'需求澄清',review:'任务书审查',research:'常规研究',strict:'高严谨度研究',verify:'独立复核',write:'报告撰写'};
const mappings=readLocal('routing',{});
const connections=readLocal('connections',[]);
const bindings={...mappings.providers};
for (const [stage,label] of Object.entries(stages)) {
  const row=el('div','','pair');
  const model=el('label',label+' · 模型'), input=document.createElement('input');
  input.name=stage;input.value=mappings[stage] || '';input.placeholder='模型标识';model.append(input);
  const provider=el('label','模型连接'), select=document.createElement('select');
  select.dataset.stage=stage;select.onchange=()=>bindings[stage]=select.value;provider.append(select);
  row.append(model,provider);$('role-fields').append(row);
}
function listConnections() {
  const box=$('connections');box.replaceChildren();
  for(const connection of connections){
    const btn=el('button',connection.provider+' · '+connection.protocol+' · '+connection.credential_ref,'entry');
    btn.onclick=()=>{for(const [key,value] of Object.entries(connection))$('connection-form').elements.namedItem(key).value=value;};
    box.append(btn);
  }
  for(const field of $('role-fields').querySelectorAll('select')){
    field.replaceChildren(new Option('待选择连接',''));
    for(const connection of connections)field.append(new Option(connection.provider,connection.provider));
    field.value=bindings[field.dataset.stage] || '';
  }
}
listConnections();
$('connection-form').onsubmit=e=>{
  e.preventDefault();
  const entry=Object.fromEntries(new FormData(e.target));entry.provider=entry.provider.trim();
  if(!entry.provider){$('connection-note').textContent='请输入连接名称。';return;}
  const next=[...connections.filter(c=>c.provider!==entry.provider),entry];
  try{
    saveLocal('connections',next);connections.splice(0,connections.length,...next);listConnections();
    $('connection-note').textContent='已保存连接草案，可在下方选择阶段模型。';e.target.reset();
  }catch{$('connection-note').textContent='连接草案保存失败。';}
};
$('routing').onsubmit=e=>{
  e.preventDefault();
  try {saveLocal('routing',{...Object.fromEntries(new FormData(e.target)),providers:bindings});$('route-note').textContent='已保存至当前浏览器，待模型路由接入后应用。';}
  catch { $('route-note').textContent='配置草案保存失败。'; }
};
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
  } catch(e) { $('ports').textContent=$('tools-list').textContent=e.message; }
}
function renderProgress(v) {
  $('allowed-tools').textContent='当前任务允许的动作 · '+v.skill.allowed.map(a=>names[a] || a).join('、');
  const path=$('path');path.replaceChildren(el('span','任务已确认'));
  for(const event of v.timeline) path.append(el('span',names[event.action] || event.action));
  if(v.options.length) path.append(el('span','待执行 · '+(names[v.options[0]] || v.options[0])));
  document.querySelectorAll('.context').forEach(n=>n.textContent=v.skill.limits.request+' · v'+v.skill.version);
  $('metric-empty').hidden=Boolean($('metrics').children.length);
  $('message').disabled=false;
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
  resetMonitor(); $('path').replaceChildren();$('metric-empty').hidden=false;
  $('chat-note').textContent='';$('message').value='';$('message').disabled=true;
  document.querySelectorAll('.context').forEach(n=>n.textContent='尚未选择运行');
  reportView=null; $('full-report').hidden=true;
}
function drawViews(){
  const grid=$('visuals'),picker=$('view-picker');grid.replaceChildren();picker.replaceChildren();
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
function drawCurve(fig,rows){
  const values=rows.flatMap(row=>row.slice(1).filter(Number.isFinite));
  if(!rows.length || !values.length)return;
  const ns='http://www.w3.org/2000/svg',svg=document.createElementNS(ns,'svg');
  svg.setAttribute('viewBox','0 0 300 105');svg.setAttribute('role','img');svg.setAttribute('aria-label','按实际步数绘制的训练和验证损失');
  const lo=Math.min(...values),hi=Math.max(...values),first=rows[0][0],last=rows.at(-1)[0];
  for(const [column,color] of [[1,'#175e56'],[2,'#7d579f']]){
    let d='',next='M';
    for(const row of rows){if(!Number.isFinite(row[column])){next='M';continue;}
      const x=4+(row[0]-first)/Math.max(last-first,1)*292,y=98-(row[column]-lo)/(hi-lo||1)*90;
      d+=next+x+' '+y+' ';if(next==='M')d+='l0.1 0 ';next='L';
    }
    const path=document.createElementNS(ns,'path');path.setAttribute('d',d);path.setAttribute('fill','none');path.setAttribute('stroke',color);path.setAttribute('stroke-width','2');path.setAttribute('stroke-linecap','round');svg.append(path);
  }
  fig.append(svg,el('small','步数 '+first+'–'+last+' · 训练（绿） / 验证（紫）'));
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
    const log=$('act-log'),follow=log.scrollHeight-log.clientHeight-log.scrollTop<10;
    if(!cursor)log.textContent=events.length?'':'等待本任务的决策记录。';
    for(const event of events){
      if(event.id<=cursor)continue;
      const row=el('div','','record');
      row.append(el('time',new Date(event.time).toLocaleString()),el('b',({decision:'决策完成',succeeded:'Act 执行成功',failed:'Act 执行失败'})[event.phase]),el('small',(names[event.action] || event.action)+' · '+event.attempt.slice(0,8)));
      if(event.analysis)row.append(el('p',event.analysis));if(event.decision)row.append(el('p',event.decision));if(event.error)row.append(el('p',event.error));
      log.append(row);cursor=event.id;
    }
    while(log.children.length>500)log.firstElementChild.remove();
    if(follow)log.scrollTop=log.scrollHeight;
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
  if(!reportView){box.textContent='打开运行后可查看逐轮观察和当前结论。';return;}
  const v=reportView;
  box.append(el('p',v.skill.limits.request),el('small','任务版本 '+v.skill.version+' · 截至第 '+v.timeline.length+' 步','muted'));
  const list=el('ol','');for(const e of v.timeline)list.append(el('li',(names[e.action] || e.action)+' · '+e.reflection));
  box.append(list,el('p',v.decision),el('p',v.options.length?'待验证：'+v.options.map(a=>names[a]||a).join('、'):'本轮已结束。','muted'));
}
function snapshotText(v){
  return [v.skill.limits.request,'任务 '+v.skill.task+' · 版本 '+v.skill.version,'已完成动作 '+v.timeline.length,
    v.decision, ...v.timeline.flatMap(e=>['',e.ordinal+' · '+(names[e.action]||e.action),e.hypothesis,e.prediction,e.reflection,'证据 '+e.id]),
    '', '任务条件',JSON.stringify(v.skill.limits,null,2)].join('\n');
}
async function fullText(v){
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
    if(save)download(text,'text/plain','report-'+v.skill.task+'.txt');
    else{$('full-report').textContent=text;$('full-report').hidden=false;}
  }catch(e){$('full-report').textContent=e.message;$('full-report').hidden=false;}
}
$('full').onclick=()=>getFull(false);
$('report').onclick=e=>{e.preventDefault();getFull(true);};
$('export').onclick=()=>{if(reportView)download(JSON.stringify(reportView,null,2),'application/json','research-'+reportView.skill.task+'.json');};
$('chat').onsubmit=e=>{
  e.preventDefault();if(!current)return;
  const text=$('message').value.trim();if(!text)return;
  if (/(?:我想|我要|我希望|我需要|我要求|请求|想要)(?:人工|手动|亲自)?(?:介入|接管)|^(?:介入|接管|生成报告|查看报告|看看报告|实验报告)[。！!？?]?$/.test(text)){
    $('message').value='';navigate('reports');return;
  }
  $('chat-note').textContent='通用对话服务待接入。当前支持主动请求介入或查看报告。';
};
listBriefs();resetProgress();loadPorts();catalog();resume();

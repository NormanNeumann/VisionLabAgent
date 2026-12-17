// Shared line icons. All drawing instructions are local constants.
const icons = {
  studio:'M3 3h7v10H3z M14 3h7v6h-7z M3 17h7v4H3z M14 13h7v8h-7z',
  folder:'M2.5 7V5a1 1 0 0 1 1-1H9l2.5 3h9a1 1 0 0 1 1 1v11a1 1 0 0 1-1 1h-17a1 1 0 0 1-1-1z M3 10h18',
  report:'M5 3h10l4 4v14H5z M14 3v5h5M9 12h6M9 16h5',
  settings:'M10 2h4l.6 2.5 2.1 1.2 2.5-.7 2 3.5-1.8 1.8v3.4l1.8 1.8-2 3.5-2.5-.7-2.1 1.2L14 22h-4l-.6-2.5-2.1-1.2-2.5.7-2-3.5 1.8-1.8v-3.4L2.8 8.5l2-3.5 2.5.7 2.1-1.2z M15.4 12a3.4 3.4 0 1 1-6.8 0 3.4 3.4 0 1 1 6.8 0',
  plus:'M5 12h14M12 5v14',close:'m6 6 12 12M6 18 18 6',
  pulse:'M2 12h5l3-9 4 18 3-9h5',
  image:'M5 3.5h14q2 0 2 2v13q0 2-2 2H5q-2 0-2-2v-13q0-2 2-2 M3 17l5-5 4 4 4-5 5 6 M10 8a1.4 1.4 0 1 1-2.8 0 1.4 1.4 0 1 1 2.8 0',
  expand:'M4 9V4h5m6 0h5v5M4 15v5h5m6 0h5v-5',
  arrows:'m8 8-4 4 4 4m8-8 4 4-4 4',bars:'M4 3v17h17 M9 15V9m5 6V4m5 11v-4',
  right:'m9 6 6 6-6 6',layers:'m12 3 10 5-10 5L2 8z M2 12l10 5 10-5M2 16l10 5 10-5',
  spark:'M10 4Q11 12 19 13Q11 14 10 22Q9 14 1 13Q9 12 10 4Z M19 2v6M16 5h6',
  history:'M3 11a9 9 0 1 1 2.5 7M3 5v6h6 M12 7v5l3 2',
  play:'M6 4v16l13-8z',send:'M12 20V4M5 11l7-7 7 7',
  chip:'M5 5h14v14H5z M9 9h6v6H9z M9 2v3m6-3v3m-6 14v3m6-3v3M2 9h3m-3 6h3m14-6h3m-3 6h3',
  upload:'M12 16V3m-5 5 5-5 5 5M4 15v5h16v-5',
  search:'M17 10a7 7 0 1 1-14 0 7 7 0 1 1 14 0m-2 5 6 6',
  check:'m5 12 4 4L19 6',down:'M5 5l14 14M7 19h12V7',up:'M5 19 19 5M7 5h12v12',
  database:'M3 6a9 3 0 0 0 18 0A9 3 0 0 0 3 6v12a9 3 0 0 0 18 0V6 M3 12a9 3 0 0 0 18 0',
  arrow:'M4 12h16m-6-6 6 6-6 6',warning:'M12 4 2 20h20zM12 10v4m0 3h.01',
};
function icon(name) {
  const svg = document.createElementNS('http://www.w3.org/2000/svg','svg');
  svg.setAttribute('viewBox','0 0 24 24');
  svg.setAttribute('class','icon');
  svg.setAttribute('aria-hidden','true');
  const path = document.createElementNS(svg.namespaceURI,'path');
  path.setAttribute('d',icons[name]);
  svg.append(path);
  return svg;
}
document.querySelectorAll('[data-icon]').forEach(node=>node.prepend(icon(node.dataset.icon)));

const preview = $('preview');
function previewMode(mode) {
  $('scene').dataset.mode = mode;
  $('divider').disabled = mode !== 'split';
  $('mask-label').textContent = mode === 'mask' ? '预测掩码' : '预测叠加';
  for (const button of $('display').children) {
    button.setAttribute('aria-pressed', String(button.dataset.mode === mode));
  }
}
for (const button of $('display').children) button.onclick = () => previewMode(button.dataset.mode);
$('divider').oninput = e => $('scene').style.setProperty('--split',e.target.value+'%');
$('arm').onchange = e => $('scene').classList.toggle('single',e.target.value === 'single');
function zoom(open) {
  preview.classList.toggle('zoom',open);
  document.body.classList.toggle('zoomed',open);
  $('expand').replaceChildren(icon(open?'close':'expand'));
  $('expand').title=open?'退出放大':'放大预览';
  $('expand').setAttribute('aria-label',$('expand').title);
  for (const node of document.querySelectorAll('header, .heading, .copilot, .canvas > :not(#preview)')) {
    node.inert = open;
  }
}
$('expand').onclick=()=>zoom(!preview.classList.contains('zoom'));
document.addEventListener('keydown',event=>{
  if(event.key==='Escape' && preview.classList.contains('zoom')) zoom(false);
});

let referenceData, comparison;
const metricsLabels = {miou:'四类 mIoU',building:'建筑 IoU',sky:'天空 IoU'};
function percent(value) { return (100*value).toFixed(2)+'%'; }
function points(value) { return (value>0?'+':'')+(100*value).toFixed(2); }
function showScores(result) {
  comparison = result;
  $('scorecards').replaceChildren();
  for(const [key,label] of Object.entries(metricsLabels)) {
    const metric=result.metrics[key];
    const line=el('div','','score');
    const value=el('strong',percent(metric.candidate));
    const change=el('span',points(metric.delta),metric.delta < 0 ? 'negative':'positive');
    change.prepend(icon(metric.delta < 0 ? 'down':'up'));
    line.append(el('span',label),value,change);
    $('scorecards').append(line);
  }
  $('scorecards').append(el('small','候选均值 · 相对基线变化（百分点）'));
  $('metrics').replaceChildren(metricTable(result));
}
$('inspect').onclick = () => {
  const table=el('table','');
  const head=table.createTHead().insertRow();
  for (const label of ['种子',...Object.values(metricsLabels)]) head.append(el('th',label));
  comparison.seeds.forEach((seed,index)=>{
    const row=table.insertRow();
    row.append(el('th',seed));
    for (const key of Object.keys(metricsLabels)) {
      const change=comparison.metrics[key].by_seed[index];
      row.append(el('td',points(change),change<0?'negative':'positive'));
    }
  });
  $('seed-table').replaceChildren(table);
  $('details').showModal();
};

// Each point represents a recorded step. Gaps in a live series stay visible.
function drawCurve(target,rows,labels=['训练损失','验证损失']) {
  const values=rows.flatMap(row=>row.slice(1).filter(Number.isFinite));
  if (!values.length) return;
  const legend=el('div','','curve-legend');
  const plot=el('div','','plot');
  const canvas=el('canvas','');
  canvas.setAttribute('role','img');
  canvas.setAttribute('aria-label',labels.join('、')+'，按实际训练步数');
  const hint=el('div','','tooltip');
  hint.hidden=true;
  const colors=['#3e60f6','#f59a52'];
  const columns=[1,2].filter(col=>rows.some(row=>Number.isFinite(row[col])));
  for(const col of columns) {
    const item=el('span',labels[col-1]);
    item.style.setProperty('--color',colors[col-1]);
    legend.append(item);
  }
  const low=Math.min(...values), high=Math.max(...values);
  const range=high-low || Math.abs(high)*0.1 || 1;
  const base=10**Math.floor(Math.log10(range/3));
  const tick=[1,2,2.5,5,10].find(n=>n*base>=range/3.5)*base;
  const floor=Math.floor(low/tick)*tick;
  const count=Math.max(1,Math.ceil((high-floor)/tick));
  const first=rows[0][0], last=rows.at(-1)[0];
  const precision=Math.min(8,Math.max(0,-Math.floor(Math.log10(tick)))+(tick/base===2.5?1:0));
  function paint() {
    const width=plot.clientWidth, height=plot.clientHeight;
    if(!width || !height) return;
    const scale=window.devicePixelRatio || 1;
    canvas.width=width*scale;
    canvas.height=height*scale;
    const ctx=canvas.getContext('2d');
    ctx.scale(scale,scale);
    ctx.font='11px Inter, system-ui, sans-serif';
    const left=ctx.measureText((floor+count*tick).toFixed(precision)).width+11;
    const bottom=height-24;
    const x=step=>left+(step-first)/(last-first||1)*(width-left-14);
    const y=value=>bottom-(value-floor)/(tick*count)*(bottom-12);
    ctx.fillStyle='#798499';
    ctx.textAlign='right';
    for(let i=0;i<=count;i++) {
      const value=floor+i*tick;
      ctx.fillText(value.toFixed(precision),left-9,y(value)+4);
      ctx.strokeStyle='#e8ebf2';
      ctx.setLineDash([3,3]);
      ctx.beginPath();ctx.moveTo(left,y(value));ctx.lineTo(width-10,y(value));ctx.stroke();
    }
    ctx.setLineDash([]);
    ctx.textAlign='center';
    const ticks=Math.min(rows.length,Math.max(2,Math.floor(width/65)));
    for(let i=0;i<ticks;i++){
      const step=rows[Math.round((rows.length-1)*i/Math.max(1,ticks-1))][0];
      ctx.fillText(step,x(step),height-4);
    }
    for(const col of columns){
      ctx.strokeStyle=colors[col-1];
      ctx.lineWidth=2.3;
      ctx.lineJoin='round';
      ctx.beginPath();
      let connected=false;
      for(const row of rows){
        if (!Number.isFinite(row[col])) {connected=false;continue;}
        if (connected) ctx.lineTo(x(row[0]),y(row[col]));
        else ctx.moveTo(x(row[0]),y(row[col]));
        connected=true;
      }
      ctx.stroke();
      if(rows.length<36) for(const row of rows){
        if(!Number.isFinite(row[col])) continue;
        ctx.fillStyle='white';
        ctx.beginPath();ctx.arc(x(row[0]),y(row[col]),3,0,Math.PI*2);ctx.fill();ctx.stroke();
      }
    }
    canvas.onpointermove=event=>{
      const distance=row=>Math.abs(x(row[0])-event.offsetX);
      const row=rows.reduce((a,b)=>distance(a)<distance(b)?a:b);
      hint.textContent=['Step '+row[0],...columns.map(col=>labels[col-1]+'  '+(row[col]?.toFixed(5)??'—'))].join('\n');
      hint.hidden=false;
      hint.style.left=Math.max(0,Math.min(width-hint.offsetWidth,x(row[0])+8))+'px';
    };
    canvas.onpointerleave=()=>hint.hidden=true;
  }
  plot.append(canvas,hint);
  target.append(legend,plot);
  plot.repaint=paint;
  plots.observe(plot);
}
const plots=new ResizeObserver(entries=>entries.forEach(entry=>entry.target.repaint()));
function clearPlots(target){
  for(const plot of target.querySelectorAll('.plot')) plots.unobserve(plot);
  target.replaceChildren();
}
function drawTraining(){
  const choice=$('seed').value;
  const rows=referenceData.training.filter(([seed])=>choice==='mean'|| String(seed)===choice);
  const steps=[...new Set(rows.map(row=>row[2]))].sort((a,b)=>a-b);
  const means=steps.map(step=>[step,...['multi','single'].map(arm=>{
    const scores=rows.filter(row=>row[1]===arm && row[2]===step);
    return scores.reduce((sum,row)=>sum+row[3],0)/scores.length;
  })]);
  clearPlots($('chart'));
  drawCurve($('chart'),means,['32 张训练图','1 张训练图']);
  $('chart').append(el('small','平均 L1 损失 · 训练步数'));
}
$('seed').onchange=drawTraining;
async function loadReference() {
  if (!referenceData) {
    referenceData=await workspaceAPI.read('/api/workbench/reference');
    $('seed').replaceChildren(new Option('种子均值','mean'));
    for (const seed of referenceData.comparison.seeds) $('seed').append(new Option('种子 '+seed,seed));
    drawTraining();
  }
  return referenceData;
}

function trail(title,detail) {
  const row=el('div','','milestone');
  const mark=el('span','','check');
  mark.append(icon('check'));
  row.append(mark,el('strong',title),el('p',detail));
  $('path').append(row);
}
function openSetup(mode){
  if(busy) return;
  const previous=current?.skill.limits;
  $('spec').reset();
  modeFields(mode);
  if (mode==='replay' && previous?.mode==='replay'){
    $('drop').value=previous.max_drop_pp;
    $('criterion').value=previous.criterion;
    $('objective').value=previous.objective;
    $('budget').value=previous.max_actions;
    $('request').value=previous.request;
  }
  $('editor').showModal();
}
function suggestion(label,action) {
  const button=el('button',label);
  button.onclick=action;
  $('suggestions').append(button);
}
function nextAction(label,action) {
  const button=el('button',label,'next-action');
  button.append(icon('arrow'));
  button.onclick=action;
  $('next').replaceChildren(button);
}
function metadata(parts){
  $('meta').replaceChildren(...parts.map(part=>el('span',part)));
}
function showLog(open) {
  $('log-toggle').setAttribute('aria-pressed',String(open));
  $('log-panel').hidden=!open;
  $('next').hidden=open;
  $('runner').hidden=open || !current?.options.length;
  $('feed').hidden=open;
  if(open) $('log-panel').scrollTop=$('log-panel').scrollHeight;
}
$('log-toggle').onclick=()=>showLog($('log-panel').hidden);
function resetAssistant(){
  showLog(false);
  for(const id of ['suggestions','conversation','next','path']) $(id).replaceChildren();
  $('message').value='';
  $('feed').scrollTop=0;
  $('runner').hidden=true;
  comparison=null;
}
function referenceActions(){
  nextAction('发起逐图诊断',()=>openSetup('diagnosis'));
  suggestion('查看种子差异',()=>$('inspect').click());
  suggestion('调整判据',()=>openSetup('replay'));
}
function referenceTitle(){
  $('title').textContent='建筑语义分割';
  $('tag').textContent='示例 · 历史回放';
  metadata(['ADE20K','56 张确认图','3 个随机种子','4/4 → 8/8']);
}
function showHome() {
  ++navigation;
  busy=loading=false;
  clearView();
  research.surface('welcome');
  $('error').textContent='';
  research.list();
  navigate('progress');
}
async function showExample() {
  const generation=++navigation;
  busy=false;
  loading=false;
  clearView();
  research.surface('run-view');
  referenceTitle();
  $('error').textContent='';
  $('question').hidden=$('tag').hidden=false;
  $('question').textContent='天空 IoU 最多下降 2 个百分点，可以把 4/4 配置换成 8/8 吗？';
  $('log-toggle').hidden=true;
  $('assessment').hidden=true;
  $('preview').hidden=false;
  $('training').hidden=false;
  $('provenance').hidden=false;
  $('evidence').hidden=true;
  $('analysis').hidden=true;
  navigate('progress');
  try {
    const result=await loadReference();
    if (generation!==navigation) return;
    showScores(result.comparison);
    const {miou,sky,building}=comparison.metrics;
    $('analysis').hidden=$('performance').hidden=$('evidence').hidden=false;
    trail('完成配对比较','四类 mIoU 从 '+percent(miou.baseline)+' 提高到 '+percent(miou.candidate)+'。');
    trail('检查类别变化','建筑 IoU 提升 '+(building.delta*100).toFixed(2)+' 个百分点。三个种子的天空 IoU 均下降。');
    $('assessment').hidden=false;
    $('assessment').classList.add('caution');
    $('status').replaceChildren(icon('warning'),'建议暂缓替换');
    $('note').textContent='天空 IoU 平均下降 '+Math.abs(sky.delta*100).toFixed(2)+' 个百分点，超出限降范围。先定位持续退步的样本。';
    referenceActions();
    $('events').replaceChildren(el('p','历史确认集 · 多图编码器 · 3 个配对种子','muted'));
    const provenance=el('a','查看原始实验与评测方法 ↗');
    provenance.href='https://github.com/NormanNeumann/single-image-segmentation-showcase/tree/44b976c68dbad504c02f9370a6618092a13ca75d/experiments';
    $('events').append(provenance);
    if(page==='reports') captureReport();
  } catch(error) {
    if(generation===navigation) $('error').textContent='无法读取历史实验。'+error.message;
  }
}
document.querySelectorAll('[data-home]').forEach(button=>button.onclick=()=>{
  if(busy)return;
  if(location.hash) history.pushState(null,'',location.pathname+location.search);
  showHome();
});

const screwBrief={
  name:'螺钉表面缺陷漏检诊断',
  question:'在正常品误报率不超过约定上限时，哪些螺钉缺陷最容易漏检？',
  repo:'https://github.com/open-edge-platform/anomalib',
  data:'MVTec AD · screw',
  criteria:'按缺陷类型核对漏检数和样本数，在封存样本上复验正常品误报率与单图耗时。',
  environment:'GCE T4 · PaDiM / ResNet-18',
};
for(const button of document.querySelectorAll('[data-example]')){
  button.onclick=()=>{
    if(busy) return;
    const mode=button.dataset.example;
    if(mode==='preview'){setLocation('example/segmentation'); showExample();}
    else if(mode==='screw') research.editBrief(screwBrief);
    else openSetup(mode);
  };
}

function renderFindings(view) {
  const panel=$('findings');
  panel.replaceChildren();
  const mode=view.skill.limits.mode;
  const screen=view.timeline.find(event=>event.action==='screen')?.result;
  const pixels=view.timeline.find(event=>event.action==='pixels')?.result;
  panel.hidden=false;
  if(!view.timeline.length) {
    const title=el('h2','研究计划');
    title.prepend(icon('layers'));
    panel.append(title);
    const checks=el('ol','','plan');
    for (const action of view.skill.allowed){
      const step=el('li','');
      step.append(el('strong',names[action]),el('p',view.next_checks[action]?.[0] || '按前一步结果决定是否执行。','muted'));
      checks.append(step);
    }
    panel.append(checks);
    return;
  }
  if(mode==='fixture'){
    panel.append(el('h2','合成样本准确率'));
    for(const event of view.timeline) {
      const row=el('div','','bar-row');
      const bar=el('meter','');
      bar.value=event.result.accuracy;
      row.append(el('span',names[event.action]),bar,el('b',percent(bar.value)));
      panel.append(row);
    }
    return;
  }
  if(!screen){panel.hidden=true;return;}
  panel.append(el('h2','跨种子表现 · '+screen.images+' 张确认图'));
  const strip=el('div','','strip');
  const legend=el('div','','legend');
  const groups=[
    ['持续提升',screen.positives,'#3b62ef'],
    ['涨跌不一',screen.images-screen.positives-screen.negatives,'#b8c7eb'],
    ['持续退步',screen.negatives,'#e57655']
  ];
  for(const [label,count,color] of groups){
    const part=el('div','');
    part.style.flex=count;
    part.style.background=color;
    const item=el('span',label+' '+count);
    item.style.setProperty('--color',color);
    legend.append(item);
    strip.append(part);
  }
  panel.append(strip,legend);
  if(!screen.delta)return;
  panel.append(el('h3','退步样本 · '+screen.image));
  const table=el('table','');
  const header=table.createTHead().insertRow();
  const labels=['种子','单图均值变化'];
  if(pixels?.available)labels.push('天空 IoU 变化','天空漏检像素增量');
  for(const label of labels) header.append(el('th',label));
  for(const [seed,value] of Object.entries(screen.delta)){
    const row=table.insertRow();
    row.append(el('th',seed),el('td',points(value),'negative'));
    if(pixels?.available){
      const rec=pixels.seeds[seed];
      const sky=rec.iou_delta.sky;
      row.append(el('td',sky==null?'—':points(sky),sky<0?'negative':''),
        el('td',rec.sky_false_negative_increase.toLocaleString()));
    }
  }
  const box=el('div','','metrics');
  box.append(table);
  panel.append(box,el('small','单图均值按图中出现的目标类别计算。IoU 变化以百分点计。'));
}

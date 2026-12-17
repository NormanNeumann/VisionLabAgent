const token = document.querySelector('meta[name="visionlab-session"]').dataset.token;
const $ = id => document.getElementById(id);

const modes = {paired:'四类分割复算', replay:'示例 · 建筑分割回放', diagnosis:'示例 · 街景逐图诊断', fixture:'示例 · 合成映射故障'};
const names = {screen:'跨种子反例筛选', pixels:'逐图混淆计数', compare:'配对指标复算', factorial:'双因素对照', verify:'独立进程复算', inspect:'检查混淆矩阵', repair:'修正类别映射', reverse:'反向复现故障'};
const defaults = {paired:'判断候选配置能否替换基线', replay:'复核 8/8 配置是否满足天空限降条件', diagnosis:'定位稳定退步样本的类别', fixture:'诊断合成类别映射故障'};
let current = null, busy = false, stop = false, nextAfter = null, navigation = 0, loading = false;
function el(tag, text, cls) {
  const node = document.createElement(tag);
  node.textContent = text;
  if (cls) node.className = cls;
  return node;
}
async function api(path, data, extraHeaders={}) {
  const options = data === undefined ? {} : {method:'POST', headers:{'Content-Type':'application/json','X-VisionLab':token,...extraHeaders}, body:JSON.stringify(data)};
  const response = await fetch('/api/tasks' + path, options);
  if (!response.ok) {
    const detail = (await response.json().catch(() => ({}))).detail;
    throw Error(typeof detail === 'string' ? detail : '请求失败（' + response.status + '）');
  }
  return response.json();
}
function controls() {
  for (const id of ['step','finish']) $(id).disabled = busy || !current?.options.length;
  for(const button of document.querySelectorAll('[data-home], [data-start], [data-example], [data-reference], [data-local], #next button, #suggestions button')) button.disabled = busy;
  $('create').disabled = busy;
  for (const button of $('history').querySelectorAll('button')) {
    button.disabled = busy;
    button.setAttribute('aria-current', String(button.dataset.task === current?.skill.task));
  }
}
function metricTable(result) {
  const table = el('table',''), head = table.createTHead().insertRow();
  for (const label of ['指标','基线','候选','变化（百分点）']) head.append(el('th',label));
  for (const [key,label] of [['building','建筑 IoU'],['sky','天空 IoU'],['miou','四类 mIoU']]) {
    const m = result.metrics[key], row = table.insertRow();
    row.append(el('th',label),el('td',(100*m.baseline).toFixed(2)+'%'),el('td',(100*m.candidate).toFixed(2)+'%'),
      el('td',(m.delta >= 0 ? '+' : '')+(100*m.delta).toFixed(2),m.delta < 0 ? 'negative' : ''));
  }
  return table;
}
function render(view) {
  research.surface('run-view');
  current = view;
  const s = view.skill, spec = s.limits, resource = '/api/tasks/' + encodeURIComponent(s.task);
  $('title').textContent = spec.request;
  $('metrics').replaceChildren();
  $('events').replaceChildren();
  for (const event of view.timeline) {
    const block = el('section','','line');
    block.append(el('h3',event.ordinal+' · '+names[event.action]),el('p',event.hypothesis),el('p','事前预测 · '+event.prediction),el('p',event.reflection));
    const details = el('details','');
    details.append(el('summary','查看原始证据'),el('pre',JSON.stringify(event.result,null,2)));
    block.append(details);
    $('events').append(block);
    if (event.action === 'compare') {
      showScores(event.result);
      const differences = event.result.metrics.sky.by_seed;
      const index = differences.indexOf(Math.min(...differences));
      $('metrics').append(el('p','天空变化最小的种子 '+event.result.seeds[index]+'：'+(100*differences[index]).toFixed(2)+' 个百分点。','muted'));
    }
  }
  renderFindings(view);
  $('downloads').hidden = false;
  renderProgress(view);
  $('source').hidden = spec.mode !== 'paired';
  $('source').href = resource + '/source.csv?version=' + s.version;
  $('source').download = 'source-' + s.task + '.csv';
  $('report').href = resource + '/report?version=' + s.version + '&completed=' + view.timeline.length;
  $('report').download = 'report-' + s.task + '.txt';
  controls();
}
function clearView() {
  current = null;
  resetProgress();
  resetAssistant();
  $('title').textContent = '尚未打开运行';
  $('status').textContent = '从项目列表打开一次研究运行，查看真实进度。';
  for (const id of ['meta','note','metrics','events']) $(id).replaceChildren();
  $('findings').hidden=true;
  $('downloads').hidden = true;
  controls();
}
async function catalog(reset=true) {
  try {
    const page = await api('?after='+encodeURIComponent(reset ? '' : nextAfter));
    if (reset) $('history').replaceChildren();
    for (const item of page.items) {
      const button = el('button','','entry');
      button.dataset.task = item.task;
      button.append(el('strong',item.request),el('small',modes[item.mode]+' · '+item.task.slice(0,8)));
      button.onclick = () => openTask(item.task);
      $('history').append(button);
    }
    if (!$('history').children.length) $('history').append(el('p','暂无工具运行记录','muted'));
    nextAfter = page.next_after;
    $('more').hidden = !nextAfter;
    $('catalogError').textContent = '';
    controls();
  } catch (e) { $('catalogError').textContent = e.message; }
}
$('more').onclick = async () => { $('more').disabled = true; await catalog(false); $('more').disabled = false; };
function setLocation(task) {
  const hash = '#' + encodeURIComponent(task);
  if (location.hash !== hash) history.pushState(null,'',hash);
}
async function openTask(task, push=true) {
  const generation = ++navigation;
  clearView();
  for(const id of ['preview','analysis','evidence','provenance','assessment','question','tag']) $(id).hidden=true;
  research.surface('run-view');
  $('title').textContent='正在读取研究运行…';
  navigate('progress');
  loading = true; busy = true; controls(); $('error').textContent = '';
  try {
    const view = await api('/'+encodeURIComponent(task));
    if (generation === navigation) {
      render(view);
      if (push) setLocation(task);
    }
  } catch (e) { if (generation === navigation) { $('title').textContent='无法打开运行'; $('error').textContent = e.message; } }
  finally { if (generation === navigation) { busy=false; loading=false; controls(); } }
}
function resume() {
  stop = true;
  if (busy && !loading) return;
  try {
    const task = decodeURIComponent(location.hash.slice(1));
    if (task === 'models'){showHome();navigate('settings');}
    else if (task === 'example/segmentation') showExample();
    else if (task.startsWith('local/')) research.open(task.slice(6), false);
    else if (task) openTask(task,false);
    else showHome();
  } catch { $('error').textContent = '任务地址无效'; }
}
window.addEventListener('hashchange',resume);
let creationKey = crypto.randomUUID();
$('spec').oninput = () => { creationKey = crypto.randomUUID(); };
$('close').onclick = () => $('editor').close();
function modeFields(mode) {
  creationKey = crypto.randomUUID();
  $('formError').textContent = '';
  $('mode').value = mode;
  $('tool-title').textContent = modes[mode];
  $('tool-context').textContent = {
    paired:'专用模板 · 基于四类分割指标，检查候选配置能否替换基线。',
    replay:'内置示例 · 在历史确认集上重新计算，不会启动训练。',
    diagnosis:'内置示例 · 仅检查示例数据中的街景图像与冻结预测。',
    fixture:'内置示例 · 从合成数据检查并反向复现类别映射故障。'
  }[mode];
  $('importBox').hidden = $('file').disabled = mode !== 'paired';
  $('controls').hidden = !['paired','replay'].includes(mode);
  $('drop').disabled = $('controls').hidden;
  $('budget').value = ['paired','diagnosis'].includes(mode) ? 2 : 3;
  $('request').value = defaults[mode];
}
$('spec').onsubmit = async e => {
  e.preventDefault();
  if (busy) return;
  busy=true; controls(); $('formError').textContent='';
  try {
    const mode=$('mode').value;
    const body={mode,request:$('request').value.trim(),objective:$('objective').value,criterion:$('criterion').value,max_drop_pp:Number($('drop').value),max_actions:Number($('budget').value)};
    if (mode==='paired') {
      const file=$('file').files[0];
      if (!file || file.size > 512*1024) throw Error('请选择不超过 512 KiB 的 UTF-8 CSV');
      body.source_csv = new TextDecoder('utf-8',{fatal:true,ignoreBOM:true}).decode(await file.arrayBuffer());
    }
    const view=await api('',body,{'Idempotency-Key':creationKey});
    ++navigation; clearView(); navigate('progress'); setLocation(view.skill.task); render(view);
    $('error').textContent=''; $('editor').close();
    await catalog();
  } catch (err) { $('formError').textContent=err.message; }
  finally { busy=false; controls(); }
};
async function advance(all) {
  if (busy || !current?.options.length) return;
  const task=current.skill.task, hash=location.hash;
  busy=true; stop=false; controls();
  $('pause').hidden=!all; $('error').textContent='';
  try {
    do {
      const view=await api('/'+encodeURIComponent(task)+'/advance',{version:current.skill.version,completed:current.timeline.length});
      render(view);
    } while (all && !stop && current.options.length && hash===location.hash);
  } catch (e) { $('error').textContent=e.message; }
  finally { busy=false; $('pause').hidden=true; controls(); if (hash!==location.hash) resume(); }
}
$('step').onclick=()=>advance(false);
$('finish').onclick=()=>advance(true);
$('pause').onclick=()=>{stop=true; $('pause').hidden=true;};

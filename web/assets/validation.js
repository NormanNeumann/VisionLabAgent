// Only this view knows the v0.3 schema. It never creates a study or launches work.
function readoutCase(record){
  const contract={metric:'读对数',direction:'max',tolerance:0,reference:null};
  const rounds=[];
  for(const s of record.steps){
    const plan=s.plan,r=s.result,verify=plan.action==='verify';
    const metrics=v=>({'读对数':v.correct,'新增失败':v.lost,'拒读数':v.reject,'误读数':v.wrong,'P95 (ms)':v.p95_ms});
    if(verify)rounds.push({phase:'verify_base',variant:rounds[0].variant,split:'新编码 · 528 张',
      points:[],metrics:metrics(r.fresh_base),note:'在新分区重新测量原基线。'});
    const names={zoom2:'两倍放大',smooth:'直接替换为降噪',fallback:'仅拒读后降噪重试'};
    const variant={key:plan.recipe,change:names[plan.recipe],hypothesis:plan.hypothesis,config:{}};
    const base=verify?r.fresh_base:r.reference,v=r.score,delta=v.correct-base.correct;
    rounds.push({phase:verify?'verify_trial':plan.action==='inspect'?'baseline':'trial',variant,
      split:verify?'新编码 · 528 张':'开发集 · 528 张',points:[],metrics:metrics(v),note:plan.reason,
      comparison:plan.action==='inspect'?null:{safe:!v.lost&&!v.wrong,comparable:delta>=0,better:delta>0}});
  }
  return {contract,rounds,outcome:{summary:record.message,reproduction:'历史结果回放 · 每组 48 个编码。仅核对配对结果，未设延迟门槛。'}};
}

if(typeof module!=='undefined')module.exports={readoutCase};
else $('v4-case').onclick=async()=>{
  const host=$('v4-records');
  host.hidden=!host.hidden;
  $('v4-case').setAttribute('aria-expanded',String(!host.hidden));
  if(!host.hidden){
    const loopHost=$('loop-demo');
    if(loopHost){loopHost.hidden=true;$('open-loop-demo')?.setAttribute('aria-expanded','false');}
    const govHost=$('gov-demo');
    if(govHost){govHost.hidden=true;$('open-gov-demo')?.setAttribute('aria-expanded','false');}
  }
  if(host.hidden||host.dataset.loaded)return;
  host.textContent='正在读取已有结果…';
  try{
    const [archive,confirmed]=await Promise.all([workspaceAPI.read('/api/workbench/reference'),researchAPI('/loop-examples/confirmed')]);
    const t=readoutCase(confirmed),first=el('div',''),second=el('div','');
    const pick=el('select',''),slider=el('input',''),progress=el('div',''),metric=el('select',''),comparison=el('div','');
    pick.setAttribute('aria-label','历史训练组');slider.setAttribute('aria-label','历史采样位置');
    slider.type='range';slider.min=1;slider.step=1;
    for(const key of new Set(archive.training.map(x=>x[0]+' / '+x[1])))pick.add(new Option('种子 '+key,key));
    function draw(){
      const rows=archive.training.filter(x=>x[0]+' / '+x[1]===pick.value).sort((a,b)=>a[2]-b[2]);
      slider.max=rows.length;
      const points=rows.slice(0,+slider.value).map(x=>({step:x[2],total:rows.at(-1)[2],metrics:{mean_l1:x[3]}}));
      progress.replaceChildren(telemetry.live({status:'历史回放',rounds:[{phase:'baseline',variant:{key:pick.value,change:'建筑分割 · 训练记录'},points,metrics:{},split:'历史样本'}]}));
    }
    pick.onchange=slider.oninput=draw;
    slider.value=4;draw();
    metric.setAttribute('aria-label','读码对比指标');
    for(const k of telemetry.fields(t.rounds))metric.add(new Option(k,k));
    metric.onchange=()=>comparison.replaceChildren(telemetry.review(t,metric.value));metric.onchange();
    first.append(el('h2','训练中 · 拖动查看采样'),el('p','历史训练损失，保留真实步号。','muted'),pick,slider,progress);
    second.append(el('h2','实验后 · 分区比较'),el('p','切换指标，展开各轮查看假设与代价。','muted'),metric,comparison);
    host.replaceChildren(first,second);host.dataset.loaded='true';
    host.scrollIntoView({block:'nearest'});
  }catch(e){host.textContent=e.message;}
};

// A single, bounded, cloud-only task. User and provider strings are always text.
function researchLoop(item=null) {
  const base=item?'/items/'+encodeURIComponent(item.id)+'/loops':'';
  const pathFor=key=>key.startsWith('examples/')?'/loop-'+key:base+'/'+key;
  const panel=el('article','','vl-loop'), head=el('div','','vl-bar');
  const title=el('h2','自主研究'), history=el('select','');
  history.setAttribute('aria-label','研究运行记录');
  title.prepend(icon('layers'));head.append(title,el('small','ZXing  ·  v0.3','vl-tag'));
  const desc=el('p','合成 Data Matrix 读码 · 对照、实验、独立复验。验收只依据本次委托的数值门槛，不自动替换配置。','muted');
  const content=el('div',''), note=el('p','','error'),bar=el('div','','vl-bar');
  note.setAttribute('role','alert');
  bar.append(history,button('刷新',()=>list(history.value),'quiet'));
  panel.append(head,desc,bar,note,content);
  const label={planning:'生成计划',consulting:'询问主 Agent',running:'云端执行',paused:'已暂停',waiting:'待批准',blocked:'规划受阻',
    uncertain:'待取回',interrupted:'已中断',candidate:'通过复验',hold:'保留基线',cancelled:'已取消',invalid:'证据无效',stale:'版本已变更',expired:'已超时'};
  const actionName={inspect:'基线',experiment:'实验',ablate:'消融',verify:'新编码复验'};
  const recipes={zoom2:'放大 2 倍',zoom3:'放大 3 倍',smooth:'降噪 ×2',smooth3:'降噪 ×3',stretch:'拉伸 ×2',median:'中值滤波 ×2',sharpen:'锐化 ×2',fallback:'仅拒读后降噪'};
  const controlNames={approve:'批准这一步',recover:'仅取回结果',rules:'改用规则继续',resume:'继续研究',cancel:'取消后续动作',pause:'完成本步后暂停'};
  const next={planning:'resume',running:'recover',consulting:'rules',paused:'resume',waiting:'approve',uncertain:'recover',blocked:'rules'};
  let timer, serial=0;
  function fail(e){note.textContent=e.message||'请求失败，请刷新。';}
  function select(options){
    const s=el('select','');for(const [key,text] of Object.entries(options))s.add(new Option(text,key));return s;
  }
  function field(box,name,node){
    const line=el('label','');line.append(el('span',name),node);box.append(line);return node;
  }
  function check(box,name){
    const row=el('label','','vl-check'), c=el('input','');c.type='checkbox';c.required=true;
    row.append(c,el('span',name));box.append(row);return c;
  }
  function configure(){
    const form=el('form',''),grid=el('div','','vl-grid'),extra=el('div','','vl-grid'), cloud=el('div','','vl-grid');
    form.append(el('p','基线先直接解码，拒读再放大 2 倍。每组 48 个编码 × 11 种条件。开发集达标后冻结配方，换新编码复验。','vl-info'),grid);
    const mode=field(grid,'控制方式',select({auto:'自动推进',step:'逐步批准'}));
    const planner=field(grid,'实验选择',select({rules:'证据规则 · 无模型费用',main:'主 Agent · 需授权',team:'主 Agent + 按需委派'}));
    function number(box,title,value,min,max,step=1){
      const n=el('input','');Object.assign(n,{type:'number',min,max,step,value,required:value!==''});
      return field(box,title,n);
    }
    const gain=number(grid,'最少净增读对（张）',1,1,528), lost=number(grid,'最多新增失败（张）',0,0,528);
    const limit=number(grid,'动作上限（含复验）',7,3,8),minutes=number(grid,'总时限（分钟）',10,1,30);
    const patience=number(grid,'连续无改善上限',3,1,6),p95=number(grid,'P95 上限（毫秒）','',0.001,10000,'any');
    p95.placeholder='可选';
    const modelBox=el('div','','vl-info'),who=el('p','');const roles=el('small','');modelBox.append(who,roles,extra);
    const calls=number(extra,'最多调用次数',3,1,8);
    const share=check(modelBox,'允许向上述连接发送研究问题、验收说明、门槛与指标摘要。委派时同连接的专家可接收摘要，主 Agent 可接收专家意见。按实际调用计费。');
    let route;
    planner.onchange=()=>{
      route=models.profile('main');const active=planner.value!=='rules';
      modelBox.hidden=calls.disabled=share.disabled=!active;share.checked=false;
      roles.textContent=planner.value==='team'&&route?'同连接可选角色（每轮至多两位，含汇总最多四次调用） · '+(Object.keys(stages).filter(k=>k!=='main'&&models.profile(k)?.id===route.id).map(k=>stages[k]).join('、')||'无'):'';
      who.textContent=route&&!route.missing?[route.name,route.model,route.url].join(' · '):'请先配置主 Agent 连接，再重新选择。';
    };
    planner.onchange();
    const target=el('p','正在检查运行环境…','muted');
    const vm=field(cloud,'已有实例',el('input','')), zone=field(cloud,'可用区',el('select',''));
    vm.required=zone.required=true;vm.placeholder='输入或查找实例';
    const options=el('div','','vl-bar'),permission=el('div',''),submit=el('button','提交研究委托','primary');
    const allow=check(permission,'授权将固定脚本和合成数据生成器传到所选实例。误读不得增加。任务计时包含审批等待，结束后不会关机。');
    const scan=button('查找运行中实例',async()=>{
      options.replaceChildren();scan.disabled=true;note.textContent='';
      try{
        const data=await researchAPI('/runtime/instances',{});
        if(data.project!==project)throw Error('云项目已变更，请刷新。');
        for(const x of data.instances)options.append(button(x.vm+' · '+x.zone+' · '+x.device,()=>{
          vm.value=x.vm;zone.value=x.zone;allow.checked=false;
        },'quiet'));
        if(!data.instances.length)options.append(el('small','没有符合条件的运行中实例。'));
      }catch(e){fail(e);}finally{scan.disabled=false;}
    },'quiet');
    form.append(modelBox,target,cloud,scan,options,permission,submit);
    content.replaceChildren(form);
    let project='',requestId;
    submit.disabled=scan.disabled=true;
    form.oninput=e=>{requestId=null;if(e.target!==allow)allow.checked=false;};
    researchAPI('/runtime').then(c=>{
      if(!c.cloud_only)throw Error('工作台版本过旧，请重启服务。');
      project=c.project;for(const z of c.zones)zone.add(new Option(z,z));
      target.textContent=project+' · 仅限私网 GCE / IAP。使用 CPU，挂载的 GPU 仍可能计费。';
      submit.disabled=scan.disabled=false;
    }).catch(fail);
    form.onsubmit=async e=>{
      e.preventDefault();note.textContent='';submit.disabled=true;
      try{
        const main=planner.value!=='rules';
        if(main&&(!route||route.missing||route.route!==models.profile('main')?.route))throw Error('请重新选择已配置的主 Agent。');
        requestId ||= crypto.randomUUID().replaceAll('-','');
        const res=await researchAPI(base,{id:requestId,revision:item.revision,project,vm:vm.value.trim(),zone:zone.value,
          mode:mode.value,planner:planner.value,authorize_upload:allow.checked,gain:+gain.value,max_lost:+lost.value,
          max_steps:+limit.value,minutes:+minutes.value,patience:+patience.value,max_p95_ms:p95.value?+p95.value:null,
          max_calls:main?+calls.value:0,share_summary:main&&share.checked,route:main?route.route:''});
        await list(res.id);
      }catch(e){fail(e);}finally{submit.disabled=false;}
    };
  }
  function render(run,key){
    const demo=key.startsWith('examples/'), spec=run.spec, live=run.live;
    const wasOpen=new Set([...content.querySelectorAll('details[open]')].map(x=>x.dataset.id));
    const box=el('div',''),banner=el('div','','vl-info'),buttons=el('div','','vl-bar');
    const state=run.interrupted_from||run.status;
    if(!demo&&run.spec.revision===item?.revision){panel.snapshot=run;if(page==='reports')captureReport();}
    banner.append(el('strong',(demo?'只读回放 · ':'')+label[run.status]),el('p',run.message));
    banner.append(el('small',demo?'来自 GCP Cloud Shell CPU · 独立示例，不写入本项目，不使用 IAP':spec.project+' / '+spec.zone+' / '+spec.vm+' · 版本 '+spec.revision));
    box.append(banner);
    const meter=el('div','','vl-metrics');
    const metric=(text,value)=>{const col=el('div','');col.append(el('small',text),el('strong',value));meter.append(col);};
    metric('完成动作',run.steps.length+' / '+spec.max_steps);metric('模型调用',run.calls+' / '+spec.max_calls);
    const last=run.steps.at(-1)?.result;
    metric(last?.fresh_base?'新编码读对':'本轮读对',last?last.score.correct+' / 528':'—');
    metric(last?.fresh_base?'复验新增失败':'新增失败',last?last.score.lost:'—');
    box.append(meter,el('p','净增 ≥ '+spec.gain+' 张 · 新增失败 ≤ '+spec.max_lost+' 张 · 误读不增加 · P95 '+(spec.max_p95_ms?'≤ '+spec.max_p95_ms+' ms':'未设上限')+' · '+spec.minutes+' 分钟','muted'));
    function step(p,index,s){
      const row=el('details','','vl-point');row.dataset.id=String(index);
      row.open=wasOpen.has(row.dataset.id)||!s;
      const summary=el('summary',(index+1)+'　'+actionName[p.action]+' · '+recipes[p.recipe]);
      row.append(summary,el('p',p.reason),el('p','假设 · '+p.hypothesis),el('p','预测 · '+p.prediction),el('p','反证条件 · '+p.falsification));
      if(s){
        const r=s.result,v=r.score,ref=r.fresh_base||r.reference;
        summary.append(el('strong',ref.correct+' → '+v.correct));
        row.append(el('p','挽回 '+v.won+'　新增失败 '+v.lost+'　拒读 '+v.reject+'　误读 '+v.wrong),
          el('p','P95 '+ref.p95_ms.toFixed(3)+' → '+v.p95_ms.toFixed(3)+' ms　'+(r.fresh_base?(r.consistent?'逐图复算一致':'复算出现分歧'):'')),
          el('p','失败分组 · '+(Object.entries(v.failures).map(([k,n])=>k+' × '+n).join(' / ')||'无')));
        if(v.regressed.length)row.append(el('p','新增失败 · '+v.regressed.join('、')));
        if(v.recovered.length)row.append(el('p','挽回 · '+v.recovered.join('、')));
        row.append(el('small',({main:'主 Agent',team:'主 Agent + '+p.reviewers?.map(k=>stages[k]).join('、'),rules:'证据规则',harness:'固定流程'})[s.source]+' · SHA-256 '+s.hash));
      }
      box.append(row);
      if(s)box.append(el('p',s.reflection,'vl-note'));
    }
    run.steps.forEach((s,i)=>step(s.plan,i,s));
    if(run.pending&&next[state])step(run.pending,run.steps.length);
    if(run.replication){
      const data=run.replication,v=data.total,group=el('div','','vl-replicas');
      group.append(el('h3','固定配方 · 另取 '+data.codes+' 个编码'),
        el('p',data.passed+'/5 组通过　拒读 '+v.base_reject+' → '+v.reject+'　误读 '+v.wrong+'　新增失败 '+v.lost));
      const table=el('table',''),head=el('tr','');
      for(const h of ['种子','基线','读对','挽回','P95（毫秒）'])head.append(el('th',h));
      table.append(head);
      for(const r of data.rows){
        const tr=el('tr','');
        for(const value of [r.seed,r.base,r.correct,'+'+r.recovered,r.p95.toFixed(3)])tr.append(el('td',value));
        table.append(tr);
      }
      group.append(table,el('small',v.n+' 张合成图，'+data.improved_codes+' 个编码有改善。每个编码下 11 张图相关。此处未设延迟上限。'));
      box.append(group);
    }
    if(run.attempts?.length){
      const record=el('details','','vl-point');record.dataset.id='attempts';record.open=wasOpen.has('attempts');
      record.append(el('summary','提交与取回记录 · '+run.attempts.length));
      for(const a of run.attempts)record.append(el('p','第 '+a.ordinal+' 步 · '+a.operation+' · '+a.state+
        (a.ended?' · '+(a.ended-a.started).toFixed(2)+' 秒':' · 尚无结束时间')));
      record.append(el('small','包含上传与回传时间。云账单以实际用量为准。'));box.append(record);
    }
    async function control(action){
      clearTimeout(timer);
      for(const b of buttons.children)b.disabled=true;
      try{await researchAPI(base+'/'+key+'/control',{action,seq:run.seq});await show();}
      catch(e){fail(e);for(const b of buttons.children)b.disabled=false;}
    }
    if(!demo&&next[state]){
      const a=live?'pause':next[state];
      if(!run.intent||!live)buttons.append(button(controlNames[a],()=>control(a),'primary'));
      if(run.intent!=='cancel'||!live)buttons.append(button(controlNames.cancel,()=>control('cancel')));
      box.append(el('small','截止 '+new Date(run.deadline*1000).toLocaleString('zh-CN')+' · 暂停与取消在动作边界生效。'));
    }
    buttons.append(button('导出报告',async()=>{
      try{download(await researchAPI(pathFor(key)+'/report'),'text/markdown',run.id+'.md');}catch(e){fail(e);}
    },'quiet'),button('证据 JSON',()=>download(JSON.stringify(run,null,2),'application/json',run.id+'.json'),'quiet'));
    box.append(buttons);content.replaceChildren(box);
    if(!demo)history.selectedOptions[0].textContent=caption({revision:spec.revision,status:run.status,created:run.created});
  }
  function caption(r){return label[r.status]+' · v'+r.revision+' · '+new Date(r.created*1000).toLocaleString('zh-CN',{hour12:false});}
  async function show(){
    clearTimeout(timer);const marker=++serial,key=history.value;note.textContent='';
    if(!key){configure();return;}
    if(key==='intro'){
      content.replaceChildren(el('p','暂无委托。可新建云端任务，或在上方查看两次实测回放。','vl-info'));
      return;
    }
    try{
      const run=await researchAPI(pathFor(key));
      if(marker!==serial||!panel.isConnected)return;
      render(run,key);
      if(run.live)timer=setTimeout(()=>{if(panel.isConnected)show();},2500);
      else if(['waiting','paused','blocked'].includes(run.status))timer=setTimeout(()=>{if(panel.isConnected)show();},Math.max(1500,run.deadline*1000-Date.now()+500));
    }catch(e){if(marker===serial)fail(e);}
  }
  async function list(prefer){
    clearTimeout(timer);const marker=++serial;
    try{
      const rows=item?await researchAPI(base):[];if(marker!==serial)return;
      history.replaceChildren();
      if(item){
        if(!rows.length)history.add(new Option('查看实测回放','intro'));
        history.add(new Option('新建云端委托',''));
      }
      for(const r of rows)history.add(new Option(caption(r),r.id));
      history.add(new Option('实测回放 01 · 六项替换均未通过','examples/first-run'));
      history.add(new Option('实测回放 02 · 拒读重试通过复验','examples/confirmed'));
      history.value=prefer??rows[0]?.id??(item?'intro':'examples/confirmed');
      await show();
    }catch(e){fail(e);}
  }
  history.onchange=()=>{content.replaceChildren();show();};
  const start=button('新建委托',()=>{history.value='';show();},'quiet');
  if(item)bar.append(start);list();return panel;
}

$('open-loop-demo').onclick=()=>{
  const host=$('loop-demo');
  if(!host.childElementCount)host.append(researchLoop());
  host.hidden=!host.hidden;
  $('open-loop-demo').setAttribute('aria-expanded',String(!host.hidden));
  if(!host.hidden){
    const v4Host=$('v4-records');
    if(v4Host){v4Host.hidden=true;$('v4-case')?.setAttribute('aria-expanded','false');}
    const govHost=$('gov-demo');
    if(govHost){govHost.hidden=true;$('open-gov-demo')?.setAttribute('aria-expanded','false');}
    host.scrollIntoView({block:'nearest'});
  }
};

// The project workspace, model dialogue and reports share the same versioned records.
const research=(()=>{
  let records=[], selected=null, snapshot=null;
  const studies=()=>records.filter(r=>r.kind==='study');
  const experiments=id=>records.filter(r=>r.kind==='experiment'&&(!id||r.project===id));
  const source=r=>researchAPI('/items/'+r.id+'/'+r.revision+'/source');
  const when=r=>new Date(r.updated).toLocaleString('zh-CN',{hour12:false});
  const label=r=>r.kind==='study'?'研究项目':r.source==='csv'?'CSV 实验':'手动记录';
  function surface(id){
    for(const key of ['welcome','overview','run-view'])$(key).hidden=key!==id;
    if(id!=='overview'){selected=null;snapshot=null;$('overview').replaceChildren();}
  }
  function entries(target,items,empty){
    target.replaceChildren();
    if(!items.length){
      const blank=el('div','','empty-state');
      blank.append(icon('folder'),el('p',empty));
      target.append(blank);return;
    }
    for(const item of items){
      const note=item.kind==='study'?item.question:studies().find(s=>s.id===item.project)?.name||'独立实验';
      const row=button('',()=>open(item.id),'item-row');
      row.dataset.local=item.id;
      const name=el('div','');
      name.append(el('strong',item.name),el('small',label(item)+' · '+note));
      row.append(icon(item.kind==='study'?'folder':'bars'),name,el('small',when(item)),icon('right'));
      target.append(row);
    }
  }
  function list(){
    entries($('recent'),records.slice(0,4),'新建研究或保存参考实验后，可在这里继续。');
    entries($('brief-list'),studies(),'从一个问题开始，资料和验收指标可以随时补充。');
    entries($('experiment-list'),experiments(),'可以独立记录实验，也可以将实验关联到已有研究。');
    for(const row of document.querySelectorAll('[data-local]'))row.disabled=busy;
  }
  function saved(item){
    records=[item,...records.filter(r=>r.id!==item.id)];list();
    open(item.id);
  }
  function actionRow(...buttons){
    const row=el('div','','actions');row.append(...buttons);return row;
  }
  function card(title,symbol){
    const panel=el('article',''),heading=el('h2',title);
    heading.prepend(icon(symbol));panel.append(heading);return panel;
  }
  function describe(rule){
    const bounds=[];
    if(rule.min!=null)bounds.push('≥ '+rule.min);
    if(rule.max!=null)bounds.push('≤ '+rule.max);
    return [measurements.directions[rule.direction],bounds.join(' 且 '),rule.each?'逐条判定':''].filter(Boolean).join(' · ');
  }
  const fmt=v=>v==null?'—':String(Number(v.toPrecision(9)));
  function outcome(r){
    const values=r.result.metrics.filter(m=>m.passed!=null);
    if(!values.length)return '未设置数值门槛，保留记录供复核。';
    const failed=values.filter(m=>!m.passed).length;
    return (values.length-failed)+' / '+values.length+' 项达到数值门槛'+(failed?'，另有 '+failed+' 项未达到。':'。');
  }
  function measurementsTable(r){
    const area=el('div','','metrics summary-metrics'),table=el('table',''),head=table.createTHead().insertRow();
    const measured=!!r.result;
    const baseline=r.result?.metrics.some(m=>m.base!=null);
    const columns=['指标','目标与判据'];
    if(baseline)columns.push('基线');
    if(measured)columns.push(r.source==='csv'?'均值':'实测值',...(baseline?['变化量']:[]),'判断');
    for(const title of columns)head.append(el('th',title));
    const body=table.createTBody();
    r.rules.forEach((rule,i)=>{
      const row=body.insertRow();
      row.append(el('th',rule.name+(rule.unit?' ('+rule.unit+')':'')),el('td',describe(rule)));
      if(!measured)return;
      const m=r.result.metrics[i];
      if(baseline)row.append(el('td',fmt(m.base)));
      row.append(el('td',fmt(m.value)));
      if(baseline)row.append(el('td',(m.delta>0?'+':'')+fmt(m.delta)));
      const result=m.passed==null?'仅记录':m.passed?'达标':rule.each?m.failures+' 条未达标':'未达标';
      row.append(el('td',result,m.passed==null?'muted':m.passed?'positive':'negative'));
    });
    for(const row of body.rows)Array.from(row.cells).forEach((cell,i)=>cell.dataset.column=columns[i]);
    area.append(table);return area;
  }
  function recordDetail(r){
    const block=el('details','','record-detail'), summary=el('summary',r.setup?.pair?'查看配对明细':'查看逐条记录');
    block.append(summary);
    block.ontoggle=async()=>{
      if(!block.open || block.children.length>1)return;
      const body=el('div','正在读取原始记录…');
      block.append(body);
      try{
        const data=measurements.parse(await source(r));
        const picker=el('select','');
        picker.setAttribute('aria-label','明细指标');
        for(const [i,rule] of r.rules.entries())picker.append(new Option(rule.name+(rule.unit?' · '+rule.unit:''),i));
        const firstFailure=r.result.metrics.findIndex(m=>m.passed===false);
        if(firstFailure>=0)picker.selectedIndex=firstFailure;
        const area=el('div','','metrics'), hint=el('small',''), nav=el('div','','actions');
        body.replaceChildren(picker,area,nav,hint);
        picker.onchange=()=>{
          const idx=picker.selectedIndex,rule=r.rules[idx],metric=r.result.metrics[idx];
          const {items,checked}=measurements.observations(data,r.setup,rule,metric);
          const paired=!!r.setup?.pair, size=15;
          hint.textContent=checked?'逐条验收 · 未达标的记录优先显示。':rule.each&&metric.passed!=null?
            '显示精度不足以重现逐条判断，请核对原始 CSV。':!paired&&r.setup?'仅列出对照组的原始数据行。':'明细用于复核，验收以汇总判据为准。';
          function draw(start){
            const table=el('table',''),row=table.createTHead().insertRow(),tbody=table.createTBody();
            const labels=[paired?r.setup.pair:'数据行',...(paired?['基线','对照','变化量']:['实测值'])];
            if(checked)labels.push('判断');
            for(const label of labels)row.append(el('th',label));
            for(const m of items.slice(start,start+size)){
              const tr=tbody.insertRow();
              tr.append(el('th',m.label));
              if(paired)tr.append(el('td',fmt(m.base)));
              tr.append(el('td',fmt(m.value)));
              if(paired)tr.append(el('td',(m.delta>0?'+':'')+fmt(m.delta)));
              if(checked)tr.append(el('td',m.failed?'未达标':'达标',m.failed?'negative':'positive'));
            }
            area.replaceChildren(table);
            nav.replaceChildren();
            if(items.length>size){
              const prev=button('上一页',()=>draw(start-size)),next=button('下一页',()=>draw(start+size));
              prev.disabled=!start;next.disabled=start+size>=items.length;
              nav.append(prev,el('small',(start+1)+'–'+Math.min(start+size,items.length)+' / '+items.length),next);
            }
          }
          draw(0);
        };
        picker.onchange();
      }catch(e){body.textContent=e.message;}
    };
    return block;
  }
  function addDetails(target,r){
    if(r.kind==='study'){
      target.append(el('p',r.question,'question-text'));
    }else{
      const x=r.result,s=r.setup;
      if(r.origin)target.append(el('p',r.origin,'question-text'));
      if(r.source==='csv'){
        target.append(el('p',x.rows+' 行 · '+x.columns+' 列 · '+(s?
          '按 '+s.group+' 分组，基线 '+s.baseline+'（'+x.before+' 行）→ 对照 '+s.candidate+'（'+x.after+' 行）'+
          (s.pair?'，按 '+s.pair+' 配对':'，不配对'):'整表算术均值'),'muted'));
      }
      if(r.observation)target.append(el('p',r.observation,'question-text'));
      if(r.rules.length)target.append(el('p',outcome(r),'verdict'));
    }
    if(r.rules.length)target.append(measurementsTable(r));
    if(r.criteria)target.append(el('h3','验收说明'),el('p',r.criteria,'question-text'));
  }
  function dialogue(item,history){
    const panel=card('研究对话','spark');panel.className='dialogue';
    const log=el('div','','thread');log.setAttribute('aria-live','polite');
    const showTurn=turn=>{
      const usage=turn.calls?.length>1?null:turn.usage?.total_tokens||turn.usage?.totalTokenCount;
      log.append(el('p',turn.text,'ask'),el('small',[stages[turn.stage],turn.model+(turn.reported?'':'（请求型号）'),usage?usage+' tokens':'','v'+turn.revision].filter(Boolean).join(' · ')),
        el('p',turn.reply,'reply'));
      if(turn.calls?.length>1){
        const trace=el('details','','board-call');
        trace.append(el('summary',turn.calls.map(c=>stages[c.role]).join(' → ')));
        for(const c of turn.calls)if(c.assignment)trace.append(el('p',[c.reason,c.assignment,c.outcome].join('\n')));
        log.append(trace);
      }
      log.scrollTop=log.scrollHeight;
    };
    for(const turn of history)showTurn(turn);
    if(!history.length)log.append(el('p','提出问题后，助手会根据当前记录回复。建议不会自动启动实验。','muted'));
    const compose=el('form',''),stage=el('select',''),message=el('textarea',''),provider=el('p','','muted');
    stage.setAttribute('aria-label','对话阶段');
    for(const [key,name] of Object.entries(stages))stage.append(new Option(name,key));
    stage.value='main';
    message.placeholder='直接描述疑问，主 Agent 会判断是否请专家复核…';message.rows=3;message.maxLength=4000;message.required=true;
    message.setAttribute('aria-label','研究对话');
    const options=el('div','','context-choices');
    const evidence=el('input',''),prior=el('input','');evidence.type=prior.type='checkbox';
    const evidenceLabel=el('label',item.kind==='study'?'附最近 3 份实验摘要':'附实测结果与观察');
    evidenceLabel.prepend(evidence);
    const historyLabel=el('label','附本版本最近 4 轮对话');historyLabel.prepend(prior);
    prior.checked=history.some(m=>m.revision===item.revision);
    historyLabel.hidden=!prior.checked;
    evidenceLabel.hidden=item.kind==='study'&&!experiments(item.id).length;
    const monitor=el('input',''),share=el('input',''),limits=el('select','');
    monitor.type=share.type='checkbox';
    const watch=el('label','附监控摘要（不含图像）');watch.prepend(monitor);
    const consent=el('label','允许委派给其他已配置连接');consent.prepend(share);
    const hosts=el('small','','muted');
    limits.setAttribute('aria-label','本轮模型调用上限');
    limits.append(new Option('自动委派 · 最多 4 次调用','4'),new Option('至多一位专家 · 最多 3 次调用','3'),new Option('仅主 Agent · 1 次调用','1'));
    options.append(evidenceLabel,historyLabel,watch,consent,hosts);
    const note=el('p','','error');note.setAttribute('role','alert');
    const send=el('button','发送','primary');send.prepend(icon('send'));
    const settings=button('配置模型',()=>navigate('settings'),'quiet','settings');
    const bar=el('div','','row');bar.append(settings,send);
    let waiting=false;
    panel.refresh=()=>{
      const cfg=models.profile(stage.value);
      limits.hidden=stage.value!=='main';
      const extra=Object.keys(stages).map(s=>models.profile(s)).filter(p=>p&&p.id!==cfg?.id);
      consent.hidden=limits.hidden||limits.value==='1'||!extra.length;
      hosts.hidden=consent.hidden;
      hosts.textContent='其他连接可收到相同的勾选资料 · '+[...new Set(extra.map(c=>new URL(c.url).host))].join('、');
      provider.textContent=cfg?cfg.name+' · '+cfg.model+' · '+new URL(cfg.url).host+(cfg.missing?' · 需补充密钥':''):'尚未添加 API 连接。保存研究和本机计算无需密钥。';
      settings.lastChild.textContent=cfg?'模型设置':'配置模型';
      send.disabled=waiting||!cfg||cfg.missing;
    };
    stage.onchange=limits.onchange=panel.refresh;panel.refresh();
    const privacy=el('small','发送当前问题、名称、验收规则和勾选的内容，可能计费。不会附带原始 CSV 或路径字段。');
    compose.append(stage,provider,limits,message,options,privacy,note,bar);
    panel.append(log,compose);
    compose.onsubmit=async e=>{
      e.preventDefault();
      const cfg=models.profile(stage.value);
      if(waiting||!cfg||!message.value.trim())return;
      const payload={id:crypto.randomUUID(),stage:stage.value,text:message.value.trim(),revision:item.revision,
        max_calls:stage.value==='main'?Number(limits.value):1,share_routes:!consent.hidden&&share.checked,include_monitor:monitor.checked,route:cfg.route,include_evidence:evidence.checked,include_history:prior.checked};
      waiting=true;message.readOnly=true;stage.disabled=limits.disabled=share.disabled=true;send.textContent='等待回复…';panel.refresh();note.textContent='';
      try{
        const turn=await researchAPI('/items/'+item.id+'/messages',payload);
        if(!panel.isConnected)return;
        message.value='';
        if(!history.length)log.replaceChildren();
        history.push(turn);showTurn(turn);
        historyLabel.hidden=false;prior.checked=true;
        if(page==='reports')captureReport();
      }catch(error){note.textContent=error.message;}
      finally{
        waiting=false;message.readOnly=false;stage.disabled=limits.disabled=share.disabled=false;send.replaceChildren(icon('send'),'发送');panel.refresh();
      }
    };
    requestAnimationFrame(()=>{log.scrollTop=log.scrollHeight;});
    return panel;
  }
  document.addEventListener('models-changed',()=>document.querySelector('.dialogue')?.refresh());

  async function csvDownload(r){
    try{download(await source(r),'text/csv','result-'+r.id+'-v'+r.revision+'.csv');}
    catch(e){$('error').textContent=e.message;}
  }
  function detail(item,record){
    const root=$('overview'), heading=el('div','','heading'),title=el('div','','heading-text');
    const study=item.kind==='study';
    const owner=studies().find(r=>r.id===item.project);
    title.append(el('h1',item.name),el('p',[label(item),'版本 '+item.revision,when(item)].join(' · ')));
    const actions=actionRow(button('查看报告',()=>navigate('reports'),'','report'),
      button(study?'编辑研究':'编辑实验',()=>study?intake.editBrief(item):intake.editExperiment(item.project,item)));
    if(study)actions.append(button('新建参考实验',()=>intake.editExperiment(item.id),'primary','plus'));
    else if(owner)actions.append(button('返回关联研究',()=>open(owner.id),'primary','folder'));
    heading.append(title,actions);
    const layout=el('div','','project-layout'), canvas=el('div','','canvas');
    const main=card(study?'研究问题':'实验与证据',study?'report':'bars');
    addDetails(main,item);
    if(item.source==='csv'&&item.rules.length)main.append(recordDetail(item));
    if(item.source==='csv')main.append(button('下载原始 CSV',()=>csvDownload(item),'quiet'));
    if(owner)main.append(el('p','关联研究 · '+owner.name+' · 建立关联时版本 '+item.project_revision,'muted'));
    canvas.append(main);
    if(study)canvas.append(researchLoop(item));
    canvas.append(projectDashboard(item,record.messages));
    if(study){
      const linked=card('参考实验','database'),listing=el('div','');
      entries(listing,experiments(item.id),'暂无关联实验，可导入已有结果或记录观察。');
      linked.append(listing);canvas.append(linked);
      const resources=card('资料与运行条件','layers');
      const dl=el('dl','');
      for(const [key,label] of Object.entries({repo:'代码与文档',data:'数据与结果',environment:'环境',budget:'预算与停止',scope:'授权范围'})){
        if(item[key])dl.append(el('dt',label),el('dd',item[key]));
      }
      if(dl.children.length)resources.append(dl);
      resources.append(el('p','已保存任务书。当前可分析记录、对话和复核数值。未读取外部路径或启动训练。','muted'));
      canvas.append(resources);
    }
    if(record.versions.length>1){
      const versions=card('历史版本','history');
      for(const version of record.versions.slice(1)){
        const block=el('details','');
        block.append(el('summary','v'+version.revision+' · '+version.name+' · '+when(version)));
        addDetails(block,version);
        if(version.source==='csv')block.append(button('下载该版本 CSV',()=>csvDownload(version),'quiet'));
        versions.append(block);
      }
      canvas.append(versions);
    }
    layout.append(canvas,dialogue(item,record.messages));root.replaceChildren(heading,layout);
  }
  async function open(id,push=true){
    if(busy&&!loading)return;
    const ticket=++navigation;
    busy=loading=false;clearView();surface('overview');selected=null;snapshot=null;
    $('overview').replaceChildren(el('p','正在读取记录…','project-empty'));
    $('error').textContent='';navigate('progress');
    try{
      const result=await researchAPI('/items/'+encodeURIComponent(id)+'/history');
      if(ticket!==navigation)return;
      snapshot=result;selected=result.current;
      if(push)setLocation('local/'+id);
      detail(selected,result);
      if(page==='reports')captureReport();
    }catch(e){
      if(ticket!==navigation)return;
      $('overview').replaceChildren(button('返回项目库',()=>navigate('projects')));
      $('error').textContent=e.message;
    }
  }
  function report(target){
    const item=selected, linked=experiments(item.id);
    const batch=[item,...linked];
    for(const r of batch){
      target.append(el('h3',r.name+' · v'+r.revision));
      addDetails(target,r);
    }
    const currentTurns=snapshot.messages.filter(t=>t.revision===item.revision);
    if(currentTurns.length)target.append(el('h3','模型回复 · 仅供研究参考'));
    for(const t of currentTurns){
      target.append(el('small',t.model+' · '+stages[t.stage]),el('p',t.text,'ask'),el('p',t.reply,'reply'));
    }
    const monitor=$('overview').querySelector('.board')?.snapshot;
    if(monitor?.events.length){
      target.append(el('h3','运行与复验 · '+monitor.run));
      for(const e of monitor.events.filter(e=>e.comparison||e.artifact||e.title==='作业中止')){
        target.append(el('p',[e.title,e.detail].filter(Boolean).join(' · ')));
      }
    }
    const loop=$('overview').querySelector('.vl-loop')?.snapshot;
    if(loop){
      target.append(el('h3','自主研究 · ZXing · '+loop.id),el('p',loop.message));
      for(const s of loop.steps){
        const r=s.result,v=r.score,ref=r.fresh_base||r.reference;
        target.append(el('p',s.plan.recipe+' · '+ref.correct+' → '+v.correct+' / 528 · '+s.reflection));
      }
    }
    const text=target.innerText;
    const exports=actionRow(button('下载阶段简报',()=>download(text,'text/plain','report-'+item.id+'.txt'),'primary'),
      button('导出记录 JSON',()=>download(JSON.stringify({records:batch,messages:currentTurns,monitor,loop},null,2),'application/json','records-'+item.id+'.json')));
    if(item.source==='csv')exports.append(button('下载原始 CSV',()=>csvDownload(item)));
    target.append(exports);
  }
  function emptyReport(target){
    target.append(el('p','打开研究、参考实验或一次工具运行，即可查看对应简报。','muted'),button('选择项目',()=>navigate('projects'),'quiet','folder'));
  }
  async function initialize(){
    try{
      const [all]=await Promise.all([researchAPI(''),models.load()]);
      records=all;
      const database=$('connection').dataset.database;
      $('connection').textContent=['本地 SQLite','Cloud SQL','MySQL'].includes(database)?database+' 已连接':'本地已连接';
      $('connection').classList.add('online');
      list();
      resume();
      const legacy=readLocal('briefs',[]).filter(b=>!records.some(r=>r.id===b.id));
      if(legacy.length){
        $('brief-list').parentNode.append(button('导入此浏览器中的 '+legacy.length+' 份旧草稿',async e=>{
          const b=e.currentTarget;b.disabled=true;
          try{
            for(const entry of legacy){
              if(records.some(r=>r.id===entry.id))continue;
              const {updated,...data}=entry;
              records.push(await researchAPI('/studies',data));
            }
            list();b.remove();
          }catch(err){$('error').textContent=err.message;b.disabled=false;}
        },'quiet','upload'));
      }
    }catch(e){
      resume();
      $('connection').textContent='连接异常';$('error').textContent=e.message;
      $('connection-note').textContent=e.message;
    }
  }
  return {initialize,surface,list,open,saved,studies,source,report,emptyReport,active:()=>selected,editBrief:intake.editBrief};
})();

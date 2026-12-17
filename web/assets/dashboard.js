// A project selects a run explicitly. Never fall back to another project's latest run.
function projectDashboard(item,history){
  const path='/items/'+item.id+'/monitor', revision=item.revision;
  const root=el('article','','board'), head=el('div','','row');
  const title=el('h2','运行监控');title.prepend(icon('pulse'));
  const zoom=button('放大大屏',()=>{
    zoom.textContent=root.classList.toggle('expanded')?'收起大屏':'放大大屏';
  },'quiet');
  head.append(title,zoom);
  const bar=el('div','','board-tabs'), main=el('section',''), acts=el('section',''), costs=el('section','');
  const panes=[main,acts,costs];
  ['实时监控','Agent 活动','用量与预算'].forEach((label,i)=>{
    const b=button(label,()=>panes.forEach((p,j)=>{
      p.hidden=i!==j;bar.children[j].setAttribute('aria-pressed',String(i===j));
    }),'quiet');bar.append(b);
  });
  bar.firstChild.click();
  const pick=el('select',''), layout=el('select',''), controls=el('div','','board-control');
  pick.setAttribute('aria-label','关联监控运行'); layout.setAttribute('aria-label','监控布局');
  layout.append(new Option('自动布局','auto'),new Option('单列','one'),new Option('双列','two'));
  const grid=el('div','','visuals'), metrics=el('div','','board-stats'), timeline=el('div','','board-log'), notice=el('p','','error');
  const filters=el('div','','board-tabs'), hidden=new Set();
  layout.onchange=()=>grid.dataset.layout=layout.value;
  controls.append(pick,layout);main.append(controls,metrics,filters,grid,timeline,industrialRunner(item));
  root.append(head,bar,notice,...panes);
  let last='', pending=false, current, timer, ticket=0, urls=[], request=0;
  const cleanup=()=>{clearPlots(grid);urls.forEach(URL.revokeObjectURL);urls=[];};
  const stat=(target,label,value)=>{
    const tile=el('div','');tile.append(el('small',label),el('strong',String(value)));target.append(tile);
  };
  function draw(d){
    const generation=++ticket;
    cleanup();grid.replaceChildren();filters.replaceChildren();metrics.replaceChildren();timeline.replaceChildren();
    root.snapshot={run:d.run,source:d.source,events:d.events,best:d.best,latest:d.rows.at(-1),calls:d.calls};
    const latest=d.rows.at(-1);
    if(latest){
      stat(metrics,latest[5]==='epoch'?'Epoch':'Batch',latest[0]+' / '+latest[4]);
      stat(metrics,'训练损失',latest[1].toFixed(4));
      if(d.best)stat(metrics,'最佳验证损失',d.best[1].toFixed(4)+' · 第 '+d.best[0]+' 步');
      if(latest[3]!=null)stat(metrics,'mIoU',(latest[3]*100).toFixed(2)+'%');
    }
    function view(name,key){
      const fig=el('figure','');fig.append(el('figcaption',name));fig.hidden=hidden.has(key);
      const b=button(name,()=>{
        fig.hidden=!fig.hidden;
        if(fig.hidden)hidden.add(key);else hidden.delete(key);
        b.setAttribute('aria-pressed',String(!fig.hidden));
      },'quiet');
      b.setAttribute('aria-pressed',String(!fig.hidden));filters.append(b);grid.append(fig);
      return fig;
    }
    if(latest)drawCurve(view('收敛曲线','loss'),d.rows.map(r=>r.slice(0,3)));
    if(d.rows.some(r=>r[3]!=null))drawCurve(view('mIoU','iou'),d.rows.map(r=>[r[0],r[3],null]),['mIoU']);
    for(const {name,step} of d.frames){
      const title=name.replace('_dev · diagnostic_examples.png',' · 诊断样例').replace('_dev · diagnostic_curves.png',' · 读码曲线').replace('_dev · score_distribution.png',' · 异常分数分布');
      const fig=view(title,'image:'+name), img=el('img','');img.alt=name;fig.append(img);
      const query=new URLSearchParams({name,step,revision,source:d.source,run:d.run});
      fetch('/api/research'+path+'/frame?'+query,{headers:{'X-VisionLab':token},mode:'same-origin',redirect:'error'})
        .then(res=>{if(!res.ok)throw Error();return res.blob();})
        .then(blob=>{if(ticket===generation&&root.isConnected){img.src=URL.createObjectURL(blob);urls.push(img.src);}})
        .catch(()=>{fig.append(el('small','图像已更新，请刷新。'));last='';});
    }
    if(!latest&&!d.frames.length&&!d.events.length)grid.append(el('p','等待采样。可在上方关联旧大屏运行，或让采集器使用当前运行编号。','muted'));
    for(const e of [...d.events].reverse()){
      const row=el('div','');row.append(el('small',new Date(e.time*1000).toLocaleTimeString()),el('p',e.title));
      if(e.detail)row.append(el('small',e.detail));
      if(e.comparison){
        const compare=el('table','','metrics');
        const codes='correct' in Object.values(e.comparison)[0];
        const header=el('tr','');
        for(const h of (codes?['方案','读对','误读','拒读']:['方案','漏检','误报']))header.append(el('th',h));
        compare.append(header);
        for(const [method,v] of Object.entries(e.comparison)){
          const tr=el('tr','');
          const values=codes?[v.correct+'/'+v.n,v.wrong,v.reject]:[v.miss+'/'+v.positive,v.fp+'/'+(v.n-v.positive)];
          for(const cell of [method,...values])tr.append(el('td',String(cell)));
          compare.append(tr);
        }
        const params=e.title.startsWith('zxing')?e.params[0]+' 倍 · '+(e.params[1]?'灰度拉伸':'不拉伸'):e.params[0]+' · 阈值 '+e.params[1];
        row.append(compare,el('small','选定参数 · '+params+' · 仅开发数据'));
      }
      if(e.artifact){
        const save=button('下载 '+e.artifact.split('/').pop(),async()=>{
          save.disabled=true;
          try{
            const query=new URLSearchParams({artifact:e.artifact,revision});
            const resp=await fetch('/api/research'+path+'/artifact?'+query,{headers:{'X-VisionLab':token},mode:'same-origin',redirect:'error'});
            if(!resp.ok)throw Error('当前运行的归档不可用。');
            const link=el('a','');link.href=URL.createObjectURL(await resp.blob());link.download=e.artifact.split('/').pop();
            link.click();setTimeout(()=>URL.revokeObjectURL(link.href),60000);
          }catch(err){save.textContent=err.message;}
          finally{save.disabled=false;}
        },'quiet');
        row.append(save);
      }
      timeline.append(row);
    }
    acts.replaceChildren();costs.replaceChildren();
    const stats=el('div','','board-stats');
    const historical=history.filter(t=>t.revision===revision&&!t.calls).map(t=>({...t,started:t.created,status:'完成',role:t.stage}));
    const calls=[...historical,...d.calls].sort((a,b)=>b.started-a.started);
    const tokens=calls.map(c=>{const u=c.usage||{};return u.total_tokens??u.totalTokenCount??(u.input_tokens!=null&&u.output_tokens!=null?u.input_tokens+u.output_tokens:null);});
    stat(stats,'模型调用',calls.length);stat(stats,'已报告 Token',tokens.reduce((a,b)=>a+(b||0),0));
    if(tokens.includes(null))stat(stats,'用量未返回',tokens.filter(n=>n==null).length);
    costs.append(stats,el('p',item.budget||'未填写项目预算。每轮调用次数由对话设置限制。','muted'));
    const gpu=d.events.filter(e=>e.minutes!=null).at(-1);
    if(gpu)costs.append(el('p','本次作业 '+gpu.minutes+' / '+gpu.limit+' 分钟 · 不含实例空闲时长'));
    for(const [i,c] of calls.entries()){
      const log=el('details','','board-call');
      log.append(el('summary',[stages[c.role]||c.role,c.status,c.model].join(' · ')));
      for(const text of [c.reason,c.assignment,c.outcome,c.error])if(text)log.append(el('p',text,'question-text'));
      log.append(el('small',new Date(c.started).toLocaleString()+' · '+(c.skill||'历史记录')));acts.append(log);
      costs.append(el('p',[c.model,tokens[i]==null?'用量未知':tokens[i]+' tokens',c.duration!=null?c.duration+' ms':'',c.status].filter(Boolean).join(' · '),'board-call'));
    }
    for(const a of d.actions)acts.append(el('p',[a.time,a.action,a.phase,a.decision||a.error].filter(Boolean).join(' · '),'board-call'));
    if(!acts.children.length)acts.append(el('p','发送消息后，在这里查看委派任务、执行状态和模型回复。','muted'));
  }
  async function poll(){
    if(!root.isConnected){cleanup();return;}
    if(page==='progress'&&!document.hidden&&!pending){
      try{
        const stamp=request;
        const d=await researchAPI(path+'?revision='+revision);
        if(!root.isConnected||pending||request!==stamp)return;
        const sig=JSON.stringify(d);
        if(last!==sig){
          const id=x=>JSON.stringify([x.source,x.run]), own={source:'local',run:item.id+'.v'+revision};
          const options=new Map([own,...d.choices,d].map(x=>[id(x),x]));
          if(current!==id(d))hidden.clear();
          current=id(d);
          pick.replaceChildren(...[...options.values()].map(x=>new Option((id(x)===id(own)?'当前版本':x.source==='legacy'?'旧大屏':'采集库')+' · '+x.run,id(x))));
          pick.value=current;draw(d);last=sig;
        }
        notice.textContent='';
      }catch(e){notice.textContent=e.message;}
      finally{clearTimeout(timer);timer=setTimeout(poll,3000);}
    }else timer=setTimeout(poll,3000);
  }
  pick.onchange=async()=>{
    request++;const [source,run]=JSON.parse(pick.value);pick.disabled=pending=true;
    try{await researchAPI(path,{source,run,revision});last='';}
    catch(e){notice.textContent=e.message;pick.value=current;}
    finally{pick.disabled=pending=false;clearTimeout(timer);poll();}
  };
  setTimeout(poll,0);
  return root;
}

function industrialRunner(item){
  const box=el('details','','assets'),form=el('form',''),mode=el('select',''),cloud=el('div','');
  box.append(el('summary','运行工业视觉实验 · 仅限 GCP'),form);
  mode.append(new Option('ZXing · 云端 CPU','zxing'),new Option('PaDiM → PatchCore · 云端 T4','screw'));
  mode.setAttribute('aria-label','实验环境');
  const input=(name,type='text')=>{
    const label=el('label',name),field=el('input','');
    field.type=type;label.append(field);cloud.append(label);return field;
  };
  const vm=input('现有专用 VM 名称'),zones=el('select','');
  zones.setAttribute('aria-label','可用区');cloud.append(zones);
  const choices=el('div','','row');
  const scan=button('查找已运行的实例',async()=>{
    scan.disabled=true;choices.replaceChildren();msg.textContent='查询中…';
    try{
      const cfg=await researchAPI('/runtime/instances',{});
      if(cfg.project!==project)throw Error('项目已变更，请刷新。');
      const eligible=cfg.instances.filter(x=>mode.value==='zxing'||x.device==='T4');
      for(const x of eligible)choices.append(button(x.vm+' · '+x.zone+' · '+x.device,()=>{
        vm.value=x.vm;zones.value=x.zone;permission.checked=false;
      },'quiet'));
      msg.textContent=eligible.length?'请选择目标实例。':'没有符合要求的运行中实例。请核对可用区、标签和网络。';
    }catch(e){msg.textContent=e.message;}
    finally{scan.disabled=false;}
  },'quiet');
  cloud.append(scan,choices);
  const data=input('screw 目录绝对路径'),weights=input('权重目录绝对路径（可留空）');
  const minutes=input('远端脚本时限（分钟）','number');
  minutes.min=1;minutes.max=180;minutes.value=30;
  const warn=el('p','','muted');cloud.append(warn);
  const permission=input('','checkbox'),consent=el('span','');
  permission.parentElement.append(consent);
  const optimize=el('input',''),opt=el('label',' 云端调参、消融与独立复算（开发集）');
  optimize.type='checkbox';opt.prepend(optimize);
  const start=el('button','提交到 GCP','primary'),msg=el('p','','muted');
  let project='';
  vm.required=zones.required=minutes.required=permission.required=true;
  form.oninput=e=>{if(e.target!==permission)permission.checked=false;};
  mode.onchange=()=>{
    const training=mode.value==='screw';
    data.parentElement.hidden=weights.parentElement.hidden=!training;
    data.required=training;
    permission.checked=false;choices.replaceChildren();msg.textContent='';
    consent.textContent=training?'同意上传开发图片、掩码、权重和脚本并使用 T4':'同意上传读码脚本并使用云端 CPU，合成图在实例内生成';
  };
  mode.onchange();
  start.disabled=scan.disabled=true;
  box.ontoggle=async()=>{
    if(!box.open||project)return;
    try{
      const cfg=await researchAPI('/runtime');
      if(!cfg.cloud_only)throw Error('服务版本过旧，已禁止提交。请重启工作台。');
      project=cfg.project;
      zones.replaceChildren(...cfg.zones.map(z=>new Option(z,z)));
      warn.textContent=project+' · 仅通过 IAP。作业结束不会关闭 VM。使用 T4 实例的 CPU 时，GPU 也可能计费。';
      start.disabled=scan.disabled=false;
    }catch(e){msg.textContent=e.message;}
  };
  form.append(mode,cloud,opt,start,msg);
  form.onsubmit=async e=>{
    e.preventDefault();if(!project||start.disabled)return;
    start.disabled=true;
    const payload={revision:item.revision,mode:mode.value,optimize:optimize.checked,
      vm:vm.value.trim(),zone:zones.value,project,minutes:Number(minutes.value),authorize_upload:permission.checked};
    if(mode.value==='screw')Object.assign(payload,{data:data.value.trim(),weights:weights.value.trim()});
    try{
      const result=await researchAPI('/items/'+item.id+'/run',payload);
      msg.textContent='已登记 · '+result.run+'，请在监控中确认云端执行状态。';
    }catch(e){msg.textContent=e.message;}
    finally{permission.checked=false;start.disabled=false;}
  };
  return box;
}

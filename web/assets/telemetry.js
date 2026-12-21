// No experiment type or metric name is required to draw a trace.
const telemetry = (()=>{
  const phase={baseline:'开发基线',trial:'候选试验',verify_base:'复验基线',verify_trial:'冻结复验'};
  const fmt=n=>Number.isFinite(n)?String(Number(n.toPrecision(5))):'—';
  const signed=n=>Number.isFinite(n)?(n>0?'+':'')+fmt(n):'—';
  const fields=rows=>[...new Set(rows.flatMap(r=>Object.keys(r.metrics)))];
  const summary=r=>{
    const x=r.comparison;
    if(!x)return r.metrics&&Object.keys(r.metrics).length?'已建立对照':'等待完整回执';
    if (r.prediction_met != null) return r.prediction_met ? '达到事前预测' : '未达到事前预测';
    if(!x.safe)return '约束超限';
    if(!x.comparable)return '超过退步容差';
    if(x.cheaper)return '成本达标';
    return x.better?'主指标改善':'容差内';
  };
  function series(rows,key){
    return rows.filter(p=>Number.isFinite(p.metrics[key])).map(p=>[p.step,p.metrics[key]]);
  }
  function line(rows,key){
    const data=series(rows,key);
    if(!data.length)return el('small','暂无采样');
    const fig=el('figure','','v4-chart'), last=data.at(-1);
    const top=el('div','','v4-row');
    top.append(el('b',key),el('strong',fmt(last[1])));
    const node=(tag,attrs={})=>{
      const e=document.createElementNS('http://www.w3.org/2000/svg',tag);
      for(const [k,v] of Object.entries(attrs))e.setAttribute(k,v);
      return e;
    };
    const svg=node('svg',{viewBox:'0 0 360 140',role:'img','aria-label':key+' 趋势，最新 '+fmt(last[1])});
    const values=data.map(p=>p[1]),lo=Math.min(...values),hi=Math.max(...values);
    for(const y of [14,62,110])svg.append(node('path',{d:'M64 '+y+'H348',stroke:'#dce5f1','stroke-dasharray':'3 4'}));
    const label=(v,x,y,anchor)=>{
      const t=node('text',{x,y,'text-anchor':anchor,fill:'#5c6d86','font-size':11});t.textContent=v;svg.append(t);
    };
    label(fmt(hi),58,18,'end');if(lo!==hi)label(fmt(lo),58,114,'end');
    label('步 '+data[0][0],64,133,'start');if(data.length>1)label(last[0],348,133,'end');
    const positions=data.map(([s,v])=>[64+284*(s-data[0][0])/(last[0]-data[0][0]||1),lo===hi?14:110-96*(v-lo)/(hi-lo)]);
    // A missing metric breaks its path. Do not interpolate a value for that step.
    let next=0,pen=false;
    const path=[],edges=new Set();
    for(const row of rows){
      if(!Number.isFinite(row.metrics[key])){pen=false;continue;}
      if(!pen){edges.add(next);edges.add(next-1);}
      path.push((pen?'L':'M')+positions[next++].join(','));
      pen=true;
    }
    svg.append(node('path',{d:path.join(' '),fill:'none',stroke:'#365fd5','stroke-width':2.2,'stroke-linejoin':'round'}));
    for(let i=0;i<data.length;i++){
      if(i%Math.ceil(data.length/45)&&i!==data.length-1&&!edges.has(i))continue;
      const [cx,cy]=positions[i],dot=node('circle',{cx,cy,r:i===data.length-1?4:2.2,fill:'#3459ec'});
      const title=node('title');title.textContent='步 '+data[i][0]+' · '+fmt(data[i][1]);dot.append(title);svg.append(dot);
    }
    fig.append(top,svg,el('small','观测 '+data.length+' 次　首末变化 '+signed(last[1]-data[0][1])));
    return fig;
  }
  function tile(name,val){
    const box=el('div','');box.append(el('small',name),el('strong',String(val)));return box;
  }
  function live(t,layout='auto'){
    const box=el('div',''),r=t.rounds.at(-1);
    if(!r)return box;
    const point=r.points.at(-1), done=Object.keys(r.metrics).length>0;
    const top=el('div','','v4-row');
    top.append(el('b',phase[r.phase]+' / '+r.variant.key),el('span',t.status,'v4-status'));
    box.append(top,el('p',r.variant.change),el('small',(t.updated?'最后记录 '+new Date(t.updated*1000).toLocaleString('zh-CN')+' · ':'')+r.split));
    const stats=el('div','','board-stats');
    stats.append(tile('已完成轮次',t.rounds.filter(x=>x.elapsed!=null).length),
      tile('当前轮采样',point?point.step+' / '+point.total:'—'));
    for(const [name,n] of Object.entries(done?r.metrics:point?.metrics||{}).slice(0,6))stats.append(tile(name,fmt(n)));
    box.append(stats);
    if(point){
      const progress=el('progress','');progress.max=point.total;progress.value=point.step;progress.setAttribute('aria-label','采样进度');box.append(progress);
    }
    if(t.error)box.append(el('p',t.error,'error'));
    if(!done&&t.status==='进行中')box.append(el('small','截至当前日志，尚未收到结束回执。'));
    const charts=el('div','','v4-grid');charts.dataset.layout=layout;
    for(const key of fields(r.points))charts.append(line(r.points,key));
    box.append(charts);
    return box;
  }
  function review(t,metric=t.contract.metric){
    const box=el('div',''),rows=t.rounds.filter(r=>Object.keys(r.metrics).length),c=t.contract;
    if(t.outcome){
      box.append(el('h3',t.outcome.summary),el('p',t.outcome.reproduction,'muted'));
      if(c.reference!=null)box.append(el('small','公开参考 '+fmt(c.reference)+' · '+c.reference_source));
    }else if(!t.conclusion || t.error) box.append(el('p',t.error||'仅展示已完成的轮次，等待冻结复验。','muted'));
    if(t.conclusion) box.append(el('p',t.conclusion,'verdict'));
    if(c.design){
      box.append(el('h3','假设与转向依据'));
      for(const r of rows.filter(r=>r.phase==='trial')){
        box.append(el('p',r.variant.key+' · '+r.variant.hypothesis),
          el('small',r.note+' · 实测变化 '+signed(r.comparison.delta)+' · '+summary(r)));
      }
    }
    box.append(el('p',c.metric+' · '+(c.direction==='max'?'越高越好':'越低越好')+' · 允许退步 '+fmt(c.tolerance)+'（指标原单位）'));
    for(const split of new Set(rows.map(r=>r.split))){
      const group=rows.filter(r=>r.split===split);
      const values=group.map(r=>r.metrics[metric]).filter(Number.isFinite);
      if(!values.length)continue;
      const base=group[0].metrics[metric],lo=Math.min(0,...values),hi=Math.max(0,...values);
      box.append(el('h3',split),el('small',metric+' · 变化按同分区首轮计算'));
      for(const r of group){
        const n=r.metrics[metric],row=el('div','','v4-bar'),bar=el('div',''),fill=el('i','');
        if(Number.isFinite(n)){
          fill.style.left=(Math.min(n,0)-lo)/(hi-lo||1)*100+'%';
          fill.style.width=Math.abs(n)/(hi-lo||1)*100+'%';
          bar.append(fill);
        }
        row.append(el('span',r.variant.key),bar,el('b',fmt(n)),el('span',r===group[0]?'对照':signed(n-base)));
        if(r===group[0])row.classList.add('is-base');box.append(row);
      }
    }
    rows.forEach((r,i)=>{
      const block=el('details','','v4-step'),summaryText=(i+1)+' · '+r.variant.change+'　'+summary(r);
      block.append(el('summary',summaryText),el('p','假设 · '+r.variant.hypothesis),el('p','选择依据 · '+r.note));
      if(r.variant.reject_if)block.append(el('p','反证条件 · '+r.variant.reject_if));
      if(r.comparison?.saving!=null)block.append(el('p','相对同分区基线的成本节省 '+fmt(r.comparison.saving*100)+'%'));
      if(r.elapsed!=null)block.append(el('small','整轮耗时 '+fmt(r.elapsed)+' 秒'));
      const stats=el('div','','board-stats');
      for(const [k,v] of Object.entries(r.metrics))stats.append(tile(k,fmt(v)));
      block.append(stats);
      if(Object.keys(r.variant.config).length)block.append(el('pre',JSON.stringify(r.variant.config,null,2)));
      for(const k of fields(r.points))block.append(line(r.points,k));
      box.append(block);
    });
    return box;
  }
  return {fields,series,summary,live,review,fmt,phase};
})();
if(typeof module!=='undefined')module.exports=telemetry;

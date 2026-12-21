const test=require('node:test');
const assert=require('node:assert/strict');
const graph=require('../web/assets/telemetry.js');
const {readoutCase}=require('../web/assets/validation.js');
const archived=require('../docs/evidence/vl03-confirmed.json');
test('arbitrary metrics, sparse samples and zero are preserved',()=>{
  const a=[{step:1,metrics:{loss:0,speed:11}},{step:4,metrics:{precision:.9}},{step:9,metrics:{loss:0.2}}];
  assert.deepEqual(graph.fields(a),['loss','speed','precision']);
  assert.deepEqual(graph.series(a,'loss'),[[1,0],[9,.2]]);
  assert.equal(graph.fmt(null),'—');
});
test('separate paired development and confirmation rows from the historical evidence',()=>{
  const t=readoutCase(archived);
  assert.equal(t.rounds.length,5);
  assert.equal(new Set(t.rounds.map(r=>r.split)).size,2);
  assert.deepEqual(t.rounds.map(x=>x.metrics['读对数']),[510,481,523,519,527]);
  assert.equal(graph.summary(t.rounds[1]),'约束超限');
  assert.equal(graph.summary(t.rounds[4]),'主指标改善');
  assert.notEqual(t.rounds[3].split,t.rounds[2].split);
});
test('never report a saving on a failed constraint or an incomplete round',()=>{
  assert.equal(graph.summary({comparison:{safe:false,cheaper:true}}),'约束超限');
  assert.equal(graph.summary({metrics:{}}),'等待完整回执');
});

test('the actual chart and review render sparse points and isolated splits',()=>{
  class Element{
    constructor(tag,text,cls){Object.assign(this,{tag,textContent:text,cls,children:[],dataset:{},style:{},attrs:{}});this.classList={add:()=>{}};}
    append(...xs){this.children.push(...xs);}
    setAttribute(k,v){this.attrs[k]=v;}
    all(){return [this,...this.children.flatMap(n=>n.all())];}
  }
  global.el=(...a)=>new Element(...a);
  global.document={createElementNS:(_,t)=>new Element(t)};
  try{
    const r=readoutCase(archived),screen=graph.review(r,'P95 (ms)').all();
    assert.equal(screen.filter(n=>n.cls==='v4-bar').length,5);
    assert.equal(screen.filter(n=>n.tag==='details').length,5);
    r.status='进行中';
    r.rounds.at(-1).points=[{step:4,total:9,metrics:{loss:0,auc:.8}},{step:8,total:9,metrics:{auc:.9}}];
    const live=graph.live(r,'two').all();
    assert.equal(live.filter(n=>n.tag==='svg').length,2);
    assert.equal(live.find(n=>n.tag==='progress').value,8);
    assert.equal(live.find(n=>n.cls==='v4-grid').dataset.layout,'two');
    assert.ok(!live.some(n=>String(n.attrs.d).includes('NaN')));
    r.rounds.at(-1).points.push({step:9,total:9,metrics:{loss:.03}});
    const path=graph.live(r).all().find(n=>n.attrs.stroke==='#365fd5');
    assert.equal(path.attrs.d.split('M').length,3);
    assert.ok(!path.attrs.d.includes('L'));
  }finally{delete global.el; delete global.document;}
});

const {test} = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const source = fs.readFileSync(require.resolve('../web/assets/charter.js'), 'utf8');

function fixture() {
  const nodes = [], sent = [], saved = [];
  function el(tag,textContent = '') {
    const x = {tag,textContent,children:[],isConnected:true,
      append(...children) {this.children.push(...children);},
      setAttribute(){},focus(){this.focused=true;}};
    nodes.push(x);
    return x;
  }
  const ctx = vm.createContext({el, button:(label,onclick)=>Object.assign(el('button',label),{onclick}),
    research:{saved:item=>saved.push(item)},researchAPI:async (path,body)=>{
      if (!body) return {revision:1,questions:{data:'如何切分？'},audit:[],
        proposals:[{state:'pending',id:'abc',source:'charter',evidence_id:'xyz',reason:'<script>',
                   diff:{token_budget_k:{before:30,after:null}}}]};
      sent.push({path,body});
      return {current:{id:'cv',revision:body.action==='approve'?2:1}};
    }});
  const panel=vm.runInContext(source+'\ncharterReview({id:"cv",revision:1})',ctx);
  return {nodes,sent,saved,panel};
}
for (const [action,n,version] of [['approve',0,2],['reject',1,1]]) {
  test('pending charter renders field diff and requires a decision reason · '+action, async ()=>{
    const {nodes,sent,saved,panel}=fixture();
    await new Promise(resolve=>setImmediate(resolve));
    assert.ok(panel.open);
    assert.equal(nodes.find(x=>x.tag==='dd').textContent,'30 → 未设上限');
    const input=nodes.find(x=>x.tag==='input');
    const btn=nodes.filter(x=>x.tag==='button')[n];
    input.value='  '; await btn.onclick();
    assert.ok(input.focused);
    assert.equal(sent.length,0);
    input.value=' rationale '; await btn.onclick();
    assert.equal(sent[0].path,'/items/cv/amendments/abc/decision');
    assert.deepEqual({...sent[0].body},{action,revision:1,reason:'rationale'});
    assert.equal(saved[0].revision,version);
    assert.ok(btn.disabled);
  });
}

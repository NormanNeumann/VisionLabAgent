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

test('design preview keeps the falsification threshold, trigger and scope explicit', () => {
  const lines = vm.runInNewContext(source + '\ndesignLines', {})({
    gain:0.05, trials:2, minutes:3, adapter_sha256:'a'.repeat(64),
    space:{metric:'loss',direction:'min',unit:'分',baseline:'原始设置',data:'样本',split:'独立分区',
      config:{depth:1},factors:[{parameter:'depth',value:2,mechanism:'<em>深度</em>',
        responds_to:'regression',targets:['latency']}]}
  });
  assert.match(lines.join(' '),/降低至少 0.05/);
  assert.match(lines.join(' '),/退步或约束越界时优先.*latency/);
  assert.match(lines.join(' '),/2 轮开发.*3 分钟/);
  assert.ok(lines.at(-1).endsWith('a'.repeat(64)));
});

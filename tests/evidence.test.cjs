const { test } = require('node:test');
const assert = require('node:assert/strict');
const { selected, attachment, references } = require('../web/assets/evidence.js');

const a = { id: 'A' }, b = { id: 'B' };
const plan = { id: 'p', packet: 'A', hash: 'hash-A' };
const trace = { id: 'run-1', seq: 42, contract: { plan_hash: 'hash-A' } };
const studio = { contexts: [b, a], plans: [{ packet: 'B' }, plan], context: a, plan, trace };

test('selection survives newer snapshots and carries the reviewed progress sequence', () => {
  assert.deepEqual(attachment(studio,true,true,true), {
    include_studio_evidence:true, include_studio_plan:true, include_studio_trace:true,
    packet_id:'A', plan_id:'p', trace_id:'run-1', trace_seq:42,
  });
  assert.ok(selected(studio).linked);
  assert.equal(attachment(studio,false,false,false).trace_id, '');
  assert.equal(attachment(undefined,true,true,true).include_studio_evidence, false);
});
test('reports never attach another snapshot or attribute an independent trace', () => {
  assert.equal(selected({...studio,context:b}).plan,null);
  assert.equal(selected({...studio,trace:{contract:{}}}).linked,false);
  assert.equal(selected({...studio,trace:null}).plan,plan);
});
test('simulations are excluded from ordinary reports and model attachment', () => {
  const s = {...studio,trace:{...trace,contract:{...trace.contract,simulated:true}}};
  assert.equal(selected(s).trace,null);
  assert.equal(selected(s).linked,false);
  assert.equal(attachment(s,true,true,true).include_studio_trace,false);
});
test('old reference experiments stay in the library without entering current evidence', () => {
  const items = [1,2].map(project_revision=>({kind:'experiment',project:'cv',project_revision}));
  assert.deepEqual(references(items, {id:'cv',revision:2}), [items[1]]);
  assert.equal(references(items).length,2);
});

test('library renders both reversible actions, reloads shelf and restores the original item', async () => {
  const vm = require('node:vm');
  const fs = require('node:fs');
  const ids = new Map();
  function el(tag, textContent = '') {
    return {
      tag, textContent, children: [], dataset: {}, classList:{add(){}},
      append(...children) { this.children.push(...children); },
      replaceChildren(...children) { this.children = children; },
      setAttribute(){}, showModal(){this.open=true;}, close(){this.open=false;},
    };
  }
  const $ = id => { if(!ids.has(id)) ids.set(id,el(id)); return ids.get(id); };
  const study = { id:'first', name:'First', revision:1, kind:'study' };
  let lifecycle = '';
  const researchAPI = async path => {
    if (path === '') return lifecycle ? [] : [study];
    if (path === '/inactive') return lifecycle ? [{...study, lifecycle}] : [];
    assert.ok(path.startsWith('/items/first/'));
    lifecycle = ({archive:'archive',delete:'trash',restore:''})[path.split('/').pop()];
  };
  const ctx = vm.createContext({
    $, el, icon:el, studyEvidence:require('../web/assets/evidence.js'),
    document:{querySelectorAll:()=>[],addEventListener(){}},
    fmtDate:()=>'', busy:false, resume(){}, readLocal:()=>[], models:{load(){}}, intake:{},
    button:(label,onclick)=>Object.assign(el('button',label),{onclick}), researchAPI,
  });
  const source = fs.readFileSync(require.resolve('../web/assets/research.js'),'utf8');
  await vm.runInContext(source+'\nresearch.initialize()',ctx);
  assert.equal($('error').textContent, '');
  for (const [label, state] of [['归档','archive'],['移入回收站','trash']]) {
    $('brief-list').children[0].children.find(b=>b.textContent===label).onclick({stopPropagation(){}});
    assert.equal($('delete-item-dialog').open,true);
    await $('delete-item-confirm').onclick();
    assert.equal(lifecycle,state);
    const restore = $('inactive-items').children[0].children.find(b=>b.textContent==='恢复');
    await restore.onclick({currentTarget:restore});
    assert.equal(lifecycle,'');
    assert.equal($('brief-list').children[0].children[0].dataset.local,'first');
  }
});

test('verification distinguishes receipt arithmetic, external labels and simulation', () => {
  const {verification} = require('../web/assets/evidence.js');
  const trace = {contract:{}, rounds:[{evidence:{accuracy_recomputed:true}}]};
  assert.match(verification(trace), /未核对外部标签/);
  trace.label_check = {samples:12,scope:'来源未经第三方认证',
    scores:[{phase:'verify_base',accuracy:0.75,macro_recall:0.5}]};
  assert.match(verification(trace), /基线准确率 75.00%，宏平均召回率 50.00%.*未经第三方认证/);
  trace.contract.simulated = true;
  assert.doesNotMatch(verification(trace), /75.00%/);
});

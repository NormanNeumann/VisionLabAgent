const test = require('node:test');
const assert = require('node:assert/strict');
const {parse, observations, limit} = require('../web/assets/measurements.js');

test('preserves arbitrary headers, quotes, embedded line breaks and exponent notation',()=>{
  const table=parse('\ufeff编号,"条件,说明",时间,成本\r\nA,"批次""一""\n高峰",2.5E-3,-4\r\nB,低峰,.02,0\r\n');
  assert.deepEqual(table.numbers,['时间','成本']);
  assert.equal(table.rows[0][1],'批次"一"\n高峰');
  assert.equal(table.columns[1],'条件,说明');
});

test('rejects malformed input and does not convert missing values to zero',()=>{
  for(const input of ['','x,y','x,x\n1,2','a,b\n1,2,3','a,b\n1,"a','a,b\n1,"value"more','x\n'+'x'.repeat(limit)]){
    assert.throws(()=>parse(input));
  }
  assert.deepEqual(parse('x,y,z\n1,,3\n2,2,Infinity').numbers,['x']);
});

test('shows failures first for a lower-bound change rule with shuffled matching IDs',()=>{
  const data=parse('批次,方案,吞吐量\n1,b,5\n1,n,10\n2,n,12\n2,b,11');
  const detail=observations(data,{group:'方案',pair:'批次',baseline:'b',candidate:'n'},
    {name:'吞吐量',direction:'gain',each:true,min:2},{passed:false,failures:1});
  assert.ok(detail.checked);
  assert.deepEqual(detail.items.map(x=>[x.label,x.delta,x.failed]),[['2',1,true],['1',5,false]]);
});

test('never labels an observation as an individual failure for an average-only rule',()=>{
  const data=parse('工时\n2\n6');
  const d=observations(data,null,{name:'工时',direction:'low',max:3,each:false},{passed:false,failures:1});
  assert.equal(d.checked,false);
  assert.equal(d.items.length,2);
});

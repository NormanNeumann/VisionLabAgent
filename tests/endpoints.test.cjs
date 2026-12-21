const test = require('node:test');
const assert = require('node:assert/strict');
const {defaults,split,resolve} = require('../web/assets/endpoints.js');

test('expands each built-in base to the existing provider URL',()=>{
  const expected={
    chat:'https://api.openai.com/v1/chat/completions',
    responses:'https://api.openai.com/v1/responses',
    anthropic:'https://api.anthropic.com/v1/messages',
    gemini:'https://generativelanguage.googleapis.com/v1beta/models/demo:generateContent'
  };
  for(const [protocol,url] of Object.entries(expected)){
    assert.equal(resolve(defaults[protocol],protocol,'demo'),url);
    assert.equal(resolve(new URL(url).origin,protocol,'demo'),url);
    assert.equal(split(url).base,defaults[protocol]);
    assert.equal(resolve(url+'/',protocol,'demo'),url);
  }
});

test('accepts DeepSeek with or without a trailing slash, version or complete path',()=>{
  const host='https://api.deepseek.com';
  for(const base of [host,host+'/v1']){
    for(const ending of ['','/','///','/chat/completions/']){
      assert.equal(resolve(base+ending,'chat','deepseek-flash'),base+'/chat/completions');
    }
  }
  assert.equal(resolve(host,'responses','deepseek-flash'),host+'/responses');
  assert.equal(resolve(host+'/anthropic','anthropic','deepseek-flash'),host+'/anthropic/v1/messages');
});

test('retains gateway paths and versions, including model-dependent Gemini URLs',()=>{
  const proxy='https://proxy.example:8443/teams/cv/v2';
  assert.equal(resolve(proxy,'chat','a'),proxy+'/chat/completions');
  assert.equal(resolve(proxy,'gemini','model/a'),proxy+'/models/model%2Fa:generateContent');
  assert.equal(resolve(proxy+'/models/a:generateContent','gemini','b'),proxy+'/models/b:generateContent');
  assert.equal(resolve('https://responses','chat','a'),'https://responses/chat/completions');
  assert.throws(()=>resolve(proxy,'gemini',' '),/模型标识/);
});

test('manual mode preserves custom URLs exactly; automatic mode rejects mismatched paths',()=>{
  const url='https://gateway.example/org/messages/';
  assert.equal(resolve(url,'chat','a',true),url);
  assert.throws(()=>resolve(url,'chat','a'),/协议/);
  assert.equal(resolve('https://gateway.example/invoke','gemini','b',true),'https://gateway.example/invoke');
});

test('checks HTTPS, credentials, fragments, parameters and final length in both modes',()=>{
  for(const manual of [false,true]){
    for(const url of ['http://x','https://','https:///x','https://u:p@x','https://x/a b',
      'https://x?key=1','https://x/#a','https://x/\\x','https://x:abc','https://x/'+'x'.repeat(500)]){
      assert.throws(()=>resolve(url,'chat','a',manual));
    }
  }
  assert.throws(()=>resolve('https://x/'+'x'.repeat(490),'chat','a'),/500/);
});

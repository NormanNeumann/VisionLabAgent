const { test } = require('node:test');
const assert = require('node:assert/strict');
const vm = require('node:vm');
const fs = require('node:fs');
const { webcrypto } = require('node:crypto');
const script = fs.readFileSync('web/assets/interfaces.js', 'utf8');

test('lost reply reuses request ID after reload without storing prompt or path', async () => {
  const storage = new Map(), requests = [];
  function reload() {
    const ctx = vm.createContext({
      crypto: webcrypto, TextEncoder, token:'local',
      sessionStorage:{
        getItem:k=>storage.get(k), setItem:(k,v)=>storage.set(k,v), removeItem:k=>storage.delete(k)
      },
      async fetch(url, options) {
        requests.push(JSON.parse(options.body));
        if (requests.length === 1) throw Error('lost HTTP response');
        return {ok:true, json:async()=>({ok:true})};
      }
    });
    vm.runInContext(script,ctx);
    return () => ctx.identifiedRequest('/items/demo/messages', {text:'private text'}, 'id');
  }
  await assert.rejects(reload(),/lost HTTP response/);
  assert.equal(storage.size, 1);
  assert.ok(!JSON.stringify([...storage]).includes('private text'));
  await reload()();
  assert.equal(requests[0].id,requests[1].id);
  assert.equal(storage.size,0);
  await reload()();
  assert.notEqual(requests[1].id,requests[2].id);
});

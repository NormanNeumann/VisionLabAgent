// Optional DOM integration test inside the isolated cloud regression environment.
const {JSDOM, VirtualConsole}=require('jsdom');
const assert=require('node:assert/strict');
const {setTimeout:wait}=require('node:timers/promises');
const origin=process.argv[2];
assert.match(origin,/^http:\/\/127\.0\.0\.1:\d+$/);
async function test(){
  const errors=[];
  const virtualConsole=new VirtualConsole();
  virtualConsole.on('jsdomError',e=>errors.push(e.message));
  const browser=await JSDOM.fromURL(origin+'/#local/demo',{
    virtualConsole,resources:'usable',runScripts:'dangerously',pretendToBeVisual:true,
    beforeParse(w){
      w.scrollTo=()=>{};
      w.HTMLElement.prototype.scrollIntoView=()=>{};
      w.structuredClone=structuredClone;
      w.TextDecoder=TextDecoder;
      w.ResizeObserver=class { observe(){} disconnect(){} };
      w.HTMLCanvasElement.prototype.getContext=()=>null;
      w.fetch=(p,opts)=>{
        const url=new URL(p,origin);
        assert.equal(url.origin,origin);
        return fetch(url,opts);
      };
    }
  });
  const d=browser.window.document;
  async function until(fn){
    for(let i=0;i<120;i++){if(fn())return;await wait(50);}
    throw Error('Timed out: '+fn+' / '+errors.join(' ')+' / '+[...d.querySelectorAll('.error')].map(e=>e.textContent).join(' '));
  }
  try{
    await until(()=>d.querySelector('#overview .vl-info'));
    d.querySelector('[data-page="examples"]').click();
    d.getElementById('open-loop-demo').click();
    await until(()=>d.querySelector('#loop-demo')?.textContent.includes('519 → 527'));
    assert.equal(d.querySelectorAll('#loop-demo .vl-replicas tr').length,6);
    const history=d.querySelector('#loop-demo select');
    history.value='examples/first-run';history.dispatchEvent(new browser.window.Event('change'));
    await until(()=>d.querySelectorAll('#loop-demo .vl-point').length===7);
    d.querySelector('[data-page="progress"]').click();
    const panel=d.querySelector('#overview .vl-loop');
    const click=txt=>[...panel.querySelectorAll('button')].find(b=>b.textContent===txt).click();
    click('新建委托');
    await until(()=>panel.querySelector('form .primary:enabled'));
    const f=panel.querySelector('form');
    assert.equal(f.checkValidity(),false);
    f.querySelector('select').value='step';
    f.querySelector('input[placeholder="输入或查找实例"]').value='vl-dummy';
    f.querySelectorAll('.vl-check input')[1].checked=true;
    assert.ok(f.checkValidity());
    f.requestSubmit();
    await until(()=>panel.textContent.includes('批准这一步'));
    click('取消后续动作');
    await until(()=>panel.textContent.includes('已取消后续动作'));
    d.querySelector('[data-page="reports"]').click();
    assert.ok(d.querySelector('#brief-report').textContent.includes('自主研究'));
    assert.deepEqual(errors,[]);
    console.log('VL_UI_PASS · replay, dry approval, cancellation, report');
  }finally{browser.window.close();}
}
test().catch(e=>{console.error(e);process.exitCode=1;});

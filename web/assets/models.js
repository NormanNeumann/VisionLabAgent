const stages = {main:'主 Agent',literature:'文献研究',implement:'工程实现',training:'训练诊断',clarify:'需求澄清',review:'任务书审查',research:'研究分析',strict:'实验设计与深入论证',verify:'独立复核',write:'报告撰写'};

function button(label,action,cls='',symbol) {
  const b=el('button',label,cls);
  b.type='button';
  if (symbol) b.prepend(icon(symbol));
  b.onclick=action;
  return b;
}

const models = (() => {
  let state={connections:{},stages:{},routes:{},missing:[]}, editing=null;
  const form=$('connection-form'), fields=form.elements;
  const endpoint=()=>editing ? editing.url : endpoints.resolve(
    fields.url.value,fields.protocol.value,fields.model.value,fields.manual.checked
  );
  function preview(){
    const note=$('address-note'), manual=fields.manual.checked, protocol=fields.protocol.value;
    $('address-label').textContent=manual?'完整请求地址':'Base URL（基础地址）';
    if(!manual && ['chat','responses'].includes(protocol))fields.url.setAttribute('list','model-bases');
    else fields.url.removeAttribute('list');
    fields.url.placeholder=manual?'填写完整的 HTTPS 请求地址':endpoints.defaults[protocol];
    fields.url.setCustomValidity('');
    if(editing){
      note.textContent='请求地址与密钥绑定。更换地址或协议请添加新连接。';
      return;
    }
    try{
      const url=endpoint();
      if(manual)note.textContent='按原地址发送，不追加路径。请核对域名。';
      else note.replaceChildren('实际请求地址 ',el('code',url));
    }catch(e){
      note.textContent=e.message;
      fields.url.setCustomValidity(e.message);
    }
  }
  const profile=stage=>{
    const binding=state.stages[stage]||{};
    const config=state.connections[binding.connection||state.default];
    if (!config) return null;
    return {...config,model:binding.model||config.model,missing:state.missing.includes(config.id),route:state.routes[stage]};
  };
  function render(next) {
    state=next;
    $('route-note').textContent='';
    $('keychain-status').textContent=state.keychain ? state.label+'可用' : '系统凭据库不可用 · 仅本次会话';
    const list=$('connections'), configs=Object.values(state.connections);
    list.replaceChildren();
    const options=()=>configs.map(c=>new Option(c.name+' · '+c.model,c.id));
    $('default-model').replaceChildren(...options());
    $('default-model').value=state.default;
    $('routing-panel').hidden=!configs.length;
    if(!configs.length) {
      const start=el('div','','empty-state');
      start.append(el('p','还没有模型连接。添加后可以在你的研究或实验中提问。'),button('添加第一个连接',()=>edit(),'quiet','plus'));
      list.append(start);
    }
    for(const config of configs){
      const row=el('div','','profile-row row'), description=el('div','');
      const missing=state.missing.includes(config.id);
      const info=[config.model,new URL(config.url).host,missing?'需重新填写密钥':config.storage==='keychain'?state.label:'本次会话'];
      const title=el('div','','title-row');title.append(el('strong',config.name));
      if(config.id===state.default)title.append(el('span','默认','tag'));
      description.append(title,el('small',info.join(' · ')));
      const actions=el('div','','actions');
      const test=button('测试连接',async()=>{
        test.disabled=true;
        $('connection-note').textContent='正在发起一次测试请求…';
        try{
          const result=await researchAPI('/models/'+config.id+'/test',{});
          $('connection-note').textContent=config.name+' 连接成功 · '+result.model+(result.reported?'':'（请求型号）');
        }catch(e){$('connection-note').textContent=e.message;}
        finally{test.disabled=false;}
      });
      test.title='发送一条简短测试消息，可能产生 API 费用';test.disabled=missing;
      actions.append(test,button(missing?'补充密钥':'编辑',()=>edit(config)),button('移除',()=>remove(config),'quiet'));
      row.append(description,actions);list.append(row);
    }
    $('role-fields').replaceChildren();
    for(const [stage,label] of Object.entries(stages)){
      const row=el('div','','route-row'), provider=el('select',''), model=el('input','');
      provider.setAttribute('aria-label',label+'连接');
      provider.name=stage;
      provider.replaceChildren(new Option('跟随默认连接',''),...options());
      provider.value=state.stages[stage]?.connection||'';
      model.setAttribute('aria-label',label+'模型');
      model.name=stage+'-model';model.placeholder='使用连接的模型';model.maxLength=128;
      model.value=state.stages[stage]?.model||'';
      const restrict=()=>{
        const chosen=state.connections[provider.value||$('default-model').value];
        model.disabled=chosen?.protocol==='gemini';
        model.placeholder=model.disabled?'模型由请求地址指定':'使用连接的模型';
        if(model.disabled)model.value='';
      };
      provider.onchange=restrict;restrict();
      row.append(el('span',label),provider,model);$('role-fields').append(row);
    }
    $('default-model').onchange=()=>{for(const select of $('role-fields').querySelectorAll('select'))select.onchange();};
    document.dispatchEvent(new Event('models-changed'));
  }
  async function load(){ render(await researchAPI('/models')); }
  function storageHint(){
    const changed=editing&&editing.storage!==fields.storage.value;
    const required=!editing||changed||state.missing.includes(editing.id);
    $('model-key').required=required;
    $('model-key').placeholder=required?'输入此连接的密钥':'留空沿用原密钥，输入新值可替换';
    $('storage-note').textContent=fields.storage.value==='keychain'?
      '密钥由系统管理，重启后可继续使用。连接列表不显示密钥。':
      '仅保留至本机服务退出。'+(changed?'保存后将移除此连接原有的钥匙串条目。':'');
  }
  function edit(config=null){
    editing=config;
    form.reset();
    $('model-title').textContent=config?'编辑连接':'添加连接';
    fields.provider.value=config?.name||'';
    fields.protocol.value=config?.protocol||'responses';
    fields.model.value=config?.model||'';
    fields.manual.checked=!!config;
    $('manual-address').hidden=!!config;
    fields.url.value=config?.url||endpoints.defaults[fields.protocol.value];
    fields.protocol.disabled=fields.url.readOnly=!!config;
    fields.model.readOnly=config?.protocol==='gemini';
    preview();
    fields.storage.options[0].textContent=state.label||'系统凭据库';
    fields.storage.options[0].disabled=!state.keychain;
    fields.storage.value=config?.storage||(state.keychain?'keychain':'session');
    storageHint();
    $('model-error').textContent='';
    $('model-editor').showModal();
  }
  fields.protocol.onchange=()=>{
    if(!fields.manual.checked && Object.values(endpoints.defaults).includes(fields.url.value)){
      fields.url.value=endpoints.defaults[fields.protocol.value];
    }
    preview();
  };
  fields.manual.onchange=()=>{
    if(!fields.manual.checked)fields.url.value=endpoints.split(fields.url.value).base;
    else if(fields.url.validity.valid){
      fields.url.value=endpoints.resolve(fields.url.value,fields.protocol.value,fields.model.value);
    }
    preview();
  };
  fields.url.oninput=fields.model.oninput=preview;
  fields.storage.onchange=storageHint;
  $('model-editor').onclose=()=>{$('model-key').value='';};
  window.addEventListener('pagehide',()=>{$('model-key').value='';});
  $('add-connection').onclick=()=>edit();
  form.onsubmit=async event=>{
    event.preventDefault();
    const key=$('model-key').value.trim();
    const submit=form.querySelector('.primary');submit.disabled=true;
    $('model-error').textContent='';
    try {
      const data={name:fields.provider.value.trim(),protocol:fields.protocol.value,model:fields.model.value.trim(),url:endpoint(),storage:fields.storage.value};
      if(editing)data.id=editing.id;
      if(key && !/^[!-~]+$/.test(key)) throw Error('密钥格式无效，请检查是否包含空格。');
      render(await researchAPI('/models',data,key));
      $('model-editor').close();
      $('connection-note').textContent='连接已保存。可测试连接，或回到工作台开始对话。';
    }catch(e){$('model-error').textContent=e.message;}
    finally{submit.disabled=false;}
  };
  function remove(config){
    $('remove-note').textContent='将从本机移除「'+config.name+'」及其密钥，使用此连接的阶段会改用默认连接。不会撤销服务商处的密钥。';
    $('remove-error').textContent='';
    $('remove-confirm').onclick=async()=>{
      try{
        render(await researchAPI('/models/'+config.id+'/remove',{}));
        $('connection-note').textContent='已移除连接。';$('remove-model').close();
      }catch(e){$('remove-error').textContent=e.message;}
    };
    $('remove-model').showModal();
  }
  $('routing').onsubmit=async e=>{
    e.preventDefault();
    const fields=e.target.elements, routes={};
    for(const stage of Object.keys(stages)){
      const connection=fields[stage].value,model=fields[stage+'-model'].value.trim();
      if(model||connection)routes[stage]={connection,model};
    }
    try{
      render(await researchAPI('/models/routes',{default:$('default-model').value,stages:routes}));
      $('route-note').textContent='阶段映射已生效。';
    }catch(e){$('route-note').textContent=e.message;}
  };
  return {load,profile};
})();

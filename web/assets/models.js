const stages = {
  main: '主 Agent',
  clarify: '需求澄清',
  review: '任务书审查',
  research: '研究分析',
  literature: '文献研究',
  strict: '实验设计与深入论证',
  implement: '工程实现',
  training: '训练诊断',
  verify: '独立复核',
  write: '报告撰写',
};

const ALL_QUOTA_STAGES = {
  plan: '三阶段研究计划',
  ...stages,
};

function button(label, action, cls = '', symbol) {
  const b = el('button', label, cls);
  b.type = 'button';
  if (symbol) b.prepend(icon(symbol));
  b.onclick = action;
  return b;
}

const models = (() => {
  let state = {
    connections: {},
    stages: {},
    routes: {},
    missing: [],
    limits_k: {},
    recommended_limits_k: { plan: 8, strict: 6, research: 6, verify: 6, write: 6, implement: 6, literature: 4, training: 4, review: 4, main: 4, clarify: 2 },
    stage_kinds: { plan: '长文本推理', strict: '长文本推理', research: '长文本推理', verify: '长文本推理', write: '长文本推理', implement: '长文本推理', literature: '中等分析', training: '中等分析', review: '中等分析', main: '主控协调', clarify: '短对话输出' },
  };
  let editing = null;
  const form = $('connection-form'), fields = form.elements;

  const endpoint = () => editing ? editing.url : endpoints.resolve(
    fields.url.value, fields.protocol.value, fields.model.value, fields.manual.checked
  );

  function preview() {
    const note = $('address-note'), manual = fields.manual.checked, protocol = fields.protocol.value;
    $('address-label').textContent = manual ? '完整请求地址' : 'Base URL（基础地址）';
    if (!manual && ['chat', 'responses'].includes(protocol)) fields.url.setAttribute('list', 'model-bases');
    else fields.url.removeAttribute('list');
    fields.url.placeholder = manual ? '填写完整的 HTTPS 请求地址' : endpoints.defaults[protocol];
    fields.url.setCustomValidity('');
    if (editing) {
      note.textContent = '请求地址与密钥绑定。更换地址或协议请添加新连接。';
      return;
    }
    try {
      const url = endpoint();
      if (manual) note.textContent = '按原地址发送，不追加路径。请核对域名。';
      else note.replaceChildren('实际请求地址 ', el('code', url));
    } catch (e) {
      note.textContent = e.message;
      fields.url.setCustomValidity(e.message);
    }
  }

  const profile = stage => {
    const key = stage === 'plan' ? 'main' : stage;
    const binding = state.stages[key] || {};
    const config = state.connections[binding.connection || state.default];
    if (!config) return null;
    return {
      ...config,
      model: binding.model || config.model,
      missing: state.missing.includes(config.id),
      route: state.routes[key],
    };
  };

  const limitK = stage => state.limits_k?.[stage] ?? state.recommended_limits_k?.[stage] ?? 4;
  const recommendedLimitK = stage => state.recommended_limits_k?.[stage] ?? 4;
  const stageKind = stage => state.stage_kinds?.[stage] ?? '标准';

  function renderPolicyPanel() {
    const host = $('policy-cards');
    if (!host) return;
    const pol = executionPolicy.current();
    const note = $('policy-note');
    host.replaceChildren();

    async function persist(patch, msg) {
      if (note) note.textContent = '正在保存策略…';
      try {
        await executionPolicy.save(patch);
        if (note) note.textContent = msg || '策略已生效（服务端硬约束）';
      } catch (e) {
        if (note) note.textContent = e.message;
      }
    }

    // Card 1: Mac Local Lightweight
    const c1 = el('div', '', 'policy-card' + (pol.allow_local_mac ? ' enabled' : ''));
    const h1 = el('div', '', 'policy-head');
    const sw1Label = el('label', '', 'switch-label');
    const sw1 = el('input', ''); sw1.type = 'checkbox'; sw1.checked = !!pol.allow_local_mac;
    sw1Label.append(sw1, el('span', pol.allow_local_mac ? '已开启' : '已锁定'));
    h1.append(el('strong', 'Mac 本地轻量执行'), sw1Label);
    c1.append(
      h1,
      el('small', '允许在本机 macOS 运行轻量级验证与对照实验（默认关闭以保持硬约束）。'),
    );
    const macParams = el('div', '', 'pair');
    const minIn = el('input', ''); minIn.type = 'number'; minIn.min = 1; minIn.max = 60; minIn.value = pol.local_mac_max_minutes;
    const triIn = el('input', ''); triIn.type = 'number'; triIn.min = 1; triIn.max = 8; triIn.value = pol.local_mac_max_trials;
    const lMin = el('label', '单次最长（分钟）'); lMin.append(minIn);
    const lTri = el('label', '最多候选（轮）'); lTri.append(triIn);
    macParams.append(lMin, lTri);
    c1.append(macParams);
    sw1.onchange = () => persist({ allow_local_mac: sw1.checked }, sw1.checked ? '已开启 Mac 本地轻量执行' : '已锁定 Mac 本地执行');
    minIn.onchange = () => persist({ local_mac_max_minutes: Math.max(1, Math.min(60, Number(minIn.value) || 10)) }, '已更新 Mac 时限硬约束');
    triIn.onchange = () => persist({ local_mac_max_trials: Math.max(1, Math.min(8, Number(triIn.value) || 3)) }, '已更新 Mac 候选上限');

    // Card 2: Google Colab GPU (T4 / A100 / CPU)
    const c2 = el('div', '', 'policy-card' + (pol.colab_enabled ? ' enabled' : ''));
    const h2 = el('div', '', 'policy-head');
    const sw2Label = el('label', '', 'switch-label');
    const sw2 = el('input', ''); sw2.type = 'checkbox'; sw2.checked = !!pol.colab_enabled;
    sw2Label.append(sw2, el('span', pol.colab_enabled ? '已开启' : '已锁定'));
    h2.append(el('strong', 'Google Colab GPU'), sw2Label);
    c2.append(
      h2,
      el('small', 'GPU 场景通过 Colab 运行并自动嵌入设备断言（T4 / A100），产物可一键导回大屏。'),
    );
    const gpuSel = el('select', '');
    gpuSel.append(
      new Option('NVIDIA T4 GPU（硬断言 T4）', 'T4'),
      new Option('NVIDIA A100 GPU（硬断言 A100）', 'A100'),
      new Option('Colab CPU（无 GPU 依赖）', 'CPU'),
    );
    gpuSel.value = pol.colab_gpu || 'T4';
    const lGpu = el('label', '目标硬件硬约束'); lGpu.append(gpuSel);
    c2.append(lGpu);
    sw2.onchange = () => persist({ colab_enabled: sw2.checked }, sw2.checked ? '已开启 Google Colab 执行策略' : '已锁定 Google Colab 策略');
    gpuSel.onchange = () => persist({ colab_gpu: gpuSel.value }, '已切换 Colab 目标设备为 ' + gpuSel.value);

    // Card 3: GCP Reserved (Paused)
    const c3 = el('div', '', 'policy-card' + (pol.gcp_enabled ? ' enabled' : ' paused'));
    const h3 = el('div', '', 'policy-head');
    const sw3Label = el('label', '', 'switch-label');
    const sw3 = el('input', ''); sw3.type = 'checkbox'; sw3.checked = !!pol.gcp_enabled;
    sw3Label.append(sw3, el('span', pol.gcp_enabled ? '已启用' : '暂缓锁定'));
    h3.append(el('strong', 'GCP 云端计算（保留）'), sw3Label);
    c3.append(
      h3,
      el('small', '本阶段暂缓 GCP 开发，默认锁定以防误操作产生云端费用；入口完整保留，成熟版可随时开启。'),
      el('span', pol.gcp_enabled ? 'GCP 入口已解锁' : '本阶段暂缓 · 保留接口', 'pill ' + (pol.gcp_enabled ? 'pill-ok' : 'pill-warn')),
    );
    sw3.onchange = () => persist({ gcp_enabled: sw3.checked }, sw3.checked ? '已解锁 GCP 保留入口' : '已恢复 GCP 暂缓锁定');

    host.append(c1, c2, c3);
  }

  document.addEventListener('policy-changed', renderPolicyPanel);

  function render(next) {
    state = next;
    $('route-note').textContent = '';
    $('keychain-status').textContent = state.keychain ? state.label + '可用' : '系统凭据库不可用 · 仅本次会话';
    const list = $('connections'), configs = Object.values(state.connections);
    list.replaceChildren();
    const options = () => configs.map(c => new Option(c.name + ' · ' + c.model, c.id));
    $('default-model').replaceChildren(...options());
    $('default-model').value = state.default;
    $('routing-panel').hidden = !configs.length;
    if (!configs.length) {
      const start = el('div', '', 'empty-state');
      start.append(el('p', '还没有模型连接。添加后可以在你的研究或实验中提问与规划。'), button('添加第一个连接', () => edit(), 'quiet', 'plus'));
      list.append(start);
    }
    for (const config of configs) {
      const row = el('div', '', 'profile-row row'), description = el('div', '');
      const missing = state.missing.includes(config.id);
      const info = [config.model, new URL(config.url).host, missing ? '需重新填写密钥' : config.storage === 'keychain' ? state.label : '本次会话'];
      const title = el('div', '', 'title-row'); title.append(el('strong', config.name));
      if (config.id === state.default) title.append(el('span', '默认', 'pill pill-info'));
      description.append(title, el('small', info.join(' · ')));
      const actions = el('div', '', 'actions');
      if (config.id !== state.default) {
        actions.append(button('设为默认', async () => {
          $('connection-note').textContent = '正在切换默认连接…';
          try {
            render(await researchAPI('/models/routes', {
              default: config.id,
              stages: state.stages,
              limits_k: state.limits_k || {},
            }));
            $('connection-note').textContent = '默认连接已切换为 ' + config.name + '。';
          } catch (e) { $('connection-note').textContent = e.message; }
        }));
      }
      const test = button('测试连接', async () => {
        test.disabled = true;
        $('connection-note').textContent = '正在发起一次测试请求…';
        try {
          const result = await researchAPI('/models/' + config.id + '/test', {});
          $('connection-note').textContent = config.name + ' 连接成功 · ' + result.model + (result.reported ? '' : '（请求型号）');
        } catch (e) { $('connection-note').textContent = e.message; }
        finally { test.disabled = false; }
      });
      test.title = '发送一条简短测试消息，可能产生 API 费用'; test.disabled = missing;
      actions.append(test, button(missing ? '补充密钥' : '编辑', () => edit(config)), button('移除', () => remove(config), 'quiet'));
      row.append(description, actions); list.append(row);
    }

    const roleHost = $('role-fields');
    roleHost.replaceChildren();
    const headerRow = el('div', '', 'route-row head');
    headerRow.append(
      el('span', '研究阶段'),
      el('span', '任务类型'),
      el('span', '模型连接'),
      el('span', '自定义模型（选填）'),
      el('span', '额度 (k tokens)'),
    );
    roleHost.append(headerRow);

    for (const [stage, label] of Object.entries(ALL_QUOTA_STAGES)) {
      const row = el('div', '', 'route-row');
      const kind = stageKind(stage);
      const kindPill = el('span', kind, 'pill ' + (kind === '长文本推理' ? 'pill-info' : kind === '短对话输出' ? 'pill-ok' : 'pill-muted'));
      const limitWrap = el('div', '', 'limit-cell');
      const limitInput = el('input', '');
      limitInput.type = 'number'; limitInput.min = 1; limitInput.max = 32; limitInput.step = 1;
      limitInput.name = 'limit-' + stage;
      limitInput.value = String(limitK(stage));
      limitInput.setAttribute('aria-label', label + ' 合并额度（k tokens）');
      limitInput.title = '推理 + 输出合并上限，推荐 ' + recommendedLimitK(stage) + ' k tokens';
      limitWrap.append(limitInput, el('small', 'k（荐 ' + recommendedLimitK(stage) + '）'));

      if (stage === 'plan') {
        row.append(
          el('strong', label),
          kindPill,
          el('small', '固定使用「主 Agent」连接'),
          el('small', '与主 Agent 一致'),
          limitWrap,
        );
      } else {
        const provider = el('select', ''), model = el('input', '');
        provider.setAttribute('aria-label', label + '连接');
        provider.name = stage;
        provider.replaceChildren(new Option('跟随默认连接', ''), ...options());
        provider.value = state.stages[stage]?.connection || '';
        model.setAttribute('aria-label', label + '模型');
        model.name = stage + '-model'; model.placeholder = '使用连接的模型'; model.maxLength = 128;
        model.value = state.stages[stage]?.model || '';
        const restrict = () => {
          const chosen = state.connections[provider.value || $('default-model').value];
          model.disabled = chosen?.protocol === 'gemini';
          model.placeholder = model.disabled ? '模型由请求地址指定' : '使用连接的模型';
          if (model.disabled) model.value = '';
        };
        provider.onchange = restrict; restrict();
        row.append(el('span', label), kindPill, provider, model, limitWrap);
      }
      roleHost.append(row);
    }

    $('default-model').onchange = () => {
      for (const select of $('role-fields').querySelectorAll('select')) select.onchange();
    };
    document.dispatchEvent(new Event('models-changed'));
  }

  $('follow-default-all').onclick = () => {
    for (const select of $('role-fields').querySelectorAll('select')) {
      select.value = '';
      select.onchange();
    }
    for (const inp of $('role-fields').querySelectorAll('input[name$="-model"]')) inp.value = '';
    $('route-note').textContent = '已将所有角色设为「跟随默认连接」，请点击保存生效。';
  };

  $('reset-recommended-limits').onclick = () => {
    for (const stage of Object.keys(ALL_QUOTA_STAGES)) {
      const inp = $('role-fields').querySelector(`input[name="limit-${stage}"]`);
      if (inp) inp.value = String(recommendedLimitK(stage));
    }
    $('route-note').textContent = '已填入推荐额度（长文本推理 6–8k，短对话 2–4k），请点击保存生效。';
  };

  async function load() {
    const [m] = await Promise.all([researchAPI('/models'), executionPolicy.load()]);
    render(m);
    renderPolicyPanel();
  }

  function storageHint() {
    const changed = editing && editing.storage !== fields.storage.value;
    const required = !editing || changed || state.missing.includes(editing.id);
    $('model-key').required = required;
    $('model-key').placeholder = required ? '输入此连接的密钥' : '留空沿用原密钥，输入新值可替换';
    $('storage-note').textContent = fields.storage.value === 'keychain' ?
      '密钥由系统管理，重启后可继续使用。连接列表不显示密钥。' :
      '仅保留至本机服务退出。' + (changed ? '保存后将移除此连接原有的钥匙串条目。' : '');
  }

  function edit(config = null) {
    editing = config;
    form.reset();
    $('model-title').textContent = config ? '编辑连接' : '添加连接';
    fields.provider.value = config?.name || '';
    fields.protocol.value = config?.protocol || 'responses';
    fields.model.value = config?.model || '';
    fields.manual.checked = !!config;
    $('manual-address').hidden = !!config;
    fields.url.value = config?.url || endpoints.defaults[fields.protocol.value];
    fields.protocol.disabled = fields.url.readOnly = !!config;
    fields.model.readOnly = config?.protocol === 'gemini';
    preview();
    fields.storage.options[0].textContent = state.label || '系统凭据库';
    fields.storage.options[0].disabled = !state.keychain;
    fields.storage.value = config?.storage || (state.keychain ? 'keychain' : 'session');
    storageHint();
    $('model-error').textContent = '';
    $('model-editor').showModal();
  }

  fields.protocol.onchange = () => {
    if (!fields.manual.checked && Object.values(endpoints.defaults).includes(fields.url.value)) {
      fields.url.value = endpoints.defaults[fields.protocol.value];
    }
    preview();
  };
  fields.manual.onchange = () => {
    if (!fields.manual.checked) fields.url.value = endpoints.split(fields.url.value).base;
    else if (fields.url.validity.valid) {
      fields.url.value = endpoints.resolve(fields.url.value, fields.protocol.value, fields.model.value);
    }
    preview();
  };
  fields.url.oninput = fields.model.oninput = preview;
  fields.storage.onchange = storageHint;
  $('model-editor').onclose = () => { $('model-key').value = ''; };
  window.addEventListener('pagehide', () => { $('model-key').value = ''; });
  $('add-connection').onclick = () => edit();

  form.onsubmit = async event => {
    event.preventDefault();
    const key = $('model-key').value.trim();
    const submit = form.querySelector('.primary'); submit.disabled = true;
    $('model-error').textContent = '';
    try {
      const data = {
        name: fields.provider.value.trim(),
        protocol: fields.protocol.value,
        model: fields.model.value.trim(),
        url: endpoint(),
        storage: fields.storage.value,
      };
      if (editing) data.id = editing.id;
      if (key && !/^[!-~]+$/.test(key)) throw Error('密钥格式无效，请检查是否包含空格。');
      render(await researchAPI('/models', data, key));
      $('model-editor').close();
      $('connection-note').textContent = '连接已保存。可测试连接，或回到工作台开始研究。';
    } catch (e) { $('model-error').textContent = e.message; }
    finally { submit.disabled = false; }
  };

  function remove(config) {
    $('remove-note').textContent = '将从本机移除「' + config.name + '」及其密钥，使用此连接的阶段会改用默认连接。不会撤销服务商处的密钥。';
    $('remove-error').textContent = '';
    $('remove-confirm').onclick = async () => {
      try {
        render(await researchAPI('/models/' + config.id + '/remove', {}));
        $('connection-note').textContent = '已移除连接。'; $('remove-model').close();
      } catch (e) { $('remove-error').textContent = e.message; }
    };
    $('remove-model').showModal();
  }

  $('routing').onsubmit = async e => {
    e.preventDefault();
    const f = e.target.elements, routes = {}, limits_k = {};
    for (const stage of Object.keys(stages)) {
      const connection = f[stage].value, model = f[stage + '-model'].value.trim();
      if (model || connection) routes[stage] = { connection, model };
    }
    for (const stage of Object.keys(ALL_QUOTA_STAGES)) {
      const raw = Number(f['limit-' + stage]?.value);
      limits_k[stage] = Math.max(1, Math.min(32, Math.round(raw || recommendedLimitK(stage))));
    }
    try {
      render(await researchAPI('/models/routes', {
        default: $('default-model').value,
        stages: routes,
        limits_k,
      }));
      $('route-note').textContent = '阶段模型与 Token 额度设置已生效。';
    } catch (e) { $('route-note').textContent = e.message; }
  };

  return { load, profile, limitK, recommendedLimitK, stageKind, renderPolicyPanel };
})();

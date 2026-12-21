// One authenticated, local reviewer. The server owns the diff and version.
function charterReview(item) {
  const path = '/items/' + encodeURIComponent(item.id) + '/amendments';
  const panel = el('details', '', 'charter-meta');
  const summary = el('summary', '正在核对任务书…');
  const message = el('p', '', 'error');
  const modes = {copilot: '辅助 · 仅建议', supervised: '半自动', autonomous: '预授权'};
  const fields = {requirements:'执行条件',design:'实验设计', name:'名称', question:'问题', governance_mode:'治理模式', scope:'授权范围',
    rules:'验收指标', budget:'运行预算', token_budget_k:'常规预算（k tokens）',
    criteria:'验收说明', repo:'代码', data:'数据', environment:'环境'};
  const show = (k, v) => {
    if (k === 'requirements') return describeRequirements(v);
    if (k === 'design') return v ? designLines(v).join(' · ') : '未绑定';
    if (v === null || v === '') return k === 'token_budget_k' ? '未设上限' : '未填写';
    if (k === 'governance_mode') return modes[v];
    if (k !== 'rules') return String(v);
    return v.map(r => [r.name, measurements.directions[r.direction],
      r.min == null ? '' : '≥ ' + r.min, r.max == null ? '' : '≤ ' + r.max,
      r.unit, r.each ? '逐种子' : '均值'].filter(Boolean).join(' ')).join('、') || '无';
  };
  panel.append(summary, message);
  researchAPI(path).then(data => {
    if (data.revision !== item.revision) throw Error('任务书已更新，请重新打开');
    const active = data.proposals.find(p => p.state === 'pending');
    const questions = Object.values(data.questions);
    const conflicts = data.assessment?.conflicts || [];
    summary.textContent = (modes[item.governance_mode] || modes.supervised) + ' · 任务书审查 · ' +
      (active ? '待审批，已暂停新实验' : conflicts.length ? conflicts.length + ' 项冲突，本机设计已阻止' : questions.length ? questions.length + ' 项待明确' : item.design ? '已签发单因素实验设计' : '已登记关键条件');
    panel.open = !!active || !!item.human_override || !!conflicts.length;
    if (item.requirements) panel.append(el('p', '当前执行条件 · ' + describeRequirements(item.requirements)));
    for (const c of conflicts) panel.append(el('p', c.detail, 'v4-warn'));
    if (item.human_override) panel.append(el('p', '该版本含人工覆写，结果仅供参考，不可认定为通过独立复验。', 'v4-warn'));
    if (active) {
      panel.append(el('h3', '修订 v' + item.revision + ' → v' + (item.revision + 1)),
        el('p', active.reason), el('small', '依据 · ' + active.source + ' · ' + active.evidence_id.slice(0,12)));
      if (active.source === 'probe') {
        panel.append(el('p', '本机探针已停止运行。审批只处理任务书，修正适配器后需重新授权，所有检查继续生效。', 'v4-warn'));
        const evidence = el('details', '');
        evidence.append(el('summary', '查看探针证据'), el('pre', JSON.stringify({
          作业:active.evidence_id, 脚本指纹:active.adapter_sha256,
          运行记录:active.trace_id || '在建立运行记录前拦截', 检测结果:active.finding
        }, null, 2)));
        panel.append(evidence);
      }
      const changes = el('dl', '');
      for (const [k, values] of Object.entries(active.diff)) {
        changes.append(el('dt',fields[k] || k),el('dd',show(k,values.before) + ' → ' + show(k,values.after)));
      }
      panel.append(changes);
      for (const c of active.assessment?.conflicts || []) panel.append(el('p', '修订后仍受限 · ' + c.detail, 'v4-warn'));
      const budget = active.budget_review?.state === 'pending';
      if (active.budget_review) panel.append(el('p', budget ?
        '先单独审阅预算。批准后仍需签发新版本才生效，驳回将终止整份提案并记录人工覆写。' :
        '预算已批准，签发后生效。历史用量继续累计。', 'v4-warn'));
      const reason = el('input', ''); reason.maxLength = 500;
      reason.placeholder = '请填写审批理由'; reason.setAttribute('aria-label',budget ? '预算审批理由' : '审批理由');
      const actions = el('div', '', 'actions');
      const decide = async action => {
        if (!reason.value.trim()) { message.textContent = '请先填写审批理由。'; reason.focus(); return; }
        for (const b of actions.children) b.disabled = true;
        try {
          const body = {revision:item.revision, action, reason:reason.value.trim()};
          if (budget) body.fingerprint = active.budget_review.fingerprint;
          const result = await researchAPI(path + '/' + active.id + (budget ? '/budget-decision' : '/decision'), body);
          if (panel.isConnected) research.saved(result.current);
        } catch (e) {
          message.textContent = e.message;
          for (const b of actions.children) b.disabled = false;
        }
      };
      actions.append(button(budget ? '批准预算，继续审阅' : '批准并签发新版本', () => decide('approve'), 'primary'),
                     button(budget ? '驳回预算及整份提案' : '驳回并记录人工覆写', () => decide('reject'), 'negative'));
      panel.append(reason, actions);
    }
    if (questions.length) {
      panel.append(el('h3', '当前版本待明确'));
      const list = el('ul','');
      for (const q of questions) list.append(el('li',q));
      panel.append(list);
    }
    if (!active) {
      panel.className = 'design-review';
      if (item.design) panel.append(designSummary(item.design, '已签发的实验设计'));
      panel.append(requirementEditor(item, path), designEditor(item, path));
    }
    for (const p of data.proposals) {
      const basis = p.review_basis;
      if (!basis) continue;
      const details = el('details','','design-review');
      const status = {pending:'待审批', approved:'已批准', rejected:'已驳回'};
      details.append(el('summary','v'+p.revision+' 审查依据 · '+(status[p.state]||p.state)+' · '+p.evidence_id.slice(0,8)),
        el('p',basis.skill.name+' · '+basis.skill.version+' · '+basis.skill.stages.join(' / ')),
        el('p','证据包 '+basis.packet.slice(0,12)+' · 指令指纹 '+basis.skill.sha256.slice(0,12)));
      for (const [key,ref] of Object.entries(basis.papers)) details.append(el('p',[key,ref.title,ref.reference,ref.locator].join(' · ')));
      for (const link of basis.links) details.append(el('p','h'+link.candidate+' · '+link.source+' · '+link.quote+' · '+link.limit));
      for (const f of basis.findings) details.append(el('p',f.source+' · '+f.quote+' · '+f.question+' · '+f.impact));
      panel.append(details);
    }
    if (data.audit.length) {
      const log = el('details','');
      log.append(el('summary','操作记录（' + data.audit.length + '）'));
      for (const event of data.audit) {
        const verb = {billing:'模型计费核对',cloud:'云作业',labels:'封存标签复算',training:'云端训练',budget:'预算审批',probe:'本机探针',reduce_budget:'收紧预算',propose:'提交修订',approve:'批准',reject:'驳回',execute:'本机运行',verify:'封存复验',reconcile:'核对作业'}[event.action];
        const result = {reconciled:'已核对',uncertain:'待核对',reconciled_billed:'已记账',reconciled_unbilled:'确认未计费',blocked:'已拦截',submitted:'已提交',rejected:'已驳回',expired:'已过期',applied:'已更新',interrupted:'中断',authorized:'已授权',completed:'已完成',failed:'失败',approved:'已批准',pending:'待审',human_override:'人工覆写'}[event.result];
        log.append(el('p', [new Date(event.at).toLocaleString(), 'v'+event.revision,
          event.actor==='worker'?'执行器':'本机用户', verb, result, event.target.slice(0,8), event.reason].filter(Boolean).join(' · ')));
      }
      panel.append(log);
    }
  }).catch(e => { summary.textContent = '任务书审查不可用'; message.textContent = e.message; panel.open = true; });
  return panel;
}

function describeRequirements(r) {
  if (!r) return '未指定';
  const partition = {ids:'样本',sources:'来源',batches:'批次'};
  return [r.metric + (r.direction === 'min' ? ' 降低' : ' 提高') + '至少 ' + r.gain + ' ' + r.unit,
    r.device.toUpperCase(), '最多 ' + r.trials + ' 轮 / ' + r.minutes + ' 分钟',
    '按' + partition[r.partition] + '隔离', r.isolation === 'sandbox' ? '必须强隔离' : '仅可信脚本'].join(' · ');
}

function requirementEditor(item, path) {
  const box = el('details', '', 'design-review'), grid = el('div', '', 'design-fields');
  const output = el('div', ''), values = {}, initial = item.requirements || {};
  let ticket = 0;
  const reset = () => { ticket++; output.replaceChildren(); };
  function field(key, label, fallback, opts) {
    const wrap = el('label', label);
    const input = el(Array.isArray(opts) ? 'select' : 'input', '');
    if (Array.isArray(opts)) {
      for (const [value, name] of opts) input.append(new Option(name, value));
    } else if (typeof opts === 'number') {
      input.type = 'number'; input.min = opts ? '1' : '0'; input.step = opts ? '1' : 'any';
      if (opts) input.max = String(opts);
    }
    input.setAttribute('aria-label',label);
    input.required = true; input.value = initial[key] ?? fallback;
    input.oninput = reset; input.onchange = reset;
    wrap.append(input); grid.append(wrap); values[key] = input;
  }
  field('metric','主指标名称','');
  field('direction','优化方向','min',[['min','降低'],['max','提高']]);
  field('unit','主指标单位',''); field('gain','最低改善量','',0);
  field('trials','执行轮数上限',2,8); field('minutes','执行时限（分钟）',2,60);
  field('device','所需设备','cpu',[['cpu','CPU'],['gpu','必须使用 GPU']]);
  field('partition','隔离依据','ids',[['ids','样本 ID'],['sources','原始来源'],['batches','批次']]);
  field('isolation','执行环境','trusted',[['trusted','已审阅的可信脚本'],['sandbox','强隔离 · 仅 WebAssembly 像素重建']]);
  async function preview(clear) {
    reset();
    const current = ticket, conditions = {};
    if (!clear) for (const [key,control] of Object.entries(values)) {
      if (!control.reportValidity()) return;
      conditions[key] = control.type === 'number' ? control.valueAsNumber : control.value.trim();
    }
    const body = {revision:item.revision, requirements:clear ? null : conditions};
    try {
      const result = await researchAPI(path + '/review',body);
      if (ticket !== current) return;
      output.append(el('p', describeRequirements(body.requirements)));
      for (const c of result.assessment.conflicts) output.append(el('p', c.detail, 'v4-warn'));
      for (const q of Object.values(result.assessment.questions)) output.append(el('p', q));
      if (result.diff.design) output.append(el('p','签发修订将解除旧实验设计。','v4-warn'));
      const reason = el('input',''); reason.placeholder = '执行条件修订依据'; reason.maxLength = 500;
      reason.setAttribute('aria-label','执行条件修订依据');
      const submit = button('提交执行条件审批', async () => {
        if (ticket !== current || !reason.value.trim()) { reason.focus(); return; }
        submit.disabled = true;
        try {
          await researchAPI(path,{revision:item.revision, evidence_id:result.evidence_id,
            reason:reason.value.trim(), changes:{requirements:body.requirements}});
          if (box.isConnected) research.open(item.id);
        } catch(e) { output.append(el('p',e.message,'error')); submit.disabled=false; }
      }, 'primary');
      output.append(reason,submit);
    } catch(e) { if (ticket === current) output.append(el('p',e.message,'error')); }
  }
  box.append(el('summary','澄清目标与执行条件'), el('p','可选。用主指标原单位填写改善量。签发后本机实验须先绑定匹配的设计。检查只在本机进行。'),
    grid,button('检查执行条件',()=>preview(false),'quiet'));
  if (item.requirements) box.append(button('预览解除执行条件',()=>preview(true),'quiet'));
  box.append(output);
  return box;
}

function designLines(plan) {
  const s = plan.space, target = s.metric + (s.direction === 'max' ? ' 提高' : ' 降低') + '至少 ' + plan.gain + '（' + s.unit + '）';
  const response = {regression:'退步或约束越界时优先', shortfall:'增益不足时优先', general:'按初始顺序'};
  return [
    s.data + ' · ' + s.split, '基线 · ' + s.baseline + ' · ' + JSON.stringify(s.config),
    '本机 CPU · 最多 ' + plan.trials + ' 轮开发 · 含审批共 ' + plan.minutes + ' 分钟',
    '预测与反证 · 同分区相对基线的 ' + target + '，未达到或违反任一约束即否决。',
    ...(plan.discovery ? ['假设来源 · ' + plan.discovery.model + ' · 证据包 ' + plan.discovery.packet.slice(0,12) +
      (plan.discovery.idea_id ? ' · 开放假设 ' + plan.discovery.idea_id.slice(0,12) : '') +
      (plan.discovery.trace ? ' · 开发反例 ' + plan.discovery.trace.slice(0,12) : '')] : []),
    ...s.factors.map((f,i) => 'h' + (i+1) + ' · ' + f.mechanism + ' · ' + f.parameter +
      ' 从 ' + s.config[f.parameter] + ' 改为 ' + f.value + ' · ' + response[f.responds_to] +
      (f.targets?.length ? ' · 优先处理 ' + f.targets.join('、') : '') +
      (plan.discovery ? predictionLine(plan.discovery.predictions[i], s) : '')),
    '仅冻结首个达到预测的候选。开发阶段没有合格候选时，不开启封存集。',
    ...(plan.wasm_runtime ? ['WebAssembly 预测核 · 禁止导入 · 每条样本独立实例 · 宿主评分',
      '运行环境指纹 · ' + plan.wasm_runtime] : []),
    '适配器 SHA-256 · ' + plan.adapter_sha256
  ];
}

function predictionLine(p, s) {
  return ' · ' + p.evidence.join('、') + ' · ' + p.rationale + ' · 控制混杂因素 · ' + p.confound +
    ' · ' + s.metric + (s.direction === 'max' ? ' 提高' : ' 降低') + '不足 ' + p.gain + ' 即否决';
}

function designSummary(plan, title) {
  const box = el('section', '', 'design-summary');
  box.append(el('h3', title));
  for (const line of designLines(plan)) box.append(el('p', line));
  return box;
}

function designEditor(item, path) {
  const box = el('details', '', 'design-review');
  const source = el('select', ''), local = el('input', ''), fields = el('div', '', 'design-fields');
  source.setAttribute('aria-label','设计来源');
  source.append(new Option('选择与研究问题匹配的适配器', ''), new Option('本机示例 · Wine 化学数据分类', 'wine'),
    new Option('沙箱 · Digits 像素重建（WebAssembly）','wasm'),
    new Option('沙箱 · 自定义 Digits 预测核（.wat）','wat'),
    new Option('自定义 · 含 DESIGN 声明的 Python 文件', 'file'));
  local.type = 'file'; local.accept = '.py'; local.hidden = true;
  local.setAttribute('aria-label','选择已审阅的设计适配器');
  function numeric(name, value, max, step = '1') {
    const field = el('input', ''), label = el('label', name);
    field.type = 'number'; field.value = value; field.required = true;
    field.step = step; field.min = step === 'any' ? '0' : '1';
    if (max) field.max = String(max);
    label.append(field); fields.append(label);
    return field;
  }
  const gain = numeric('最小增益（指标原单位）', '', null, 'any');
  const trials = numeric('开发轮数上限', '2', 8), minutes = numeric('总时限（分钟）', '2', 60);
  const preview = el('div', ''), error = el('p', '', 'error'), note = el('small', '');
  const reason = el('input','');
  reason.placeholder = '说明设计依据与对照条件'; reason.maxLength = 500;
  reason.setAttribute('aria-label', '实验设计依据');
  let generation = 0;
  const reset = () => { generation++; preview.replaceChildren(); error.textContent = ''; };
  for (const input of [gain, trials, minutes, local]) input.oninput = reset;
  source.onchange = () => {
    reset(); local.hidden = !['file','wat'].includes(source.value);
    const wasm=['wasm','wat'].includes(source.value);
    local.accept=wasm?'.wat':'.py'; local.value='';
    trials.max=wasm?'2':'8';
    if (wasm) {
      gain.value='0.2'; trials.value='2';
      note.textContent='仅适用于 Digits 灰度像素重建。预览检查模块和入口，不运行预测。每次仅传两个邻域均值、训练均值与三个配置值。自定义 WAT 限 16 KiB。';
      return;
    }
    gain.value = source.value === 'wine' ? '0.05' : '';
    note.textContent = source.value === 'wine' ?
      '仅用于 Wine 分类课题。示例目标为准确率提高 5 个百分点。' :
      '请选择已脱敏的 UTF-8 脚本。工作台只静态读取声明和顶层依赖，不运行文件。';
  };
  const check = button('生成实验设计预览', async () => {
    reset();
    if (!source.value) { source.focus(); return; }
    for (const field of [gain,trials,minutes]) {
      if (!field.reportValidity()) return;
    }
    const ticket = generation;
    check.disabled = true;
    try {
      const body = {revision:item.revision,gain:gain.valueAsNumber,trials:trials.valueAsNumber,minutes:minutes.valueAsNumber};
      if (['wasm','wat'].includes(source.value)) body.backend='wasm';
      if (!local.hidden) {
        const file = local.files[0];
        if (body.backend==='wasm' && (!file || file.size>16384)) throw Error('请选择 16 KiB 以内的 .wat 文件。');
        if (!file || file.size > 200000) throw Error('请选择不超过 200 KB 的已审阅脚本。');
        body.source = await file.text();
      }
      const draft = await researchAPI(path + '/design', body);
      if (ticket !== generation) return;
      const submit = button('提交设计与预算审批', async () => {
        if (!reason.value.trim()) { reason.focus(); return; }
        submit.disabled = true;
        try {
          await researchAPI(path + '/design', {...body, fingerprint:draft.fingerprint,reason:reason.value.trim()});
          if (box.isConnected) research.open(item.id);
        } catch (e) { error.textContent = e.message; submit.disabled = false; }
      }, 'primary');
      preview.append(designSummary(draft.diff.design.after, '待核对的单因素实验'),reason,submit);
    } catch (e) { if (ticket === generation) error.textContent = e.message; }
    finally { check.disabled = false; }
  }, 'quiet');
  box.append(el('summary', '从适配器生成单因素实验设计'), source, local, note, fields, check, preview, error);
  return box;
}

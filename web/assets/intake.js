// Shared intake for studies (with token_budget_k & revision-isolation warning) and reference experiments (with smart group auto-detection).
const intake = (() => {
  const brief = $('brief-form'), form = $('reference-form');
  let study = null, experiment = null, file = null, uploadRevision = 0, resetRules = true;

  function toggle(node, on) {
    node.hidden = node.disabled = !on;
  }
  function field(label, control) {
    const node = el('label', label);
    node.append(control);
    return node;
  }
  function numberInput(value, placeholder) {
    const input = el('input', '');
    input.type = 'number'; input.step = 'any'; input.value = value ?? ''; input.placeholder = placeholder;
    return input;
  }
  function addRule(kind, rule = {}) {
    const fromCSV = kind === 'reference' && form.elements.source.value === 'csv';
    const manual = kind === 'reference' && !fromCSV;
    const box = el('fieldset', '', 'rule-editor');
    const line = el('div', '', 'rule-line');
    const name = el(fromCSV ? 'select' : 'input', ''), unit = el('input', ''), direction = el('select', '');
    if (fromCSV) {
      name.append(new Option('选择数值列', ''), ...file.data.numbers.map(c => new Option(c, c)));
      if (rule.name && !file.data.numbers.includes(rule.name)) name.options[0].textContent = '映射「' + rule.name + '」';
    } else { name.placeholder = '自定义名称'; name.maxLength = 256; }
    name.required = true; name.value = rule.name || '';
    if (fromCSV && name.selectedIndex < 0) name.selectedIndex = 0;
    unit.value = rule.unit || ''; unit.placeholder = '选填'; unit.maxLength = 40;
    for (const [key, label] of Object.entries(measurements.directions)) direction.append(new Option(label, key));
    direction.value = rule.direction || 'observe';
    const remove = button('', () => { box.remove(); }, 'iconbtn', 'close');
    remove.setAttribute('aria-label', '移除指标');
    line.append(field(fromCSV ? '数据列' : '指标名称', name), field('单位', unit), field('目标', direction), remove);
    box.append(line);
    const extras = el('div', '', 'rule-extra');
    const min = numberInput(rule.min, '选填'), max = numberInput(rule.max, '选填');
    const minBox = field('下限', min), maxBox = field('上限', max);
    const value = numberInput(rule.value, '必填'), base = numberInput(rule.base, '选填');
    const scope = el('select', '');
    scope.append(new Option('按均值判断', 'mean'), new Option('每条都须满足', 'each'));
    scope.value = rule.each ? 'each' : 'mean';
    const scopeBox = field('判断范围', scope);
    if (manual) {
      value.required = true;
      extras.append(field('实测值', value), field('基线值', base));
    }
    extras.append(minBox, maxBox);
    if (!manual) extras.append(scopeBox);
    if (kind === 'brief') scope.options[1].textContent = '逐种子判定';
    box.append(extras);
    function refresh() {
      const op = direction.value;
      toggle(minBox, ['high', 'gain', 'range'].includes(op));
      toggle(maxBox, ['low', 'cap', 'range'].includes(op));
      min.disabled = minBox.hidden; max.disabled = maxBox.hidden;
      min.required = ['gain', 'range'].includes(op); max.required = ['cap', 'range'].includes(op);
      min.placeholder = min.required ? '必填' : '可选最低值';
      max.placeholder = max.required ? '必填' : '可选最高值';
      minBox.firstChild.textContent = op === 'gain' ? '变化量 ≥' : '下限 ≥';
      maxBox.firstChild.textContent = op === 'cap' ? '变化量 ≤' : '上限 ≤';
      scopeBox.hidden = op === 'observe';
      base.required = manual && ['gain', 'cap'].includes(op);
      base.placeholder = base.required ? '必填' : '选填';
      extras.hidden = !manual && op === 'observe';
    }
    direction.onchange = refresh; refresh();
    const number = input => input.disabled || input.value === '' ? null : input.valueAsNumber;
    box.rule = () => ({
      name: name.value.trim(), unit: unit.value.trim(), direction: direction.value,
      min: number(min), max: number(max), each: !manual && !scopeBox.hidden && scope.value === 'each',
      ...(manual ? { value: number(value), base: number(base) } : {}),
    });
    $(kind + '-rules').append(box);
    return name;
  }
  function rules(kind) {
    return Array.from($(kind + '-rules').children, box => box.rule());
  }
  for (const b of document.querySelectorAll('[data-add]')) b.onclick = () => addRule(b.dataset.add).focus();

  let quotaRevision = 0;
  const check = $('gce-check'), use = $('gce-use'), status = $('gce-status');
  check.onclick = async () => {
    const revision = ++quotaRevision;
    check.disabled = true;
    use.hidden = true;
    status.textContent = '正在查询 Compute Engine 配额…';
    try {
      const { project, region, total, cards, preferred } = await researchAPI('/gce/quota', {});
      if (revision !== quotaRevision) return;
      const count = q => q.free + '/' + q.limit;
      status.textContent = project + ' · ' + region + ' · 剩余/上限 · 全局 ' + count(total) + ' · L4 ' + count(cards.L4) + ' · T4 ' + count(cards.T4)
        + (preferred ? '。配额充足，库存以开机时为准。' : '。当前无可用 T4 配额，已有实例请在实验面板检查。');
      if (preferred) {
        use.textContent = '填入 ' + region + ' ' + preferred + ' 环境';
        use.hidden = false;
        use.onclick = () => {
          brief.elements.environment.value = 'GCE · ' + project + ' · ' + region + ' · NVIDIA ' + preferred + ' × 1 · IAP';
          brief.elements.environment.focus();
        };
      }
    } catch (e) { if (revision === quotaRevision) status.textContent = e.message; }
    finally { if (revision === quotaRevision) check.disabled = false; }
  };

  function editBrief(item = {}, idea = '') {
    quotaRevision++;
    check.disabled = false;
    use.hidden = true;
    status.textContent = '仅查询 Google Cloud 配额，不启动实例或上传文件（需先在运行策略开启 GCP）。';
    study = item.id ? item : null;
    brief.reset();
    $('brief-title').textContent = study ? '编辑研究' : '新建研究';
    $('save-brief').textContent = study ? '提交修订提案' : '创建研究';
    const warnEl = $('brief-version-warn');
    if (warnEl) warnEl.hidden = !study;
    $('revision-request').hidden = !study;
    $('revision-reason').required = !!study;
    const source = $('revision-evidence');
    source.replaceChildren(new Option('当前任务书快照',''));
    const active = $('overview').querySelector('.v4')?.record;
    if (study && research.active()?.id === study.id) {
      for (const record of active?.hypotheses || []) {
        if (record.findings?.length && record.packet===active.context?.id) {
          source.add(new Option('任务书审查建议 · '+record.id.slice(0,12),record.id));
        }
      }
      for (const [title, obj] of [['选中资料',active?.context],['选中计划',active?.plan],['选中运行',active?.trace]]) {
        if (obj && !obj.contract?.simulated) source.add(new Option(title+' · '+obj.id.slice(0,12),obj.id));
      }
    }
    $('brief-error').textContent = '';
    $('brief-rules').replaceChildren();
    for (const f of brief.elements) {
      if (f.name) f.value = item[f.name] ?? (f.name === 'governance_mode' ? 'supervised' : '');
    }
    for (const rule of item.rules || []) addRule('brief', rule);
    if (idea) brief.elements.question.value = idea;
    $('resources').open = ['repo', 'data', 'budget', 'environment', 'scope'].some(k => item[k]);
    $('brief-editor').showModal();
    brief.elements.question.focus();
  }

  function identity(item) {
    return { id: item?.id || crypto.randomUUID(), revision: item?.revision || 0 };
  }

  async function save(path, body, dialog, error, submit) {
    $(submit).disabled = true; $(error).textContent = '';
    try {
      const result = await researchAPI(path, body);
      $(dialog).close();
      if (dialog === 'brief-editor' && !study) $('idea-text').value = '';
      research.saved(result);
    } catch (e) { $(error).textContent = e.message; $(error).scrollIntoView({ block: 'nearest' }); }
    finally { $(submit).disabled = false; }
  }

  brief.onsubmit = async event => {
    event.preventDefault();
    const data = Object.fromEntries([...new FormData(brief)].map(([k, v]) => [k, v.trim()]));
    if (!data.question) { $('brief-error').textContent = '请填写研究问题或工程需求。'; return; }
    data.name ||= data.question.slice(0, 44);
    const budgetRaw = data.token_budget_k;
    delete data.token_budget_k;
    if (budgetRaw !== '' && budgetRaw != null) {
      const n = Math.round(Number(budgetRaw));
      if (!Number.isFinite(n) || n < 1 || n > 5000) {
        $('brief-error').textContent = '常规 Token 预算上限须为 1 至 5000 之间的整数（单位 k tokens）。';
        return;
      }
      data.token_budget_k = n;
    }
    if (study) {
      const item = study, path = '/items/' + encodeURIComponent(item.id) + '/amendments';
      const reason = $('revision-reason').value.trim();
      const evidence = $('revision-evidence').value;
      const changes = {...data, token_budget_k:data.token_budget_k ?? null, rules:rules('brief')};
      $('save-brief').disabled = true;
      try {
        const evidence_id = evidence || (await researchAPI(path)).evidence_id;
        await researchAPI(path, {revision:item.revision, evidence_id, reason, changes});
        $('brief-editor').close();
        research.open(item.id);
      } catch (e) { $('brief-error').textContent = e.message; }
      finally { $('save-brief').disabled = false; }
      return;
    }
    save('/studies', { ...identity(study), ...data, rules: rules('brief') }, 'brief-editor', 'brief-error', 'save-brief');
  };

  $('idea').onsubmit = e => { e.preventDefault(); if (!busy) editBrief({}, $('idea-text').value); };
  for (const b of document.querySelectorAll('[data-start]')) {
    if (!b.closest('#idea')) b.onclick = () => { if (!busy) editBrief(); };
  }
  for (const b of document.querySelectorAll('[data-reference]')) b.onclick = e => {
    e.preventDefault(); if (!busy) editExperiment();
  };

  function step(second) {
    toggle($('source-step'), !second); toggle($('metric-step'), second);
    $('back-step').hidden = !second;
    $('save-reference').textContent = second ? (experiment ? '保存新版本' : '保存参考实验') : '下一步';
    [...$('steps').children].forEach((node, i) => node.classList.toggle('selected', i === Number(second)));
    $('reference-error').textContent = '';
    $('reference-editor').scrollTop = 0;
  }

  function chooseSource() {
    const csv = form.elements.source.value === 'csv';
    toggle($('csv-fields'), csv); toggle($('manual-fields'), !csv);
    resetRules = true;
    $('save-reference').textContent = csv && !file && !$('pasted').hidden ? '预览数据' : '下一步';
    $('reference-error').textContent = '';
  }

  function clearFile() {
    ++uploadRevision;
    file = null;
    $('data-file').value = $('pasted').value = '';
    $('file-preview').hidden = true; $('choose-file').hidden = false;
    $('pasted').hidden = true; $('paste-toggle').setAttribute('aria-expanded', 'false');
    $('reference-error').textContent = '';
    $('save-reference').textContent = '下一步';
    $('save-reference').disabled = false;
    resetRules = true;
  }

  function preview(text, origin) {
    const data = measurements.parse(text);
    file = { text, origin, data }; resetRules = true;
    $('file-preview').hidden = false; $('choose-file').hidden = true;
    $('save-reference').textContent = '下一步';
    $('file-name').textContent = origin;
    $('file-stats').textContent = data.rows.length + ' 行 · ' + data.columns.length + ' 列 · ' + data.numbers.length + ' 个完整数值列 · 预览前 3 行';
    const table = el('table', ''), head = table.createTHead().insertRow();
    for (const col of data.columns.slice(0, 24)) head.append(el('th', col));
    for (const row of data.rows.slice(0, 3)) {
      const tr = table.insertRow();
      for (const cell of row.slice(0, 24)) tr.append(el('td', cell));
    }
    $('sample-rows').replaceChildren(table);
    $('reference-error').textContent = '';
  }

  async function upload(selected) {
    if (!selected) return;
    const rev = ++uploadRevision;
    $('save-reference').disabled = true;
    try {
      if (selected.size > measurements.limit) throw Error('文件不能超过 512 KiB。');
      const text = new TextDecoder('utf-8', { fatal: true, ignoreBOM: true }).decode(await selected.arrayBuffer());
      if (rev === uploadRevision) preview(text, selected.name);
    } catch (e) {
      if (rev === uploadRevision) {
        $('reference-error').textContent = e instanceof TypeError ? '请使用 UTF-8 编码的文件。' : e.message;
        $('data-file').value = '';
      }
    } finally { if (rev === uploadRevision) $('save-reference').disabled = false; }
  }

  for (const field of form.elements.source) field.onchange = chooseSource;
  $('data-file').onchange = e => upload(e.target.files[0]);
  $('choose-file').ondragover = e => e.preventDefault();
  $('choose-file').ondrop = e => { e.preventDefault(); upload(e.dataTransfer.files[0]); };
  $('paste-toggle').onclick = () => {
    $('pasted').hidden = !$('pasted').hidden;
    $('paste-toggle').setAttribute('aria-expanded', String(!$('pasted').hidden));
    $('save-reference').textContent = $('pasted').hidden ? '下一步' : '预览数据';
    if (!$('pasted').hidden) $('pasted').focus();
  };
  $('csv-template').onclick = () => download('batch,version,latency,throughput\nA,v1,150,420\nA,v2,110,470\nB,v1,138,450\nB,v2,118,482\n', 'text/csv', 'results.csv');
  $('replace-file').onclick = clearFile;
  $('owner').onchange = () => { resetRules = true; };
  $('back-step').onclick = () => step(false);
  $('layout').onchange = () => toggle($('groups'), $('layout').value === 'groups');

  function selectColumn(setup = {}) {
    const { columns, rows } = file.data;
    const i = columns.indexOf($('group-by').value);
    const names = i >= 0 ? [...new Set(rows.map(r => r[i]).filter(Boolean))] : [];
    for (const id of ['baseline', 'candidate']) {
      $(id).replaceChildren(...names.map(lbl => new Option(lbl, lbl)));
      if (names.includes(setup[id])) $(id).value = setup[id];
      else if (id === 'baseline' && names.includes('baseline')) $(id).value = 'baseline';
      else $(id).selectedIndex = id === 'baseline' ? 0 : Math.min(1, names.length - 1);
    }
    $('pair-by').replaceChildren(new Option('不配对', ''), ...columns.filter(c => c !== columns[i]).map(c => new Option(c, c)));
    if (setup.pair && columns.includes(setup.pair)) {
      $('pair-by').value = setup.pair;
    } else {
      const guessedPair = columns.find(c => c !== columns[i] && /^(seed|batch|id|sample|pair|split)$/i.test(c));
      $('pair-by').value = guessedPair || '';
    }
  }
  $('group-by').onchange = () => selectColumn();

  function configure() {
    const csv = form.elements.source.value === 'csv';
    if (csv && !file) {
      if ($('pasted').hidden || !$('pasted').value.trim()) throw Error('请选择文件，或粘贴 CSV 数据。');
      preview($('pasted').value, '粘贴的 CSV');
      return;
    }
    const owner = research.studies().find(r => r.id === $('owner').value);
    $('source-summary').textContent = [owner?.name, csv ? file.origin + ' · ' + file.data.rows.length + ' 行' : '手动记录'].filter(Boolean).join(' / ');
    toggle($('arrangement'), csv);
    if (resetRules) {
      $('reference-rules').replaceChildren();
      const existing = experiment && experiment.source === form.elements.source.value &&
        (!csv || file.text === experiment.csv) && experiment.project === $('owner').value;
      const inheritedRules = existing ? experiment.rules : (owner?.rules || []);
      let setup = existing && experiment.setup;
      if (csv) {
        // Smart default: if inherited rules need baseline comparison (gain/cap) and CSV has a grouping column, default to groups!
        const needsGroups = inheritedRules.some(r => r.direction === 'gain' || r.direction === 'cap');
        const guessedGroup = !setup && needsGroups
          ? (file.data.columns.find(c => /^(group|arm|version|variant|method|config|model)$/i.test(c))
            || file.data.columns.find(c => !file.data.numbers.includes(c)))
          : null;
        const autoUseGroups = !!(setup || guessedGroup);
        $('layout').value = autoUseGroups ? 'groups' : 'single';
        $('layout').onchange();
        $('group-by').replaceChildren(new Option('选择分组列', ''), ...file.data.columns.map(col => new Option(col, col)));
        $('group-by').value = setup?.group || guessedGroup || '';
        selectColumn(setup || {});
        $('group-by').required = $('baseline').required = $('candidate').required = true;
      }
      const numbers = !csv || file.data.numbers.length > 0;
      document.querySelector('[data-add=reference]').disabled = !numbers;
      $('metric-help').textContent = !numbers ? '没有完整数值列，可保存原始证据和文字说明。' :
        (csv ? '请选择完整数值列，单位沿用原表。' : '可只保存文字证据。') + '变化量按实测值减基线值计算。未设阈值时只记录结果。';
      if (numbers) for (const rule of inheritedRules) addRule('reference', rule);
      if (!existing && !experiment) form.elements.criteria.value = owner?.criteria || '';
      resetRules = false;
    }
    step(true);
  }

  async function editExperiment(project = '', item = null) {
    const revision = ++uploadRevision;
    form.reset(); step(false);
    $('reference-title').textContent = item ? '编辑参考实验' : '新建参考实验';
    $('owner').replaceChildren(new Option('独立实验', ''), ...research.studies().map(s => new Option(s.name, s.id)));
    $('owner').value = project;
    $('reference-editor').showModal();
    experiment = item;
    if (item) {
      for (const key of ['name', 'source', 'origin', 'observation', 'criteria']) form.elements[key].value = item[key] || '';
    }
    chooseSource();
    if (item?.source === 'csv') {
      $('save-reference').disabled = true;
      try {
        const csv = await research.source(item);
        if (revision !== uploadRevision) return;
        experiment = { ...item, csv }; preview(csv, item.origin);
      } catch (e) { $('reference-error').textContent = e.message; }
      finally { if (revision === uploadRevision) $('save-reference').disabled = false; }
    } else clearFile();
  }

  $('reference-editor').onclose = () => { clearFile(); experiment = null; };
  form.onsubmit = event => {
    event.preventDefault();
    if (!$('source-step').hidden) {
      try { configure(); } catch (e) { $('reference-error').textContent = e.message; }
      return;
    }
    const f = form.elements, csv = f.source.value === 'csv';
    const data = {
      ...identity(experiment), project: $('owner').value, source: f.source.value,
      origin: csv ? file.origin : f.origin.value.trim(), observation: csv ? '' : f.observation.value.trim(),
      criteria: f.criteria.value.trim(), rules: rules('reference'),
    };
    data.name = f.name.value.trim() || (csv ? data.origin : data.rules[0]?.name || '手动记录 ' + new Date().toLocaleDateString()).slice(0, 60);
    if (csv) {
      data.csv = file.text;
      if ($('layout').value === 'groups') data.setup = { group: $('group-by').value, pair: $('pair-by').value, baseline: $('baseline').value, candidate: $('candidate').value };
    }
    save('/experiments', data, 'reference-editor', 'reference-error', 'save-reference');
  };
  return { editBrief, editExperiment };
})();

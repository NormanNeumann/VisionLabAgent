// Redesigned project workspace, Markdown-rendered copilot with unified context & k-token controls,
// verdict-badged project library with search/delete, and complete v0.4+CSV unified reports.

const research = (() => {
  let records = [], selected = null, snapshot = null, filterQuery = '';
  const studies = () => records.filter(r => r.kind === 'study');
  const experiments = id => studyEvidence.references(records,
    id ? studies().find(s => s.id === id) || { id, revision: -1 } : null);
  const source = r => researchAPI('/items/' + r.id + '/' + r.revision + '/source');
  const when = r => fmtDate(r.updated);
  const label = r => r.kind === 'study' ? '研究项目' : r.source === 'csv' ? 'CSV 实验' : '手动记录';

  function surface(id) {
    for (const key of ['welcome', 'overview']) $(key).hidden = key !== id;
    if (id !== 'overview') { selected = null; snapshot = null; $('overview').replaceChildren(); }
  }

  function experimentBadge(item) {
    if (item.kind !== 'experiment' || !item.result?.metrics) return null;
    const checked = item.result.metrics.filter(m => m.passed != null);
    if (!checked.length) return el('span', '仅记录', 'pill pill-muted');
    const passed = checked.filter(m => m.passed).length;
    if (passed === checked.length) return el('span', `${passed}/${checked.length} 达标`, 'pill pill-ok');
    return el('span', `${passed}/${checked.length} 未达标`, 'pill pill-err');
  }

  let inactive = [];
  async function reloadCatalog() {
    [records, inactive] = await Promise.all([researchAPI(''), researchAPI('/inactive')]);
    list();
  }

  function confirmDelete(item, action = 'delete') {
    const dlg = $('delete-item-dialog');
    const verb = action === 'archive' ? '归档' : '移入回收站';
    $('delete-item-title').textContent = verb;
    $('delete-item-confirm').textContent = verb;
    $('delete-item-note').textContent = '将「' + item.name + '」' + verb +
      '？历史版本、证据和调用账本将保留，可从项目库恢复。关联实验仍在项目库中。';
    $('delete-item-error').textContent = '';
    const confirmBtn = $('delete-item-confirm');
    confirmBtn.disabled = false;
    confirmBtn.onclick = async () => {
      confirmBtn.disabled = true;
      $('delete-item-error').textContent = '';
      try {
        await researchAPI('/items/' + encodeURIComponent(item.id) + '/' + action, {});
        await reloadCatalog();
        dlg.close();
        if (selected && page === 'projects') {
          // Drop the stale detail without navigating away from the recovery controls.
          if (selected.id === item.id || selected.id === item.project || selected.project === item.id) {
            surface('welcome');
          }
        } else if (selected?.id === item.id) {
          selected = null; snapshot = null;
          if (location.hash) history.pushState(null, '', location.pathname + location.search);
          showHome();
        } else if (selected?.kind === 'study') {
          open(selected.id, false);
        }
        list();
      } catch (e) {
        $('delete-item-error').textContent = e.message;
        confirmBtn.disabled = false;
      }
    };
    dlg.showModal();
  }

  function entries(target, items, empty, { allowDelete = true } = {}) {
    target.replaceChildren();
    if (!items.length) {
      const blank = el('div', '', 'empty-state');
      blank.append(icon('folder'), el('p', empty));
      target.append(blank); return;
    }
    for (const item of items) {
      const note = item.kind === 'study'
        ? item.question
        : item.parent_hidden ? '关联研究已收起' : (studies().find(s => s.id === item.project)?.name || '独立实验');
      const line = el('div', '', 'item-line');
      const row = button('', () => open(item.id), 'item-row');
      row.dataset.local = item.id;
      const body = el('div', '');
      const titleLine = el('div', '', 'item-title-line');
      titleLine.append(el('strong', item.name));
      const badge = experimentBadge(item);
      if (badge) titleLine.append(badge);
      if (item.kind === 'study') titleLine.append(el('span', 'v' + item.revision, 'pill pill-muted'));
      body.append(titleLine, el('small', label(item) + ' · ' + note));
      row.append(icon(item.kind === 'study' ? 'folder' : 'bars'), body, el('small', when(item)), icon('right'));
      line.append(row);
      if (allowDelete) {
        const del = button('移入回收站', e => { e.stopPropagation(); confirmDelete(item); }, 'item-delete');
        del.setAttribute('aria-label', '移入回收站 ' + item.name);
        line.append(button('归档', () => confirmDelete(item, 'archive'), 'item-delete'), del);
      }
      target.append(line);
    }
  }

  function matchesQuery(r) {
    if (!filterQuery) return true;
    const q = filterQuery.toLowerCase();
    return (r.name || '').toLowerCase().includes(q)
      || (r.question || '').toLowerCase().includes(q)
      || (r.criteria || '').toLowerCase().includes(q);
  }

  function list() {
    const shelf = $('inactive-items');
    shelf.replaceChildren();
    for (const r of inactive.filter(matchesQuery)) {
      const row = el('div', '', 'item-line');
      row.append(el('span', r.lifecycle === 'archive' ? '归档' : '回收站', 'pill pill-muted'),
        el('strong', r.name + ' · v' + r.revision),
        button('恢复', async e => {
          e.currentTarget.disabled = true;
          try {
            await researchAPI('/items/' + encodeURIComponent(r.id) + '/restore', {});
            await reloadCatalog();
          } catch (err) { $('error').textContent = err.message; list(); }
        }, 'quiet'));
      shelf.append(row);
    }
    if (!shelf.children.length) shelf.append(el('p', '暂无匹配记录', 'muted'));
    entries($('recent'), records.slice(0, 5), '新建研究或导入参考实验后，可在这里继续。', { allowDelete: false });
    entries($('brief-list'), studies().filter(matchesQuery), filterQuery ? '没有匹配的研究项目。' : '从一个问题开始，资料和验收指标可以随时补充。');
    entries($('experiment-list'), experiments().filter(matchesQuery), filterQuery ? '没有匹配的参考实验。' : '可以独立记录实验，也可以将实验关联到已有研究。');
    for (const row of document.querySelectorAll('[data-local]')) row.disabled = busy;
  }

  const searchInput = $('library-search');
  if (searchInput) {
    searchInput.oninput = () => { filterQuery = searchInput.value.trim(); list(); };
  }

  function saved(item) {
    records = [item, ...records.filter(r => r.id !== item.id)];
    list();
    open(item.id);
  }

  function actionRow(...buttons) {
    const row = el('div', '', 'actions'); row.append(...buttons); return row;
  }
  function card(title, symbol) {
    const panel = el('article', ''), heading = el('h2', title);
    heading.prepend(icon(symbol)); panel.append(heading); return panel;
  }
  function describe(rule) {
    const bounds = [];
    if (rule.min != null) bounds.push('≥ ' + rule.min);
    if (rule.max != null) bounds.push('≤ ' + rule.max);
    return [measurements.directions[rule.direction], bounds.join(' 且 '), rule.each ? '逐条判定' : ''].filter(Boolean).join(' · ');
  }
  const fmtCell = v => {
    const td = el('td', fmtNum(v, 2));
    if (v != null && Number.isFinite(Number(v))) td.title = String(v);
    return td;
  };
  const fmtSignedCell = v => {
    const txt = v == null || !Number.isFinite(Number(v)) ? '—' : (Number(v) > 0 ? '+' : '') + fmtNum(v, 2);
    const td = el('td', txt);
    if (v != null && Number.isFinite(Number(v))) td.title = (Number(v) > 0 ? '+' : '') + String(v);
    return td;
  };

  function outcome(r) {
    const values = r.result.metrics.filter(m => m.passed != null);
    if (!values.length) return { text: '未设置数值门槛，保留记录供复核。', cls: '' };
    const failed = values.filter(m => !m.passed).length;
    return {
      text: (values.length - failed) + ' / ' + values.length + ' 项达到数值门槛' + (failed ? '，另有 ' + failed + ' 项未达到。' : '，全部达标。'),
      cls: failed ? 'fail' : 'pass',
    };
  }

  function measurementsTable(r) {
    const area = el('div', '', 'metrics summary-metrics'), table = el('table', ''), head = table.createTHead().insertRow();
    const measured = !!r.result;
    const baseline = r.result?.metrics.some(m => m.base != null);
    const columns = ['指标', '目标与判据'];
    if (baseline) columns.push('基线');
    if (measured) columns.push(r.source === 'csv' ? '均值' : '实测值', ...(baseline ? ['变化量'] : []), '判断');
    for (const title of columns) head.append(el('th', title));
    const body = table.createTBody();
    r.rules.forEach((rule, i) => {
      const row = body.insertRow();
      row.append(el('th', rule.name + (rule.unit ? ' (' + rule.unit + ')' : '')), el('td', describe(rule)));
      if (!measured) return;
      const m = r.result.metrics[i];
      if (baseline) row.append(fmtCell(m.base));
      row.append(fmtCell(m.value));
      if (baseline) row.append(fmtSignedCell(m.delta));
      const result = m.passed == null ? '仅记录' : m.passed ? '达标' : rule.each ? m.failures + ' 条未达标' : '未达标';
      row.append(el('td', result, m.passed == null ? 'muted' : m.passed ? 'positive' : 'negative'));
    });
    for (const row of body.rows) Array.from(row.cells).forEach((cell, i) => cell.dataset.column = columns[i]);
    area.append(table); return area;
  }

  function recordDetail(r) {
    const block = el('details', '', 'record-detail'), summary = el('summary', r.setup?.pair ? '查看配对明细' : '查看逐条记录');
    block.append(summary);
    block.ontoggle = async () => {
      if (!block.open || block.children.length > 1) return;
      const body = el('div', '正在读取原始记录…');
      block.append(body);
      try {
        const data = measurements.parse(await source(r));
        const picker = el('select', '');
        picker.setAttribute('aria-label', '明细指标');
        for (const [i, rule] of r.rules.entries()) picker.append(new Option(rule.name + (rule.unit ? ' · ' + rule.unit : ''), i));
        const firstFailure = r.result.metrics.findIndex(m => m.passed === false);
        if (firstFailure >= 0) picker.selectedIndex = firstFailure;
        const area = el('div', '', 'metrics'), hint = el('small', ''), nav = el('div', '', 'actions');
        body.replaceChildren(picker, area, nav, hint);
        picker.onchange = () => {
          const idx = picker.selectedIndex, rule = r.rules[idx], metric = r.result.metrics[idx];
          const { items, checked } = measurements.observations(data, r.setup, rule, metric);
          const paired = !!r.setup?.pair, size = 15;
          hint.textContent = checked ? '逐条验收 · 未达标的记录优先显示。' : rule.each && metric.passed != null ?
            '显示精度不足以重现逐条判断，请核对原始 CSV。' : !paired && r.setup ? '仅列出对照组的原始数据行。' : '明细用于复核，验收以汇总判据为准。';
          function draw(start) {
            const table = el('table', ''), row = table.createTHead().insertRow(), tbody = table.createTBody();
            const labels = [paired ? r.setup.pair : '数据行', ...(paired ? ['基线', '对照', '变化量'] : ['实测值'])];
            if (checked) labels.push('判断');
            for (const lbl of labels) row.append(el('th', lbl));
            for (const m of items.slice(start, start + size)) {
              const tr = tbody.insertRow();
              tr.append(el('th', m.label));
              if (paired) tr.append(fmtCell(m.base));
              tr.append(fmtCell(m.value));
              if (paired) tr.append(fmtSignedCell(m.delta));
              if (checked) tr.append(el('td', m.failed ? '未达标' : '达标', m.failed ? 'negative' : 'positive'));
            }
            area.replaceChildren(table);
            nav.replaceChildren();
            if (items.length > size) {
              const prev = button('上一页', () => draw(start - size)), next = button('下一页', () => draw(start + size));
              prev.disabled = !start; next.disabled = start + size >= items.length;
              nav.append(prev, el('small', (start + 1) + '–' + Math.min(start + size, items.length) + ' / ' + items.length), next);
            }
          }
          draw(0);
        };
        picker.onchange();
      } catch (e) { body.textContent = e.message; }
    };
    return block;
  }

  function addDetails(target, r) {
    if (r.kind === 'study') {
      target.append(el('p', r.question, 'question-text'));
    } else {
      const x = r.result, s = r.setup;
      if (r.origin) target.append(el('p', r.origin, 'question-text'));
      if (r.source === 'csv') {
        target.append(el('p', x.rows + ' 行 · ' + x.columns + ' 列 · ' + (s ?
          '按 ' + s.group + ' 分组，基线 ' + s.baseline + '（' + x.before + ' 行）→ 对照 ' + s.candidate + '（' + x.after + ' 行）' +
          (s.pair ? '，按 ' + s.pair + ' 配对' : '，不配对') : '整表算术均值'), 'muted'));
      }
      if (r.observation) target.append(el('p', r.observation, 'question-text'));
      if (r.rules.length) {
        const res = outcome(r);
        target.append(el('p', res.text, 'verdict ' + res.cls));
      }
    }
    if (r.rules.length) target.append(measurementsTable(r));
    if (r.criteria) target.append(el('h3', '验收说明'), el('p', r.criteria, 'question-text'));
  }

  function dialogue(item, history, layoutNode, getStudioState, onBoardRefresh) {
    const panel = el('article', '', 'dialogue');
    const head = el('div', '', 'dialogue-head');
    const h2 = el('h2', '研究对话'); h2.prepend(icon('spark'));
    const wideBtn = button('展开阅读', () => {
      const on = panel.classList.toggle('wide');
      layoutNode.classList.toggle('copilot-wide', on);
      wideBtn.textContent = on ? '恢复窄栏' : '展开阅读';
    }, 'quiet', 'expand');
    head.append(h2, wideBtn);

    const log = el('div', '', 'thread'); log.setAttribute('aria-live', 'polite');

    const showTurn = turn => {
      const card = el('div', '', 'turn-card');
      card.append(el('p', turn.text, 'ask'));
      const meta = el('div', '', 'turn-meta');
      const usage = turn.calls?.length > 1
        ? turn.calls.reduce((s, c) => s + (callTokens(c.usage) || 0), 0)
        : callTokens(turn.usage);
      meta.append(
        el('span', stages[turn.stage] || turn.stage, 'pill pill-info'),
        el('span', turn.model + (turn.reported ? '' : '（请求型号）')),
      );
      if (usage) meta.append(el('span', usage + ' tokens'));
      if (turn.is_retry) meta.append(el('span', '二次确认重试', 'pill pill-warn'));
      meta.append(el('span', 'v' + turn.revision));
      card.append(meta, renderMarkdown(turn.reply));

      if (turn.calls?.length > 1) {
        const trace = el('details', '', 'delegation-tree');
        const tSum = el('summary', '委派树（' + turn.calls.length + ' 跳）：' + turn.calls.map(c => stages[c.role] || c.role).join(' → '));
        trace.append(tSum);
        const branch = el('div', '', 'tree-branch');
        for (const c of turn.calls) {
          const node = el('div', '', 'tree-node' + (c.status === '失败' ? ' is-err' : ''));
          const nHead = el('div', '', 'tree-node-head');
          const cTok = callTokens(c.usage);
          nHead.append(
            el('strong', stages[c.role] || c.role),
            el('span', c.reason || (c.role === 'main' ? '主控汇总' : '专家分析'), 'pill pill-muted'),
          );
          const statParts = [];
          if (c.duration != null) statParts.push((c.duration / 1000).toFixed(1) + 's');
          if (cTok != null) statParts.push(cTok + ' tok');
          if (statParts.length) nHead.append(el('small', statParts.join(' · ')));
          node.append(nHead);
          if (c.outcome || c.assignment) node.append(renderMarkdown(c.outcome || c.assignment));
          branch.append(node);
        }
        trace.append(branch);
        card.append(trace);
      }
      log.append(card);
      log.scrollTop = log.scrollHeight;
    };

    for (const turn of history) if (turn.revision === item.revision) showTurn(turn);
    if (!history.some(m => m.revision === item.revision)) {
      log.append(el('p', '提出问题后，助手会结合勾选的项目代码、三阶段计划与实验记录回复。建议不会自动启动实验。', 'muted'));
    }

    const compose = el('form', ''), stage = el('select', ''), message = el('textarea', ''), provider = el('p', '', 'muted');
    stage.setAttribute('aria-label', '对话阶段');
    for (const [key, name] of Object.entries(stages)) stage.append(new Option(name, key));
    stage.value = 'main';

    const limitWrap = el('label', '', 'limit-inline');
    const limitIn = el('input', '');
    limitIn.type = 'number'; limitIn.min = 1; limitIn.max = 32; limitIn.step = 1;
    limitIn.value = String(models.limitK('main'));
    limitIn.setAttribute('aria-label', '单次推理与输出合并额度（k tokens）');
    limitIn.title = '推理与输出共用同一额度上限（单位 k tokens，最低 1 k）';
    const limitHint = el('span', 'k');
    limitWrap.append(el('span', '额度'), limitIn, limitHint);
    const syncStageLimit = () => {
      limitIn.value = String(models.limitK(stage.value));
      limitHint.textContent = 'k（荐 ' + models.recommendedLimitK(stage.value) + 'k）';
    };
    syncStageLimit();

    const topGrid = el('div', '', 'composer-grid');
    topGrid.append(stage, limitWrap);

    message.placeholder = '直接描述疑问，主 Agent 会结合代码证据与实验数据判断并按需委派专家…';
    message.rows = 3; message.maxLength = 4000; message.required = true;
    message.setAttribute('aria-label', '研究对话');

    const options = el('div', '', 'context-choices');
    const mkOpt = (text, checked = false) => {
      const cb = el('input', ''); cb.type = 'checkbox'; cb.checked = checked;
      const lbl = el('label', text); lbl.prepend(cb);
      return [lbl, cb];
    };
    const [studioEvLbl, studioEv] = mkOpt('附项目代码证据', false);
    const [studioPlanLbl, studioPlan] = mkOpt('附三阶段计划', false);
    const [studioTraceLbl, studioTrace] = mkOpt('附大屏运行摘要', false);
    const [evidenceLbl, evidence] = mkOpt(item.kind === 'study' ? '附最近 3 份参考实验' : '附实测结果与观察', false);
    const [historyLbl, prior] = mkOpt('附本版本最近 4 轮对话', history.some(m => m.revision === item.revision));
    const [watchLbl, monitor] = mkOpt('附旧监控摘要', false);
    const [consentLbl, share] = mkOpt('允许跨连接委派', false);

    studioEvLbl.hidden = studioPlanLbl.hidden = studioTraceLbl.hidden = true;
    historyLbl.hidden = !prior.checked;
    evidenceLbl.hidden = item.kind === 'study' && !experiments(item.id).length;
    if (!evidenceLbl.hidden && item.kind === 'study') evidence.checked = true;

    const hosts = el('small', '', 'muted');
    const limits = el('select', '');
    limits.setAttribute('aria-label', '本轮模型调用上限');
    limits.append(
      new Option('自动委派 · 最多 4 次调用', '4'),
      new Option('至多一位专家 · 最多 3 次调用', '3'),
      new Option('仅主 Agent · 1 次调用', '1')
    );

    options.append(studioEvLbl, studioPlanLbl, studioTraceLbl, evidenceLbl, historyLbl, watchLbl, consentLbl);

    let studioSyncedOnce = false;
    function syncStudioContext() {
      if (item.kind !== 'study' || !getStudioState) return;
      const st = getStudioState();
      const hasEv = !!(st?.context?.excerpts?.length);
      const hasPlan = !!st?.plan;
      const hasTrace = !!st?.trace && !st.trace.contract.simulated;
      const prevEvHidden = studioEvLbl.hidden;
      const prevPlanHidden = studioPlanLbl.hidden;
      const prevTraceHidden = studioTraceLbl.hidden;
      studioEvLbl.hidden = !hasEv;
      studioPlanLbl.hidden = !hasPlan;
      studioTraceLbl.hidden = !hasTrace;
      if (!studioSyncedOnce || (prevEvHidden && hasEv)) studioEv.checked = hasEv;
      if (!studioSyncedOnce || (prevPlanHidden && hasPlan)) studioPlan.checked = hasPlan;
      if (!studioSyncedOnce || (prevTraceHidden && hasTrace)) studioTrace.checked = hasTrace;
      if (hasEv || hasPlan || hasTrace) studioSyncedOnce = true;
    }

    const onStudioUpdate = e => {
      if (!panel.isConnected) { document.removeEventListener('studio-updated', onStudioUpdate); return; }
      if (e.detail?.item === item.id) syncStudioContext();
    };
    document.addEventListener('studio-updated', onStudioUpdate);

    const note = el('p', '', 'error'); note.setAttribute('role', 'alert');
    const retrySlot = el('div', '');
    const send = el('button', '发送', 'primary'); send.prepend(icon('send'));
    const settingsBtn = button('模型与额度', () => navigate('settings'), 'quiet', 'settings');
    const bar = el('div', '', 'row'); bar.append(settingsBtn, send);

    let waiting = false;

    panel.refresh = () => {
      const cfg = models.profile(stage.value);
      limits.hidden = stage.value !== 'main';
      const extra = Object.keys(stages).map(s => models.profile(s)).filter(p => p && p.id !== cfg?.id);
      consentLbl.hidden = limits.hidden || limits.value === '1' || !extra.length;
      hosts.hidden = consentLbl.hidden;
      hosts.textContent = '跨连接可收到相同勾选资料：' + [...new Set(extra.map(c => c.name + ' (' + c.model + ')'))].join('、');
      provider.textContent = cfg
        ? `${cfg.name} · ${cfg.model} · ${new URL(cfg.url).host}${cfg.missing ? ' · 需补充密钥' : ''}`
        : '尚未添加 API 连接。保存研究和本机计算无需密钥。';
      send.disabled = waiting || !cfg || cfg.missing;
    };

    stage.onchange = () => { syncStageLimit(); panel.refresh(); };
    limits.onchange = panel.refresh;
    panel.refresh();

    const privacy = el('small', '发送问题、验收规则与勾选资料（不含原始 CSV 或本机路径）。推理与输出共用上述 k tokens 额度。');
    compose.append(topGrid, provider, limits, message, options, hosts, privacy, note, retrySlot, bar);
    panel.append(head, log, compose);

    async function submitQuestion(text, retryObj = null, original = null) {
      const cfg = models.profile(stage.value);
      if (waiting || !cfg || !text) return;
      const limitK = retryObj?.override_limit_k ?? Math.max(1, Math.min(32, Math.round(Number(limitIn.value) || models.limitK(stage.value))));
      const st = getStudioState?.();
      const payload = {
        ...studyEvidence.attachment(st, !studioEvLbl.hidden && studioEv.checked,
          !studioPlanLbl.hidden && studioPlan.checked, !studioTraceLbl.hidden && studioTrace.checked),
        stage: stage.value,
        text,
        revision: item.revision,
        max_calls: stage.value === 'main' ? Number(limits.value) : 1,
        share_routes: !consentLbl.hidden && share.checked,
        include_monitor: monitor.checked,
        route: cfg.route,
        include_evidence: !evidenceLbl.hidden && evidence.checked,
        include_history: prior.checked,
        max_output_k_tokens: limitK,
        ...(retryObj ? { ...original, retry: retryObj } : {}),
      };
      waiting = true; message.readOnly = true; stage.disabled = limits.disabled = share.disabled = limitIn.disabled = true;
      send.textContent = retryObj ? '二次确认重试中…' : '等待回复…';
      panel.refresh(); note.textContent = ''; retrySlot.replaceChildren();
      const loader = typeof createThinkingLoader === 'function'
        ? createThinkingLoader(retryObj
            ? ['核对二次确认重试凭据与独立计账…', '重新向模型发送研究上下文…', '等待回复生成…']
            : ['读取研究任务书与勾选证据…', '主 Agent 评估委派与 Token 额度…', '等待模型返回结构化分析…'])
        : null;
      if (loader) { log.append(loader.node); log.scrollTop = log.scrollHeight; }
      try {
        const turn = await identifiedRequest('/items/' + item.id + '/messages', payload, 'id');
        if (!panel.isConnected) return;
        if (message.value.trim() === text) message.value = '';
        if (!history.some(m => m.revision === item.revision)) log.replaceChildren();
        history.push(turn); showTurn(turn);
        historyLbl.hidden = false; prior.checked = true;
        if (onBoardRefresh) onBoardRefresh();
        if (page === 'reports') captureReport();
      } catch (err) {
        note.textContent = err.message;

        if (onBoardRefresh) onBoardRefresh();
        // Fetch latest failed ledger call for this item to offer audited secondary-confirmation retry!
        try {
          const mon = await researchAPI('/items/' + item.id + '/monitor?revision=' + item.revision);
          const failed = [...(mon.calls || [])].reverse().find(c => c.status === '失败' && c.message === payload.id && c.operation === 'dialogue');
          if (failed && panel.isConnected) {
            retrySlot.replaceChildren(
              button('查看失败原因并二次确认重试', () => openRetryModal({
                failedCall: failed,
                defaultLimitK: limitK,
                onConfirm: rPayload => submitQuestion(text, rPayload, failed.original_question),
              }), 'danger')
            );
          }
        } catch { /* ignore */ }
      } finally {
        if (loader) loader.stop();
        waiting = false; message.readOnly = false; stage.disabled = limits.disabled = share.disabled = limitIn.disabled = false;
        send.replaceChildren(icon('send'), '发送'); panel.refresh();
      }
    }

    compose.onsubmit = e => {
      e.preventDefault();
      submitQuestion(message.value.trim());
    };

    panel.retryFromLedger = failedCall => {
      const original = failedCall.original_question;
      if (!original) { note.textContent = '旧记录缺少原始请求，无法核验重试授权。'; return; }
      stage.value = original.stage;
      syncStageLimit(); panel.refresh();
      const qText = original.text;
      openRetryModal({
        failedCall,
        defaultLimitK: models.limitK(stage.value),
        onConfirm: rPayload => submitQuestion(qText, rPayload, original),
      });
    };

    requestAnimationFrame(() => { log.scrollTop = log.scrollHeight; });
    return panel;
  }

  document.addEventListener('models-changed', () => {
    document.querySelector('.dialogue')?.refresh();
    document.querySelector('#overview .v4')?.refreshModel();
  });

  async function csvDownload(r) {
    try { download(await source(r), 'text/csv', 'result-' + r.id + '-v' + r.revision + '.csv'); }
    catch (e) { $('error').textContent = e.message; }
  }

  function detail(item, record) {
    const root = $('overview');
    const study = item.kind === 'study';
    const owner = studies().find(r => r.id === item.project);

    const crumb = el('div', '', 'breadcrumb-row');
    crumb.append(
      button('← 工作台', () => {
        if (location.hash) history.pushState(null, '', location.pathname + location.search);
        showHome();
      }, 'quiet'),
    );
    if (!study && owner) {
      crumb.append(el('small', '/'), button(owner.name, () => open(owner.id), 'quiet'));
    }

    const heading = el('div', '', 'heading'), title = el('div', '', 'heading-text');
    const tRow = el('div', '', 'title-row');
    tRow.append(el('h1', item.name), el('span', 'v' + item.revision, 'pill pill-info'));
    const expB = experimentBadge(item);
    if (expB) tRow.append(expB);
    title.append(tRow, el('p', [label(item), when(item), item.token_budget_k ? '常规预算 ' + item.token_budget_k + 'k tokens' : ''].filter(Boolean).join(' · ')));

    const actions = actionRow(
      button('查看报告', () => navigate('reports'), '', 'report'),
      button(study ? '编辑研究' : '编辑实验', () => study ? intake.editBrief(item) : intake.editExperiment(item.project, item)),
      button('移入回收站', () => confirmDelete(item), 'danger'),
    );
    if (study) actions.append(button('新建参考实验', () => intake.editExperiment(item.id), 'primary', 'plus'));
    else if (owner) actions.append(button('返回关联研究', () => open(owner.id), 'primary', 'folder'));
    heading.append(title, actions);

    const layout = el('div', '', 'project-layout'), canvas = el('div', '', 'canvas');

    if (study) {
      // Compact Study Charter Card
      const charter = el('article', '', 'charter-card');
      const chHead = el('div', '', 'row');
      const chH2 = el('h2', '研究目标与约束'); chH2.prepend(icon('report'));
      chHead.append(chH2);
      charter.append(chHead, el('p', item.question, 'question-text'));

      if (item.rules.length) {
        const pills = el('div', '', 'charter-pills');
        for (const rule of item.rules) {
          pills.append(el('span', `${rule.name}${rule.unit ? ' (' + rule.unit + ')' : ''}：${describe(rule)}`, 'pill pill-info'));
        }
        charter.append(pills);
      }
      if (item.criteria) charter.append(el('p', '验收说明：' + item.criteria, 'muted'));

      const hasRes = ['repo', 'data', 'environment', 'budget', 'scope'].some(k => item[k]);
      if (hasRes) {
        const resDetails = el('details', '', 'charter-meta');
        resDetails.append(el('summary', '查看登记的资料与运行条件'));
        const dl = el('dl', '');
        for (const [key, lbl] of Object.entries({ repo: '代码与文档', data: '数据与结果', environment: '运行环境', budget: '预算与停止', scope: '授权范围' })) {
          if (item[key]) dl.append(el('dt', lbl), el('dd', item[key]));
        }
        resDetails.append(dl, el('p', '此处路径仅用于文字登记。实际资料检索请使用下方「资料与计划」。', 'muted'));
        charter.append(resDetails);
      }
      let approval = charterReview(item);
      charter.append(approval);
      canvas.append(charter);

      let copilotRef = null;
      const studioNode = fieldwork(item, record.messages, experiments(item.id), {
        renderEntries: (target, listItems, emptyMsg) => entries(target, listItems, emptyMsg),
        onRetryDialogueCall: c => copilotRef?.retryFromLedger(c),
        onProbe: () => {
          const next = charterReview(item);
          approval.replaceWith(next);
          approval = next;
        },
      });
      canvas.append(studioNode);

      copilotRef = dialogue(
        item,
        record.messages,
        layout,
        () => studioNode.record,
        () => studioNode.refreshBoard(),
      );

      if (record.versions.length > 1) {
        const versions = card('历史版本', 'history');
        for (const version of record.versions.slice(1)) {
          const block = el('details', '');
          block.append(el('summary', 'v' + version.revision + ' · ' + version.name + ' · ' + when(version)));
          addDetails(block, version);
          versions.append(block);
        }
        canvas.append(versions);
      }
      layout.append(canvas, copilotRef);
    } else {
      // Reference Experiment Detail View
      const main = card('实验与证据', 'bars');
      addDetails(main, item);
      if (item.source === 'csv' && item.rules.length) main.append(recordDetail(item));
      if (item.source === 'csv') main.append(button('下载原始 CSV', () => csvDownload(item), 'quiet'));
      if (owner) main.append(el('p', '关联研究：' + owner.name + '（关联时版本 v' + item.project_revision + '）', 'muted'));
      canvas.append(main);

      let copilotRef = null;
      const board = projectDashboard(item, record.messages, {
        onRetryCall: c => copilotRef?.retryFromLedger(c),
      });
      canvas.append(board);

      if (record.versions.length > 1) {
        const versions = card('历史版本', 'history');
        for (const version of record.versions.slice(1)) {
          const block = el('details', '');
          block.append(el('summary', 'v' + version.revision + ' · ' + version.name + ' · ' + when(version)));
          addDetails(block, version);
          if (version.source === 'csv') block.append(button('下载该版本 CSV', () => csvDownload(version), 'quiet'));
          versions.append(block);
        }
        canvas.append(versions);
      }

      copilotRef = dialogue(item, record.messages, layout, null, () => board.forceRefresh());
      layout.append(canvas, copilotRef);
    }

    root.replaceChildren(crumb, heading, layout);
  }

  async function open(id, push = true) {
    if (busy && !loading) return;
    const ticket = ++navigation;
    busy = loading = false; surface('overview'); selected = null; snapshot = null;
    $('overview').replaceChildren(el('p', '正在读取记录…', 'project-empty'));
    $('error').textContent = ''; navigate('progress', false);
    try {
      const result = await researchAPI('/items/' + encodeURIComponent(id) + '/history');
      if (ticket !== navigation) return;
      snapshot = result; selected = result.current;
      records = records.map(r => r.id === selected.id ? selected : r);
      if (push) setLocation('local/' + id);
      detail(selected, result);
      if (page === 'reports') captureReport();
    } catch (e) {
      if (ticket !== navigation) return;
      $('overview').replaceChildren(button('返回项目库', () => navigate('projects')));
      $('error').textContent = e.message;
    }
  }

  function report(target) {
    const item = selected, linked = experiments(item.id);
    const batch = [item, ...linked];

    // 1. Study & linked reference experiments
    const sec1 = el('div', '', 'report-section');
    for (const r of batch) {
      sec1.append(el('h3', r.name + ' · v' + r.revision));
      addDetails(sec1, r);
    }
    if (item.human_override) sec1.append(el('p', '该版本含人工覆写，不能认定为通过独立复验。', 'v4-warn'));
    target.append(sec1);

    // Keep selected materials separate from any independently imported trace.
    const studio = $('overview').querySelector('.v4')?.record;
    const { context, plan, trace, simulated, linked: matchedTrace } = studyEvidence.selected(studio);
    if (simulated) target.append(el('p', '已排除所选模拟示例，不计入研究成果。', 'v4-warn'));
    if (context && !plan) target.append(el('p', '当前资料尚无计划 · ' + context.documents.map(d => d.name).join('、'), 'muted'));

    if (plan) {
      const secPlan = el('div', '', 'report-section');
      const pHead = el('div', '', 'row');
      pHead.append(
        el('h3', '三阶段研究计划 · ' + plan.model),
        el('span', matchedTrace ? '计划指纹一致 · 执行内容待核对' : '待执行 / 独立计划', 'pill ' + (matchedTrace ? 'pill-ok' : 'pill-info')),
      );
      secPlan.append(pHead);
      for (const [key, lbl] of Object.entries({ reproduce: '01 复现对照', experiment: '02 改动与验证', verify: '03 冻结复验' })) {
        const st = plan.plan[key];
        const card = el('div', '', 'v4-stage-card');
        card.append(
          el('b', lbl),
          el('p', st.action),
          el('p', '预期：' + st.expected),
          el('p', '否决条件：' + st.reject_if),
          el('small', '引用片段：' + st.evidence.join('、')),
        );
        secPlan.append(card);
      }
      if (plan.plan.gaps?.length) {
        const gBox = el('div', '', 'v4-warn');
        gBox.append(el('strong', '待核实项：'), el('p', plan.plan.gaps.join('；')));
        secPlan.append(gBox);
      }
      if (context?.excerpts?.length) {
        secPlan.append(el('small', '证据包 ' + context.id.slice(0, 12) + ' · 计划 ' + plan.hash.slice(0, 12) +
          (context.commit ? ' · Commit ' + context.commit : '')));
        const refs = el('p', '引用来源：' + context.excerpts.map(s => `${s.id} (${s.name} L${s.start}–${s.end})`).join('；'), 'muted');
        secPlan.append(refs);
      }
      target.append(secPlan);
    }

    // 3. v0.4 Execution Trace Summary
    if (trace) {
      const secTrace = el('div', '', 'report-section');
      secTrace.append(
        el('h3', trace.origin + ' · ' + trace.run.slice(0, 12)),
        el('p', (matchedTrace ? '已关联所选计划' : '独立运行，不能归因于所选计划') +
          ' · ' + studyEvidence.verification(trace), 'v4-warn'),
        el('p', trace.status + ' · ' + (trace.conclusion || trace.outcome?.summary || trace.error || '尚未完成复验'), 'verdict'),
      );
      if (trace.outcome?.reproduction) secTrace.append(el('p', trace.outcome.reproduction, 'muted'));
      for (const r of trace.rounds) {
        secTrace.append(el('p', [
          telemetry.phase[r.phase], r.variant.change, r.split,
          trace.contract.metric + ' ' + telemetry.fmt(r.metrics[trace.contract.metric]),
          telemetry.summary(r), ...(trace.contract.design && r.phase === 'trial' ? [r.variant.hypothesis, r.note] : []),
        ].join(' · ')));
      }
      target.append(secTrace);
    }

    // 4. Model Dialogue (Properly Rendered with Safe Markdown!)
    const currentTurns = snapshot.messages.filter(t => t.revision === item.revision);
    if (currentTurns.length) {
      const secChat = el('div', '', 'report-section');
      secChat.append(el('h3', '模型研究对话 · 仅供研究参考'));
      for (const t of currentTurns) {
        secChat.append(
          el('small', [t.model, stages[t.stage] || t.stage, fmtDate(t.created)].join(' · ')),
          el('p', t.text, 'ask'),
          renderMarkdown(t.reply),
        );
      }
      target.append(secChat);
    }

    // 5. Token Quota & Retry Overage Summary
    const boardSnap = $('overview').querySelector('.board')?.snapshot;
    const calls = boardSnap?.calls || [];
    if (calls.length) {
      const secCost = el('div', '', 'report-section');
      let reg = 0, over = 0;
      for (const c of calls) {
        const tok = callTokens(c.usage) || 0;
        if (c.excluded_from_quota || c.is_retry) over += tok;
        else reg += tok;
      }
      secCost.append(
        el('h3', 'Token 消耗账本摘要'),
        el('p', `本版本共 ${calls.length} 次调用 · 常规计入额度：${fmtKTokens(reg)} · 二次确认重试超额（不计入常规额度）：${fmtKTokens(over)}`, 'muted'),
      );
      const q = boardSnap.quota;
      if (q) secCost.append(el('p', `全项目跨版本 · 常规 ${q.used} · 预留 ${q.reserved} · 额外重试 ${q.extra} tokens · 无法核算 ${q.unknown} 次`));
      target.append(secCost);
    }

    if (boardSnap?.events?.length) {
      const secMon = el('div', '', 'report-section');
      secMon.append(el('h3', '运行事件 · ' + boardSnap.run));
      for (const e of boardSnap.events.filter(e => e.comparison || e.artifact || e.title === '作业中止')) {
        secMon.append(el('p', [e.title, e.detail].filter(Boolean).join(' · ')));
      }
      target.append(secMon);
    }

    const loop = $('overview').querySelector('.vl-loop')?.snapshot;
    if (loop) {
      const secLoop = el('div', '', 'report-section');
      secLoop.append(el('h3', '自主研究 · ZXing · ' + loop.id), el('p', loop.message));
      for (const s of loop.steps) {
        const r = s.result, v = r.score, ref = r.fresh_base || r.reference;
        secLoop.append(el('p', s.plan.recipe + ' · ' + ref.correct + ' → ' + v.correct + ' / 528 · ' + s.reflection));
      }
      target.append(secLoop);
    }

    const text = target.innerText;
    const exports = actionRow(
      button('下载阶段简报 (.txt)', () => download(text, 'text/plain', 'report-' + item.id + '.txt'), 'primary'),
      button('导出完整记录 (.json)', () => download(JSON.stringify({ records: batch, messages: currentTurns, monitor: boardSnap, loop, trace, plan, context }, null, 2), 'application/json', 'records-' + item.id + '.json')),
    );
    if (item.source === 'csv') exports.append(button('下载原始 CSV', () => csvDownload(item)));
    target.append(exports);
  }

  function emptyReport(target) {
    target.append(el('p', '打开研究项目或参考实验，即可在此查看并导出完整阶段报告。', 'muted'), button('前往项目库选择项目', () => navigate('projects'), 'quiet', 'folder'));
  }

  async function initialize() {
    try {
      await Promise.all([reloadCatalog(), models.load()]);
      const database = $('connection').dataset.database;
      $('connection').textContent = ['本地 SQLite', 'Cloud SQL', 'MySQL'].includes(database) ? database + ' 已连接' : '本地已连接';
      $('connection').classList.add('online');
      list();
      resume();
      const legacy = readLocal('briefs', []).filter(b => !records.some(r => r.id === b.id));
      if (legacy.length) {
        $('brief-list').parentNode.append(button('导入此浏览器中的 ' + legacy.length + ' 份旧草稿', async e => {
          const b = e.currentTarget; b.disabled = true;
          try {
            for (const entry of legacy) {
              if (records.some(r => r.id === entry.id)) continue;
              const { updated, ...data } = entry;
              records.push(await researchAPI('/studies', data));
            }
            list(); b.remove();
          } catch (err) { $('error').textContent = err.message; b.disabled = false; }
        }, 'quiet', 'upload'));
      }
    } catch (e) {
      resume();
      $('connection').textContent = '连接异常'; $('error').textContent = e.message;
      $('connection-note').textContent = e.message;
    }
  }

  return { initialize, surface, list, open, saved, studies, source, report, emptyReport, active: () => selected, editBrief: intake.editBrief };
})();

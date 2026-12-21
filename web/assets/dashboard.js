// Unified Activity, Token Quota Ledger (Regular vs Retry Overage), Legacy Monitor, and Preserved GCP Runner.

function callTokens(usage) {
  if (!usage) return null;
  if (typeof usage.total_tokens === 'number') return usage.total_tokens;
  if (typeof usage.totalTokenCount === 'number') return usage.totalTokenCount;
  const inp = usage.input_tokens ?? usage.prompt_tokens ?? usage.promptTokenCount;
  const out = usage.output_tokens ?? usage.completion_tokens ?? usage.candidatesTokenCount;
  if (inp != null || out != null || usage.thoughtsTokenCount != null) return (inp || 0) + (out || 0) + (usage.thoughtsTokenCount || 0);
  return null;
}

function callInputOutput(usage) {
  if (!usage) return '';
  const inp = usage.input_tokens ?? usage.prompt_tokens ?? usage.promptTokenCount;
  const out = usage.output_tokens ?? usage.completion_tokens ?? usage.candidatesTokenCount;
  if (inp == null && out == null) return '';
  return `入 ${inp ?? 0} / 出 ${(out ?? 0) + (usage.thoughtsTokenCount || 0)}`;
}

function projectDashboard(item, history, opts = {}) {
  const path = '/items/' + item.id + '/monitor', revision = item.revision;
  const embedded = !!opts.embedded;
  const root = el(embedded ? 'div' : 'article', '', embedded ? 'board embedded-board' : 'board');
  const head = el('div', '', 'row');
  if (!embedded) {
    const title = el('h2', '活动、账本与采集监控'); title.prepend(icon('pulse'));
    const zoom = button('放大大屏', () => {
      zoom.textContent = root.classList.toggle('expanded') ? '收起大屏' : '放大大屏';
    }, 'quiet');
    head.append(title, zoom);
  }
  const bar = el('div', '', 'board-tabs'), acts = el('section', ''), costs = el('section', ''), legacy = el('section', '');
  const panes = [acts, costs, legacy];
  ['Agent 活动', '用量与预算', '旧版采集监控'].forEach((label, i) => {
    const b = button(label, () => panes.forEach((p, j) => {
      p.hidden = i !== j; bar.children[j].setAttribute('aria-pressed', String(i === j));
    }), 'quiet'); bar.append(b);
  });
  bar.firstChild.click();

  const pick = el('select', ''), layout = el('select', ''), controls = el('div', '', 'board-control');
  pick.setAttribute('aria-label', '关联监控运行'); layout.setAttribute('aria-label', '监控布局');
  layout.append(new Option('自动布局', 'auto'), new Option('单列', 'one'), new Option('双列', 'two'));
  const grid = el('div', '', 'visuals'), metrics = el('div', '', 'board-stats'), timeline = el('div', '', 'board-log'), notice = el('p', '', 'error');
  const filters = el('div', '', 'board-tabs'), hidden = new Set();
  layout.onchange = () => grid.dataset.layout = layout.value;
  controls.append(pick, layout);
  legacy.append(
    el('p', '兼容早期 SQLite 采集器与建筑分割/ZXing 历史大屏运行。新项目推荐使用「实验执行与实时大屏」标签页。', 'muted'),
    controls, metrics, filters, grid, timeline
  );

  if (!embedded) root.append(head);
  const recovery = el('section', '');
  root.append(bar, notice, recovery, ...panes);

  // Keep drafts and keyboard focus intact when the monitor refreshes.
  const reviews = new Map();
  function reconcileCalls(outstanding) {
    for (const [key, node] of reviews) {
      if (!outstanding.some(c => c.fingerprint === key)) {
        node.remove(); reviews.delete(key);
      }
    }
    for (const c of outstanding) {
      if (reviews.has(c.fingerprint)) continue;
      const card = el('section', '', 'v4-step reconcile-inbox-card');
      const amount = el('input', ''), reason = el('input', ''), consent = el('input', '');
      amount.type = 'number'; amount.min = '0'; amount.max = '1000000000000'; amount.required = true;
      amount.placeholder = '账单总 Token 数';
      reason.placeholder = '核对依据（请勿填写密钥）'; reason.maxLength = 500;
      for (const input of [amount, reason]) input.setAttribute('aria-label', input.placeholder);
      consent.type = 'checkbox';
      const label = el('label', '', 'switch-label');
      label.append(consent, el('span', '已确认调用结束并核对供应商账单'));
      const error = el('p', '', 'error');
      const submit = button('确认用量并记账', async () => {
        if (!amount.reportValidity()) return;
        if (!reason.value.trim()) { reason.focus(); return; }
        if (!consent.checked) { consent.focus(); return; }
        submit.disabled = true;
        try {
          await researchAPI(path + '/calls/' + encodeURIComponent(c.id) + '/reconcile', {
            revision, call_revision:c.revision, fingerprint:c.fingerprint,
            confirmed_stopped:true, tokens:amount.valueAsNumber, reason:reason.value.trim(),
          });
          root.forceRefresh();
        } catch (e) { error.textContent = e.message; submit.disabled = false; }
      }, 'primary');
      card.append(el('h3', '模型计费待核对 · v' + c.revision),
        el('p', [new Date(c.started).toLocaleString(), c.model || c.role, c.id.slice(0,12),
          c.extra ? '额外重试' : '常规预留 ' + (c.reserved ?? '未知') + ' tokens'].join(' · ')),
        el('p', '仅在确认未计费时填写 0。记账不会重发请求，也不会生成回复。', 'v4-warn'),
        amount, reason, label, submit, error);
      reviews.set(c.fingerprint, card);
      recovery.append(card);
    }
  }

  let last = '', pending = false, current, timer, ticket = 0, urls = [], request = 0;
  const cleanup = () => { clearPlots(grid); urls.forEach(URL.revokeObjectURL); urls = []; };
  const stat = (target, label, value, cls = '') => {
    const tile = el('div', '', cls); tile.append(el('small', label), el('strong', String(value))); target.append(tile);
  };

  function draw(d) {
    const generation = ++ticket;
    cleanup(); grid.replaceChildren(); filters.replaceChildren(); metrics.replaceChildren(); timeline.replaceChildren();
    root.snapshot = { quota: d.quota, run: d.run, source: d.source, events: d.events, best: d.best, latest: d.rows.at(-1), calls: d.calls };
    const latest = d.rows.at(-1);
    if (latest) {
      stat(metrics, latest[5] === 'epoch' ? 'Epoch' : 'Batch', latest[0] + ' / ' + latest[4]);
      stat(metrics, '训练损失', latest[1].toFixed(4));
      if (d.best) stat(metrics, '最佳验证损失', d.best[1].toFixed(4) + ' · 第 ' + d.best[0] + ' 步');
      if (latest[3] != null) stat(metrics, 'mIoU', (latest[3] * 100).toFixed(2) + '%');
    }
    function view(name, key) {
      const fig = el('figure', ''); fig.append(el('figcaption', name)); fig.hidden = hidden.has(key);
      const b = button(name, () => {
        fig.hidden = !fig.hidden;
        if (fig.hidden) hidden.add(key); else hidden.delete(key);
        b.setAttribute('aria-pressed', String(!fig.hidden));
      }, 'quiet');
      b.setAttribute('aria-pressed', String(!fig.hidden)); filters.append(b); grid.append(fig);
      return fig;
    }
    if (latest) drawCurve(view('收敛曲线', 'loss'), d.rows.map(r => r.slice(0, 3)));
    if (d.rows.some(r => r[3] != null)) drawCurve(view('mIoU', 'iou'), d.rows.map(r => [r[0], r[3], null]), ['mIoU']);
    for (const { name, step } of d.frames) {
      const title = name.replace('_dev · diagnostic_examples.png', ' · 诊断样例').replace('_dev · diagnostic_curves.png', ' · 读码曲线').replace('_dev · score_distribution.png', ' · 异常分数分布');
      const fig = view(title, 'image:' + name), img = el('img', ''); img.alt = name; fig.append(img);
      const query = new URLSearchParams({ name, step, revision, source: d.source, run: d.run });
      fetch('/api/research' + path + '/frame?' + query, { headers: { 'X-VisionLab': token }, mode: 'same-origin', redirect: 'error' })
        .then(res => { if (!res.ok) throw Error(); return res.blob(); })
        .then(blob => { if (ticket === generation && root.isConnected) { img.src = URL.createObjectURL(blob); urls.push(img.src); } })
        .catch(() => { fig.append(el('small', '图像已更新，请刷新。')); last = ''; });
    }
    if (!latest && !d.frames.length && !d.events.length) {
      grid.append(el('p', '当前版本暂无旧版采集器采样。如需查看历史示例，可在上方下拉选择已保存的采集运行。', 'muted'));
    }
    for (const e of [...d.events].reverse()) {
      const row = el('div', ''); row.append(el('small', fmtDate(e.time)), el('p', e.title));
      if (e.detail) row.append(el('small', e.detail));
      if (e.comparison) {
        const compare = el('table', '', 'metrics');
        const codes = 'correct' in Object.values(e.comparison)[0];
        const header = el('tr', '');
        for (const h of (codes ? ['方案', '读对', '误读', '拒读'] : ['方案', '漏检', '误报'])) header.append(el('th', h));
        compare.append(header);
        for (const [method, v] of Object.entries(e.comparison)) {
          const tr = el('tr', '');
          const values = codes ? [v.correct + '/' + v.n, v.wrong, v.reject] : [v.miss + '/' + v.positive, v.fp + '/' + (v.n - v.positive)];
          for (const cell of [method, ...values]) tr.append(el('td', String(cell)));
          compare.append(tr);
        }
        const params = e.title.startsWith('zxing') ? e.params[0] + ' 倍 · ' + (e.params[1] ? '灰度拉伸' : '不拉伸') : e.params[0] + ' · 阈值 ' + e.params[1];
        row.append(compare, el('small', '选定参数 · ' + params + ' · 仅开发数据'));
      }
      if (e.artifact) {
        const save = button('下载 ' + e.artifact.split('/').pop(), async () => {
          save.disabled = true;
          try {
            const query = new URLSearchParams({ artifact: e.artifact, revision });
            const resp = await fetch('/api/research' + path + '/artifact?' + query, { headers: { 'X-VisionLab': token }, mode: 'same-origin', redirect: 'error' });
            if (!resp.ok) throw Error('当前运行的归档不可用。');
            const link = el('a', ''); link.href = URL.createObjectURL(await resp.blob()); link.download = e.artifact.split('/').pop();
            link.click(); setTimeout(() => URL.revokeObjectURL(link.href), 60000);
          } catch (err) { save.textContent = err.message; }
          finally { save.disabled = false; }
        }, 'quiet');
        row.append(save);
      }
      timeline.append(row);
    }

    reconcileCalls(d.outstanding || []);
    acts.replaceChildren(); costs.replaceChildren();
    const stats = el('div', '', 'board-stats');
    const historical = (history || []).filter(t => t.revision === revision && !t.calls).map(t => ({ ...t, started: t.created, status: '完成', role: t.stage }));
    const calls = [...historical, ...d.calls].sort((a, b) => (b.started || 0) - (a.started || 0));

    let regularTokens = 0, overageTokens = 0, unknownCount = 0;
    const retriedSucceeded = new Set(calls.filter(c => c.retry_of).map(c => c.retry_of));

    for (const c of calls) {
      const tok = callTokens(c.usage);
      if (tok == null) unknownCount++;
      else if (c.excluded_from_quota || c.is_retry) overageTokens += tok;
      else regularTokens += tok;
    }

    stat(stats, '模型调用总次数', calls.length);
    stat(stats, '常规计入额度 Token', fmtKTokens(regularTokens));
    stat(stats, '重试超额 Token（不计入额度）', fmtKTokens(overageTokens), overageTokens > 0 ? 'overage-tile' : '');
    if (unknownCount) stat(stats, '用量未返回', unknownCount);
    costs.append(stats);

    if (d.quota && item.kind === "study") {
      costs.append(el('p', '跨版本常规用量 ' + d.quota.used + ' · 预留 ' + d.quota.reserved +
        ' · 额外重试 ' + d.quota.extra + ' tokens · 无法核算 ' + d.quota.unknown + ' 次', 'muted'));
      regularTokens = d.quota.used + d.quota.reserved;
    }
    if (item.token_budget_k) {
      const cap = item.token_budget_k * 1000;
      const pct = Math.min(100, (regularTokens / cap) * 100);
      const barWrap = el('div', '', 'quota-bar');
      const fill = el('i', '', pct >= 100 ? 'full' : pct >= 80 ? 'warn' : '');
      fill.style.width = pct.toFixed(1) + '%';
      barWrap.append(fill);
      costs.append(
        el('small', `本研究常规预算上限：${item.token_budget_k} k tokens（已用及预留 ${(regularTokens / 1000).toFixed(2)} k / ${pct.toFixed(1)}%；失败二次确认重试超额部分不计入此上限）`),
        barWrap
      );
    }
    if (item.budget) costs.append(el('p', '项目预算备注：' + item.budget, 'muted'));

    const gpu = d.events.filter(e => e.minutes != null).at(-1);
    if (gpu) costs.append(el('p', '本次云端作业 ' + gpu.minutes + ' / ' + gpu.limit + ' 分钟 · 不含实例空闲时长'));

    const callCards = new Map();
    const wf = typeof buildWaterfallSummary === 'function' ? buildWaterfallSummary(calls) : null;
    if (wf && wf.rows.length) {
      const box = el('section', '', 'trace-waterfall');
      const head = el('div', '', 'wf-head');
      const sum = el('div', '', 'wf-summary');
      sum.append(
        el('span', `最近 ${wf.shown} / ${wf.count} 跳`),
        el('span', wf.hasTiming ? `总耗时 ${(wf.totalDurationMs / 1000).toFixed(2)}s` : '按 Token 比例'),
        el('span', `合计 ${fmtKTokens(wf.totalTokens)}`),
      );
      head.append(el('strong', '调用耗时与 Token 瀑布流'), sum);
      const rowsWrap = el('div', '', 'wf-rows');
      for (const r of wf.rows) {
        const btn = el('button', '', 'wf-row');
        btn.type = 'button';
        const lbl = el('span', '', 'wf-label');
        const dotCls = r.isError ? 'err' : r.isLive ? 'live' : 'ok';
        lbl.append(el('i', '', 'status-dot ' + dotCls), el('span', stages[r.role] || r.role, 'wf-role-name'));
        if (r.isSlowest) lbl.append(el('span', '最慢', 'wf-slow-tag'));
        const track = el('span', '', 'wf-bar-track');
        const barCls = ['wf-bar', r.isError ? 'is-err' : r.isLive ? 'is-live' : r.isRetry ? 'is-retry' : r.isSlowest ? 'is-slowest' : ''].filter(Boolean).join(' ');
        const barEl = el('i', '', barCls);
        barEl.style.left = r.offsetPct + '%';
        barEl.style.width = r.widthPct + '%';
        track.append(barEl);
        const durTxt = r.durationMs > 0 ? (r.durationMs / 1000).toFixed(1) + 's' : '—';
        const tokTxt = r.tokens > 0 ? r.tokens + ' tok' : '—';
        btn.append(lbl, track, el('span', durTxt, 'wf-metric'), el('span', tokTxt, 'wf-metric'));
        btn.onclick = () => {
          const target = callCards.get(r.id);
          if (target) {
            target.open = true;
            target.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
          }
        };
        rowsWrap.append(btn);
      }
      box.append(head, rowsWrap);
      acts.append(box);
    }

    for (const c of calls) {
      const tok = callTokens(c.usage);
      const io = callInputOutput(c.usage);
      const log = el('details', '', 'board-call');
      if (c.id) callCards.set(c.id, log);
      const sum = el('summary', '');
      const statusCls = c.status === '完成' ? 'pill-ok' : c.status === '失败' ? 'pill-err' : 'pill-warn';
      const dotCls = c.status === '完成' ? 'ok' : c.status === '失败' ? 'err' : 'live';
      sum.append(
        el('i', '', 'status-dot ' + dotCls),
        el('strong', stages[c.role] || c.role),
        el('span', c.status, 'pill ' + statusCls),
        el('span', c.model || '—', 'pill pill-muted'),
      );
      if (c.is_retry || c.excluded_from_quota) sum.append(el('span', '二次确认重试·超额不计入', 'pill pill-warn'));
      if (c.limit_k) sum.append(el('small', '额度 ' + c.limit_k + 'k'));
      if (tok != null) sum.append(el('small', tok + ' tok' + (io ? '（' + io + '）' : '')));
      if (c.duration != null) sum.append(el('small', (c.duration / 1000).toFixed(1) + 's'));
      log.append(sum);

      if (c.reason) log.append(el('p', '意图：' + c.reason));
      if (c.error) {
        const errP = el('p', '失败原因：' + c.error, 'error');
        log.append(errP);
        if (c.status === '失败' && (c.original_question || c.packet) && !retriedSucceeded.has(c.id) && opts.onRetryCall) {
          log.append(button('查看原因并二次确认重试', () => opts.onRetryCall(c), 'danger'));
        }
      }
      if (c.confirmed_reason) log.append(el('small', '已核实重试原因：' + c.confirmed_reason));
      if (c.assignment) log.append(el('p', '委派内容：' + c.assignment, 'question-text'));
      if (c.outcome) {
        log.append(el('p', '阶段产出：' + c.outcome.slice(0, 600), 'question-text'));
        const cpBtn = button('复制产出', async () => {
          try {
            await navigator.clipboard.writeText(c.outcome);
            cpBtn.textContent = '已复制 ✓';
            setTimeout(() => { cpBtn.textContent = '复制产出'; }, 1600);
          } catch { /* ignore clipboard denial */ }
        }, 'quiet call-copy-btn');
        log.append(cpBtn);
      }
      log.append(el('small', fmtDate(c.started) + ' · ' + (c.skill || '历史记录') + (c.id ? ' · ID ' + c.id.slice(0, 10) : '')));
      acts.append(log);

      const costRow = el('div', '', 'board-call');
      const costLine = [
        fmtDate(c.started),
        stages[c.role] || c.role,
        c.model,
        tok == null ? '用量未知' : tok + ' tokens' + (io ? '（' + io + '）' : ''),
        c.limit_k ? '上限 ' + c.limit_k + 'k' : '',
        c.duration != null ? (c.duration / 1000).toFixed(1) + 's' : '',
        c.status,
      ].filter(Boolean).join(' · ');
      const lineP = el('p', costLine);
      if (c.is_retry || c.excluded_from_quota) lineP.append(' ', el('span', '重试超额·不计入常规额度', 'pill pill-warn'));
      costRow.append(lineP);
      if (c.error) costRow.append(el('small', '原因：' + c.error, 'error'));
      costs.append(costRow);
    }

    for (const a of d.actions) {
      acts.append(el('p', [a.time, a.action, a.phase, a.decision || a.error].filter(Boolean).join(' · '), 'board-call'));
    }
    if (!acts.children.length) {
      acts.append(el('p', '生成计划或发送研究对话后，在这里查看每跳委派任务、Token 明细、执行状态和失败重试入口。', 'muted'));
    }
  }

  async function poll() {
    if (!root.isConnected) { cleanup(); return; }
    if (page === 'progress' && !document.hidden && !pending) {
      try {
        const stamp = request;
        const d = await researchAPI(path + '?revision=' + revision);
        if (!root.isConnected || pending || request !== stamp) return;
        const sig = JSON.stringify(d);
        if (last !== sig) {
          const id = x => JSON.stringify([x.source, x.run]), own = { source: 'local', run: item.id + '.v' + revision };
          const options = new Map([own, ...d.choices, d].map(x => [id(x), x]));
          if (current !== id(d)) hidden.clear();
          current = id(d);
          pick.replaceChildren(...[...options.values()].map(x => new Option((id(x) === id(own) ? '当前版本' : x.source === 'legacy' ? '旧大屏' : '采集库') + ' · ' + x.run, id(x))));
          pick.value = current; draw(d); last = sig;
          if (opts.onCallsUpdated) opts.onCallsUpdated(d.calls);
        }
        notice.textContent = '';
      } catch (e) { notice.textContent = e.message; }
      finally { clearTimeout(timer); timer = setTimeout(poll, 3500); }
    } else timer = setTimeout(poll, 3500);
  }

  pick.onchange = async () => {
    request++; const [source, run] = JSON.parse(pick.value); pick.disabled = pending = true;
    try { await researchAPI(path, { source, run, revision }); last = ''; }
    catch (e) { notice.textContent = e.message; pick.value = current; }
    finally { pick.disabled = pending = false; clearTimeout(timer); poll(); }
  };

  root.forceRefresh = () => { last = ''; clearTimeout(timer); poll(); };
  setTimeout(poll, 0);
  return root;
}

// Preserved GCP Industrial Runner (paused by default via executionPolicy.gcp_enabled)
function industrialRunner(item, enabled = true) {
  const box = el('div', '', 'gcp-runner'), form = el('form', ''), mode = el('select', ''), cloud = el('div', '');
  const base = '/items/' + encodeURIComponent(item.id);
  const review = el('section', '', 'v4-step');
  const notice = el('p', '', 'muted');
  box.append(review, notice);
  async function refreshRun() {
    try { renderRequest(await researchAPI(base + '/training?revision=' + item.revision)); }
    catch (e) { notice.textContent = e.message; }
  }
  function renderRequest(request) {
    review.replaceChildren();
    review.hidden = !['pending', 'running', 'uncertain'].includes(request.state);
    form.hidden = !review.hidden || !enabled;
    if (review.hidden) return;
    if (request.run) {
      const unknown = request.state === 'uncertain';
      review.append(el('h3', unknown ? '云作业待核对' : '云作业执行中'),
        el('p', [request.zone, request.vm, request.mode, request.run].join(' · ')),
        el('small', '远端作业 ' + request.job),
        button('刷新云作业状态', refreshRun, 'quiet'));
      if (!unknown) return;
      const stopped = el('input', ''), label = el('label', '', 'switch-label'), reason = el('input', '');
      stopped.type = 'checkbox';
      label.append(stopped, el('span', '已在云端确认原作业停止'));
      reason.placeholder = '远端核对依据'; reason.maxLength = 500;
      reason.setAttribute('aria-label', reason.placeholder);
      const close = button('核对并解除占用', async () => {
        if (!reason.value.trim()) { reason.focus(); return; }
        if (!stopped.checked) { stopped.focus(); return; }
        close.disabled = true;
        try {
          await researchAPI(base + '/run/' + request.run + '/reconcile', {
            revision:item.revision, confirmed_stopped:true, fingerprint:request.fingerprint, reason:reason.value.trim(),
          });
          notice.textContent = '已核对，未再提交。请另行检查实例费用。';
          await refreshRun();
        } catch (e) { notice.textContent = e.message; close.disabled = false; }
      });
      review.append(el('p', '请检查原作业和实例账单。此操作不会停止实例或重新提交。', 'v4-warn'), reason, label, close);
      return;
    }
    const s = request.spec;
    const reason = el('input', '');
    reason.placeholder = '请填写训练审批理由';
    reason.setAttribute('aria-label', '训练审批理由');
    reason.maxLength = 500;
    const approve = button('批准并提交本次训练', () => decide('approve'), 'primary');
    const reject = button('驳回训练', () => decide('reject'), 'negative');
    approve.disabled = !enabled;
    async function decide(action) {
      if (!reason.value.trim()) { reason.focus(); return; }
      approve.disabled = reject.disabled = true;
      try {
        const result = await researchAPI(base + '/training/' + request.id + '/decision', {
          revision:item.revision, fingerprint:request.fingerprint, action, reason:reason.value.trim(),
        });
        await refreshRun();
        notice.textContent = result.run ? '已登记 · ' + result.run + '，请在活动与账本中核对远端状态。' : '已驳回，未提交云端训练。';
      } catch (e) {
        notice.textContent = e.message;
        approve.disabled = !enabled;
        reject.disabled = false;
      }
    }
    review.append(el('h3', 'T4 训练待审批 · 尚未上传'),
      el('p', [s.project, s.zone, s.vm, s.minutes + ' 分钟', s.optimize ? '含调参与复算' : '不调参'].join(' · ')),
      el('p', '开发数据目录 ' + s.data + ' · 权重目录 ' + (s.weights || '默认缓存')),
      el('p', '批准会上传图片、掩码、权重和脚本并启动训练。请复核目录内容，作业结束后实例仍可能计费。', 'v4-warn'),
      el('small', '申请指纹 ' + request.fingerprint.slice(0,12)), reason, approve, reject);
  }
  review.hidden = form.hidden = true;
  refreshRun();
  if (!enabled) return box;
  mode.append(new Option('ZXing · 云端 CPU', 'zxing'), new Option('PaDiM → PatchCore · 云端 T4', 'screw'));
  mode.setAttribute('aria-label', '实验环境');
  const input = (name, type = 'text') => {
    const label = el('label', name), field = el('input', '');
    field.type = type; label.append(field); cloud.append(label); return field;
  };
  const vm = input('现有专用 VM 名称'), zones = el('select', '');
  zones.setAttribute('aria-label', '可用区'); cloud.append(zones);
  const choices = el('div', '', 'row');
  const scan = button('查找已运行的实例', async () => {
    scan.disabled = true; choices.replaceChildren(); msg.textContent = '查询中…';
    try {
      const cfg = await researchAPI('/runtime/instances', {});
      if (cfg.project !== project) throw Error('项目已变更，请刷新。');
      const eligible = cfg.instances.filter(x => mode.value === 'zxing' || x.device === 'T4');
      for (const x of eligible) choices.append(button(x.vm + ' · ' + x.zone + ' · ' + x.device, () => {
        vm.value = x.vm; zones.value = x.zone; permission.checked = false;
      }, 'quiet'));
      msg.textContent = eligible.length ? '请选择目标实例。' : '没有符合要求的运行中实例。请核对可用区、标签和网络。';
    } catch (e) { msg.textContent = e.message; }
    finally { scan.disabled = false; }
  }, 'quiet');
  cloud.append(scan, choices);
  const data = input('screw 目录绝对路径'), weights = input('权重目录绝对路径（可留空）');
  const minutes = input('远端脚本时限（分钟）', 'number');
  minutes.min = 1; minutes.max = 180; minutes.value = 30;
  const warn = el('p', '', 'muted'); cloud.append(warn);
  const permission = input('', 'checkbox'), consent = el('span', '');
  permission.parentElement.append(consent);
  const optimize = el('input', ''), opt = el('label', ' 云端调参、消融与独立复算（开发集）');
  optimize.type = 'checkbox'; opt.prepend(optimize);
  const start = el('button', '提交到 GCP', 'primary'), msg = el('p', '', 'muted');
  let project = '';
  vm.required = zones.required = minutes.required = permission.required = true;
  form.oninput = e => { if (e.target !== permission) permission.checked = false; };
  mode.onchange = () => {
    const training = mode.value === 'screw';
    start.textContent = training ? '申请 T4 训练审批' : '提交到 GCP';
    data.parentElement.hidden = weights.parentElement.hidden = !training;
    data.required = training;
    permission.checked = false; choices.replaceChildren(); msg.textContent = '';
    consent.textContent = training ? '同意上传开发图片、掩码、权重和脚本并使用 T4' : '同意上传读码脚本并使用云端 CPU，合成图在实例内生成';
  };
  mode.onchange();
  start.disabled = scan.disabled = true;

  async function initRuntime() {
    if (project) return;
    try {
      const cfg = await researchAPI('/runtime');
      if (!cfg.cloud_only) throw Error('服务版本过旧，已禁止提交。请重启工作台。');
      project = cfg.project;
      zones.replaceChildren(...cfg.zones.map(z => new Option(z, z)));
      warn.textContent = project + ' · 仅通过 IAP。作业结束不会关闭 VM。使用 T4 实例的 CPU 时，GPU 也可能计费。';
      start.disabled = scan.disabled = false;
    } catch (e) { msg.textContent = e.message; }
  }

  form.append(mode, cloud, opt, start, msg);
  form.onsubmit = async e => {
    e.preventDefault(); if (!project || start.disabled) return;
    start.disabled = true;
    const payload = {
      revision: item.revision, mode: mode.value, optimize: optimize.checked,
      vm: vm.value.trim(), zone: zones.value, project, minutes: Number(minutes.value), authorize_upload: permission.checked,
    };
    if (mode.value === 'screw') Object.assign(payload, { data: data.value.trim(), weights: weights.value.trim() });
    try {
      notice.textContent = '';
      const result = await identifiedRequest(base + '/run', payload, 'request_id');
      if (result.state === 'pending') { renderRequest(result); return; }
      notice.textContent = '已登记 · ' + result.run + '，请在活动与账本中核对远端状态。';
      await refreshRun();
    } catch (e) { msg.textContent = e.message; }
    finally { permission.checked = false; start.disabled = false; }
  };
  box.append(form);
  initRuntime();
  return box;
}

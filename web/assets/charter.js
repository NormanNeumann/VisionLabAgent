// One authenticated, local reviewer. The server owns the diff and version.
function charterReview(item) {
  const path = '/items/' + encodeURIComponent(item.id) + '/amendments';
  const panel = el('details', '', 'charter-meta');
  const summary = el('summary', '正在核对任务书…');
  const message = el('p', '', 'error');
  const modes = {copilot: '辅助 · 仅建议', supervised: '半自动', autonomous: '预授权'};
  const fields = {name:'名称', question:'问题', governance_mode:'治理模式', scope:'授权范围',
    rules:'验收指标', budget:'运行预算', token_budget_k:'常规预算（k tokens）',
    criteria:'验收说明', repo:'代码', data:'数据', environment:'环境'};
  const show = (k, v) => {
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
    summary.textContent = (modes[item.governance_mode] || modes.supervised) + ' · 任务书审查 · ' +
      (active ? '待审批，已暂停新实验' : questions.length ? questions.length + ' 项待明确' : '已登记关键条件');
    panel.open = !!active || !!item.human_override;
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

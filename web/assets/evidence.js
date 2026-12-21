// Use the user's current selection consistently in dialogue, reports and exports.
const studyEvidence = (() => {
  function selected(studio) {
    const context = studio?.context || null;
    const plan = context && studio?.plan?.packet === context.id ? studio.plan : null;
    const simulated = !!studio?.trace?.contract?.simulated;
    const trace = simulated ? null : studio?.trace || null;
    const linked = !!plan?.hash && trace?.contract?.plan_hash === plan.hash;
    return { context, plan, trace, simulated, linked };
  }

  function attachment(studio, evidence, planning, running) {
    const { context, plan, trace } = selected(studio);
    return {
      include_studio_evidence: !!(evidence && context),
      include_studio_plan: !!(planning && plan),
      include_studio_trace: !!(running && trace),
      packet_id: evidence && context ? context.id : '',
      plan_id: planning && plan ? plan.id : '',
      trace_id: running && trace ? trace.id : '',
      trace_seq: running && trace ? trace.seq : null,
    };
  }

  function references(records, owner) {
    return records.filter(r => r.kind === 'experiment' &&
      (!owner || (r.project === owner.id && r.project_revision === owner.revision)));
  }

  function verification(trace) {
    if (trace.contract.simulated) return '模拟示例，不计入研究成果';
    const proof = trace.label_check;
    if (proof) return '已用外部标签表复算封存分类指标 · ' + proof.samples + ' 个样本 · ' +
      proof.scores.map(s => (s.phase === 'verify_base' ? '基线' : '候选') +
        '准确率 ' + (100*s.accuracy).toFixed(2) + '%，宏平均召回率 ' +
        (100*s.macro_recall).toFixed(2) + '%').join(' / ') + ' · ' + proof.scope;
    if (trace.rounds.some(r => r.evidence?.regression_recomputed))
      return '仅按回执中的估计与目标复算 RMSE，未核对外部真值';
    return trace.rounds.some(r => r.evidence?.accuracy_recomputed) ?
      '仅按回执中的预测与标签复算准确率，未核对外部标签' : '未独立复算';
  }

  return { selected, attachment, references, verification };
})();
if (typeof module !== 'undefined') module.exports = studyEvidence;

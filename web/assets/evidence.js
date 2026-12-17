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

  return { selected, attachment, references };
})();
if (typeof module !== 'undefined') module.exports = studyEvidence;

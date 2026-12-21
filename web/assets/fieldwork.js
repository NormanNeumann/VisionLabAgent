// Unified 5-Tab Research Flow Workbench:
// 1) 资料与计划  2) 实验执行与实时大屏 (Mac / Colab / GCP保留)  3) 轮后分析  4) 参考实验  5) 活动、账本与旧监控

function fieldwork(item, historyMessages = [], linkedExperiments = [], helpers = {}) {
  const api = '/items/' + encodeURIComponent(item.id) + '/studio', revision = item.revision;
  const root = el('article', '', 'v4'), nav = el('div', '', 'board-tabs'), head = el('div', '', 'v4-row');
  const error = el('p', '', 'error'); error.setAttribute('role', 'alert');
  const planning = el('section', ''), live = el('section', ''), review = el('section', ''), refsPane = el('section', ''), activityPane = el('section', '');
  const panes = [planning, live, review, refsPane, activityPane];
  const state = { papers: [], hypotheses: [], contexts: [], plans: [], traces: [], failedPlans: [], localJob: null, context: null, plan: null, trace: null };
  root.record = state;

  const row = (...nodes) => { const x = el('div', '', 'v4-row'); x.append(...nodes); return x; };
  const check = text => { const label = el('label', '', 'v4-check'), x = el('input', ''); x.type = 'checkbox'; label.append(x, el('span', text)); return [label, x]; };
  const json = (record, name) => download(JSON.stringify(record, null, 2), 'application/json', name + '.json');
  const select = title => { const s = el('select', ''); s.setAttribute('aria-label', title); return s; };
  const fail = e => { error.textContent = e.message || String(e); };

  function notifyStudioChanged() {
    document.dispatchEvent(new CustomEvent('studio-updated', { detail: { item: item.id, revision, state } }));
    if (page === 'reports') captureReport();
  }

  function switchTo(i) {
    if (i === 1) renderExecutionRunners();
    panes.forEach((x, j) => {
      x.hidden = i !== j;
      nav.children[j].setAttribute('aria-pressed', String(i === j));
    });
  }

  ['资料与计划', '实验执行与实时大屏', '轮后分析', '参考实验 (' + linkedExperiments.length + ')', '活动与账本'].forEach((v, i) => {
    nav.append(button(v, () => switchTo(i), 'quiet'));
  });

  const zoom = button('全屏展开', () => {
    zoom.textContent = root.classList.toggle('expanded') ? '退出全屏' : '全屏展开';
  }, 'quiet');
  const title = el('h2', '研究工作流'); title.prepend(icon('layers'));
  head.append(title, el('span', 'v0.4 · 统一工作台', 'pill pill-info'), zoom);
  root.append(head, nav, error, ...panes);
  switchTo(0);

  // =========================================================================
  // TAB 1: 资料与计划 (Evidence Retrieval + Unified k-Token Plan + Audited Retry)
  // =========================================================================
  const docs = el('input', '');
  docs.type = 'file'; docs.multiple = true;
  docs.accept = '.txt,.md,.rst,.py,.json,.toml,.yaml,.yml,.cfg,.ini,.sh';
  docs.setAttribute('aria-label', '选择项目文本');

  const repo = el('input', '');
  repo.placeholder = '可选 · 粘贴 GitHub 完整链接或 owner/repo[/子目录]';
  repo.setAttribute('aria-label', '公开仓库');

  const [allowBox, allow] = check('允许只读检索该公开 GitHub 仓库的文档、配置与代码，不运行代码。');
  let lastRepo = '';
  repo.oninput = () => {
    const val = repo.value.trim();
    allowBox.hidden = !val;
    if (!val) allow.checked = false;
    else if (lastRepo && val !== lastRepo && !val.includes(lastRepo) && !lastRepo.includes(val)) {
      allow.checked = false;
    }
    lastRepo = val;
  };
  repo.oninput();

  const materials = el('details', '', 'v4-sources'); materials.open = true;
  const search = button('检索项目证据', async () => {
    error.textContent = ''; search.disabled = true;
    try {
      const files = [...docs.files];
      if (files.length > 20 || files.some(f => f.size > 400000) || files.reduce((s, f) => s + f.size, 0) > 2000000) {
        throw Error('请最多选择 20 个文件，合计不超过 2 MB。');
      }
      const input = await Promise.all(files.map(async f => ({ name: f.name, text: await f.text() })));
      const context = await researchAPI(api + '/retrieve', {
        revision, docs: input, github: repo.value.trim(), allow_public_read: allow.checked,
      });
      await refresh(context.id);
      materials.open = false;
    } catch (e) { fail(e); } finally { search.disabled = false; }
  }, 'primary');
  materials.append(
    el('summary', '接入项目资料（本地文件 / 公开 GitHub 仓库）'),
    el('p', '支持上传脱敏 README、config.json、评测或训练脚本（.py/.json/.yaml/.md/.sh 等），或直接粘贴公开 GitHub URL。只保存命中片段与行号。', 'muted'),
    docs, repo, allowBox, search
  );

  const contexts = select('证据版本'), results = el('div', '');
  const reader = el('details', '', 'v4-sources'), savedPapers = el('div', '');
  const paperText = el('textarea', ''), paperFile = el('input', ''), paperError = el('p', '', 'error');
  paperFile.type = 'file'; paperFile.accept = '.txt,.md'; paperFile.setAttribute('aria-label','本地论文文本');
  paperText.rows = 12; paperText.setAttribute('aria-label','论文阅读区');
  paperText.placeholder = '粘贴论文原文或打开本地 TXT / Markdown。选中需要引用的一段文字。';
  const paperFields = el('div', '', 'design-fields');
  function paperField(title,max) {
    const label=el('label',title), input=el('input','');
    input.required=true; input.maxLength=max; label.append(input); paperFields.append(label);
    return input;
  }
  const paperTitle=paperField('论文标题',320), ref=paperField('DOI、arXiv 编号或来源',320), locator=paperField('页码或章节',160);
  paperFile.onchange = async () => {
    const f = paperFile.files[0];
    if (!f) return;
    paperError.textContent = ''; paperText.value = '';
    if (f.size > 2000000) { paperError.textContent='请打开 2 MB 以内的论文文本。'; return; }
    try {
      const value = await f.text();
      if (paperFile.files[0] === f) { paperText.value=value; paperTitle.value=f.name.slice(0,320); ref.value=''; locator.value=''; }
    } catch(e) { paperError.textContent=e.message; }
  };
  const saveExcerpt = button('仅保存选中摘录', async () => {
    paperError.textContent='';
    const excerpt=paperText.value.slice(paperText.selectionStart,paperText.selectionEnd).trim();
    if (excerpt.length<6 || excerpt.length>2400) { paperError.textContent='请在阅读区选中 6～2400 字的原文。'; return; }
    for (const input of [paperTitle,ref,locator]) if (!input.reportValidity()) return;
    saveExcerpt.disabled=true;
    try {
      await researchAPI(api+'/papers',{revision,title:paperTitle.value.trim(),reference:ref.value.trim(),locator:locator.value.trim(),excerpt});
      await refresh(state.context?.id);
    } catch(e) { paperError.textContent=e.message; }
    finally { saveExcerpt.disabled=false; }
  },'quiet');
  reader.append(el('summary','论文阅读与摘录'),el('p','全文留在浏览器。只保存选段与出处，来源为手工登记。检索项目证据后，可在提出假设时勾选摘录并预览。'),
    paperFile,paperText,paperFields,saveExcerpt,paperError,savedPapers);
  planning.append(materials, reader, contexts, results);

  function triggerPlanRetry(failedCall, packetId) {
    const cfg = models.profile('main');
    if (!cfg || cfg.missing) { fail(Error('请先在「设置与模型」配置有效主模型连接。')); return; }
    openRetryModal({
      failedCall,
      defaultLimitK: models.limitK('plan'),
      onConfirm: async retryPayload => {
        try {
          await researchAPI(api + '/plan', {
            revision, packet: packetId, route: cfg.route, share: true,
            limit_k: retryPayload.override_limit_k, retry: retryPayload,
          });
        } finally {
          await refresh(packetId);
          board.forceRefresh();
        }
      },
    });
  }

  function hypothesisPanel(ctx, cfg) {
    const panel = el('details', '', 'design-review');
    const records = state.hypotheses.filter(r => r.packet === ctx.id);
    panel.append(el('summary', '提出新假设与实验设计' + (records.length ? ' · ' + records.length + ' 份记录' : '')));
    panel.open = !!records.length;
    const message = el('p', '', 'error');
    message.setAttribute('role', 'alert');
    for (const record of records) {
      const card = el('section', '', 'design-summary');
      card.append(el('small', record.model + ' · ' + fmtDate(record.created) + ' · 未经实验确认'));
      if (record.skill) card.append(el('p',record.skill.name + ' · ' + record.skill.version + ' · ' + record.skill.stages.join(' / ')));
      if (record.findings) {
        card.append(el('h3','任务书审查建议'),el('small','意见仅供复核。请在任务书中修订并提交审批。'));
        if (!record.findings.length) card.append(el('p','模型未提出新问题，仍需核对本机检查。'));
        for (const f of record.findings) card.append(el('p',(f.kind==='missing'?'待澄清':'可能冲突')+' · '+f.question),
          el('p',f.source+' · '+f.quote),el('p','影响 · '+f.impact));
      }
      for (const [i,key] of (record.paper_ids||[]).entries()) {
        const p=state.papers.find(x=>x.id===key);
        if (p) card.append(el('p','P'+(i+1)+' · '+p.title+' · '+p.reference+' · '+p.locator));
      }
      for (const link of record.paper_links||[]) card.append(el('p','h'+link.candidate+' / '+link.source+' · '+link.quote),
        el('p','迁移限制 · '+link.limit));
      if (record.ablation) {
        const a=record.ablation;
        card.append(el('h3','消融建议 · '+a.factors.join(' × ')),el('p',a.reason),
          el('pre',JSON.stringify(a.controls,null,2)),
          el('p','同一开发分区比较 AB − A − B + 基线，指标为 '+a.metric+'。仅供审查，组合实验未获授权。'));
      }
      if (record.pause) {
        card.append(el('p', '等待补证 · ' + record.pause, 'v4-warn'),
          el('small', '补充资料后重新检索并预览。系统不会自动重试。'));
      }
      for (const [i, idea] of (record.ideas || []).entries()) {
        card.append(el('h3', '假设 ' + (i+1) + ' · ' + idea.mechanism),
          el('p', idea.evidence.join('、') + ' · ' + idea.rationale),
          el('p', '对照 · ' + idea.baseline + ' → ' + idea.intervention),
          el('p', '预测 · ' + idea.prediction + ' · 反证 · ' + idea.reject_if),
          el('p', '混杂控制 · ' + idea.confound + ' · 所需条件 · ' + idea.requires));
      }
      if (record.design) {
        const reason = el('input', '');
        reason.setAttribute('aria-label', '假设审阅依据');
        reason.placeholder = '说明选择依据，确认数据分区、指标与脚本适合当前课题';
        reason.maxLength = 500;
        const submit = button('提交假设与实验预算审批', async () => {
          if (!reason.value.trim()) { reason.focus(); return; }
          submit.disabled = true;
          try {
            await researchAPI('/items/' + encodeURIComponent(item.id) + '/amendments/hypotheses',
              {revision, evidence_id:record.id, reason:reason.value.trim()});
            if (panel.isConnected) research.open(item.id);
          } catch (e) { message.textContent = e.message; submit.disabled = false; }
        }, 'primary');
        card.append(designSummary(record.design, '待核对的竞争假设'), reason, submit);
      }
      panel.append(card);
    }
    panel.append(message);
    if (!cfg || cfg.missing) {
      panel.append(el('p', '请先配置主模型。已有建议仍可查看。'));
      return panel;
    }
    const mode = select('假设设计模式'), file = el('input', '');
    mode.append(new Option('开放探索 · 仅提出假设与实验思路', 'ideas'),
      new Option('任务书审查 · 核对证据并澄清问题', 'review'),
      new Option('可执行设计 · Digits 遮挡像素重建（RMSE）', 'builtin'),
      new Option('可执行设计 · 自定义 CAPABILITIES 适配器', 'custom'));
    file.type = 'file'; file.accept = '.py'; file.hidden = true;
    file.setAttribute('aria-label', '已审阅的能力声明脚本');
    const trace = select('开发反例');
    trace.append(new Option('不附加开发反例', ''));
    for (const t of state.traces.filter(t => t.can_pivot)) {
      trace.append(new Option('从开发反例转向 · ' + fmtDate(t.created) + ' · ' + t.id.slice(0,8), t.id));
    }
    trace.hidden = trace.options.length < 2;
    const ideas = select('已有开放假设');
    ideas.append(new Option('从资料直接设计新假设', ''));
    for (const r of records.filter(r => r.ideas)) {
      ideas.append(new Option('沿用开放假设 · ' + r.ideas[0].mechanism, r.id));
    }
    ideas.hidden = true;
    const optionalFields = el('div',''); optionalFields.hidden=true;
    const reviewFields = [];
    for (const [key,label] of Object.entries({data:'数据',environment:'环境',budget:'预算说明',scope:'权限范围',repo:'代码地址'})) {
      if (!item[key]?.trim()) continue;
      const [wrap,box]=check('附上任务书中的'+label+'（请先脱敏）');
      optionalFields.append(wrap); reviewFields.push({key,box}); box.onchange=()=>reset();
    }
    const paperChoices = el('div','');
    if (state.papers.length) paperChoices.append(el('small','可选论文证据 · 最多三段，编号以预览为准'));
    const selectedPapers=state.papers.map(p=>{
      const [label,input]=check(p.title+' · '+p.locator+' · '+p.excerpt.slice(0,55));
      paperChoices.append(label);
      input.onchange=()=>{ reset(); ideas.value=''; };
      return {input,id:p.id};
    });
    const fields = el('div', '', 'design-fields'), preview = el('div', '');
    fields.hidden = true;
    function number(label, initial, max) {
      const input = el('input', ''), wrap = el('label', label);
      input.type = 'number'; input.required = true; input.value = String(initial);
      input.min = max ? '1' : '0'; input.step = max ? '1' : 'any';
      if (max) input.max = String(max);
      wrap.append(input); fields.append(wrap);
      return input;
    }
    const gain = number('主指标最小改善量', 0.05), trials = number('最多开发轮数', 2, 5);
    const minutes = number('总时限（分钟）', 2, 60);
    const limit = number('推理与输出上限（k tokens）', models.limitK('plan'), 32);
    const quota = limit.parentElement;
    let generation = 0;
    const reset = () => { generation++; preview.replaceChildren(); message.textContent = ''; };
    mode.onchange = () => {
      reset(); fields.hidden = ['ideas','review'].includes(mode.value); file.hidden = mode.value !== 'custom';
      optionalFields.hidden=mode.value!=='review';
      prepare.textContent = mode.value==='review'?'预览任务书审查请求':'预览假设生成请求';
      trace.hidden = mode.value==='review' || trace.options.length<2;
      if (trace.hidden) trace.value='';
      if (fields.hidden) ideas.value='';
      ideas.hidden = fields.hidden || ideas.options.length < 2;
      gain.value = mode.value === 'custom' ? '' : '0.05';
    };
    for (const input of [file, gain, trials, minutes, limit, trace]) input.oninput = reset;
    ideas.onchange = () => {
      reset();
      const origin = records.find(r => r.id === ideas.value);
      trace.value = origin?.trace || '';
      if (origin) for (const {input,id} of selectedPapers) input.checked = (origin.paper_ids||[]).includes(id);
    };
    trace.onchange = () => { reset(); ideas.value = ''; };
    const prepare = button('预览假设生成请求', async () => {
      reset();
      const ticket = generation;
      if (!limit.reportValidity()) return;
      const body = {revision, route:cfg.route, packet:ctx.id, mode:mode.value, limit_k:limit.valueAsNumber};
      if (body.mode==='review') body.review_fields=reviewFields.filter(x=>x.box.checked).map(x=>x.key);
      if (trace.value) body.trace = trace.value;
      body.paper_ids = records.find(r=>r.id===ideas.value)?.paper_ids || selectedPapers.filter(p=>p.input.checked).map(p=>p.id);
      if (body.paper_ids.length>3) { message.textContent='一次最多选择三段论文证据。'; return; }
      if (!fields.hidden) {
        for (const x of [gain, trials, minutes]) if (!x.reportValidity()) return;
        if (!gain.valueAsNumber) { gain.focus(); return; }
        if (ideas.value) body.idea_id = ideas.value;
        Object.assign(body, {gain:gain.valueAsNumber, trials:trials.valueAsNumber, minutes:minutes.valueAsNumber});
      }
      prepare.disabled = true;
      try {
        if (!file.hidden) {
          const f = file.files[0];
          if (!f || f.size > 200000) throw Error('请选择不超过 200 KB 的已审阅脚本。');
          body.source = await f.text();
        }
        const draft = await researchAPI(api + '/hypotheses', body);
        if (ticket !== generation) return;
        const [permission, consent] = check('允许向 ' + cfg.name + ' / ' + cfg.model + '（' + new URL(cfg.url).host +
          '）发送上述内容一次，推理与输出最多 ' + body.limit_k + 'k tokens，可能产生费用。');
        const send = button(body.mode==='review'?'生成任务书审查建议':'生成竞争假设', async () => {
          if (!consent.checked || ticket !== generation) return;
          send.disabled = true; consent.disabled = true;
          try {
            await researchAPI(api + '/hypotheses', {...body, share:true, fingerprint:draft.fingerprint});
            if (panel.isConnected) await refresh(ctx.id);
          } catch (e) { message.textContent = e.message; }
          finally { board.forceRefresh(); }
        }, 'primary');
        send.disabled = true;
        consent.onchange = () => send.disabled = !consent.checked;
        preview.append(el('h3', '核对模型指令和即将发送的数据'),
          el('small', draft.skill ? draft.skill.name+' · '+draft.skill.version+' · '+draft.skill.stages.join(' / ') : ''), el('pre', draft.system),
          el('pre', JSON.stringify(JSON.parse(draft.prompt), null, 2)), permission, send);
      } catch (e) { if (ticket === generation) message.textContent = e.message; }
      finally { prepare.disabled = false; }
    }, 'quiet');
    panel.append(el('p', '开放探索可跨领域提出对照。可执行设计仅在可信脚本的数值范围内选择单因素改动。预览会在本机静态检查脚本。'),
      mode, file, trace, ideas, optionalFields, paperChoices, fields, quota, prepare, preview);
    return panel;
  }

  function showPlan(id) {
    results.replaceChildren();
    const ctx = state.context = state.contexts.find(x => x.id === id);
    state.plan = null;
    if (!ctx) { notifyStudioChanged(); return; }

    const links = new Map();
    const metaRow = el('div', '', 'v4-row');
    metaRow.append(el('small', `${ctx.excerpts.length} 个命中片段 · ${ctx.documents.length} 份资料（按问题、复现、数据、评测、结构、参数与输入检索）`));
    if (ctx.commit) metaRow.append(el('span', ctx.github + ' @ ' + ctx.commit.slice(0, 10), 'pill pill-info'));
    results.append(metaRow);

    if (ctx.missing.length) {
      results.append(el('p', '未命中关键词：' + ctx.missing.join('、') + '。请核对是否缺少关键源码或配置文件。', 'v4-warn'));
    }

    for (const d of ctx.excerpts) {
      const card = el('details', '', 'v4-step');
      card.append(el('summary', d.id + ' · ' + d.name + '　L' + d.start + '–' + d.end), el('pre', d.text));
      if (d.source === 'github') {
        const link = el('a', '查看固定版本源码', 'inline-link'); link.prepend(icon('link')); link.target = '_blank'; link.rel = 'noopener noreferrer';
        link.href = 'https://github.com/' + ctx.github + '/blob/' + ctx.commit + '/' + d.name.split('/').map(encodeURIComponent).join('/') + '#L' + d.start;
        card.append(link);
      }
      results.append(card); links.set(d.id, card);
    }

    if (ctx.review_questions?.length) {
      const advice=el('section','','design-summary');
      advice.append(el('h3','依据代码待澄清的条件'),el('small','静态检查只读取命中片段。请核对实际执行路径。'));
      for (const q of ctx.review_questions) {
        advice.append(el('p',q.question),el('p',q.impact),button('查看依据 '+q.source,()=>{
          const source=links.get(q.source);
          if (source) { source.open=true; source.scrollIntoView({block:'center'}); }
        },'quiet'));
      }
      results.append(advice);
    }

    // Show unresolved failed plan calls for this packet with audited secondary-confirmation retry!
    const failedForPacket = state.failedPlans.filter(f => !f.resolved && f.packet === ctx.id);
    for (const f of failedForPacket) {
      const banner = el('div', '', 'retry-banner');
      const bHead = el('div', '', 'retry-banner-head');
      const tok = callTokens(f.usage);
      bHead.append(
        el('strong', `上次计划生成失败 · ${f.model || '主模型'}${tok != null ? ' · 已消耗 ' + tok + ' tokens' : ''}${f.limit_k ? ' · 原额度 ' + f.limit_k + 'k' : ''}`),
        button('查看原因并二次确认重试', () => triggerPlanRetry(f, ctx.id), 'danger'),
      );
      banner.append(bHead, el('div', '失败原因：' + (f.error || '模型或证据校验失败'), 'retry-reason-box'));
      results.append(banner);
    }

    const plans = state.plans.filter(x => x.packet === ctx.id);
    const previous = el('div', '');
    function display(record) {
      state.plan = record; previous.replaceChildren();
      if (!record) { notifyStudioChanged(); return; }
      const pHead = el('div', '', 'v4-row');
      pHead.append(
        el('h3', '三阶段研究计划 · ' + record.model),
        el('span', '已校验引用编号', 'pill pill-ok'),
      );
      if (record.limit_k) pHead.append(el('span', '额度 ' + record.limit_k + 'k', 'pill pill-muted'));
      if (record.is_retry) pHead.append(el('span', '二次确认重试产出', 'pill pill-warn'));
      previous.append(pHead, el('small', '事实、假设与实验结论须严格区分，未执行前不构成性能验证。'));

      for (const [k, name] of Object.entries({ reproduce: '01 复现对照', experiment: '02 改动与验证', verify: '03 冻结复验' })) {
        const s = record.plan[k], card = el('div', '', 'v4-stage-card');
        card.append(el('b', name), el('p', s.action));
        const meta = el('div', '', 'v4-stage-meta');
        const expDiv = el('div', ''); expDiv.append(el('small', '预期观察'), el('span', s.expected));
        const rejDiv = el('div', ''); rejDiv.append(el('small', '否决与停止条件'), el('span', s.reject_if));
        meta.append(expDiv, rejDiv);
        card.append(meta);
        const citeBar = el('div', '', 'cite-bar');
        citeBar.append(el('small', '依据片段：'));
        for (const refId of s.evidence) {
          citeBar.append(button(refId, () => {
            const d = links.get(refId);
            if (d) { d.open = true; d.scrollIntoView({ behavior: 'smooth', block: 'center' }); }
          }, 'cite-chip'));
        }
        card.append(citeBar);
        previous.append(card);
      }

      if (record.plan.gaps.length) {
        const warnBox = el('div', '', 'v4-warn');
        warnBox.append(el('strong', '待核实项：'));
        const ul = el('ul', ''); ul.style.margin = '4px 0 0'; ul.style.paddingLeft = '18px';
        for (const g of record.plan.gaps) ul.append(el('li', g));
        warnBox.append(ul);
        previous.append(warnBox);
      }
      previous.append(button('导出计划与引用 JSON', () => json({ project: item.id, context: ctx, plan: record.plan, hash: record.hash }, 'visionlab-plan')));
      notifyStudioChanged();
    }

    if (plans.length) {
      const picker = select('规划记录');
      plans.forEach((p, i) => picker.add(new Option(p.model + ' · ' + fmtDate(p.created), i)));
      picker.onchange = () => display(plans[+picker.value]);
      results.append(picker);
      display(plans[0]);
    } else {
      notifyStudioChanged();
    }
    results.append(previous);

    if (!ctx.excerpts.length) return;
    const cfg = models.profile('main');
    results.append(hypothesisPanel(ctx, cfg));
    if (!cfg || cfg.missing) {
      results.append(button('配置主模型后生成计划', () => navigate('settings'), 'quiet', 'settings'));
      return;
    }

    const actionBox = el('div', '', 'plan-action-bar');
    const topLine = el('div', '', 'v4-row');
    topLine.append(
      el('small', `主模型：${cfg.name} / ${cfg.model}（${new URL(cfg.url).host}）`),
      button('切换模型', () => navigate('settings'), 'quiet', 'settings'),
    );
    const limitWrap = el('label', '', 'limit-inline');
    const limitIn = el('input', '');
    limitIn.type = 'number'; limitIn.min = 1; limitIn.max = 32; limitIn.step = 1;
    limitIn.value = String(models.limitK('plan'));
    limitIn.setAttribute('aria-label', '计划生成推理与输出合并额度（k tokens）');
    limitWrap.append(el('span', '推理+输出额度'), limitIn, el('span', 'k tokens（荐 ' + models.recommendedLimitK('plan') + 'k）'));
    topLine.append(limitWrap);

    const [permission, consent] = check(
      `允许向 ${cfg.name} / ${cfg.model} 发送本项目问题、验收说明和以上 ${ctx.excerpts.length} 个片段及文件名，最多调用一次，推理与输出共用上述额度。`
    );
    const make = button('生成带引用的计划', async () => {
      if (!consent.checked) return;
      make.disabled = true; error.textContent = '';
      const lk = Math.max(1, Math.min(32, Math.round(Number(limitIn.value) || models.limitK('plan'))));
      try {
        await researchAPI(api + '/plan', { revision, packet: id, route: cfg.route, share: true, limit_k: lk });
        await refresh(id);
        board.forceRefresh();
      } catch (e) {
        fail(e);
        await refresh(id);
        board.forceRefresh();
      } finally { make.disabled = false; }
    }, 'primary');
    make.disabled = true;
    consent.onchange = () => make.disabled = !consent.checked;
    actionBox.append(topLine, permission, make);
    results.append(actionBox);
  }
  contexts.onchange = () => showPlan(contexts.value);

  // =========================================================================
  // TAB 2: 实验执行与实时大屏 (Mac Local / Google Colab T4·A100 / Preserved GCP + Live Telemetry)
  // =========================================================================
  const execWrap = el('div', '', 'exec-box');
  const execTabs = el('div', '', 'exec-subtabs');
  const macPane = el('div', ''), colabPane = el('div', ''), gcpPane = el('div', '');
  const execPanes = [macPane, colabPane, gcpPane];
  let activeExec = 0;

  function switchExec(i) {
    activeExec = i;
    execPanes.forEach((p, j) => {
      p.hidden = i !== j;
      execTabs.children[j].setAttribute('aria-pressed', String(i === j));
    });
  }

  ['Mac 本地轻量执行', 'Google Colab GPU', 'GCP 云端计算（保留）'].forEach((lbl, i) => {
    execTabs.append(button(lbl, () => switchExec(i)));
  });
  execWrap.append(execTabs, macPane, colabPane, gcpPane);
  switchExec(0);

  let localPollTimer = null;

  function verificationPanel(job, enabled) {
    const review = job.review;
    const panel = el('section', '', 'v4-step');
    const reason = el('input', '');
    reason.placeholder = '请说明本次复验决定的理由';
    reason.maxLength = 500;
    reason.setAttribute('aria-label', '复验审批理由');
    const confirm = button('批准本次复验', () => decide('approve'), 'primary');
    const stop = button('驳回并停止', () => decide('reject'), 'negative');
    confirm.disabled = !enabled;
    async function decide(action) {
      if (!reason.value.trim()) { reason.focus(); fail(Error('请填写复验审批理由')); return; }
      confirm.disabled = stop.disabled = true;
      try {
        await researchAPI(api + '/run-local/' + job.id + '/decision', {
          revision, fingerprint:review.fingerprint, action, reason:reason.value.trim()
        });
        error.textContent = '';
        await pollLocalJob();
      } catch (e) {
        fail(e);
        confirm.disabled = !enabled;
        stop.disabled = false;
      }
    }
    panel.append(el('h3', '开发阶段已结束 · 等待封存复验审批'),
      el('p', (review.candidate ? '冻结候选 ' + review.candidate + ' 与基线配对复验' : '没有合格候选，仅复核原始基线') +
        '。审批截止 ' + new Date(job.deadline * 1000).toLocaleString() + '，逾期自动停止。'),
      el('p', '开发集 ' + review.metric + ' · ' + review.scores.map(([name,value]) => name + ' ' + value).join(' / ')),
      el('p', review.samples == null ? '未提交样本清单，无法核验跨运行隔离。' :
        '封存集 ' + review.samples + ' 个样本。批准后即登记为已使用，同一研究跨版本查重。', 'v4-warn'),
      el('small', '请先核对开发集结果。审批编号 ' + review.fingerprint.slice(0,12)),
      reason, row(confirm, stop));
    return panel;
  }

  async function renderExecutionRunners() {
    const pol = executionPolicy.current();

    // --- 2A: Mac Local Lightweight Runner ---
    macPane.replaceChildren();
    const macHead = el('div', '', 'v4-row');
    const macSwLabel = el('label', '', 'switch-label');
    const macSw = el('input', ''); macSw.type = 'checkbox'; macSw.checked = !!pol.allow_local_mac;
    macSwLabel.append(macSw, el('span', pol.allow_local_mac ? 'Mac 本地轻量执行：已开启' : 'Mac 本地轻量执行：硬约束锁定'));
    macSw.onchange = async () => {
      macSw.disabled = true;
      try { await executionPolicy.save({ allow_local_mac: macSw.checked }); }
      catch (e) { fail(e); } finally { macSw.disabled = false; }
    };
    macHead.append(
      macSwLabel,
      el('small', `上限：≤ ${pol.local_mac_max_minutes} 分钟 / ≤ ${pol.local_mac_max_trials} 轮候选`),
      button(state.context ? '按所选资料生成适配器草案' : '下载 adapter.py 模板', async () => {
        try {
          const resp = await fetch('/api/research' + api + '/templates/adapter?revision=' + revision +
            (state.context ? '&packet=' + encodeURIComponent(state.context.id) : ''), { headers: { 'X-VisionLab': token } });
          if (!resp.ok) throw Error('模板下载失败');
          download(await resp.text(), 'text/x-python', 'adapter-' + item.id.slice(0, 12) + '.py');
        } catch (e) { fail(e); }
      }, 'quiet'),
    );
    macPane.append(macHead);

    if (item.governance_mode === 'copilot') {
      macPane.append(el('p','辅助模式不会提交实验。编辑研究并批准模式修订后可运行。','v4-warn'));
      colabPane.replaceChildren(); gcpPane.replaceChildren();
      return;
    }
    if (state.localJob?.status === 'running' && state.localJob.review?.state === 'pending') {
      macPane.append(verificationPanel(state.localJob, pol.allow_local_mac));
    } else if (!pol.allow_local_mac && state.localJob?.status !== 'uncertain') {
      macPane.append(el('p', '当前为默认硬约束状态：禁止在 Mac 上运行实验。打开上方开关即可授权本机运行轻量级验证或自定义适配器脚本。', 'v4-warn'));
    } else {
      const adapterSel = el('select', '');
      if (item.design) {
        adapterSel.append(item.design.wasm_runtime
          ? (item.design.example ? new Option('沙箱 · Digits WebAssembly 预测核','validation/pixel.wat')
             : new Option('沙箱 · 原 .wat 文件路径','__custom__'))
          : item.design.example
          ? new Option('已签发 · Wine 化学数据分类', 'validation/wine.py')
          : item.design.discovery?.builtin
            ? new Option('已签发 · Digits 像素重建', 'validation/restoration.py')
            : new Option('已签发 · 填写同一已审阅脚本的路径', '__custom__'));
        macPane.append(el('p', '单因素对照 · ' + item.design.space.metric + ' · 最多 ' +
          item.design.trials + ' 轮 · ' + item.design.minutes + ' 分钟 · 脚本 ' + item.design.adapter_sha256.slice(0,12)));
      } else {
        adapterSel.append(
          new Option('内置轻量验证案例：validation/digits.py（手写数字分类复现，约 2 秒）', 'validation/digits.py'),
          new Option('自定义已审阅本地适配器路径（.py）', '__custom__'),
        );
      }
      const customPath = el('input', '');
      customPath.placeholder = item.design?.wasm_runtime ? '已批准 .wat 文件的绝对路径' : '填写本机已审阅的 adapter.py 绝对路径';
      customPath.hidden = adapterSel.value !== '__custom__';
      adapterSel.onchange = () => {
        customPath.hidden = adapterSel.value !== '__custom__';
        linkBox.hidden = customPath.hidden || !chosenPlan;
        linkPlan.checked = false;
        macAuth.checked = false; runBtn.disabled = true;
      };
      customPath.oninput = adapterSel.onchange;

      const chosenPlan = state.plan;
      const [linkBox, linkPlan] = check('我已核对适配器对应计划 ' + (chosenPlan?.hash.slice(0, 12) || '') +
        '，记录指纹（不自动执行计划文本）');
      linkBox.hidden = customPath.hidden || !chosenPlan;
      const [macAuthBox, macAuth] = check(item.design?.wasm_runtime ?
        '我已核对并授权本次沙箱预测。模块不接收标签、路径或网络接口，宿主按审批分区评分。' : '我已审阅此脚本并授权本次执行。独立进程仍有本机文件访问权限，请只运行可信脚本。');
      const runStatus = el('p', '', 'muted');
      const runBtn = button('在 Mac 本地运行轻量实验', async () => {
        if (!macAuth.checked) return;
        const target = adapterSel.value === '__custom__' ? customPath.value.trim() : adapterSel.value;
        if (!target) { fail(Error('请填写本地 .py 适配器路径。')); return; }
        runBtn.disabled = true; error.textContent = '';
        try {
          const job = await identifiedRequest(api + '/run-local', {
            revision, adapter: target, authorize_local: true,
            plan_id: linkPlan.checked && !linkBox.hidden ? chosenPlan.id : "",
          }, 'request_id');
          state.localJob = job;
          runStatus.textContent = '已启动本地运行（' + job.adapter + '），正在实时写入大屏…';
          renderExecutionRunners();
          pollLocalJob();
        } catch (e) { fail(e); runBtn.disabled = false; }
      }, 'primary');
      runBtn.disabled = true;
      macAuth.onchange = () => {
        runBtn.disabled = !macAuth.checked;
      };

      if (state.localJob && state.localJob.status !== 'idle') {
        const j = state.localJob;
        runStatus.textContent = j.status === 'running'
          ? `本地运行中：${j.adapter}…`
          : j.review?.state === 'rejected' ? '已驳回复验，保留开发集结果，未放行封存集。'
          : j.status === 'completed'
            ? `最近本地运行已完成：${j.adapter}（已自动导入实时大屏与轮后分析）`
            : `最近本地运行失败：${j.error || '请检查适配器脚本'}`;
      }
      if (state.localJob?.status === 'running') {
        macPane.append(runStatus);
      } else if (state.localJob?.status === 'uncertain') {
        const lost = state.localJob;
        runStatus.textContent = '执行进程心跳中断，已保留回执。请先检查原作业。';
        const [confirmBox, confirmed] = check('已核对原进程停止，保留证据并解除锁定，不重新运行。');
        const release = button('确认中断', async () => {
          if (!confirmed.checked) return;
          try {
            await researchAPI(api + '/run-local/' + lost.id + '/reconcile?revision=' + revision + '&confirmed_stopped=true', {});
            await refresh();
          } catch (e) { fail(e); }
        });
        macPane.append(runStatus, el('small','原时限 ' + new Date(lost.deadline*1000).toLocaleString() + ' 后可核对'), confirmBox, release);
      } else {
        macPane.append(adapterSel, customPath, linkBox, macAuthBox, row(runBtn, runStatus));
      }
      if (state.localJob?.probe) {
        macPane.append(el('p', '本机探针已拦截。请在上方「任务书审查」核对提案或操作记录，修正后重新授权。', 'v4-warn'));
      }
      if (!item.design) macPane.append(el('small', `CLI 命令（需显式加开关）：python -m scripts.run_study --adapter validation/digits.py --project ${item.id} --revision ${revision} --out results --allow-local-mac`));
    }

    // --- 2B: Google Colab GPU Runner (T4 / A100 / CPU) ---
    colabPane.replaceChildren();
    const colabHead = el('div', '', 'v4-row');
    const colSwLabel = el('label', '', 'switch-label');
    const colSw = el('input', ''); colSw.type = 'checkbox'; colSw.checked = !!pol.colab_enabled;
    colSwLabel.append(colSw, el('span', pol.colab_enabled ? 'Google Colab 策略：已开启' : 'Google Colab 策略：硬约束锁定'));
    const gpuPick = el('select', '');
    gpuPick.setAttribute('aria-label', 'Colab 目标 GPU');
    gpuPick.append(new Option('T4 GPU', 'T4'), new Option('A100 GPU', 'A100'), new Option('CPU', 'CPU'));
    gpuPick.value = pol.colab_gpu || 'T4';
    colSw.onchange = async () => {
      colSw.disabled = true;
      try { await executionPolicy.save({ colab_enabled: colSw.checked }); }
      catch (e) { fail(e); } finally { colSw.disabled = false; }
    };
    gpuPick.onchange = async () => {
      try { await executionPolicy.save({ colab_gpu: gpuPick.value }); }
      catch (e) { fail(e); }
    };
    colabHead.append(colSwLabel, gpuPick);
    colabPane.append(colabHead);

    try {
      const colab = await researchAPI(api + '/colab?revision=' + revision);
      if (!colab.enabled) {
        colabPane.append(el('p', colab.note, 'v4-warn'));
      } else {
        colabPane.append(el('p', colab.note, 'muted'));
        if (colab.notebooks?.length) {
          const nbGrid = el('div', '', 'nb-grid');
          for (const nb of colab.notebooks) {
            const card = el('div', '', 'nb-card');
            card.append(
              el('strong', nb.title),
              el('span', nb.accelerator, 'pill pill-info'),
              el('small', nb.summary),
              button('下载 .ipynb', async () => {
                const resp = await fetch('/api/research/notebooks/' + encodeURIComponent(nb.file), { headers: { 'X-VisionLab': token } });
                if (!resp.ok) throw Error('下载失败');
                download(await resp.text(), 'application/x-ipynb+json', nb.file);
              }, 'quiet'),
            );
            nbGrid.append(card);
          }
          colabPane.append(nbGrid);
        }
        const pre = el('pre', colab.cell);
        const copyBtn = button('复制 Colab 执行单元（含 ' + colab.gpu + ' 硬断言）', async () => {
          try {
            await navigator.clipboard.writeText(colab.cell);
            copyBtn.textContent = '已复制到剪贴板';
            setTimeout(() => { copyBtn.textContent = '复制 Colab 执行单元（含 ' + colab.gpu + ' 硬断言）'; }, 2000);
          } catch { fail(Error('浏览器未授予剪贴板权限，请手动选中上方代码复制。')); }
        }, 'primary');
        colabPane.append(pre, copyBtn);
      }
    } catch (e) {
      colabPane.append(el('p', e.message, 'error'));
    }

    // --- 2C: Preserved GCP Entry (Paused by default) ---
    gcpPane.replaceChildren();
    const gcpHead = el('div', '', 'v4-row');
    const gcpSwLabel = el('label', '', 'switch-label');
    const gcpSw = el('input', ''); gcpSw.type = 'checkbox'; gcpSw.checked = !!pol.gcp_enabled;
    gcpSwLabel.append(gcpSw, el('span', pol.gcp_enabled ? 'GCP 云端计算：已解锁' : 'GCP 云端计算：本阶段暂缓（已锁定）'));
    gcpSw.onchange = async () => {
      gcpSw.disabled = true;
      try { await executionPolicy.save({ gcp_enabled: gcpSw.checked }); }
      catch (e) { fail(e); } finally { gcpSw.disabled = false; }
    };
    gcpHead.append(gcpSwLabel, el('span', '保留入口', 'pill pill-warn'));
    gcpPane.append(gcpHead);

    if (!pol.gcp_enabled) {
      gcpPane.append(
        industrialRunner(item, false),
        el('p', 'GCP Compute Engine（T4 / 云端 CPU / v0.3 自主读码闭环）入口已完整保留。当前阶段策略为暂缓云端开发，已默认锁定以防产生意外账单；成熟版阶段打开上方开关即可立即恢复使用。', 'v4-warn')
      );
    } else {
      const sub1 = el('details', '', 'v4-step'); sub1.open = true;
      sub1.append(el('summary', 'GCP 工业视觉作业提交（PaDiM / PatchCore / ZXing）'), industrialRunner(item));
      const sub2 = el('details', '', 'v4-step');
      sub2.append(el('summary', 'GCP v0.3 自主研究闭环（ZXing Data Matrix）'), researchLoop(item));
      gcpPane.append(sub1, sub2);
    }
  }

  async function pollLocalJob() {
    clearTimeout(localPollTimer);
    if (!root.isConnected) return;
    try {
      const st = await researchAPI(api + '/run-local/status?revision=' + revision);
      const prev = state.localJob;
      state.localJob = st;
      const changed = prev?.id !== st.id || prev?.review?.state !== st.review?.state;
      if (st.status === 'running' && changed) renderExecutionRunners();
      if (st.trace_id && st.status === 'running' && (changed || st.review?.state !== 'pending' || !state.trace)) {
        await fetchTrace(st.trace_id);
      }
      if (st.status === 'running') {
        localPollTimer = setTimeout(pollLocalJob, 1200);
      } else {
        renderExecutionRunners();
        if (st.probe) helpers.onProbe?.();
        await refresh(state.context?.id, st.trace_id || undefined);
      }
    } catch (e) { fail(e); if (root.isConnected) localPollTimer = setTimeout(pollLocalJob, 3000); }
  }

  document.addEventListener('policy-changed', () => {
    if (root.isConnected) renderExecutionRunners();
  });

  // Live Telemetry controls
  const traces = select('运行记录'), layout = select('图表排列'), metric = select('比较指标');
  for (const [id, n] of [['auto', '自动布局'], ['one', '单列'], ['two', '双列']]) layout.add(new Option(n, id));
  const charts = el('div', ''), after = el('div', ''), status = el('small', '');
  const input = el('input', ''); input.type = 'file'; input.accept = '.jsonl,.ndjson'; input.hidden = true;
  const loadBtn = button('导入运行日志 (JSONL)', () => input.click(), 'primary');
  const follow = button('跟随日志文件', watch);
  follow.hidden = typeof window.showOpenFilePicker !== 'function';
  const sampleJsonlBtn = button('下载示例 JSONL', async () => {
    try {
      const resp = await fetch('/api/research' + api + '/templates/jsonl?revision=' + revision, { headers: { 'X-VisionLab': token } });
      if (!resp.ok) throw Error('示例生成失败');
      download(await resp.text(), 'application/x-ndjson', `visionlab-sample-${item.id.slice(0, 12)}-v${revision}.jsonl`);
    } catch (e) { fail(e); }
  }, 'quiet');

  let timer, watching = false, version = 0, serial = 0;
  function stop() { watching = false; version++; clearTimeout(timer); follow.textContent = '跟随日志文件'; }

  function draw() {
    const t = state.trace;
    if (!t) {
      metric.hidden = true;
      save.disabled = true;
      return;
    }
    save.disabled = false;
    const label = () => el('p', t.origin + ' · ' + studyEvidence.verification(t) +
      (item.human_override || t.contract.human_override ? ' · 人工覆写，不能认定通过独立复验' : ''), 'v4-warn');
    charts.replaceChildren(label(), telemetry.live(t, layout.value));
    if (t.conclusion) charts.append(el('p', t.conclusion, 'verdict'));
    const keys = telemetry.fields(t.rounds), key = metric.value;
    metric.replaceChildren(...keys.map(k => new Option(k, k)));
    metric.value = keys.includes(key) ? key : t.contract.metric;
    metric.hidden = !keys.length;
    after.replaceChildren(label(), telemetry.review(t, metric.value || t.contract.metric));
    if (!t.contract.simulated) {
      for (const r of t.rounds) {
        for (const g of r.comparison?.violations || []) {
          after.append(el('p', r.variant.key + ' · ' + g.metric + ' · ' +
            (g.seed === 'mean' ? '均值' : '种子 ' + g.seed) + ' 未达标，实测 ' +
            Number(g.actual.toPrecision(6)) + '，要求 ' + [g.lower == null ? '' : '≥ '+g.lower,
              g.upper == null ? '' : '≤ '+g.upper].filter(Boolean).join(' 且 '), 'v4-warn'));
        }
      }
      if (t.outcome && t.contract.manifest && !t.label_check &&
          t.rounds.filter(r => r.phase.startsWith('verify')).every(r => r.evidence?.accuracy_recomputed)) {
        const file = el('input', '');
        file.type = 'file'; file.accept = '.csv'; file.hidden = true;
        const choose = button('选择封存标签表复算', () => file.click());
        file.onchange = async () => {
          const selected = file.files[0];
          if (!selected || state.trace !== t) return;
          choose.disabled = true;
          try {
            if (selected.size > 4000000) throw Error('标签表超过 4 MB');
            const text = new TextDecoder('utf-8', {fatal:true}).decode(await selected.arrayBuffer());
            if (state.trace !== t) return;
            const proof = await researchAPI(api + '/trace/' + t.id + '/labels', {revision, seq:t.seq, text});
            if (state.trace === t) { t.label_check = proof; error.textContent = ''; draw(); }
          } catch (e) { fail(e); }
          finally { choose.disabled = false; file.value = ''; }
        };
        after.append(row(file, choose), el('small',
          '请选择另行保管的 UTF-8 CSV，表头为 id,label。每个封存 ID 对应一个整数标签。仅向工作台发送，保存复算摘要与指纹。'));
      }
    }
    notifyStudioChanged();
  }

  function options(id) {
    traces.replaceChildren(...state.traces.map(r => new Option(r.origin + ' · ' + r.status + ' · ' + r.run.slice(0, 8) + ' · ' + fmtDate(r.created), r.id)));
    traces.hidden = !state.traces.length;
    layout.hidden = !state.traces.length;
    if (id) traces.value = id;
  }

  async function fetchTrace(id) {
    const ticket = ++serial;
    if (state.trace?.id !== id) {
      state.trace = null; charts.replaceChildren(); after.replaceChildren(); save.disabled = true;
      notifyStudioChanged();
    }
    try {
      const data = await researchAPI(api + '/trace/' + id + '?revision=' + revision);
      if (ticket === serial) { state.trace = data; draw(); }
    } catch (e) { fail(e); }
  }

  async function ingest(file, partial, v) {
    if (file.size > 4000000) throw Error('日志超过 4 MB。');
    let text = await file.text();
    if (partial) text = text.slice(0, text.lastIndexOf('\n') + 1);
    if (!text.trim() || v !== version) return;
    const ticket = ++serial, t = await researchAPI(api + '/trace', { revision, text });
    if (v !== version || ticket !== serial) return;
    state.trace = t;
    state.traces = [{ ...t, created: t.updated }, ...state.traces.filter(x => x.id !== t.id)];
    options(t.id); draw(); error.textContent = '';
    status.textContent = t.seq + ' 条事件 · ' + (watching && t.status === '进行中' ? '每 2 秒读取新增记录' : '已保存快照');
    if (t.status !== '进行中') stop();
  }

  async function watch() {
    if (watching) { stop(); status.textContent = '已停止跟随，保留最后快照'; return; }
    try {
      const [handle] = await window.showOpenFilePicker({ multiple: false, types: [{ description: 'VisionLab JSONL', accept: { 'application/json': ['.jsonl', '.ndjson'] } }] });
      const v = ++version; watching = true; follow.textContent = '停止跟随'; let last = -1;
      async function poll() {
        if (!root.isConnected || v !== version) return;
        try { const f = await handle.getFile(); if (f.size !== last) { await ingest(f, true, v); last = f.size; } }
        catch (e) { stop(); fail(e); return; }
        if (watching && v === version) timer = setTimeout(poll, 2000);
      }
      await poll();
    } catch (e) { if (e.name !== 'AbortError') fail(e); }
  }

  input.onchange = async () => { const f = input.files[0]; stop(); try { if (f) await ingest(f, false, version); } catch (e) { fail(e); } finally { input.value = ''; } };
  traces.onchange = () => { stop(); status.textContent = ''; fetchTrace(traces.value); };
  layout.onchange = metric.onchange = draw;

  const schemaDoc = el('details', '', 'v4-step');
  schemaDoc.append(
    el('summary', 'JSONL 日志协议说明与外部接入命令'),
    el('p', '每行为一个 JSON 事件，包含 seq（从 1 递增）、run（32 位 hex）、phase（baseline/trial/verify_base/verify_trial/finish/error）、kind（start/point/result/end）、at（时间戳）；首行须含 contract（与当前项目 ID 和版本匹配）。点击上方「下载示例 JSONL」可获取可直接导入的完整样例。'),
    el('pre', `python -m scripts.run_study --adapter validation/digits.py --project ${item.id} --revision ${revision} --out results --allow-local-mac`),
  );

  const actionsBar = el('div', '', 'v4-row v4-actions');
  actionsBar.append(loadBtn, follow, sampleJsonlBtn);
  live.append(
    execWrap,
    el('h3', '实时遥测大屏（JSONL）'),
    el('small', `项目 ${item.id} · 版本 ${revision} · 支持本地直跑、Colab 导回或文件实时跟随。`),
    input,
    actionsBar,
    row(traces, layout),
    status,
    charts,
    schemaDoc,
  );

  // =========================================================================
  // TAB 3: 轮后分析
  // =========================================================================
  after.append(el('div', '', 'empty-state'));
  after.firstChild.append(el('p', '尚未导入或执行 v0.4 实验运行。在「实验执行与实时大屏」运行轻量实验或导入 JSONL 后，此处将按数据分区隔离展示对比结论。'));
  const save = button('导出运行证据 JSON', () => { if (state.trace) json(state.trace, 'run-' + state.trace.run); });
  save.disabled = true;
  metric.hidden = true;
  review.append(row(metric, save), after);

  // =========================================================================
  // TAB 4: 参考实验 (Linked CSV / Manual Experiments with Verdict Badges)
  // =========================================================================
  function renderLinkedRefs() {
    refsPane.replaceChildren();
    const rHead = el('div', '', 'v4-row');
    rHead.append(
      el('p', '导入外部训练或本地脚本生成的配对 CSV，自动沿用本研究的多指标阈值检验达标与局部退步。', 'muted'),
      button('新建参考实验', () => intake.editExperiment(item.id), 'primary', 'plus'),
    );
    refsPane.append(rHead);
    const listBox = el('div', '');
    if (helpers.renderEntries) {
      helpers.renderEntries(listBox, linkedExperiments, '暂无关联参考实验，点击右上角导入 CSV 或手动记录结果。');
    }
    refsPane.append(listBox);
  }
  renderLinkedRefs();

  // =========================================================================
  // TAB 5: 活动、账本与旧监控
  // =========================================================================
  const board = projectDashboard(item, historyMessages, {
    embedded: true,
    onRetryCall: c => {
      if ((c.skill || '').startsWith('project-plan@')) {
        const pkt = c.packet;
        if (!pkt) { fail(Error('未找到对应证据包，请先在「资料与计划」选择资料版本。')); return; }
        triggerPlanRetry(c, pkt);
      } else if (helpers.onRetryDialogueCall) {
        helpers.onRetryDialogueCall(c);
      }
    },
  });
  activityPane.append(board);
  root.board = board;

  async function refresh(id, preferTraceId) {
    const data = await researchAPI(api + '?revision=' + revision);
    state.contexts = data.context || [];
    state.plans = data.plan || [];
    state.hypotheses = data.hypothesis || [];
    state.papers = data.paper || [];
    savedPapers.replaceChildren();
    for (const p of state.papers) {
      const card=el('details','','v4-step');
      card.append(el('summary',p.title+' · '+p.locator),el('small',p.reference+' · '+p.id.slice(0,12)),el('pre',p.excerpt));
      savedPapers.append(card);
    }
    state.traces = data.trace || [];
    state.failedPlans = data.failed_plans || [];
    state.localJob = data.local_job || null;

    contexts.replaceChildren(...state.contexts.map(c => {
      const label = c.github
        ? `${c.github} (${c.documents.length} 份)`
        : (c.documents.length > 1 ? `本地 ${c.documents.length} 份资料 · ${c.documents[0]?.name} 等` : (c.documents[0]?.name || '本地资料'));
      return new Option(`${label} · ${fmtDate(c.created)}`, c.id);
    }));
    contexts.hidden = !state.contexts.length;
    materials.open = contexts.hidden;
    if (id && state.contexts.some(c => c.id === id)) contexts.value = id;
    showPlan(contexts.value);

    const traceId = preferTraceId || state.trace?.id || state.traces[0]?.id;
    options(traceId);
    if (traceId && (!state.trace || state.trace.id !== traceId || preferTraceId)) {
      await fetchTrace(traceId);
    } else if (!state.traces.length) {
      draw();
    }
    renderExecutionRunners();
    if (state.localJob?.status === 'running') pollLocalJob();
  }

  root.refreshModel = () => showPlan(contexts.value);
  root.refreshBoard = () => board.forceRefresh();
  refresh().catch(fail);
  return root;
}

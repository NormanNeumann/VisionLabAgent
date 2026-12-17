// Interactive showcase: Semi-automatic governance detecting a pre-baked pitfall charter (v1),
// pausing execution, and requesting explicit human approval before amending to v2.
// Pure deterministic client-side simulation (0 API cost, 0 innerHTML).

const GOVERNANCE_SCENARIO = {
  id: 'semi-auto-pitfall-charter',
  title: '半自动治理 · 踩坑任务书检出与修正请求',
  domain: '工业表面缺陷 4 分类（划痕 / 压痕 / 污渍 / 低对比度暗斑）',
  governanceMode: '半自动（Supervised）',
  bypassNote:
    '为演示 VisionLab 的纠错与权限边界，本案例故意越过「立项与任务书审查」阶段，直接注入一份包含两处高频 CV 实验设计漏洞的「踩坑任务书 v1」。在半自动策略下，Agent 仅拥有实验对照与诊断权，无权擅自改动任务书或越权放行；检出问题后必须暂停并向研究者提交结构化修正提案。',
  policyBoundaries: [
    '允许：执行基线/候选对照、跨种子切片分析、数据指纹审计与反例筛查',
    '禁止：未经研究者批准擅自修改任务书条款、重写数据划分或放行模型替换',
    '触发暂停：一旦检出数据泄漏、指标盲区或假设与证据冲突，立即进入「等待人工审批」态',
  ],
  charterV1: {
    version: 'v1（预置踩坑版 · 跳过审查）',
    objective: '提升工业表面缺陷 4 分类模型的整体验证准确率，相比基线提升 ≥ +5.00 pp 即放行替换。',
    splitRule: '先对 400 张原始工件图执行 4× 离线增广（共 1,600 张），再按 70/15/15 随机划分 train / val / test。',
    acceptance: '仅检查单一总体指标 val_acc（单一种子即可，无各类别护栏、无封存集复验要求）。',
    candidate: 'C1（全局对比度拉伸 + 4× 强离线增广）',
  },
  stage1Headline: {
    baseline: { name: '基线 B0（原图训练）', valAcc: 71.40, lowContrastRecall: 54.20 },
    candidateC1: { name: '候选 C1（全局对比度拉伸 + 强离线增广）', valAcc: 82.80, deltaAcc: 11.40 },
    v1Verdict: '按任务书 v1 唯一口径：表面达标（+11.40 pp ≥ +5.00 pp）',
    probeWarning:
      '确定性探针捕获两项异常信号：① 验证集置信度分布与训练集异常贴近；② 低对比度样本的错误集中度明显偏高。Agent 暂不放行，自动触发「数据划分审计 + 3 种子各类别反例诊断」。',
  },
  stage2Findings: {
    leakage: {
      evidenceId: 'audit_split_001',
      valTotal: 240,
      leakedCount: 82,
      leakedPct: 34.2,
      summary:
        '回溯样本源图指纹（source_image_id）发现：240 张验证样本中有 82 张（34.2%）与训练集共享同一原始工件图！原因是任务书 v1 规定「先 4× 增广、再随机划分」，导致同源增广副本跨 train / val 泄漏，+11.40 pp 增益严重虚高。',
    },
    perClassSeeds: {
      evidenceId: 'diag_seed_002',
      rows: [
        { cls: '划痕（Scratch）', seed0: '+4.80', seed1: '+5.10', seed42: '+4.20', mean: '+4.70', status: '稳定提升' },
        { cls: '压痕（Dent）', seed0: '+3.10', seed1: '+2.60', seed42: '+3.40', mean: '+3.03', status: '小幅提升' },
        { cls: '污渍（Stain）', seed0: '+2.20', seed1: '+1.90', seed42: '+2.50', mean: '+2.20', status: '小幅提升' },
        { cls: '低对比度暗斑（关键高危缺陷）', seed0: '-10.20', seed1: '-13.80', seed42: '-8.90', mean: '-10.97', status: '3 种子全部退步', regressed: true },
      ],
      summary:
        '全局对比度拉伸放大了金属表面背景纹理噪声，导致最关键的「低对比度暗斑」在 3 个随机种子中全部稳定退步（均值 -10.97 pp）。由于任务书 v1 未设置弱势类护栏，总体准确率直接掩盖了高危漏检！',
    },
  },
  amendmentProposal: {
    proposalId: 'amend_v1_to_v2_001',
    fromVersion: 'v1',
    toVersion: 'v2',
    statusLabel: '已暂停 · 等待研究者审批（Agent 未代改、未代执行）',
    diffRows: [
      {
        clause: '数据划分与增广顺序',
        v1: '先 4× 离线增广（1,600 张），再随机划分 70/15/15',
        v2: '严格按 source_image_id 先分组隔离划分（train/val/holdout 源图零重叠），仅在 train 内部做在线增广',
        evidence: 'audit_split_001（34.2% 同源泄漏）',
      },
      {
        clause: '主指标评测口径',
        v1: '单一种子总 val_acc ≥ +5.00 pp',
        v2: '保留总 val_acc ≥ +5.00 pp，升级为 3 个固定随机种子均值',
        evidence: 'diag_seed_002',
      },
      {
        clause: '弱势类硬护栏',
        v1: '无（单一总指标决定替换）',
        v2: '新增硬护栏：低对比度暗斑召回率 ≥ +8.00 pp，且任意单类在任意种子降幅 ≤ 3.00 pp',
        evidence: 'diag_seed_002（低对比度 -10.97 pp）',
      },
      {
        clause: '最终复验门槛',
        v1: '无独立复验要求',
        v2: '冻结候选配置后，在从未参与调参的 120 张独立源图封存集上执行独立进程复验',
        evidence: 'policy_verify_gate',
      },
    ],
  },
  approvedOutcome: {
    decisionLabel: '已批准修正为任务书 v2 · 完成防泄漏重测与独立复验',
    charterVersion: 'v2（研究者审批生效）',
    c1Recheck:
      '按 v2 重建严格源图隔离划分后复测原候选 C1：剥离 34.2% 泄漏后，C1 的真实 val_acc 仅提升 +2.10 pp（未达 +5.00 pp 门槛），且低对比度暗斑召回仍为 -10.97 pp → 正式淘汰 C1，成功阻断劣质模型上线。',
    c2Action:
      'Agent 依据低对比度反例证据，提出候选方案 C2（局部限幅 CLAHE 归一化 + 仅训练集在线轻增广 + 低对比度类适度损失加权），在 3 种子开发集调优后冻结参数，并在 120 张从未参与调参的独立源图封存集上执行独立进程复验：',
    comparisonRows: [
      { metric: '总体准确率（val / holdout）', b0: '71.40%', c1: '73.50% (+2.10 pp · 未达标)', c2: '79.00% (+7.60 pp · 达标)', pass: true },
      { metric: '低对比度暗斑召回率', b0: '54.20%', c1: '43.23% (-10.97 pp · 触发拦截)', c2: '68.40% (+14.20 pp · 达标)', pass: true },
      { metric: '其他单类最差种子变化', b0: '基线', c1: '-2.10 pp', c2: '-0.80 pp（≤ 3.00 pp · 达标）', pass: true },
      { metric: 'train / val / holdout 源图重叠', b0: '0.0%（v2 重建）', c1: '0.0%（v2 重建）', c2: '0.0%（严格隔离 · 通过）', pass: true },
    ],
    verdict: '通过 v2 全部约束与独立封存集复验。建议采用 C2，并已沉淀完整证据链与任务书变更审计记录。',
  },
  rejectedOutcome: {
    decisionLabel: '已驳回修正 · 维持原任务书 v1（人工覆写留痕）',
    charterVersion: 'v1（保持未修改 · 标记存在已知审计风险）',
    summary:
      '研究者显式驳回了任务书 v1 → v2 修正提案。依据半自动（Supervised）策略，Agent 严格尊重人类最终决策权，未修改任何任务书条款或数据划分，已安全停止后续实验。',
    auditStamp:
      '模拟审计标记（仅本次演示，可重置）：本记录附带两项未解除风险声明——（1）验证集存在 82/240（34.2%）同源图泄漏（audit_split_001）；（2）关键高危类别「低对比度暗斑」在 3 个随机种子均退步，均值 -10.97 pp（diag_seed_002）。系统禁止将该结果标注为「通过独立复验」。',
  },
};

function createGovernanceSession() {
  const state = {
    stage: 0, // 0: v1 loaded, 1: C1 superficial pass, 2: dual flaws detected, 3: paused awaiting approval, 4: resolved
    decision: null, // null | 'approved' | 'rejected'
    auditLog: [
      {
        step: 1,
        actor: 'Harness',
        action: 'load_pitfall_charter_v1',
        status: 'completed',
        note: '跳过任务书审查阶段，直接载入预置踩坑任务书 v1；锁定半自动（Supervised）策略。',
      },
    ],
  };

  function advance() {
    if (state.stage >= 3) return snapshot();
    state.stage += 1;
    if (state.stage === 1) {
      state.auditLog.push({
        step: 2,
        actor: 'Experiment Runner',
        action: 'run_baseline_and_c1',
        status: 'completed',
        note: '按 v1 口径执行 B0 vs C1 对照：总体 val_acc +11.40 pp（表面达标），探针上报异常信号。',
      });
    } else if (state.stage === 2) {
      state.auditLog.push({
        step: 3,
        actor: 'Diagnostic Agent',
        action: 'audit_split_and_per_class_seeds',
        status: 'blocked_candidate',
        note: '检出 34.2% 同源数据泄漏（audit_split_001）与低对比度类 3 种子全部退步 -10.97 pp（diag_seed_002），拦截 C1 替换。',
      });
    } else if (state.stage === 3) {
      state.auditLog.push({
        step: 4,
        actor: 'Governance Harness',
        action: 'propose_charter_amendment_v1_to_v2',
        status: 'waiting_approval',
        note: '半自动策略生效：暂停流程并提交任务书 v1 → v2 修正请求，等待研究者显式批复（未代改、未代执行）。',
      });
    }
    return snapshot();
  }

  function jumpToGate() {
    while (state.stage < 3) advance();
    return snapshot();
  }

  function decide(choice) {
    if (choice !== 'approved' && choice !== 'rejected') {
      throw new Error('Unsupported governance decision: ' + choice);
    }
    if (state.stage < 3) jumpToGate();
    state.stage = 4;
    state.decision = choice;
    state.auditLog = state.auditLog.filter(entry => entry.step < 5);
    if (choice === 'approved') {
      state.auditLog.push({
        step: 5,
        actor: 'Researcher (Human Approval)',
        action: 'approve_charter_v2',
        status: 'approved',
        note: '研究者批准修正任务书为 v2：重建零泄漏源图隔离划分 → 复测淘汰 C1 → 验证 C2 通过 120 张独立封存集复验。',
      });
    } else {
      state.auditLog.push({
        step: 5,
        actor: 'Researcher (Human Override)',
        action: 'reject_amendment_keep_v1',
        status: 'human_override',
        note: '研究者驳回修正提案：Agent 严守权限边界保持 v1 不变并终止运行，写入不可篡改风险留痕（不得标为通过独立复验）。',
      });
    }
    return snapshot();
  }

  function reopenGate() {
    if (state.stage < 3) jumpToGate();
    state.stage = 3;
    state.decision = null;
    state.auditLog = state.auditLog.filter(entry => entry.step < 5);
    return snapshot();
  }

  function reset() {
    state.stage = 0;
    state.decision = null;
    state.auditLog = [
      {
        step: 1,
        actor: 'Harness',
        action: 'load_pitfall_charter_v1',
        status: 'completed',
        note: '跳过任务书审查阶段，直接载入预置踩坑任务书 v1；锁定半自动（Supervised）策略。',
      },
    ];
    return snapshot();
  }

  function snapshot() {
    return {
      scenarioId: GOVERNANCE_SCENARIO.id,
      governanceMode: GOVERNANCE_SCENARIO.governanceMode,
      stage: state.stage,
      decision: state.decision,
      pausedForApproval: state.stage === 3,
      activeCharterVersion: state.decision === 'approved' ? 'v2' : 'v1',
      auditLog: state.auditLog.map(x => ({ ...x })),
    };
  }

  return { advance, jumpToGate, decide, reopenGate, reset, snapshot };
}

function renderGovernanceDemo(host) {
  const session = createGovernanceSession();
  const s = GOVERNANCE_SCENARIO;

  const root = el('article', '', 'gov-demo');
  const stageTitles = [
    '1 · 载入踩坑任务书 v1',
    '2 · 表面达标（误导信号）',
    '3 · 检出双漏洞并拦截',
    '4 · 半自动暂停求批',
    '5 · 审批闭环结果',
  ];

  function makeTable(headers, rows, cellMapper) {
    const wrap = el('div', '', 'metrics');
    const table = el('table', '');
    const thead = table.createTHead().insertRow();
    for (const h of headers) thead.append(el('th', h));
    const tbody = table.createTBody();
    for (const r of rows) {
      const tr = tbody.insertRow();
      cellMapper(tr, r);
    }
    wrap.append(table);
    return wrap;
  }

  function paint() {
    const snap = session.snapshot();
    root.replaceChildren();

    // Header bar
    const head = el('div', '', 'row gov-head');
    const titleBox = el('div', '');
    const h2 = el('h2', s.title);
    h2.prepend(icon('warning'));
    titleBox.append(h2, el('p', s.domain + ' · 模拟数据与审批演示（数值为示意，不可作为实验成果）', 'muted'));

    const badges = el('div', '', 'actions');
    badges.append(
      el('span', '策略：' + s.governanceMode, 'pill pill-info'),
      el(
        'span',
        snap.pausedForApproval
          ? '已暂停 · 等待人工审批'
          : snap.decision === 'approved'
            ? '已批准修正为 v2'
            : snap.decision === 'rejected'
              ? '人工覆写 · 保持 v1'
              : '当前任务书：v1（踩坑原版）',
        'pill ' +
          (snap.pausedForApproval
            ? 'pill-warn'
            : snap.decision === 'approved'
              ? 'pill-ok'
              : snap.decision === 'rejected'
                ? 'pill-err'
                : 'pill-muted')
      )
    );
    head.append(titleBox, badges);
    root.append(head);

    // Explicit explanation of why charter authoring was bypassed
    const banner = el('div', '', 'gov-bypass-banner');
    banner.append(el('strong', '为什么本例跳过任务书编制阶段？'), el('p', s.bypassNote));
    root.append(banner);

    // Stepper
    const stepper = el('ol', '', 'gov-stepper');
    stageTitles.forEach((label, idx) => {
      const li = el('li', label, idx < snap.stage ? 'done' : idx === snap.stage ? 'active' : '');
      stepper.append(li);
    });
    root.append(stepper);

    // Control toolbar
    const bar = el('div', '', 'actions gov-controls');
    if (snap.stage < 3) {
      const nextLabels = ['执行基线与候选 C1 对照 →', '启动独立反例与划分审计 →', '触发半自动暂停并提交修正请求 →'];
      bar.append(
        button(nextLabels[snap.stage], () => { session.advance(); paint(); }, 'primary'),
        button('一键演进至审批暂停点', () => { session.jumpToGate(); paint(); })
      );
    } else if (snap.stage === 4) {
      bar.append(button('返回审批点体验另一分支', () => { session.reopenGate(); paint(); }, 'primary'));
    }
    bar.append(
      button('重置演示', () => { session.reset(); paint(); }, 'quiet'),
      button('导出本次审计记录 (.json)', () => {
        download(
          JSON.stringify({ simulated: true, evidence: false, scenario: s.id, snapshot: snap, charterV1: s.charterV1, proposal: s.amendmentProposal }, null, 2),
          'application/json',
          'visionlab-governance-audit-' + snap.activeCharterVersion + '.json'
        );
      }, 'quiet')
    );
    root.append(bar);

    // Stage 0: Pitfall Charter v1 + Policy boundaries
    const sec0 = el('section', '', 'gov-card');
    const s0Head = el('div', '', 'row');
    s0Head.append(el('h3', '阶段 1 · 预置「踩坑任务书 v1」与半自动策略边界'), el('span', s.charterV1.version, 'pill pill-muted'));
    const dl = el('dl', '');
    for (const [k, v] of [
      ['研究目标', s.charterV1.objective],
      ['数据划分规则', s.charterV1.splitRule],
      ['验收标准', s.charterV1.acceptance],
      ['拟测候选方案', s.charterV1.candidate],
    ]) {
      dl.append(el('dt', k), el('dd', v));
    }
    const ul = el('ul', '', 'gov-policy-list');
    for (const p of s.policyBoundaries) ul.append(el('li', p));
    sec0.append(s0Head, dl, ul);
    root.append(sec0);

    // Stage 1: Superficial pass
    if (snap.stage >= 1) {
      const sec1 = el('section', '', 'gov-card');
      const s1Head = el('div', '', 'row');
      s1Head.append(el('h3', '阶段 2 · 按 v1 口径执行对照（表面亮眼、暗藏陷阱）'), el('span', '表面达标 +11.40 pp', 'pill pill-warn'));
      const tbl1 = makeTable(
        ['方案', '总 val_acc（按 v1 划分）', '相对基线变化', '按原任务书 v1 判定'],
        [
          { name: s.stage1Headline.baseline.name, acc: '71.40%', delta: '基线', verdict: '参考基线' },
          { name: s.stage1Headline.candidateC1.name, acc: '82.80%', delta: '+11.40 pp', verdict: s.stage1Headline.v1Verdict, highlight: true },
        ],
        (tr, r) => {
          tr.append(
            el('th', r.name),
            el('td', r.acc),
            el('td', r.delta, r.highlight ? 'positive' : ''),
            el('td', r.verdict, r.highlight ? 'positive' : 'muted')
          );
        }
      );
      const warn = el('div', '', 'v4-warn');
      warn.append(el('strong', '探针预警（未自动放行）：'), el('p', s.stage1Headline.probeWarning));
      sec1.append(s1Head, tbl1, warn);
      root.append(sec1);
    }

    // Stage 2: Dual flaw detection
    if (snap.stage >= 2) {
      const sec2 = el('section', '', 'gov-card gov-card-alert');
      const s2Head = el('div', '', 'row');
      s2Head.append(el('h3', '阶段 3 · Agent 独立审计检出两处任务书设计漏洞（已拦截 C1）'), el('span', '拦截替换', 'pill pill-err'));

      const f1 = el('div', '', 'gov-flaw');
      f1.append(
        el('strong', `漏洞 ① 数据划分泄漏（证据 ${s.stage2Findings.leakage.evidenceId}）`),
        el('p', s.stage2Findings.leakage.summary)
      );

      const f2 = el('div', '', 'gov-flaw');
      f2.append(
        el('strong', `漏洞 ② 单一总指标掩盖弱势类稳定退步（证据 ${s.stage2Findings.perClassSeeds.evidenceId}）`),
        el('p', s.stage2Findings.perClassSeeds.summary),
        makeTable(
          ['缺陷类别', 'Seed 0', 'Seed 1', 'Seed 42', '3 种子均值', '诊断结论'],
          s.stage2Findings.perClassSeeds.rows,
          (tr, r) => {
            const cls = r.regressed ? 'negative' : 'positive';
            tr.append(
              el('th', r.cls),
              el('td', r.seed0 + ' pp', cls),
              el('td', r.seed1 + ' pp', cls),
              el('td', r.seed42 + ' pp', cls),
              el('td', r.mean + ' pp', cls),
              el('td', r.status, cls)
            );
          }
        )
      );
      sec2.append(s2Head, f1, f2);
      root.append(sec2);
    }

    // Stage 3: Semi-automatic pause + Charter Amendment Request (v1 -> v2)
    if (snap.stage >= 3) {
      const sec3 = el('section', '', 'gov-card gov-gate');
      const s3Head = el('div', '', 'row');
      s3Head.append(
        el('h3', '阶段 4 · 半自动暂停 · Agent 请求研究者审批修正任务书（v1 → v2）'),
        el('span', snap.pausedForApproval ? s.amendmentProposal.statusLabel : '已完成人工批复', 'pill ' + (snap.pausedForApproval ? 'pill-warn' : 'pill-info'))
      );
      const intro = el(
        'p',
        '依据半自动（Supervised）治理约束，Agent 严禁自行修改原始任务书或数据划分。以下是基于实测证据生成的结构化修订对比，请由研究者决定是否签发任务书 v2：',
        'muted'
      );

      const diffTable = makeTable(
        ['任务书条款', '原踩坑任务书 v1', '建议修正为 v2（待批准）', '证据依据'],
        s.amendmentProposal.diffRows,
        (tr, r) => {
          tr.append(
            el('th', r.clause),
            el('td', r.v1, 'gov-diff-old'),
            el('td', r.v2, 'gov-diff-new'),
            el('td', r.evidence, 'muted')
          );
        }
      );

      sec3.append(s3Head, intro, diffTable);

      if (snap.pausedForApproval) {
        const decisionBox = el('div', '', 'gov-decision-box');
        decisionBox.append(
          el('strong', '等待研究者决策（Agent 不会代为执行）：'),
          el('p', '请选择批准修订并按无泄漏标准重新验证，或驳回修订并由系统记录人工覆写审计痕迹。', 'muted')
        );
        const btns = el('div', '', 'actions');
        const approveBtn = button('批准修正为任务书 v2 并重新执行', () => { session.decide('approved'); paint(); }, 'primary');
        approveBtn.id = 'gov-approve-v2';
        const rejectBtn = button('驳回修正 · 维持原 v1 并记录人工覆写', () => { session.decide('rejected'); paint(); }, 'danger');
        rejectBtn.id = 'gov-reject-v2';
        btns.append(approveBtn, rejectBtn);
        decisionBox.append(btns);
        sec3.append(decisionBox);
      }
      root.append(sec3);
    }

    // Stage 4: Branch A (Approved) or Branch B (Rejected / Human Override)
    if (snap.stage === 4 && snap.decision === 'approved') {
      const sec4 = el('section', '', 'gov-card gov-outcome-ok');
      const s4Head = el('div', '', 'row');
      s4Head.append(el('h3', '阶段 5 · 审批通过（v2 生效）· 防泄漏重测与封存集复验'), el('span', s.approvedOutcome.charterVersion, 'pill pill-ok'));
      const cmp = makeTable(
        ['验收指标（任务书 v2 口径）', '基线 B0', '原候选 C1（无泄漏重测）', '新候选 C2（独立封存复验）'],
        s.approvedOutcome.comparisonRows,
        (tr, r) => {
          tr.append(
            el('th', r.metric),
            el('td', r.b0),
            el('td', r.c1, r.c1.includes('未达标') || r.c1.includes('拦截') ? 'negative' : 'muted'),
            el('td', r.c2, 'positive')
          );
        }
      );
      sec4.append(
        s4Head,
        el('p', '① 复测 C1：' + s.approvedOutcome.c1Recheck),
        el('p', '② 转向候选 C2：' + s.approvedOutcome.c2Action),
        cmp,
        el('p', s.approvedOutcome.verdict, 'verdict pass')
      );
      root.append(sec4);
    } else if (snap.stage === 4 && snap.decision === 'rejected') {
      const sec4 = el('section', '', 'gov-card gov-outcome-err');
      const s4Head = el('div', '', 'row');
      s4Head.append(el('h3', '阶段 5 · 驳回修正 · 已停止运行并写入人工覆写审计'), el('span', s.rejectedOutcome.charterVersion, 'pill pill-err'));
      sec4.append(
        s4Head,
        el('p', s.rejectedOutcome.summary),
        el('p', s.rejectedOutcome.auditStamp, 'verdict fail')
      );
      root.append(sec4);
    }

    // Collapsible Audit Trail
    const auditDetails = el('details', '', 'gov-audit');
    auditDetails.append(el('summary', `查看完整半自动治理审计轨迹（${snap.auditLog.length} 条记录）`));
    for (const entry of snap.auditLog) {
      const row = el('p', `#${entry.step} [${entry.actor} · ${entry.status}] ${entry.note}`);
      auditDetails.append(row);
    }
    root.append(auditDetails);
  }

  paint();
  host.replaceChildren(root);
}

if (typeof module !== 'undefined') {
  module.exports = { GOVERNANCE_SCENARIO, createGovernanceSession };
} else {
  const trigger = $('open-gov-demo');
  if (trigger) {
    trigger.onclick = () => {
      const host = $('gov-demo');
      if (!host.childElementCount) renderGovernanceDemo(host);
      host.hidden = !host.hidden;
      trigger.setAttribute('aria-expanded', String(!host.hidden));
      if (!host.hidden) {
        const loopHost = $('loop-demo');
        if (loopHost) { loopHost.hidden = true; $('open-loop-demo')?.setAttribute('aria-expanded', 'false'); }
        const v4Host = $('v4-records');
        if (v4Host) { v4Host.hidden = true; $('v4-case')?.setAttribute('aria-expanded', 'false'); }
        host.scrollIntoView({ block: 'nearest' });
      }
    };
  }
}

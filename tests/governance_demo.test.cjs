const test = require('node:test');
const assert = require('node:assert/strict');
const { GOVERNANCE_SCENARIO, createGovernanceSession } = require('../web/assets/governance_demo.js');

test('governance scenario encodes pitfall charter v1 bypass and dual CV flaws', () => {
  assert.equal(GOVERNANCE_SCENARIO.governanceMode, '半自动（Supervised）');
  assert.equal(GOVERNANCE_SCENARIO.stage2Findings.leakage.leakedCount, 82);
  assert.equal(GOVERNANCE_SCENARIO.stage2Findings.leakage.valTotal, 240);
  const regressed = GOVERNANCE_SCENARIO.stage2Findings.perClassSeeds.rows.filter(r => r.regressed);
  assert.equal(regressed.length, 1);
  assert.equal(regressed[0].mean, '-10.97');
  assert.equal(GOVERNANCE_SCENARIO.amendmentProposal.diffRows.length, 4);
});

test('semi-automatic session pauses at approval gate and never mutates charter without human decision', () => {
  const s = createGovernanceSession();
  assert.equal(s.snapshot().stage, 0);
  assert.equal(s.snapshot().activeCharterVersion, 'v1');
  assert.equal(s.snapshot().pausedForApproval, false);

  s.advance(); // stage 1: superficial pass
  assert.equal(s.snapshot().stage, 1);
  assert.equal(s.snapshot().activeCharterVersion, 'v1');

  s.advance(); // stage 2: dual flaws detected
  assert.equal(s.snapshot().stage, 2);
  assert.equal(s.snapshot().activeCharterVersion, 'v1');

  s.advance(); // stage 3: paused awaiting human approval
  let snap = s.snapshot();
  assert.equal(snap.stage, 3);
  assert.equal(snap.pausedForApproval, true);
  assert.equal(snap.activeCharterVersion, 'v1');

  // Calling advance() while paused must NOT bypass human approval
  snap = s.advance();
  assert.equal(snap.stage, 3);
  assert.equal(snap.pausedForApproval, true);
  assert.equal(snap.activeCharterVersion, 'v1');
});

test('approving amendment upgrades charter to v2 and rejecting preserves v1 with human-override audit', () => {
  const s = createGovernanceSession();
  s.jumpToGate();
  assert.equal(s.snapshot().pausedForApproval, true);

  const approved = s.decide('approved');
  assert.equal(approved.stage, 4);
  assert.equal(approved.decision, 'approved');
  assert.equal(approved.activeCharterVersion, 'v2');
  assert.equal(approved.auditLog.at(-1).status, 'approved');

  // Reopen gate and test human override rejection branch
  const reopened = s.reopenGate();
  assert.equal(reopened.stage, 3);
  assert.equal(reopened.pausedForApproval, true);
  assert.equal(reopened.activeCharterVersion, 'v1');

  const rejected = s.decide('rejected');
  assert.equal(rejected.stage, 4);
  assert.equal(rejected.decision, 'rejected');
  assert.equal(rejected.activeCharterVersion, 'v1');
  assert.equal(rejected.auditLog.at(-1).status, 'human_override');

  // Reset returns cleanly to stage 0
  const resetSnap = s.reset();
  assert.equal(resetSnap.stage, 0);
  assert.equal(resetSnap.decision, null);
  assert.equal(resetSnap.auditLog.length, 1);
});

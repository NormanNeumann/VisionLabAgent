// AffectUI-inspired Agent trace waterfall computation + 8-ray shimmering Thinking Loader.
// Pure zero-dependency DOM & deterministic logic (strict CSP, zero innerHTML).

function _extractTokens(usage) {
  if (!usage) return null;
  if (typeof usage.total_tokens === 'number') return usage.total_tokens;
  if (typeof usage.totalTokenCount === 'number') return usage.totalTokenCount;
  const inp = usage.input_tokens ?? usage.prompt_tokens ?? usage.promptTokenCount;
  const out = usage.output_tokens ?? usage.completion_tokens ?? usage.candidatesTokenCount;
  if (inp != null || out != null || usage.thoughtsTokenCount != null) {
    return (inp || 0) + (out || 0) + (usage.thoughtsTokenCount || 0);
  }
  return null;
}

function buildWaterfallSummary(calls, maxRows = 12) {
  if (!Array.isArray(calls) || !calls.length) return null;
  // Take up to maxRows most recent calls, then display chronologically left -> right
  const recent = [...calls]
    .sort((a, b) => (b.started || 0) - (a.started || 0))
    .slice(0, maxRows)
    .reverse();

  let totalDurationMs = 0;
  let totalTokens = 0;
  let maxDuration = 0;
  let slowestIndex = -1;

  const items = recent.map((c, idx) => {
    const durationMs = typeof c.duration === 'number' && c.duration > 0 ? c.duration : 0;
    const tokens = _extractTokens(c.usage) || 0;
    totalDurationMs += durationMs;
    totalTokens += tokens;
    if (durationMs > maxDuration) {
      maxDuration = durationMs;
      slowestIndex = idx;
    }
    return {
      id: c.id || String(idx),
      role: c.role || 'main',
      model: c.model || '—',
      status: c.status || '完成',
      durationMs,
      tokens,
      isRetry: Boolean(c.is_retry || c.excluded_from_quota),
      isError: c.status === '失败',
      isLive: c.status === '调用中' || c.status === '待核对',
    };
  });

  const hasTiming = totalDurationMs > 0;
  const tokenTotal = items.reduce((s, r) => s + r.tokens, 0);
  let cursor = 0;

  const rows = items.map((item, idx) => {
    let offsetPct = 0;
    let widthPct = 14;
    if (hasTiming) {
      offsetPct = (cursor / totalDurationMs) * 100;
      const rawWidth = item.durationMs > 0 ? (item.durationMs / totalDurationMs) * 100 : 4;
      widthPct = Math.max(4, Math.min(100 - offsetPct, rawWidth));
      cursor += item.durationMs;
    } else if (tokenTotal > 0) {
      offsetPct = 0;
      widthPct = Math.max(6, Math.min(100, (item.tokens / tokenTotal) * 100));
    }
    return {
      ...item,
      offsetPct: Number(offsetPct.toFixed(2)),
      widthPct: Number(widthPct.toFixed(2)),
      isSlowest: hasTiming && items.length > 1 && idx === slowestIndex,
    };
  });

  return {
    count: calls.length,
    shown: rows.length,
    totalDurationMs,
    totalTokens,
    hasTiming,
    slowestIndex: hasTiming && items.length > 1 ? slowestIndex : -1,
    rows,
  };
}

function createThinkingLoader(phases = ['读取勾选上下文与任务书约束…', '主 Agent 评估委派路径与额度…', '等待模型返回结构化分析…']) {
  const wrap = el('div', '', 'thinking-pill');
  wrap.setAttribute('role', 'status');
  wrap.setAttribute('aria-live', 'polite');

  const svgNS = 'http://www.w3.org/2000/svg';
  const spinner = document.createElementNS(svgNS, 'svg');
  spinner.setAttribute('viewBox', '0 0 24 24');
  spinner.setAttribute('class', 'thinking-rays');
  spinner.setAttribute('aria-hidden', 'true');
  for (let i = 0; i < 8; i++) {
    const angle = (i * 45 * Math.PI) / 180;
    const x1 = 12 + Math.cos(angle) * 5.2;
    const y1 = 12 + Math.sin(angle) * 5.2;
    const x2 = 12 + Math.cos(angle) * 9.6;
    const y2 = 12 + Math.sin(angle) * 9.6;
    const line = document.createElementNS(svgNS, 'line');
    line.setAttribute('x1', x1.toFixed(2));
    line.setAttribute('y1', y1.toFixed(2));
    line.setAttribute('x2', x2.toFixed(2));
    line.setAttribute('y2', y2.toFixed(2));
    line.setAttribute('stroke', 'currentColor');
    line.setAttribute('stroke-width', '2.1');
    line.setAttribute('stroke-linecap', 'round');
    line.setAttribute('opacity', (0.22 + (i / 7) * 0.78).toFixed(2));
    spinner.append(line);
  }

  let phaseIndex = 0;
  const label = el('span', phases[0] || '处理中…', 'thinking-shimmer');
  const timer = el('span', '0.0s', 'thinking-timer');
  wrap.append(spinner, label, timer);

  const startedAt = performance.now();
  const clockId = setInterval(() => {
    const sec = (performance.now() - startedAt) / 1000;
    timer.textContent = sec.toFixed(1) + 's';
  }, 150);
  const phaseId = phases.length > 1
    ? setInterval(() => {
        phaseIndex = (phaseIndex + 1) % phases.length;
        label.textContent = phases[phaseIndex];
      }, 2200)
    : null;

  return {
    node: wrap,
    stop() {
      clearInterval(clockId);
      if (phaseId) clearInterval(phaseId);
      wrap.remove();
    },
  };
}

if (typeof module !== 'undefined') {
  module.exports = { buildWaterfallSummary };
}

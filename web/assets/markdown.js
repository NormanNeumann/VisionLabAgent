// Zero-dependency, XSS-safe DOM Markdown renderer, shared formatters, execution policy store, and audited retry modal.

function fmtDate(msOrSec) {
  if (!msOrSec) return '—';
  const ms = msOrSec < 1e12 ? msOrSec * 1000 : msOrSec;
  const d = new Date(ms);
  if (Number.isNaN(d.getTime())) return '—';
  const p = n => String(n).padStart(2, '0');
  return `${d.getFullYear()}/${p(d.getMonth() + 1)}/${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}:${p(d.getSeconds())}`;
}

function fmtNum(v, decimals = 4) {
  if (v == null || !Number.isFinite(Number(v))) return '—';
  const n = Number(v);
  if (Math.abs(n) >= 1000 || Number.isInteger(n)) return String(n);
  return String(Number(n.toFixed(decimals)));
}

function fmtKTokens(tokens) {
  if (tokens == null || !Number.isFinite(Number(tokens))) return '—';
  const n = Number(tokens);
  return `${(n / 1000).toFixed(2)} k (${n.toLocaleString()})`;
}

function renderInlineMarkdown(text) {
  const frag = document.createDocumentFragment();
  const re = /(\*\*[^*\n]+\*\*|`[^`\n]+`|\*[^*\n]+\*)/g;
  let last = 0, m;
  while ((m = re.exec(text)) !== null) {
    if (m.index > last) frag.append(document.createTextNode(text.slice(last, m.index)));
    const tok = m[0];
    if (tok.startsWith('**') && tok.endsWith('**')) {
      const b = document.createElement('strong');
      b.textContent = tok.slice(2, -2);
      frag.append(b);
    } else if (tok.startsWith('`') && tok.endsWith('`')) {
      const c = document.createElement('code');
      c.textContent = tok.slice(1, -1);
      frag.append(c);
    } else if (tok.startsWith('*') && tok.endsWith('*')) {
      const em = document.createElement('em');
      em.textContent = tok.slice(1, -1);
      frag.append(em);
    } else {
      frag.append(document.createTextNode(tok));
    }
    last = re.lastIndex;
  }
  if (last < text.length) frag.append(document.createTextNode(text.slice(last)));
  return frag;
}

function parseTableRow(line) {
  const trimmed = line.trim().replace(/^\|/, '').replace(/\|$/, '');
  return trimmed.split('|').map(c => c.trim());
}

function isTableDivider(line) {
  return /^\s*\|?(\s*:?-{3,}:?\s*\|)+\s*:?-{3,}:?\s*\|?\s*$/.test(line);
}

function renderMarkdown(source) {
  const root = document.createElement('div');
  root.className = 'md-body';
  if (!source) return root;
  const lines = String(source).replace(/\r\n/g, '\n').split('\n');
  let i = 0;

  while (i < lines.length) {
    const line = lines[i];
    if (!line.trim()) { i++; continue; }

    // Fenced code block
    if (line.trim().startsWith('```')) {
      const lang = line.trim().slice(3).trim();
      const buf = [];
      i++;
      while (i < lines.length && !lines[i].trim().startsWith('```')) {
        buf.push(lines[i]);
        i++;
      }
      if (i < lines.length) i++;
      const pre = document.createElement('pre');
      pre.className = 'md-code';
      if (lang) pre.dataset.lang = lang;
      const code = document.createElement('code');
      code.textContent = buf.join('\n');
      pre.append(code);
      root.append(pre);
      continue;
    }

    // Horizontal rule
    if (/^\s*([-*_])\s*\1\s*\1[\s\1]*$/.test(line)) {
      root.append(document.createElement('hr'));
      i++;
      continue;
    }

    // Heading
    const h = line.match(/^(#{1,4})\s+(.+)$/);
    if (h) {
      const level = Math.min(4, Math.max(2, h[1].length + 1));
      const tag = document.createElement('h' + level);
      tag.append(renderInlineMarkdown(h[2].trim()));
      root.append(tag);
      i++;
      continue;
    }

    // GFM Pipe table
    if (line.includes('|') && i + 1 < lines.length && isTableDivider(lines[i + 1])) {
      const headers = parseTableRow(line);
      i += 2;
      const bodyRows = [];
      while (i < lines.length && lines[i].includes('|') && lines[i].trim()) {
        bodyRows.push(parseTableRow(lines[i]));
        i++;
      }
      const wrap = document.createElement('div');
      wrap.className = 'md-table-wrap';
      const tbl = document.createElement('table');
      const thead = tbl.createTHead().insertRow();
      for (const cell of headers) {
        const th = document.createElement('th');
        th.append(renderInlineMarkdown(cell));
        thead.append(th);
      }
      const tbody = tbl.createTBody();
      for (const r of bodyRows) {
        const tr = tbody.insertRow();
        headers.forEach((_, idx) => {
          const td = document.createElement('td');
          td.append(renderInlineMarkdown(r[idx] || ''));
          tr.append(td);
        });
      }
      wrap.append(tbl);
      root.append(wrap);
      continue;
    }

    // Blockquote
    if (line.trim().startsWith('>')) {
      const quoteLines = [];
      while (i < lines.length && lines[i].trim().startsWith('>')) {
        quoteLines.push(lines[i].trim().replace(/^>\s?/, ''));
        i++;
      }
      const bq = document.createElement('blockquote');
      bq.append(renderInlineMarkdown(quoteLines.join(' ')));
      root.append(bq);
      continue;
    }

    // Unordered list
    if (/^\s*[-*•]\s+/.test(line)) {
      const ul = document.createElement('ul');
      while (i < lines.length && /^\s*[-*•]\s+/.test(lines[i])) {
        const li = document.createElement('li');
        li.append(renderInlineMarkdown(lines[i].replace(/^\s*[-*•]\s+/, '')));
        ul.append(li);
        i++;
      }
      root.append(ul);
      continue;
    }

    // Ordered list
    if (/^\s*\d+[.)]\s+/.test(line)) {
      const ol = document.createElement('ol');
      while (i < lines.length && /^\s*\d+[.)]\s+/.test(lines[i])) {
        const li = document.createElement('li');
        li.append(renderInlineMarkdown(lines[i].replace(/^\s*\d+[.)]\s+/, '')));
        ol.append(li);
        i++;
      }
      root.append(ol);
      continue;
    }

    // Paragraph (join contiguous plain lines)
    const para = [];
    while (
      i < lines.length &&
      lines[i].trim() &&
      !lines[i].trim().startsWith('```') &&
      !lines[i].match(/^#{1,4}\s+/) &&
      !/^\s*[-*•]\s+/.test(lines[i]) &&
      !/^\s*\d+[.)]\s+/.test(lines[i]) &&
      !lines[i].trim().startsWith('>') &&
      !/^\s*([-*_])\s*\1\s*\1[\s\1]*$/.test(lines[i]) &&
      !(lines[i].includes('|') && i + 1 < lines.length && isTableDivider(lines[i + 1]))
    ) {
      para.push(lines[i]);
      i++;
    }
    if (para.length) {
      const p = document.createElement('p');
      para.forEach((ln, idx) => {
        if (idx > 0) p.append(document.createElement('br'));
        p.append(renderInlineMarkdown(ln));
      });
      root.append(p);
    }
  }
  return root;
}

// Execution policy client store (Mac lightweight local / Google Colab GPU / GCP reserved pause)
const executionPolicy = (() => {
  let state = {
    allow_local_mac: false,
    local_mac_max_minutes: 10,
    local_mac_max_trials: 3,
    colab_enabled: false,
    colab_gpu: 'T4',
    gcp_enabled: false,
    explicit: false,
    platform: 'darwin',
  };

  function updateHeaderPill() {
    const pill = document.getElementById('policy-pill');
    if (!pill) return;
    const active = [];
    if (state.allow_local_mac) active.push('Mac 轻量');
    if (state.colab_enabled) active.push('Colab ' + state.colab_gpu);
    if (state.gcp_enabled) active.push('GCP');
    pill.textContent = active.length ? '运行: ' + active.join(' + ') : '运行: 仅只读/待开启';
    pill.className = 'policy-pill ' + (active.length ? 'active' : 'locked');
  }

  async function load() {
    try {
      state = await researchAPI('/execution-policy');
      updateHeaderPill();
      document.dispatchEvent(new CustomEvent('policy-changed', { detail: state }));
    } catch {
      updateHeaderPill();
    }
    return state;
  }

  async function save(patch) {
    const payload = {
      allow_local_mac: patch.allow_local_mac ?? state.allow_local_mac,
      local_mac_max_minutes: Number(patch.local_mac_max_minutes ?? state.local_mac_max_minutes),
      local_mac_max_trials: Number(patch.local_mac_max_trials ?? state.local_mac_max_trials),
      colab_enabled: patch.colab_enabled ?? state.colab_enabled,
      colab_gpu: patch.colab_gpu ?? state.colab_gpu,
      gcp_enabled: patch.gcp_enabled ?? state.gcp_enabled,
    };
    state = await researchAPI('/execution-policy', payload);
    updateHeaderPill();
    document.dispatchEvent(new CustomEvent('policy-changed', { detail: state }));
    return state;
  }

  return { load, save, current: () => ({ ...state }), updateHeaderPill };
})();

// Audited secondary-confirmation retry modal controller
function openRetryModal({ failedCall, defaultLimitK, onConfirm }) {
  const dlg = document.getElementById('retry-dialog');
  if (!dlg) return;
  const reason = (failedCall.error || '模型或证据校验失败').trim();
  const prevLimit = failedCall.limit_k || null;
  const suggestedLimit = Math.min(
    32,
    Math.max(
      defaultLimitK || 8,
      failedCall.error_code === 'output_limit_reached' && prevLimit ? prevLimit + 4 : (prevLimit || defaultLimitK || 8)
    )
  );

  document.getElementById('retry-call-meta').textContent = [
    '调用 ID ' + (failedCall.id || '').slice(0, 12),
    failedCall.model || '未知模型',
    failedCall.original_question?.text?.slice(0, 140),
    failedCall.input_reserve ? '另预留输入约 ' + failedCall.input_reserve + ' tokens' : '',
    prevLimit ? '原额度 ' + prevLimit + ' k tokens' : '',
    failedCall.usage?.total_tokens ? '上次消耗 ' + failedCall.usage.total_tokens + ' tokens' : '',
  ].filter(Boolean).join(' · ');

  document.getElementById('retry-recorded-reason').textContent = reason;
  const limitInput = document.getElementById('retry-limit-k');
  limitInput.value = String(suggestedLimit);

  const checkReason = document.getElementById('retry-confirm-reason');
  const checkOverage = document.getElementById('retry-confirm-overage');
  const errBox = document.getElementById('retry-error');
  const submitBtn = document.getElementById('retry-submit');

  checkReason.checked = false;
  checkOverage.checked = false;
  errBox.textContent = '';

  const sync = () => {
    submitBtn.disabled = !(checkReason.checked && checkOverage.checked);
  };
  checkReason.onchange = checkOverage.onchange = sync;
  sync();

  const form = document.getElementById('retry-form');
  form.onsubmit = async e => {
    e.preventDefault();
    if (!(checkReason.checked && checkOverage.checked)) return;
    const limitK = Math.max(1, Math.min(32, Math.round(Number(limitInput.value) || suggestedLimit)));
    submitBtn.disabled = true;
    errBox.textContent = '';
    try {
      await onConfirm({
        failed_call_id: failedCall.id,
        confirmed_reason: reason,
        ack_overage_risk: true,
        override_limit_k: limitK,
      });
      dlg.close();
    } catch (err) {
      errBox.textContent = err.message || '重试失败';
      sync();
    }
  };

  dlg.showModal();
}

if (typeof module !== 'undefined') {
  module.exports = { fmtDate, fmtNum, fmtKTokens, renderMarkdown };
}

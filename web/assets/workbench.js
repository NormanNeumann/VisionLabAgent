// Top-level navigation, workspace interface contract view, unified report trigger, and downloads.
let page = 'progress';

function navigate(next, pushHash = true) {
  page = next;
  document.querySelectorAll('[data-panel]').forEach(panel => {
    panel.hidden = panel.dataset.panel !== next;
  });
  document.querySelectorAll('[data-page]').forEach(btn => {
    if (btn.dataset.page === next) btn.setAttribute('aria-current', 'page');
    else btn.removeAttribute('aria-current');
  });
  if (pushHash) {
    if (['projects', 'reports', 'examples', 'settings'].includes(next)) {
      const targetHash = '#' + next;
      if (location.hash !== targetHash) history.pushState(null, '', targetHash);
    } else if (next === 'progress' && !research.active()) {
      if (location.hash) history.pushState(null, '', location.pathname + location.search);
    }
  }
  window.scrollTo(0, 0);
  if (next === 'projects') research.list();
  if (next === 'reports') captureReport();
}

document.querySelectorAll('[data-page]').forEach(b => {
  b.onclick = () => {
    if (b.dataset.page === 'progress' && page === 'progress' && research.active()) {
      if (location.hash) history.pushState(null, '', location.pathname + location.search);
      showHome(false);
      return;
    }
    navigate(b.dataset.page);
  };
});

function readLocal(key, fallback) {
  try { return JSON.parse(localStorage.getItem('visionlab:' + key)) ?? fallback; } catch { return fallback; }
}

document.querySelectorAll('[data-close]').forEach(b => {
  b.onclick = () => $(b.dataset.close).close();
});

async function loadPorts() {
  try {
    const ports = await workspaceAPI.contracts();
    for (const [key, p] of Object.entries(ports)) {
      const details = el('details', '', 'tool');
      const status = p.available ? '已接入' : '待接入';
      details.append(
        el('summary', p.label + ' · ' + status),
        el('pre', [p.method + ' ' + p.url, '输入　' + p.inputs, '输出　' + p.outputs].join('\n'))
      );
      $('ports').append(details);
      if (['tools.search', 'tools.register', 'skills.install', 'experiments.sandbox'].includes(key)) {
        const block = el('div', '', 'tool');
        block.append(
          el('b', p.label),
          el('p', {
            'tools.search': '主 Agent 发现工具缺口后，请求授权检索。',
            'tools.register': '发现合适候选后，单独确认来源、版本与权限。',
            'skills.install': '通过版本化清单接入任务方法、评测器和证据视图。',
            'experiments.sandbox': '缺少可复用工具或要求原创推理时，提交隔离试跑。',
          }[key], 'muted'),
          el('small', status, 'state')
        );
        $('tools-list').append(block);
      }
    }
  } catch (e) {
    $('connection').textContent = '连接异常';
    $('ports').textContent = $('tools-list').textContent = e.message;
  }
}

function captureReport() {
  const box = $('brief-report');
  box.replaceChildren();
  if (research.active()) research.report(box);
  else research.emptyReport(box);
}

function download(text, type, name) {
  const a = el('a', '');
  a.href = URL.createObjectURL(new Blob([text], { type }));
  a.download = name;
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 1500);
}

loadPorts();
research.initialize();

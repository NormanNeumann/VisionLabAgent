// Shared line icons, canvas curve renderer (used by legacy telemetry view), and home navigation.
const icons = {
  studio:'M3 3h7v10H3z M14 3h7v6h-7z M3 17h7v4H3z M14 13h7v8h-7z',
  folder:'M2.5 7V5a1 1 0 0 1 1-1H9l2.5 3h9a1 1 0 0 1 1 1v11a1 1 0 0 1-1 1h-17a1 1 0 0 1-1-1z M3 10h18',
  report:'M5 3h10l4 4v14H5z M14 3v5h5M9 12h6M9 16h5',
  settings:'M10 2h4l.6 2.5 2.1 1.2 2.5-.7 2 3.5-1.8 1.8v3.4l1.8 1.8-2 3.5-2.5-.7-2.1 1.2L14 22h-4l-.6-2.5-2.1-1.2-2.5.7-2-3.5 1.8-1.8v-3.4L2.8 8.5l2-3.5 2.5.7 2.1-1.2z M15.4 12a3.4 3.4 0 1 1-6.8 0 3.4 3.4 0 1 1 6.8 0',
  plus:'M5 12h14M12 5v14',close:'m6 6 12 12M6 18 18 6',
  pulse:'M2 12h5l3-9 4 18 3-9h5',
  image:'M5 3.5h14q2 0 2 2v13q0 2-2 2H5q-2 0-2-2v-13q0-2 2-2 M3 17l5-5 4 4 4-5 5 6 M10 8a1.4 1.4 0 1 1-2.8 0 1.4 1.4 0 1 1 2.8 0',
  expand:'M4 9V4h5m6 0h5v5M4 15v5h5m6 0h5v-5',
  arrows:'m8 8-4 4 4 4m8-8 4 4-4 4',bars:'M4 3v17h17 M9 15V9m5 6V4m5 11v-4',
  right:'m9 6 6 6-6 6',layers:'m12 3 10 5-10 5L2 8z M2 12l10 5 10-5M2 16l10 5 10-5',
  spark:'M10 4Q11 12 19 13Q11 14 10 22Q9 14 1 13Q9 12 10 4Z M19 2v6M16 5h6',
  history:'M3 11a9 9 0 1 1 2.5 7M3 5v6h6 M12 7v5l3 2',
  play:'M6 4v16l13-8z',send:'M12 20V4M5 11l7-7 7 7',
  chip:'M5 5h14v14H5z M9 9h6v6H9z M9 2v3m6-3v3m-6 14v3m6-3v3M2 9h3m-3 6h3m14-6h3m-3 6h3',
  upload:'M12 16V3m-5 5 5-5 5 5M4 15v5h16v-5',
  search:'M17 10a7 7 0 1 1-14 0 7 7 0 1 1 14 0m-2 5 6 6',
  check:'m5 12 4 4L19 6',down:'M5 5l14 14M7 19h12V7',up:'M5 19 19 5M7 5h12v12',
  database:'M3 6a9 3 0 0 0 18 0A9 3 0 0 0 3 6v12a9 3 0 0 0 18 0V6 M3 12a9 3 0 0 0 18 0',
  arrow:'M4 12h16m-6-6 6 6-6 6',warning:'M12 4 2 20h20zM12 10v4m0 3h.01',
  link:'M10 13a5 5 0 0 0 7.54.54l3-3a5 5 0 0 0-7.07-7.07l-1.72 1.71 M14 11a5 5 0 0 0-7.54-.54l-3 3a5 5 0 0 0 7.07 7.07l1.71-1.71',
};

function icon(name) {
  const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
  svg.setAttribute('viewBox', '0 0 24 24');
  svg.setAttribute('class', 'icon');
  svg.setAttribute('aria-hidden', 'true');
  const path = document.createElementNS(svg.namespaceURI, 'path');
  path.setAttribute('d', icons[name]);
  svg.append(path);
  return svg;
}
document.querySelectorAll('[data-icon]').forEach(node => node.prepend(icon(node.dataset.icon)));

// Each point represents a recorded step. Gaps in a live series stay visible.
function drawCurve(target, rows, labels = ['训练损失', '验证损失']) {
  const values = rows.flatMap(row => row.slice(1).filter(Number.isFinite));
  if (!values.length) return;
  const legend = el('div', '', 'curve-legend');
  const plot = el('div', '', 'plot');
  const canvas = el('canvas', '');
  canvas.setAttribute('role', 'img');
  canvas.setAttribute('aria-label', labels.join('、') + '，按实际训练步数');
  const hint = el('div', '', 'tooltip');
  hint.hidden = true;
  const colors = ['#3e60f6', '#f59a52'];
  const columns = [1, 2].filter(col => rows.some(row => Number.isFinite(row[col])));
  for (const col of columns) {
    const item = el('span', labels[col - 1]);
    item.style.setProperty('--color', colors[col - 1]);
    legend.append(item);
  }
  const low = Math.min(...values), high = Math.max(...values);
  const range = high - low || Math.abs(high) * 0.1 || 1;
  const base = 10 ** Math.floor(Math.log10(range / 3));
  const tick = [1, 2, 2.5, 5, 10].find(n => n * base >= range / 3.5) * base;
  const floor = Math.floor(low / tick) * tick;
  const count = Math.max(1, Math.ceil((high - floor) / tick));
  const first = rows[0][0], last = rows.at(-1)[0];
  const precision = Math.min(8, Math.max(0, -Math.floor(Math.log10(tick))) + (tick / base === 2.5 ? 1 : 0));
  function paint() {
    const width = plot.clientWidth, height = plot.clientHeight;
    if (!width || !height) return;
    const scale = window.devicePixelRatio || 1;
    canvas.width = width * scale;
    canvas.height = height * scale;
    const ctx = canvas.getContext('2d');
    ctx.scale(scale, scale);
    ctx.font = '11px Inter, system-ui, sans-serif';
    const left = ctx.measureText((floor + count * tick).toFixed(precision)).width + 11;
    const bottom = height - 24;
    const x = step => left + (step - first) / (last - first || 1) * (width - left - 14);
    const y = value => bottom - (value - floor) / (tick * count) * (bottom - 12);
    ctx.fillStyle = '#798499';
    ctx.textAlign = 'right';
    for (let i = 0; i <= count; i++) {
      const value = floor + i * tick;
      ctx.fillText(value.toFixed(precision), left - 9, y(value) + 4);
      ctx.strokeStyle = '#e8ebf2';
      ctx.setLineDash([3, 3]);
      ctx.beginPath(); ctx.moveTo(left, y(value)); ctx.lineTo(width - 10, y(value)); ctx.stroke();
    }
    ctx.setLineDash([]);
    ctx.textAlign = 'center';
    const ticks = Math.min(rows.length, Math.max(2, Math.floor(width / 65)));
    for (let i = 0; i < ticks; i++) {
      const step = rows[Math.round((rows.length - 1) * i / Math.max(1, ticks - 1))][0];
      ctx.fillText(step, x(step), height - 4);
    }
    for (const col of columns) {
      ctx.strokeStyle = colors[col - 1];
      ctx.lineWidth = 2.3;
      ctx.lineJoin = 'round';
      ctx.beginPath();
      let connected = false;
      for (const row of rows) {
        if (!Number.isFinite(row[col])) { connected = false; continue; }
        if (connected) ctx.lineTo(x(row[0]), y(row[col]));
        else ctx.moveTo(x(row[0]), y(row[col]));
        connected = true;
      }
      ctx.stroke();
      if (rows.length < 36) for (const row of rows) {
        if (!Number.isFinite(row[col])) continue;
        ctx.fillStyle = 'white';
        ctx.beginPath(); ctx.arc(x(row[0]), y(row[col]), 3, 0, Math.PI * 2); ctx.fill(); ctx.stroke();
      }
    }
    canvas.onpointermove = event => {
      const distance = row => Math.abs(x(row[0]) - event.offsetX);
      const row = rows.reduce((a, b) => distance(a) < distance(b) ? a : b);
      hint.textContent = ['Step ' + row[0], ...columns.map(col => labels[col - 1] + '  ' + (row[col]?.toFixed(5) ?? '—'))].join('\n');
      hint.hidden = false;
      hint.style.left = Math.max(0, Math.min(width - hint.offsetWidth, x(row[0]) + 8)) + 'px';
    };
    canvas.onpointerleave = () => hint.hidden = true;
  }
  plot.append(canvas, hint);
  target.append(legend, plot);
  plot.repaint = paint;
  plots.observe(plot);
}

const plots = new ResizeObserver(entries => entries.forEach(entry => entry.target.repaint()));

function clearPlots(target) {
  for (const plot of target.querySelectorAll('.plot')) plots.unobserve(plot);
  target.replaceChildren();
}

function showHome(pushHash = false) {
  ++navigation;
  busy = loading = false;
  research.surface('welcome');
  $('error').textContent = '';
  research.list();
  navigate('progress', pushHash);
}

document.querySelectorAll('[data-home]').forEach(btn => {
  btn.onclick = () => {
    if (busy) return;
    if (location.hash) history.pushState(null, '', location.pathname + location.search);
    showHome();
  };
});

// Core DOM helpers, session token, and hash routing.
const token = document.querySelector('meta[name="visionlab-session"]').dataset.token;
const $ = id => document.getElementById(id);

let busy = false, navigation = 0, loading = false;

function el(tag, text, cls) {
  const node = document.createElement(tag);
  node.textContent = text;
  if (cls) node.className = cls;
  return node;
}

function setLocation(target) {
  const hash = '#' + encodeURIComponent(target);
  if (location.hash !== hash) history.pushState(null, '', hash);
}

function resume() {
  if (busy && !loading) return;
  try {
    const target = decodeURIComponent(location.hash.slice(1));
    if (target === 'models' || target === 'settings') { showHome(false); navigate('settings', false); }
    else if (target === 'projects') { showHome(false); navigate('projects', false); }
    else if (target === 'reports') { navigate('reports', false); }
    else if (target === 'examples') { showHome(false); navigate('examples', false); }
    else if (target === 'examples/governance') {
      showHome(false);
      navigate('examples', false);
      const trigger = $('open-gov-demo');
      if (trigger && trigger.getAttribute('aria-expanded') !== 'true') trigger.click();
    }
    else if (target.startsWith('local/')) research.open(target.slice(6), false);
    else showHome(false);
  } catch {
    $('error').textContent = '页面地址无效';
  }
}

window.addEventListener('hashchange', resume);

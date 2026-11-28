// Library page: splash, game list, per-game detail panel and launching.

window.addEventListener('DOMContentLoaded', async () => {
  const splash = document.getElementById('splash-screen');
  const appRoot = document.getElementById('app');
  const list = document.getElementById('gameList');
  const search = document.getElementById('search');
  const showUnsupported = document.getElementById('showUnsupported');
  const detail = document.getElementById('detail');
  const launchBtn = document.getElementById('launchBtn');
  const chooseExe = document.getElementById('chooseExe');
  const exePathLabel = document.getElementById('exePath');
  const statusText = document.getElementById('statusMessage');
  const logBox = document.getElementById('log');
  const detailEmpty = document.getElementById('detailEmpty');
  const countText = document.getElementById('libraryCount');

  let games = [];
  let settings = {};
  let selected = null;
  let exePath = null;
  let busy = false;

  // Splash only on the first window load, not when coming back from Settings.
  const showApp = () => {
    splash.style.display = 'none';
    appRoot.hidden = false;
  };
  if (sessionStorage.getItem('splashShown')) {
    showApp();
  } else {
    sessionStorage.setItem('splashShown', '1');
    setTimeout(() => {
      splash.style.transition = 'opacity 0.6s ease';
      splash.style.opacity = '0';
      setTimeout(showApp, 600);
    }, 2000);
  }

  const appendLog = (line) => {
    logBox.textContent += `${line}\n`;
    logBox.scrollTop = logBox.scrollHeight;
  };

  window.tini.onBackendEvent((event) => {
    if (event.type === 'log') appendLog(event.message);
  });

  function render() {
    const q = search.value.trim().toLowerCase();
    list.replaceChildren();
    const visible = games.filter((g) =>
      (showUnsupported.checked || g.status !== 'unsupported') &&
      (!q || g.name.toLowerCase().includes(q) || g.id.includes(q)));
    for (const game of visible) {
      const unsupported = game.status === 'unsupported';
      const item = el('li', {
        class: [unsupported ? 'unsupported' : '', selected?.id === game.id ? 'selected' : ''].join(' ').trim(),
        tabindex: '0',
        dataset: { value: game.id },
        onclick: () => select(game),
        onkeydown: (e) => { if (e.key === 'Enter') select(game); },
      },
      el('img', { src: 'assets/lemon.svg', class: 'lemon-icon', alt: '' }),
      el('span', { class: 'game-name' }, game.name),
      el('span', { class: `badge ${game.status}` }, unsupported ? 'not supported' : game.status));
      list.append(item);
    }
    if (visible.length === 0) list.append(el('li', { class: 'empty' }, 'No games match.'));
    const supported = games.filter((g) => g.status !== 'unsupported').length;
    countText.textContent = `${supported} presets · showing ${visible.length}`;
  }

  function fact(label, value) {
    return [el('dt', {}, label), el('dd', {}, value)];
  }

  function select(game) {
    selected = game;
    render();
    detail.hidden = false;
    detailEmpty.hidden = true;
    logBox.textContent = '';
    statusText.textContent = '';
    document.getElementById('detailName').textContent = game.name;
    const facts = document.getElementById('detailFacts');

    if (game.status === 'unsupported') {
      document.getElementById('detailNotes').textContent = game.reason;
      facts.replaceChildren(...fact('Anti-cheat', game.anti_cheat));
      document.getElementById('exeRow').hidden = true;
      launchBtn.hidden = true;
      return;
    }
    document.getElementById('exeRow').hidden = false;
    launchBtn.hidden = false;
    document.getElementById('detailNotes').textContent = game.notes || '';
    facts.replaceChildren(
      ...fact('Windows version', game.windows_version),
      ...fact('Prefix', `${game.prefix} (${game.arch})`),
      ...fact('Graphics', game.dxvk ? `${game.graphics_api} via DXVK` : `${game.graphics_api} via wined3d`),
      ...(Object.keys(game.dll_overrides).length
        ? fact('DLL overrides', Object.entries(game.dll_overrides).map(([k, v]) => `${k}=${v}`).join(', '))
        : []),
      ...(Object.keys(game.env).length
        ? fact('Environment', Object.entries(game.env).map(([k, v]) => `${k}=${v}`).join(' '))
        : []),
      ...(game.store ? fact('Store', game.store) : []),
    );
    exePath = settings.exe_paths?.[game.id] || null;
    exePathLabel.textContent = exePath || 'No executable chosen';
    showLastReport(game);
  }

  // Result of the last reported launch, with the service's diagnosis.
  async function showLastReport(game) {
    if (!settings.telemetry) return;
    let last = null;
    try {
      last = await window.tini.lastReport(game.id);
    } catch {
      return;
    }
    if (!last || selected?.id !== game.id) return;
    const facts = document.getElementById('detailFacts');
    const outcome = { success: 'worked', crash: 'crashed', short_exit: 'exited quickly' }[last.outcome] || last.outcome;
    facts.append(...fact('Last launch', `${outcome} (${last.at.replace('T', ' ')})`));
    const ai = last.diagnosis?.ai;
    if (ai?.status === 'done') {
      // Unknown to the rules; a model's guess. Shown as such, never applied.
      facts.append(...fact('Likely cause (AI, unverified)', ai.cause));
      facts.append(...fact('Try (AI, unverified)', ai.fix));
      if (ai.try_preset) facts.append(...fact('Preset to try', ai.try_preset));
    } else if (ai?.status === 'pending') {
      facts.append(...fact('Likely cause', 'not a known pattern; asking the AI diagnosis service'));
    } else if (last.diagnosis) {
      facts.append(...fact('Likely cause', last.diagnosis.title));
      facts.append(...fact('Try', last.diagnosis.suggestion));
    } else if (!last.uploaded) {
      facts.append(...fact('Report', 'waiting to upload'));
    }
  }

  chooseExe.addEventListener('click', async () => {
    const picked = await window.tini.selectExe();
    if (picked) {
      exePath = picked;
      exePathLabel.textContent = picked;
    }
  });

  launchBtn.addEventListener('click', async () => {
    if (busy || !selected) return;
    if (!exePath) {
      statusText.textContent = 'Choose the game\'s .exe first.';
      return;
    }
    busy = true;
    launchBtn.disabled = true;
    logBox.textContent = '';
    statusText.textContent = `Preparing ${selected.name}…`;
    try {
      const res = await window.tini.launchGame(selected.id, exePath);
      settings.exe_paths = { ...settings.exe_paths, [selected.id]: exePath };
      statusText.textContent = `Launched ${selected.name}${res.pid ? ` (pid ${res.pid})` : ''}.`;
      if (res.community) {
        appendLog(`Community settings: ${res.community.successes} working launches on ${res.community.basis}`);
      }
      if (res.reporting) appendLog('The result will be reported when the game exits.');
      appendLog(`Log file: ${res.log}`);
    } catch (err) {
      statusText.textContent = `Couldn't launch: ${String(err).replace(/^Error: /, '')}`;
    } finally {
      busy = false;
      launchBtn.disabled = false;
    }
  });

  search.addEventListener('input', render);
  showUnsupported.addEventListener('change', render);

  try {
    [games, settings] = await Promise.all([window.tini.listGames(), window.tini.getSettings()]);
    render();
  } catch (err) {
    list.replaceChildren(el('li', { class: 'empty' }, `Couldn't load the library: ${err}`));
  }
});

window.addEventListener('DOMContentLoaded', async () => {
  const system = document.getElementById('system');
  const warnings = document.getElementById('warnings');
  const prefixes = document.getElementById('prefixes');

  document.getElementById('openLogs').addEventListener('click', () => window.tini.openLogs());

  const gb = (bytes) => (bytes ? `${(bytes / 1024 ** 3).toFixed(1)} GB` : 'unknown');
  const row = (label, value) => [el('dt', {}, label), el('dd', {}, value ?? 'not found')];

  try {
    const info = await window.tini.systemInfo();
    system.replaceChildren(
      ...row('OS', `${info.os} ${info.os_version}`),
      ...row('CPU', `${info.cpu} (${info.cpu_count} cores)`),
      ...row('Architecture', info.is_arm ? `${info.machine} (Wine runs via Rosetta 2)` : info.machine),
      ...row('Memory', gb(info.memory_bytes)),
      ...row('Wine', info.wine_version
        ? `${info.wine_version}${info.wine_arch?.length ? ` (${info.wine_arch.join(' + ')})` : ''} at ${info.wine}`
        : null),
      ...('rosetta_installed' in info
        ? row('Rosetta 2', info.rosetta_installed ? 'installed' : 'not installed')
        : []),
      ...row('MoltenVK', info.moltenvk),
      ...row('DXVK bundle', `${info.dxvk_bundle} ${info.dxvk_bundle_ok ? '(complete)' : '(files missing)'}`),
      ...row('Native helper', info.native_helper || 'not built (run make -C native)'),
    );
    warnings.replaceChildren(...info.warnings.map((w) => el('li', {}, w)));
  } catch (err) {
    system.textContent = `Couldn't read system info: ${err}`;
  }

  try {
    const list = await window.tini.listPrefixes();
    if (list.length === 0) {
      prefixes.append(el('li', {}, 'No prefixes yet. One is created the first time you launch a game.'));
    }
    for (const p of list) {
      const dxvkFiles = Object.values(p.dxvk);
      const dxvkOn = dxvkFiles.length > 0 && dxvkFiles.every((v) => v === 'dxvk');
      prefixes.append(el('li', {},
        el('strong', {}, p.name),
        ` ${p.state.arch || ''} · Windows ${p.state.windows_version || '?'} · DPI ${p.state.dpi || '?'} · `,
        dxvkOn ? `DXVK ${p.state.dxvk}` : 'wined3d'));
    }
  } catch (err) {
    prefixes.append(el('li', {}, `Couldn't list prefixes: ${err}`));
  }
});

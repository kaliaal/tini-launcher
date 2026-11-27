window.addEventListener('DOMContentLoaded', async () => {
  const form = document.getElementById('settingsForm');
  const dpiSlider = document.getElementById('dpiSlider');
  const dpiValue = document.getElementById('dpiValue');
  const retinaToggle = document.getElementById('retinaToggle');
  const hudSelect = document.getElementById('hudSelect');
  const winePath = document.getElementById('winePath');
  const pythonPath = document.getElementById('pythonPath');
  const status = document.getElementById('status');
  const telemetryToggle = document.getElementById('telemetryToggle');
  const communityToggle = document.getElementById('communityToggle');
  const apiUrl = document.getElementById('apiUrl');

  const settings = await window.tini.getSettings();
  dpiSlider.value = settings.dpi || 96;
  dpiValue.textContent = dpiSlider.value;
  retinaToggle.checked = Boolean(settings.retina);
  hudSelect.value = settings.dxvk_hud || '0';
  winePath.value = settings.wine_path || '';
  pythonPath.value = settings.python_path || '';
  telemetryToggle.checked = Boolean(settings.telemetry);
  communityToggle.checked = Boolean(settings.community_presets);
  apiUrl.value = settings.api_url || '';

  dpiSlider.addEventListener('input', () => {
    dpiValue.textContent = dpiSlider.value;
  });

  form.addEventListener('submit', async (e) => {
    e.preventDefault();
    const url = apiUrl.value.trim();
    if (url && !url.startsWith('https://') && !url.startsWith('http://127.0.0.1')) {
      status.textContent = 'The API URL must start with https://';
      return;
    }
    await window.tini.saveSettings({
      dpi: parseInt(dpiSlider.value, 10),
      retina: retinaToggle.checked,
      dxvk_hud: hudSelect.value,
      wine_path: winePath.value.trim(),
      python_path: pythonPath.value.trim(),
      telemetry: telemetryToggle.checked,
      community_presets: communityToggle.checked,
      api_url: url,
    });
    status.textContent = 'Settings saved. They apply the next time you launch a game.';
  });
});

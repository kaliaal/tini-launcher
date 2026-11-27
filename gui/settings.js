window.addEventListener('DOMContentLoaded', async () => {
  const form = document.getElementById('settingsForm');
  const dpiSlider = document.getElementById('dpiSlider');
  const dpiValue = document.getElementById('dpiValue');
  const retinaToggle = document.getElementById('retinaToggle');
  const hudSelect = document.getElementById('hudSelect');
  const winePath = document.getElementById('winePath');
  const pythonPath = document.getElementById('pythonPath');
  const status = document.getElementById('status');

  const settings = await window.tini.getSettings();
  dpiSlider.value = settings.dpi || 96;
  dpiValue.textContent = dpiSlider.value;
  retinaToggle.checked = Boolean(settings.retina);
  hudSelect.value = settings.dxvk_hud || '0';
  winePath.value = settings.wine_path || '';
  pythonPath.value = settings.python_path || '';

  dpiSlider.addEventListener('input', () => {
    dpiValue.textContent = dpiSlider.value;
  });

  form.addEventListener('submit', async (e) => {
    e.preventDefault();
    await window.tini.saveSettings({
      dpi: parseInt(dpiSlider.value, 10),
      retina: retinaToggle.checked,
      dxvk_hud: hudSelect.value,
      wine_path: winePath.value.trim(),
      python_path: pythonPath.value.trim(),
    });
    status.textContent = 'Settings saved. They apply the next time you launch a game.';
  });
});

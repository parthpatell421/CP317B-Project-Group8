/* Apply a saved theme before rendering to avoid flashing the wrong theme. */
(() => {
  let theme;
  try { theme = localStorage.getItem('driveflow-theme'); } catch {}
  if (theme !== 'light' && theme !== 'dark') {
    theme = window.matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light';
  }
  document.documentElement.dataset.theme = theme;
})();

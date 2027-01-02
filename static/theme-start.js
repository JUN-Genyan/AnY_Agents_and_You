// Apply the saved theme and language before the browser paints or modules execute.
// Light is the product default; an explicit system/light/dark choice wins.
(() => {
  let theme = '';
  let langPref = 'auto';
  try {
    const stored = [localStorage.getItem('any_theme'), localStorage.getItem('cojam_theme')];
    theme = stored.find(value => value === 'light' || value === 'dark' || value === 'system') || '';
    const storedLang = [localStorage.getItem('any_lang'), localStorage.getItem('cojam_lang')];
    langPref = storedLang.find(value => value === 'zh-CN' || value === 'en' || value === 'auto') || 'auto';
  } catch {}
  if (!theme) theme = 'light';

  const resolveLang = pref => {
    if (pref === 'en' || pref === 'zh-CN') return pref;
    const nav = (typeof navigator !== 'undefined' && navigator.language) ? navigator.language.toLowerCase() : 'en';
    return nav.startsWith('zh') ? 'zh-CN' : 'en';
  };
  const resolvedLang = resolveLang(langPref);

  const el = document.documentElement;
  if (theme === 'system') delete el.dataset.theme;
  else el.dataset.theme = theme;
  el.lang = resolvedLang;

  if (typeof window !== 'undefined') {
    window.anyResolveLang = resolveLang;
    window.anyIsEn = () => {
      try {
        const pref = localStorage.getItem('any_lang') || localStorage.getItem('cojam_lang') || 'auto';
        return resolveLang(pref) === 'en';
      } catch {
        return resolvedLang === 'en';
      }
    };
    window.anyTr = (zh, en) => (window.anyIsEn() ? en : zh);
  }

  const colorScheme = document.querySelector('meta[name="color-scheme"]');
  if (colorScheme) colorScheme.content = theme === 'system' ? 'light dark' : theme;
  document.querySelectorAll('meta[name="theme-color"][data-system-media]').forEach(tag => {
    tag.media = theme === 'system' ? tag.dataset.systemMedia : theme === tag.dataset.theme ? 'all' : 'not all';
  });
})();

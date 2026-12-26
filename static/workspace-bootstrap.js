// Boot the module graph for proxied devices after the document is ready.
addEventListener('DOMContentLoaded', async () => {
  for (const dependency of document.querySelectorAll('script[type="application/x-any-workspace"][data-src]')) {
    let loaded = false;
    for (let attempt = 0; attempt < 3 && !loaded; attempt++) {
      if (attempt) await new Promise(resolve => setTimeout(resolve, 300 * attempt));
      loaded = await new Promise(resolve => {
        const script = document.createElement('script');
        script.type = 'module';
        script.src = dependency.dataset.src;
        script.onload = () => resolve(true);
        script.onerror = () => {
          script.remove();
          resolve(false);
        };
        document.head.append(script);
      });
    }
    if (loaded) continue;

    const langPref = (() => { try { return localStorage.getItem('any_lang') || 'auto'; } catch (e) { return 'auto'; } })();
    const navLang = (typeof navigator !== 'undefined' && navigator.language) ? String(navigator.language).toLowerCase() : 'zh-cn';
    const en = langPref === 'en' || (langPref !== 'zh-CN' && !navLang.startsWith('zh'));
    document.getElementById('feed').innerHTML =
      '<div class="workspace-empty" role="status"><h2>' + (en ? 'AnY failed to finish loading' : 'AnY 页面加载不完整') + '</h2>'
      + '<p>' + (en ? 'Reload the page to open your projects and sessions.' : '重新加载后再打开项目和会话。') + '</p><button type="button" id="retryWorkspace">' + (en ? 'Reload' : '重新加载') + '</button></div>';
    document.getElementById('retryWorkspace').onclick = () => location.reload();
    return;
  }
}, { once: true });

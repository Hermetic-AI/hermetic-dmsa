(() => {
  const modal = document.querySelector('#lookup');
  const field = modal.querySelector('input');
  const status = modal.querySelector('[role=status]');
  const list = modal.querySelector('.matches');
  const index = new URL(modal.dataset.index, location.href);
  const root = new URL('../', index);
  let loading = false;
  function search() {
    list.replaceChildren();
    if (!window.docsIndex) return;
    const tokens = field.value.trim().toLowerCase().split(/\s+/).filter(Boolean);
    if (!tokens.length) {
      status.textContent = '试试「条件化局部更新」「/search」或「控制台」。多个关键词用空格分隔。';
      return;
    }
    const hits = [];
    for (const [title, url, content, group] of window.docsIndex) {
      const body = content.toLowerCase();
      const label = title.toLowerCase();
      if (!tokens.every(t => label.includes(t) || body.includes(t))) continue;
      const score = tokens.reduce((sum,t) => sum + (label.includes(t) ? 8 : 0)
        + (body.slice(0, 60).includes(t) ? 3 : 0), 0) + (group === 'Docs' && url.startsWith('index.html') ? 4 : 0);
      const i = Math.max(0, body.indexOf(tokens[0]) - 28);
      hits.push({title,url,group,score,snippet:(i?'…':'') + content.slice(i,i+108)});
    }
    hits.sort((a,b) => b.score-a.score);
    const pages = new Set();
    for (const hit of hits) {
      const path = hit.url.split('#')[0];
      if (pages.has(path)) continue;
      pages.add(path);
      const a = document.createElement('a');
      a.href = new URL(hit.url,root);
      const h = document.createElement('strong');
      h.textContent = hit.group + '  /  ' + hit.title;
      const p = document.createElement('p');
      p.textContent = hit.snippet;
      a.append(h,p);
      list.append(a);
    }
    status.textContent = pages.size ? '找到 ' + pages.size + ' 篇 · 回车打开第一篇' : '没有匹配的内容，请缩短关键词。';
  }
  function open() {
    if (!modal.open) modal.showModal();
    field.focus();
    field.select();
    if (window.docsIndex) return search();
    if (loading) return;
    loading = true;
    status.textContent = '正在读取索引…';
    const script = document.createElement('script');
    script.onload = search;
    script.onerror = () => { loading = false; status.textContent = '索引未加载，请检查构建结果后重试。'; };
    script.src = index;
    document.head.append(script);
  }
  document.querySelector('#find').onclick = open;
  field.oninput = search;
  field.onkeydown = e => {
    if (e.isComposing) return;
    if (e.key === 'Enter') { e.preventDefault(); list.firstChild?.click(); }
    if (e.key === 'ArrowDown') { e.preventDefault(); list.firstChild?.focus(); }
  };
  list.onclick = () => modal.close();
  modal.addEventListener('click', e => { if (e.target === modal) modal.close(); });
  document.addEventListener('keydown', e => {
    if (e.isComposing) return;
    if ((!modal.open && e.key === '/' && !e.target.matches('input, textarea, [contenteditable]')) ||
        ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'k')) {
      e.preventDefault();
      open();
    }
  });
})();

// Keep a reading mode even in embedded browsers that disallow fullscreen.
(() => {
  const button = document.getElementById('wide-view');
  if (!button) return;
  const root = document.documentElement;
  function setWide(on) {
    root.classList.toggle('read-wide', on);
    button.setAttribute('aria-pressed', String(on));
    button.title = on ? '退出全屏阅读 (Esc)' : '全屏阅读';
    button.setAttribute('aria-label', button.title);
    button.querySelector('span').textContent = on ? '退出全屏' : '全屏';
  }
  button.addEventListener('click', async () => {
    if (document.fullscreenElement === root) {
      await document.exitFullscreen();
    } else if (root.classList.contains('read-wide')) {
      setWide(false);
    } else {
      setWide(true);
      if (document.fullscreenEnabled) {
        try { await root.requestFullscreen(); } catch { /* Keep sidebars hidden. */ }
      }
    }
  });
  document.addEventListener('fullscreenchange', () => setWide(document.fullscreenElement === root));
  document.addEventListener('keydown', event => {
    if (event.key === 'Escape' && !document.fullscreenElement && !document.querySelector('dialog[open]')) setWide(false);
  });
})();

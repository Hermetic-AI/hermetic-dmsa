(() => {
  const lesson = document.querySelector('[data-retrieval-lesson]');
  if (!lesson) return;
  const slider = lesson.querySelector('input');
  const results = [...lesson.querySelectorAll('li')];
  const total = results.filter(item => item.hasAttribute('data-relevant')).length;
  const score = (hits, count) => `${hits}/${count}（${Number((100 * hits / count).toFixed(1))}%）`;
  function update() {
    const k = Number(slider.value);
    let hits = 0;
    results.forEach((item, index) => {
      const selected = index < k;
      const relevant = item.hasAttribute('data-relevant');
      if (selected && relevant) hits++;
      item.classList.toggle('picked', selected);
      item.querySelector('span').textContent = selected
        ? (relevant ? '相关' : '不相关') : (relevant ? '未召回' : '未返回');
    });
    lesson.querySelector('output').textContent =
      `K = ${k} · 精确率 ${score(hits, k)} · 召回率 ${score(hits, total)}`;
  }
  slider.max = results.length;
  slider.addEventListener('input', update);
  update();
  lesson.hidden = false;
})();

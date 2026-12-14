// 手册交互：目录高亮、阅读进度、截图灯箱、复制命令。
(function () {
  "use strict";

  var progress = document.getElementById("progress");
  var tocLinks = Array.prototype.slice.call(document.querySelectorAll("nav.toc a[href^='#']"));
  var targets = tocLinks
    .map(function (link) { return document.querySelector(link.getAttribute("href")); })
    .filter(Boolean);

  function onScroll() {
    var max = document.documentElement.scrollHeight - window.innerHeight;
    if (progress) progress.style.width = (max > 0 ? (window.scrollY / max) * 100 : 0) + "%";

    var current = targets[0];
    for (var i = 0; i < targets.length; i += 1) {
      if (targets[i].getBoundingClientRect().top <= 120) current = targets[i];
    }
    tocLinks.forEach(function (link) {
      link.classList.toggle("active", current && link.getAttribute("href") === "#" + current.id);
    });
  }
  window.addEventListener("scroll", onScroll, { passive: true });
  onScroll();

  // 点击截图放大；Esc / 点击背景关闭。
  var lightbox = document.getElementById("lightbox");
  var lightboxImg = document.getElementById("lightbox-img");
  document.querySelectorAll(".shot-frame img").forEach(function (img) {
    img.addEventListener("click", function () {
      if (!lightbox || !lightboxImg) return;
      lightboxImg.src = img.src;
      lightboxImg.alt = img.alt;
      lightbox.classList.add("open");
    });
  });
  function closeLightbox() {
    if (lightbox) lightbox.classList.remove("open");
    if (lightboxImg) lightboxImg.removeAttribute("src");
  }
  if (lightbox) lightbox.addEventListener("click", closeLightbox);
  document.addEventListener("keydown", function (event) {
    if (event.key === "Escape") closeLightbox();
  });

  // 复制代码块：按钮 data-copy 指向代码元素 id。
  document.querySelectorAll(".copy[data-copy]").forEach(function (button) {
    button.addEventListener("click", function () {
      var node = document.getElementById(button.getAttribute("data-copy"));
      if (!node) return;
      var text = node.innerText;
      var done = function () {
        var old = button.textContent;
        button.textContent = "已复制";
        setTimeout(function () { button.textContent = old; }, 1600);
      };
      if (navigator.clipboard && navigator.clipboard.writeText) {
        navigator.clipboard.writeText(text).then(done, done);
      } else {
        var area = document.createElement("textarea");
        area.value = text;
        document.body.appendChild(area);
        area.select();
        try { document.execCommand("copy"); } catch (error) { /* 忽略旧浏览器 */ }
        area.remove();
        done();
      }
    });
  });
})();

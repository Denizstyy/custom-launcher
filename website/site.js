  // Dil: kayıtlı seçim → tarayıcı dili → Türkçe değilse İngilizce
(function () {
  var saved = null;
  try { saved = localStorage.getItem("cl-lang"); } catch (e) {}
  var lang = saved || ((navigator.language || "en").toLowerCase().startsWith("tr") ? "tr" : "en");
  function set(l) {
    document.documentElement.lang = l;
    document.querySelectorAll(".lang button").forEach(function (b) { b.classList.toggle("on", b.dataset.lang === l); });
    var t = document.documentElement.dataset["title" + l.toUpperCase()];
    if (t) document.title = t;
    try { localStorage.setItem("cl-lang", l); } catch (e) {}
  }
  set(lang);
  document.querySelectorAll(".lang button").forEach(function (b) { b.onclick = function () { set(b.dataset.lang); }; });

  // Kopyala
  document.querySelectorAll(".copy").forEach(function (btn) {
    btn.onclick = function () {
      var el = btn.dataset.copy ? document.getElementById(btn.dataset.copy) : btn.parentElement.querySelector("pre, code");
      var text = el.innerText.replace(/^\$ /, "");
      (navigator.clipboard ? navigator.clipboard.writeText(text) : Promise.reject()).then(function () {
        var old = btn.innerHTML; btn.textContent = "✓"; setTimeout(function () { btn.innerHTML = old; }, 1400);
      }).catch(function () {});
    };
  });

  // Kaydırınca belirme
  var io = "IntersectionObserver" in window ? new IntersectionObserver(function (es) {
    es.forEach(function (e) { if (e.isIntersecting) { e.target.classList.add("in"); io.unobserve(e.target); } });
  }, { threshold: .12 }) : null;
  document.querySelectorAll(".reveal").forEach(function (el, i) {
    el.style.transitionDelay = (i % 3) * 70 + "ms";
    io ? io.observe(el) : el.classList.add("in");
  });

  // En son sürüm numarası (GitHub API; başarısızsa sabit metin kalır)
  fetch("https://api.github.com/repos/Denizstyy/custom-launcher/releases/latest")
    .then(function (r) { return r.ok ? r.json() : null; })
    .then(function (d) { var v = document.querySelector(".ver"); if (d && d.tag_name && v) v.textContent = d.tag_name; })
    .catch(function () {});
})();

// Belgeler: içindekiler bağlantısını kaydırmaya göre vurgula
(function () {
  var links = document.querySelectorAll(".toc a");
  if (!links.length || !("IntersectionObserver" in window)) return;
  var map = {};
  links.forEach(function (a) { map[a.getAttribute("href").slice(1)] = a; });
  var obs = new IntersectionObserver(function (es) {
    es.forEach(function (e) {
      if (e.isIntersecting && map[e.target.id]) {
        links.forEach(function (a) { a.classList.remove("on"); });
        map[e.target.id].classList.add("on");
      }
    });
  }, { rootMargin: "-80px 0px -70% 0px" });
  Object.keys(map).forEach(function (id) { var el = document.getElementById(id); if (el) obs.observe(el); });
})();

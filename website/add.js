// Paylaşılan kartı (#c=base64url(zlib(JSON))) tarayıcıda çözüp gösterir. Hiçbir yere istek göndermez.
(function () {
  "use strict";
  var $ = function (id) { return document.getElementById(id); };
  function fail() { $("card-error").hidden = false; $("card-name").textContent = "—"; }
  function show(data) {
    var item = data && data.item;
    if (!item || typeof item.name !== "string") return fail();
    $("card-name").textContent = item.name;
    $("card-sub").textContent = [item.category, item.description].filter(Boolean).join(" · ");
    var list = $("card-profiles");
    Object.keys(item.profiles || {}).forEach(function (os) {
      if (os.charAt(0) === "_") return;
      var p = item.profiles[os] || {};
      var li = document.createElement("li");
      var b = document.createElement("b"); b.textContent = os + ": ";
      var parts = [(p.type || "?") + " → " + (p.target || "")];
      if (p.args && p.args.length) parts.push(p.args.join(" "));
      ["pre_commands", "post_commands", "wrappers"].forEach(function (k) {
        (p[k] || []).forEach(function (c) { parts.push("[" + k.replace("_commands", "") + "] " + c); });
      });
      if (p.stop_command) parts.push("[stop] " + p.stop_command);
      var code = document.createElement("code"); code.textContent = parts.join(" · ");
      li.appendChild(b); li.appendChild(code); list.appendChild(li);
    });
  }
  var m = location.hash.match(/[#&]c=([A-Za-z0-9_-]+)/);
  if (!m || !window.DecompressionStream) return fail();
  try {
    var b64 = m[1].replace(/-/g, "+").replace(/_/g, "/");
    while (b64.length % 4) b64 += "=";
    var bin = atob(b64), bytes = new Uint8Array(bin.length);
    for (var i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
    var stream = new Blob([bytes]).stream().pipeThrough(new DecompressionStream("deflate"));
    new Response(stream).text().then(function (t) { show(JSON.parse(t)); }).catch(fail);
  } catch (e) { fail(); }
  $("copy-link").onclick = function () {
    var url = location.href;
    (navigator.clipboard ? navigator.clipboard.writeText(url) : Promise.reject()).catch(function () {
      window.prompt("", url);
    });
  };
})();

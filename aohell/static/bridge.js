// aohell bridge: the tiny real script injected into hallucinated pages.
// reports navigation, title, and byte counts to the shell, and tags
// clicked links with their anchor text (_a) so generation knows what
// the link promised. the modem is real, the web is hallucinated.
(function () {
  "use strict";
  function send(kind, data) {
    try {
      parent.postMessage(Object.assign(
        { aohell: true, kind: kind, url: location.pathname + location.search,
          title: document.title }, data || {}), "*");
    } catch (e) { /* shell gone; page carries on dreaming */ }
  }
  function reportBytes() {
    var bytes = 0;
    try {
      bytes = performance.getEntriesByType("resource")
        .reduce(function (sum, r) { return sum + (r.transferSize || 0); }, 0);
      var nav = performance.getEntriesByType("navigation")[0];
      if (nav) bytes += nav.transferSize || 0;
    } catch (e) { /* older engine; estimate from dom */ }
    if (!bytes) bytes = document.documentElement.outerHTML.length;
    send("loaded", { bytes: bytes });
  }
  document.addEventListener("click", function (ev) {
    var a = ev.target.closest ? ev.target.closest("a[href]") : null;
    if (!a) return;
    var href = a.getAttribute("href") || "";
    if (href.indexOf("/f/") === 0 && href.indexOf("_a=") === -1) {
      var anchor = (a.textContent || "").trim().slice(0, 120);
      if (anchor) {
        ev.preventDefault();
        var sep = href.indexOf("?") === -1 ? "?" : "&";
        location.href = href + sep + "_a=" + encodeURIComponent(anchor);
        return;
      }
    }
    send("navigating", { href: href });
  }, true);
  // progress: while the document streams in, report dom growth so
  // the shell can fire data bursts when bytes actually move (and
  // stay silent between). stops shortly after load.
  var lastLen = 0, ticks = 0;
  var progressTimer = setInterval(function () {
    ticks++;
    var len = document.documentElement
      ? document.documentElement.outerHTML.length : 0;
    if (len - lastLen > 200) {
      send("progress", { delta: len - lastLen });
      lastLen = len;
    }
    if ((document.readyState === "complete" && ticks > 4) || ticks > 240)
      clearInterval(progressTimer);
  }, 300);
  if (document.readyState === "complete") reportBytes();
  else addEventListener("load", reportBytes);
  send("ready", {});
})();

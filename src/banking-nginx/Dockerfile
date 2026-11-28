FROM node:24-alpine AS build
WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci
COPY . .
RUN npm run build

FROM nginx:1.29-alpine
COPY nginx.conf /etc/nginx/conf.d/default.conf
RUN sed -i 's|listen 8090;|listen 8090; add_header X-Robots-Tag "noindex, nofollow" always;|; s|add_header Cache-Control|add_header X-Robots-Tag "noindex, nofollow" always; add_header Cache-Control|' /etc/nginx/conf.d/default.conf
# Our deck also under the main host: proxied to the web service, the URL stays on trustli.apertool.ch.
# Docker DNS + variable, so nginx starts even if the web service is not up yet.
RUN printf '%s\n' \
  '  location ~ ^/(pitch|og|demo-video)(/|$) {' \
  '    resolver 127.0.0.11 valid=30s;' \
  '    set $trustroom_web http://web:3000;' \
  '    proxy_pass $trustroom_web;' \
  '    proxy_set_header Host $host;' \
  '    proxy_set_header X-Forwarded-Proto https;' \
  '    add_header X-Robots-Tag "noindex, nofollow" always;' \
  '  }' > /etc/nginx/trustroom-paths.inc \
 && sed -i 's|^  location / {|  include /etc/nginx/trustroom-paths.inc;\n  location / {|' /etc/nginx/conf.d/default.conf \
 && nginx -t
# The full-page TrustRoom (/trustroom) fills the window: the template's fixed "100vh - 310px" leaves a gap below the box.
# A small stylesheet is injected into the template's index.html; starter/ itself stays untouched.
RUN printf '%s\n' \
  '  sub_filter_once on;' \
  '  sub_filter "</head>" "<style>main:has(> div > iframe[title=TrustRoom]){display:flex;flex-direction:column}main > div:has(> iframe[title=TrustRoom]){flex:1 1 auto;height:auto !important;min-height:420px}</style><link rel=stylesheet href=/latent-mobile.css><script defer src=/latent-mobile.js></script></head>";' \
  > /etc/nginx/trustroom-layout.inc \
 && sed -i 's|^  location / {|  include /etc/nginx/trustroom-layout.inc;\n  location / {|' /etc/nginx/conf.d/default.conf \
 && nginx -t
# Phone layout and Swiss line (served as static files, linked by the sub_filter above; no cache so a deploy shows at once).
RUN printf '%s\n' \
  '  location ~ ^/latent-mobile\.(css|js)$ {' \
  '    add_header Cache-Control "no-cache";' \
  '    add_header X-Robots-Tag "noindex, nofollow" always;' \
  '  }' > /etc/nginx/trustroom-static.inc \
 && sed -i 's|^  location / {|  include /etc/nginx/trustroom-static.inc;\n  location / {|' /etc/nginx/conf.d/default.conf \
 && nginx -t
COPY --from=build /app/dist /usr/share/nginx/html
RUN cat > /usr/share/nginx/html/latent-mobile.css <<'LATENT_CSS'
/* Latent: phone layout and Swiss line for ti&m's e-banking. Injected, the template stays untouched. */
.tr-menu, .tr-swiss { display: none; }

div:has(> main > div > iframe[title=TrustRoom]) > footer { display: flex; flex-wrap: wrap; align-items: center; gap: 8px 16px; }
div:has(> main > div > iframe[title=TrustRoom]) > footer .tr-swiss { display: inline-flex; position: relative; margin-left: auto; }
.tr-swiss > button { display: inline-flex; align-items: center; gap: 6px; padding: 0; border: 0; background: none; color: var(--color-text-muted); font: inherit; cursor: pointer; }
.tr-swiss > button:hover { color: var(--color-text); }
.tr-swiss svg { flex: none; border-radius: 2px; }
.tr-pop { display: none; position: absolute; right: 0; bottom: calc(100% + 8px); width: max-content; max-width: min(300px, 80vw); padding: 12px 14px; border: 1px solid var(--color-border); border-radius: var(--radius); background: var(--color-surface); color: var(--color-text); box-shadow: var(--shadow-pop); font-size: 13px; line-height: 1.45; }
.tr-swiss.tr-open .tr-pop { display: block; }
.tr-demo { display: none; }
div:has(> main > div > iframe[title=TrustRoom]) > footer .tr-demo { display: inline-flex; align-items: center; gap: 5px; padding: 2px 9px; border: 1px dashed var(--color-border); border-radius: 999px; background: none; color: var(--color-text-muted); font: inherit; font-size: 11px; cursor: pointer; opacity: 0.7; }
div:has(> main > div > iframe[title=TrustRoom]) > footer .tr-demo:hover, div:has(> main > div > iframe[title=TrustRoom]) > footer .tr-demo:focus-visible { opacity: 1; color: var(--color-text); }
.tr-demo[disabled] { cursor: progress; }
@keyframes tr-ring { 0%, 100% { transform: none; } 20% { transform: scale(1.35); } 40% { transform: scale(0.95); } 60% { transform: scale(1.15); } }
.tr-ring { animation: tr-ring 1.2s ease-out 2; }

@media (max-width: 767.98px) {
  :root { --header-height: 56px; --content-padding: 16px; }
  html, body { overflow-x: hidden; }

  nav:has(button[aria-label="Toggle navigation"]) { width: min(280px, 86vw) !important; z-index: 40; transform: translateX(-100%); visibility: hidden; transition: transform 0.2s, visibility 0.2s; }
  html.tr-nav-open nav:has(button[aria-label="Toggle navigation"]) { transform: none; visibility: visible; box-shadow: var(--shadow-pop); }
  html.tr-nav-open body::after { content: ""; position: fixed; inset: 0; z-index: 30; background: rgb(11 30 42 / 0.5); }
  nav button[aria-label="Toggle navigation"] { display: none; }
  nav:has(button[aria-label="Toggle navigation"]) > div:first-child { padding-left: 68px; }
  nav:has(button[aria-label="Toggle navigation"]) > div:first-child span { font-size: 30px; }
  nav:has(button[aria-label="Toggle navigation"]) + div { margin-left: 0 !important; min-height: 100vh; min-height: 100dvh; min-width: 0; }
  body:has(nav button[aria-label="Toggle navigation"]) .tr-menu { display: flex; }

  .tr-menu { position: fixed; top: 8px; left: 8px; z-index: 50; align-items: center; justify-content: center; width: 40px; height: 40px; padding: 0; border: 0; border-radius: var(--radius-sm); background: none; color: var(--color-primary); cursor: pointer; }
  html.tr-nav-open .tr-menu { color: #fff; }
  .tr-menu .tr-x, html.tr-nav-open .tr-menu .tr-burger { display: none; }
  html.tr-nav-open .tr-menu .tr-x { display: block; }

  nav:has(button[aria-label="Toggle navigation"]) + div > header { height: 56px; padding: 0 4px 0 56px; }
  nav:has(button[aria-label="Toggle navigation"]) + div > header > label { display: none; }
  nav:has(button[aria-label="Toggle navigation"]) + div > header > div { flex: 1; min-width: 0; }
  nav:has(button[aria-label="Toggle navigation"]) + div > header > div > * { flex: 1 1 0; min-width: 0; padding: 0 2px; gap: 0; border-left: 0; }
  nav:has(button[aria-label="Toggle navigation"]) + div > header > div > * > span:first-of-type { position: absolute; width: 1px; height: 1px; overflow: hidden; clip-path: inset(50%); white-space: nowrap; }
  nav:has(button[aria-label="Toggle navigation"]) + div > header > div > * > span + span { top: 8px; left: calc(50% + 4px); font-size: 10px; padding: 0 5px; }

  main { min-width: 0; }
  [class*="_grid_"], [class*="_tiles_"], [class*="_donuts_"], [class*="_form_"], [class*="_terms_"] { grid-template-columns: minmax(0, 1fr) !important; grid-auto-rows: auto; gap: 16px; }
  [class*="_grid_"] > [style*="grid-area"] { grid-area: auto !important; }
  /* Dashboard tiles are placed with inline grid-column/grid-row; on a phone they stack in one column. */
  [class*="_grid_"] > [style*="grid-column"] { grid-column: 1 / -1 !important; grid-row: auto !important; }
  [class*="_grid_"] > [class*="_emptyCell_"] { display: none; }
  [class*="_rowText_"] { overflow-wrap: anywhere; }
  main table { display: block; max-width: 100%; overflow-x: auto; }
  [class*="_pageHeader_"] { flex-wrap: wrap; gap: 12px; margin-bottom: 20px; }
  [class*="_detailList_"], [class*="_review_"] { grid-template-columns: minmax(0, 120px) minmax(0, 1fr) !important; }
  main:has(> div > iframe[title=TrustRoom]) { padding: 0; min-height: 0; }
  main:has(> div > iframe[title=TrustRoom]) > div:not(:has(> iframe)) { display: none; }
  main > div:has(> iframe[title=TrustRoom]) { min-height: 0 !important; border-radius: 0; box-shadow: none; }

  aside[aria-label=TrustRoom] { inset: 0 !important; width: 100% !important; height: 100dvh; border: 0; border-radius: 0; z-index: 60; }
  aside[aria-label=TrustRoom] > header { padding: 8px 8px 8px 16px; min-height: 56px; box-sizing: border-box; }

  #root > div:has(> main > form) { flex-direction: column; }
  #root > div > aside:has(+ main > form) { width: auto; flex-direction: row; align-items: baseline; gap: 12px; padding: 16px 20px; }
  #root > div > aside:has(+ main > form) > span:first-child { font-size: 30px; }
  #root > div > main > form { width: 100%; max-width: 420px; box-sizing: border-box; padding: 24px 20px; }
  #root > div > main:has(> form) { align-items: flex-start; }
}

@media (max-width: 480px) {
  div:has(> main > div > iframe[title=TrustRoom]) > footer { display: none; }
}

@keyframes tr-glow { 0% { box-shadow: 0 0 0 0 rgb(46 107 102 / 0); } 25% { box-shadow: 0 0 0 3px #2e6b66, 0 0 22px 4px rgb(46 107 102 / 0.55); } 100% { box-shadow: 0 0 0 0 rgb(46 107 102 / 0); } }
.tr-glow { border-radius: var(--radius); animation: tr-glow 1.5s ease-out 1; }
LATENT_CSS
RUN cat > /usr/share/nginx/html/latent-mobile.js <<'LATENT_JS'
(function () {
  var d = document, h = d.documentElement;
  var b = d.createElement("button");
  b.type = "button";
  b.className = "tr-menu";
  b.setAttribute("aria-label", "Toggle navigation");
  b.setAttribute("aria-expanded", "false");
  b.innerHTML =
    '<svg class="tr-burger" width="26" height="26" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><path d="M4 6h16M4 12h16M4 18h16"/></svg>' +
    '<svg class="tr-x" width="26" height="26" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><path d="M6 6l12 12M18 6L6 18"/></svg>';
  function setNav(open) {
    h.classList.toggle("tr-nav-open", open);
    b.setAttribute("aria-expanded", String(open));
  }
  b.addEventListener("click", function () { setNav(!h.classList.contains("tr-nav-open")); });
  d.body.appendChild(b);

  var swiss = d.createElement("span");
  swiss.className = "tr-swiss";
  swiss.innerHTML =
    '<button type="button" aria-expanded="false"><svg width="14" height="14" viewBox="0 0 32 32" aria-hidden="true"><rect width="32" height="32" fill="#d52b1e"/><path fill="#fff" d="M13 6h6v7h7v6h-7v7h-6v-7H6v-6h7z"/></svg>Your data stays inside your bank</button>' +
    '<span class="tr-pop" role="status">Apertus (Swiss AI) · bank&#39;s own servers · nothing leaves your bank.</span>';
  var sb = swiss.firstChild;
  function setPop(open) {
    swiss.classList.toggle("tr-open", open);
    sb.setAttribute("aria-expanded", String(open));
  }
  sb.addEventListener("click", function () { setPop(!swiss.classList.contains("tr-open")); });

  // Demo mode (presenter control): the room resets all demo data and starts the timed reminder; the page then reloads.
  var DEMO = "latent-demo", trOrigin = "";
  try { trOrigin = new URL((window.TRUSTROOM_CONFIG || {}).trustroomUrl).origin; } catch (e) {}
  var demo = d.createElement("button");
  demo.type = "button";
  demo.className = "tr-demo";
  demo.title = "Presenter control: reset all demo data and start demo mode";
  var demoLabel = '<svg width="10" height="10" viewBox="0 0 10 10" aria-hidden="true"><path d="M2 1l7 4-7 4z" fill="currentColor"/></svg>Start demo';
  demo.innerHTML = demoLabel;
  var demoTimer = 0;
  function frames() { return [].slice.call(d.querySelectorAll("iframe[title=TrustRoom]")); }
  function roomFrame() { return d.querySelector("main > div > iframe[title=TrustRoom]") || frames()[0]; }
  function toRoom(type, payload) {
    frames().forEach(function (f) { if (f.contentWindow) f.contentWindow.postMessage({ protocol: DEMO, type: type, payload: payload || {} }, trOrigin || "*"); });
  }
  demo.addEventListener("click", function () {
    var f = roomFrame();
    if (!f || !f.contentWindow || demo.disabled) return;
    var m = /[?&]demo_delay=(\d+)/.exec(location.search);
    demo.disabled = true;
    demo.textContent = "Starting…";
    f.contentWindow.postMessage({ protocol: DEMO, type: "start", payload: { delay: m ? Number(m[1]) : null } }, trOrigin || "*");
    clearTimeout(demoTimer);
    demoTimer = setTimeout(function () { demo.disabled = false; demo.innerHTML = demoLabel; demo.title = "Start did not answer, try again"; }, 20000);
  });
  var bellExtra = 0;
  function bell() {
    var btn = [].slice.call(d.querySelectorAll("header button")).filter(function (b) { return /Notifications/.test(b.textContent || ""); })[0];
    return btn ? btn.querySelector("span + span") : null;
  }
  function applyBell(ring) {
    var b = bell();
    if (!b || !bellExtra) return;
    if (!b.dataset.trBase) b.dataset.trBase = b.textContent || "0";
    var want = String((parseInt(b.dataset.trBase, 10) || 0) + bellExtra);
    if (b.textContent !== want) b.textContent = want;
    if (ring) { b.classList.remove("tr-ring"); void b.offsetWidth; b.classList.add("tr-ring"); }
  }
  window.addEventListener("message", function (e) {
    var x = e.data;
    if (!x || x.protocol !== DEMO || (trOrigin && e.origin !== trOrigin)) return;
    if (!frames().some(function (f) { return f.contentWindow === e.source; })) return;
    if (x.type === "started") { clearTimeout(demoTimer); location.reload(); }
    else if (x.type === "start-failed") { clearTimeout(demoTimer); demo.disabled = false; demo.innerHTML = demoLabel; demo.title = "Start failed: " + ((x.payload && x.payload.message) || "error"); }
    else if (x.type === "reminder" && !bellExtra) { bellExtra = 1; applyBell(true); }
  });

  d.addEventListener("click", function (e) {
    var t = e.target;
    var rb = t.closest && t.closest("footer > button");
    if (rb && rb !== demo && /Reset demo data/.test(rb.textContent || "")) toRoom("stop");
    if (swiss.classList.contains("tr-open") && !swiss.contains(t)) setPop(false);
    if (!h.classList.contains("tr-nav-open") || b.contains(t)) return;
    if (!t.closest("nav") || t.closest("nav a")) setNav(false);
  });
  d.addEventListener("keydown", function (e) {
    if (e.key === "Escape") { setNav(false); setPop(false); }
  });


  // After "Add to dashboard" the room opens /dashboard/<id>?highlight=<widget>: scroll to the new widget and let it glow.
  // Tiles carry no widget id in the DOM, so the newest TrustRoom widget (first tile) is the target.
  var hl = "", hlTimer = 0;
  function tile() {
    var t = d.querySelector('main [class*="_grid_"] > [class*="_tile_"]');
    return t && /^\s*TrustRoom/.test(t.textContent || "") ? t : null;
  }
  function highlight() {
    var m = /[?&]highlight=([^&]+)/.exec(location.search);
    if (!m || m[1] === hl) return;
    var t = tile();
    if (!t) return;
    hl = m[1];
    clearTimeout(hlTimer);
    hlTimer = setTimeout(function () {
      t = tile() || t;
      t.scrollIntoView({ behavior: "smooth", block: "center" });
      t.classList.add("tr-glow");
      setTimeout(function () { t.classList.remove("tr-glow"); }, 1600);
      try { history.replaceState(history.state, "", location.pathname + location.hash); } catch (e) {}
    }, 900);
  }

  var queued = false;
  function place() {
    queued = false;
    var frame = d.querySelector("main > div > iframe[title=TrustRoom]");
    var footer = frame && d.querySelector("main ~ footer");
    if (footer && swiss.parentNode !== footer) footer.appendChild(swiss);
    else if (!footer && swiss.parentNode) swiss.parentNode.removeChild(swiss);
    if (footer && demo.parentNode !== footer) footer.appendChild(demo);
    else if (!footer && demo.parentNode) demo.parentNode.removeChild(demo);
    applyBell(false);
  }
  new MutationObserver(function () {
    if (!queued) { queued = true; requestAnimationFrame(place); }
    if (location.search.indexOf("highlight=") >= 0) highlight();
  }).observe(d.getElementById("root") || d.body, { childList: true, subtree: true });
  place();
  highlight();
})();
LATENT_JS
COPY docker-config.sh /docker-entrypoint.d/40-trustroom-config.sh
RUN chmod +x /docker-entrypoint.d/40-trustroom-config.sh
ENV API_URL=http://localhost:8000/api \
    TRUSTROOM_URL=""
EXPOSE 8090

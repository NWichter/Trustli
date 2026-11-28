(function () {
  var q = new URLSearchParams(location.search);
  var body = document.body;
  var slides = [].slice.call(document.querySelectorAll(".slide"));
  var one = parseInt(q.get("slide") || "", 10);
  if (one) {
    body.classList.add("single");
    if (slides[one - 1]) {
      slides[one - 1].classList.add("on");
      if (!q.has("still")) {
        void slides[one - 1].offsetWidth;
        slides[one - 1].classList.add("play");
      }
    }
    return;
  }
  if (q.has("print")) return;
  if (q.has("all") || innerWidth < 900) {
    body.classList.add("all");
    var zoom = function () {
      body.style.setProperty("--z", Math.min(1, innerWidth / 1920));
    };
    zoom();
    addEventListener("resize", zoom);
    return;
  }

  var cur = -1;
  var cnt = document.querySelector(".cnt"),
    bar = document.querySelector(".prog i");
  body.classList.add("present");
  function fit() {
    body.style.setProperty(
      "--k",
      Math.min(innerWidth / 1920, innerHeight / 1080),
    );
  }
  fit();
  addEventListener("resize", fit);
  function pad(n) {
    return (n < 10 ? "0" : "") + n;
  }
  function show(i) {
    i = Math.max(0, Math.min(slides.length - 1, i));
    if (i === cur) return;
    if (cur >= 0) slides[cur].classList.remove("on", "play");
    cur = i;
    var s = slides[cur];
    s.classList.add("on");
    [].forEach.call(s.querySelectorAll("img[data-anim]"), function (img) {
      if (!matchMedia("(prefers-reduced-motion: reduce)").matches)
        img.src = img.getAttribute("data-anim");
    });
    void s.offsetWidth;
    s.classList.add("play");
    phoneFit();
    cnt.textContent = pad(cur + 1) + " / " + pad(slides.length);
    body.classList.toggle("first", cur === 0);
    var nt = document.querySelector(".notes");
    if (nt) nt.textContent = s.getAttribute("data-notes") || "";
    bar.style.width = ((cur + 1) / slides.length) * 100 + "%";
    if (location.hash !== "#" + (cur + 1))
      history.replaceState(null, "", "#" + (cur + 1));
  }
  function go(d) {
    show(cur + d);
  }
  function demoFull() {
    body.classList.toggle("demomax");
    phoneFit();
  }
  var df = document.querySelector(".demoframe");
  var pbtn = document.querySelector(".pbtn");
  function phoneFit() {
    if (!df) return;
    var s = Math.min(1, (df.offsetHeight - 56) / 844, (df.offsetWidth - 56) / 390);
    df.style.setProperty("--ps", Math.max(0.3, s));
  }
  function phoneToggle() {
    if (!df) return;
    var on = df.classList.toggle("phone");
    phoneFit();
    if (pbtn) {
      pbtn.textContent = on ? "Desktop (P)" : "Phone (P)";
      pbtn.setAttribute("aria-pressed", on ? "true" : "false");
    }
  }
  addEventListener("resize", phoneFit);
  // While the demo has the focus, the deck keys go to the e-banking (typing the login must work).
  // Esc always leaves the enlarged demo, also with the focus inside it: the e-banking (same origin) gets a
  // listener after every load, the embedded TrustRoom (other origin) posts "trustroom:escape" to the top window.
  function exitDemo() {
    if (!body.classList.contains("demomax")) return;
    body.classList.remove("demomax");
    phoneFit();
    var f = document.querySelector(".demoframe iframe");
    if (f) f.blur();
    window.focus();
  }
  addEventListener("message", function (e) {
    if (e.data && e.data.type === "trustroom:escape") exitDemo();
  });
  var dfr = document.querySelector(".demoframe iframe");
  function hookFrame() {
    try {
      var w = dfr.contentWindow;
      if (!w || w.__deckEsc) return;
      w.__deckEsc = true;
      w.addEventListener("keydown", function (e) {
        if (e.key === "Escape") exitDemo();
      });
    } catch (err) {}
  }
  if (dfr) {
    dfr.addEventListener("load", hookFrame);
    hookFrame();
  }
  var dbar = document.querySelector(".demobar");
  if (dbar) dbar.addEventListener("click", function (e) {
    e.stopPropagation();
    if (e.target.closest(".pbtn")) {
      phoneToggle();
      e.target.closest(".pbtn").blur();
      return;
    }
    demoFull();
  });
  function fs() {
    if (document.fullscreenElement) document.exitFullscreen();
    else if (document.documentElement.requestFullscreen)
      document.documentElement.requestFullscreen();
  }
  var idle;
  addEventListener("mousemove", function () {
    body.classList.remove("idle");
    clearTimeout(idle);
    idle = setTimeout(function () {
      body.classList.add("idle");
    }, 2600);
  });
  function wake() {
    body.classList.remove("idle");
    clearTimeout(idle);
    idle = setTimeout(function () {
      body.classList.add("idle");
    }, 2600);
  }
  addEventListener("focusin", wake);
  addEventListener("keydown", function (e) {
    if (e.metaKey || e.ctrlKey || e.altKey) return;
    wake();
    var k = e.key;
    if (
      (k === " " || k === "Enter") &&
      e.target.closest &&
      e.target.closest("a, button, input, textarea, select, summary")
    )
      return;
    if (k === "ArrowRight" || k === "PageDown" || k === " " || k === "Enter") {
      e.preventDefault();
      go(1);
    } else if (k === "ArrowLeft" || k === "PageUp" || k === "Backspace") {
      e.preventDefault();
      go(-1);
    } else if (k === "Home") show(0);
    else if (k === "End") show(slides.length - 1);
    else if (k === "f" || k === "F") fs();
    else if (k === "b" || k === "B") body.classList.toggle("fallback");
    else if (k === "e" || k === "E") demoFull();
    else if (k === "Escape") exitDemo();
    else if (k === "p" || k === "P") phoneToggle();
    else if (k === "n" || k === "N") body.classList.toggle("shownotes");
    else if (k === "r" || k === "R") {
      var fr = document.querySelector(".demoframe iframe");
      if (fr) fr.src = fr.src;
    }
  });
  document.querySelector(".ctl").addEventListener("click", function (e) {
    var b = e.target.closest("button");
    if (!b) return;
    e.stopPropagation();
    if (b.hasAttribute("data-fs")) fs();
    else go(+b.dataset.go);
  });
  addEventListener("click", function (e) {
    if (e.button !== 0 || e.target.closest("a,button,.ctl")) return;
    if (String(getSelection())) return;
    go(e.clientX < innerWidth / 3 ? -1 : 1);
  });
  var tx = null;
  addEventListener(
    "touchstart",
    function (e) {
      tx = e.touches[0].clientX;
    },
    { passive: true },
  );
  addEventListener("touchend", function (e) {
    if (tx === null) return;
    var dx = e.changedTouches[0].clientX - tx;
    tx = null;
    if (Math.abs(dx) > 40) go(dx < 0 ? 1 : -1);
  });
  addEventListener("hashchange", function () {
    show((parseInt(location.hash.slice(1), 10) || 1) - 1);
  });
  show((parseInt(location.hash.slice(1), 10) || 1) - 1);
  idle = setTimeout(function () {
    body.classList.add("idle");
  }, 3500);
})();

/* ═══════════════════════════════════════════════════════════════
   MAISON CÉCILE — interaction engine
   Transform/opacity only. No dependencies.
   ═══════════════════════════════════════════════════════════════ */
(function () {
  'use strict';

  var doc = document;
  var root = doc.documentElement;
  var page = doc.getElementById('page');
  var reduced = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  var coarse = window.matchMedia('(hover: none), (pointer: coarse)').matches;

  root.classList.remove('no-js');

  /* ── helpers ───────────────────────────────────────────────── */
  function $(sel, ctx) { return (ctx || doc).querySelector(sel); }
  function $$(sel, ctx) { return Array.prototype.slice.call((ctx || doc).querySelectorAll(sel)); }
  function clamp(v, a, b) { return v < a ? a : (v > b ? b : v); }

  /* ══════════════════════════════════════════════════════════
     1. LOADER
     ══════════════════════════════════════════════════════════ */
  var loader = doc.getElementById('loader');
  function dismissLoader() {
    if (!loader || loader.classList.contains('is-gone')) return;
    loader.classList.add('is-gone');
    setTimeout(function () { loader.setAttribute('hidden', ''); }, 900);
  }
  if (loader) {
    if (doc.readyState === 'complete') setTimeout(dismissLoader, 420);
    else window.addEventListener('load', function () { setTimeout(dismissLoader, 520); });
    setTimeout(dismissLoader, 2600); // hard safety net
  }

  /* ══════════════════════════════════════════════════════════
     2. SMOOTH SCROLL (lerp on a fixed wrapper)
     ══════════════════════════════════════════════════════════ */
  var smooth = false;
  var target = 0, current = 0, ticking = false;

  function canSmooth() {
    return !reduced && !coarse && window.innerWidth > 760 && page !== null;
  }

  function enableSmooth() {
    root.classList.add('js-smooth');
    smooth = true;
    current = target = window.scrollY;
    syncHeight();
    window.addEventListener('scroll', onScroll, { passive: true });
    window.addEventListener('resize', syncHeight);
    if ('ResizeObserver' in window) {
      new ResizeObserver(syncHeight).observe(page);
    } else {
      window.addEventListener('resize', syncHeight);
    }
    raf();
  }

  function disableSmooth() {
    root.classList.remove('js-smooth');
    smooth = false;
    doc.body.style.height = '';
    page.style.transform = '';
    window.removeEventListener('scroll', onScroll);
  }

  function onScroll() {
    target = window.scrollY;
    if (!ticking) { ticking = true; requestAnimationFrame(raf); }
  }

  function syncHeight() {
    if (!smooth || !page) return;
    var h = page.offsetHeight;
    if (h > 0) doc.body.style.height = h + 'px';
  }

  function raf() {
    if (!smooth) { ticking = false; return; }
    var diff = target - current;
    current += diff * 0.09;
    if (Math.abs(diff) < 0.12) current = target;
    page.style.transform = 'translate3d(0,' + (-current).toFixed(2) + 'px,0)';
    ticking = false;
    if (Math.abs(target - current) > 0.12) { ticking = true; requestAnimationFrame(raf); }
  }

  if (canSmooth()) enableSmooth();

  /* offset of an element inside the transformed wrapper */
  function offsetWithin(el) {
    var y = 0, n = el;
    while (n && n !== page) { y += n.offsetTop; n = n.offsetParent; }
    return y;
  }

  function scrollToId(hash) {
    var el = doc.querySelector(hash);
    if (!el) return;
    var head = $('[data-scroll-offset]') ? 0 : 0;
    var top = offsetWithin(el) - 74;
    if (top < 0) top = 0;
    window.scrollTo({ top: top, behavior: reduced ? 'auto' : 'smooth' });
    void head;
  }

  $$('a[href^="#"]').forEach(function (a) {
    a.addEventListener('click', function (e) {
      var href = a.getAttribute('href');
      if (!href || href === '#' || href.length < 2) return;
      var el = doc.querySelector(href);
      if (!el) return;
      e.preventDefault();
      closeMenu();
      scrollToId(href);
      if (history.replaceState) history.replaceState(null, '', href);
    });
  });

  /* ══════════════════════════════════════════════════════════
     3. REVEAL ON SCROLL
     ══════════════════════════════════════════════════════════ */
  var revealEls = $$('.reveal');
  revealEls.forEach(function (el) {
    if (el.dataset.delay) el.style.setProperty('--d', el.dataset.delay);
  });

  if ('IntersectionObserver' in window && !reduced) {
    var io = new IntersectionObserver(function (entries) {
      entries.forEach(function (entry) {
        if (entry.isIntersecting) {
          entry.target.classList.add('is-in');
          io.unobserve(entry.target);
        }
      });
    }, { threshold: 0.1, rootMargin: '0px 0px -6% 0px' });
    revealEls.forEach(function (el) { io.observe(el); });
  } else {
    revealEls.forEach(function (el) { el.classList.add('is-in'); });
  }

  /* ══════════════════════════════════════════════════════════
     4. PARALLAX (transform only)
     ══════════════════════════════════════════════════════════ */
  var parallaxEls = $$('[data-parallax]');
  function updateParallax() {
    var vh = window.innerHeight;
    for (var i = 0; i < parallaxEls.length; i++) {
      var el = parallaxEls[i];
      var r = el.getBoundingClientRect();
      if (r.bottom < -200 || r.top > vh + 200) continue;
      var mid = r.top + r.height / 2;
      var delta = (vh / 2 - mid) / vh;
      var amt = parseFloat(el.getAttribute('data-parallax')) || 0.1;
      var y = clamp(delta * amt * vh, -amt * vh * 0.6, amt * vh * 0.6);
      el.style.setProperty('--py', y.toFixed(2) + 'px');
    }
  }

  /* ══════════════════════════════════════════════════════════
     5. PROGRESS + MASTHEAD STATE
     ══════════════════════════════════════════════════════════ */
  var progress = doc.getElementById('progress');
  var masthead = doc.getElementById('masthead');
  function updateChrome() {
    var max = Math.max(1, doc.documentElement.scrollHeight - window.innerHeight);
    var p = clamp(window.scrollY / max, 0, 1);
    if (progress) progress.firstElementChild.style.width = (p * 100).toFixed(2) + '%';
    if (masthead) masthead.classList.toggle('is-stuck', window.scrollY > 40);
  }

  /* ══════════════════════════════════════════════════════════
     6. PROJECT PANELS
     ══════════════════════════════════════════════════════════ */
  $$('.project__toggle').forEach(function (btn) {
    var article = btn.closest('.project');
    var label = $('.project__toggle-txt', btn);
    btn.addEventListener('click', function () {
      var open = btn.getAttribute('aria-expanded') === 'true';
      btn.setAttribute('aria-expanded', open ? 'false' : 'true');
      article.classList.toggle('is-open', !open);
      if (label) label.textContent = open ? 'Ouvrir la fiche' : 'Refermer la fiche';
      if (!open) {
        setTimeout(function () {
          syncHeight();
          updateParallax();
        }, 60);
      } else {
        syncHeight();
      }
    });
  });

  /* ══════════════════════════════════════════════════════════
     7. MOBILE INDEX PANEL
     ══════════════════════════════════════════════════════════ */
  var menuToggle = doc.getElementById('menuToggle');
  var menuPanel = doc.getElementById('menuPanel');
  var menuOpen = false;

  function openMenu() {
    if (!menuPanel) return;
    menuPanel.hidden = false;
    // force reflow so the transition runs
    void menuPanel.offsetWidth;
    menuPanel.classList.add('is-open');
    menuOpen = true;
    menuToggle.setAttribute('aria-expanded', 'true');
    doc.documentElement.style.overflow = 'hidden';
  }
  function closeMenu() {
    if (!menuPanel || !menuOpen) return;
    menuPanel.classList.remove('is-open');
    menuOpen = false;
    menuToggle.setAttribute('aria-expanded', 'false');
    doc.documentElement.style.overflow = '';
    setTimeout(function () { if (!menuOpen) menuPanel.hidden = true; }, 520);
  }
  if (menuToggle) {
    menuToggle.addEventListener('click', function () {
      if (menuOpen) { closeMenu(); } else { openMenu(); }
    });
  }
  doc.addEventListener('keydown', function (e) {
    if (e.key === 'Escape' && menuOpen) { closeMenu(); menuToggle.focus(); }
  });

  /* ══════════════════════════════════════════════════════════
     8. COPY TO CLIPBOARD
     ══════════════════════════════════════════════════════════ */
  function flash(el, msg) {
    var note = doc.getElementById('copyNote');
    if (note) note.textContent = msg || 'copié ✿';
    el.classList.add('is-copied');
    setTimeout(function () { el.classList.remove('is-copied'); }, 1800);
  }
  $$('[data-copy]').forEach(function (btn) {
    btn.addEventListener('click', function () {
      var value = btn.getAttribute('data-copy');
      var done = function () { flash(btn, value + ' — copié ✿'); };
      if (navigator.clipboard && navigator.clipboard.writeText) {
        navigator.clipboard.writeText(value).then(done, function () { flash(btn, value); });
      } else {
        var ta = doc.createElement('textarea');
        ta.value = value;
        ta.setAttribute('readonly', '');
        ta.style.position = 'fixed';
        ta.style.opacity = '0';
        doc.body.appendChild(ta);
        ta.select();
        try { doc.execCommand('copy'); } catch (err) { /* no-op */ }
        doc.body.removeChild(ta);
        done();
      }
    });
  });

  /* ══════════════════════════════════════════════════════════
     9. LETTER SIGN-UP
     ══════════════════════════════════════════════════════════ */
  var form = doc.getElementById('subscribeForm');
  if (form) {
    form.addEventListener('submit', function (e) {
      e.preventDefault();
      var input = doc.getElementById('email');
      var note = doc.getElementById('subscribeNote');
      var value = (input.value || '').trim();
      var ok = /^[^\s@]+@[^\s@]+\.[^\s@]{2,}$/.test(value);
      if (!ok) {
        if (note) note.textContent = 'une adresse valide, s’il vous plaît ✿';
        input.focus();
        return;
      }
      if (note) note.textContent = 'merci ! la prochaine lettre part en octobre ✿';
      input.value = '';
    });
  }

  /* ══════════════════════════════════════════════════════════
     10. CURSOR
     ══════════════════════════════════════════════════════════ */
  var cursor = doc.getElementById('cursor');
  if (cursor && !coarse && !reduced) {
    var cx = window.innerWidth / 2, cy = window.innerHeight / 2, tx = cx, ty = cy;
    doc.addEventListener('mousemove', function (e) {
      tx = e.clientX; ty = e.clientY;
      cursor.classList.add('is-on');
    });
    (function loop() {
      cx += (tx - cx) * 0.18;
      cy += (ty - cy) * 0.18;
      cursor.style.transform = 'translate3d(' + cx.toFixed(1) + 'px,' + cy.toFixed(1) + 'px,0)';
      requestAnimationFrame(loop);
    })();
    var hotSel = 'a, button, input, .project__media, .polaroid, .service';
    doc.addEventListener('mouseover', function (e) {
      var hot = e.target.closest && e.target.closest(hotSel);
      cursor.classList.toggle('is-hot', !!hot);
    });
  }

  /* ══════════════════════════════════════════════════════════
     11. MISC
     ══════════════════════════════════════════════════════════ */
  var yearEl = doc.getElementById('year');
  if (yearEl) yearEl.textContent = String(new Date().getFullYear());

  /* ══════════════════════════════════════════════════════════
     12. MAIN LOOP
     ══════════════════════════════════════════════════════════ */
  var queued = false;
  function frame() {
    updateParallax();
    updateChrome();
    queued = false;
  }
  function request() {
    if (!queued) { queued = true; requestAnimationFrame(frame); }
  }
  window.addEventListener('scroll', request, { passive: true });
  window.addEventListener('resize', function () {
    if (canSmooth() && !smooth) enableSmooth();
    if (!canSmooth() && smooth) disableSmooth();
    request();
  });

  updateParallax();
  updateChrome();
  window.addEventListener('load', function () { syncHeight(); request(); });
  if (doc.fonts && doc.fonts.ready) {
    doc.fonts.ready.then(function () { syncHeight(); request(); });
  }
  setTimeout(function () { syncHeight(); request(); }, 400);
})();

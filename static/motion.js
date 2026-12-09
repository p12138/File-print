'use strict';

/* File-print · 交互动效脚本（与 app.js 解耦，只读 DOM） */

(function () {
  const FOLLOW_SELECTOR = '.btn, .btn-glass, .channel-test, .pp-tool, .pp-nav, .card-more, .seg-btn, .text-button';
  const PULL_SELECTOR = '.btn, .btn-glass, .channel-test, .pp-tool, .card-more';
  const PULL_MAX = 3.2;

  /* ---------- 1/2 · 指针跟随与吸附 ---------- */

  let activeEl = null;
  let frame = 0;
  let lastPoint = null;

  function reset(el) {
    if (!el) return;
    el.style.setProperty('--pull-x', '0px');
    el.style.setProperty('--pull-y', '0px');
    el.style.setProperty('--mx', '50%');
    el.style.setProperty('--my', '50%');
  }

  function paint() {
    frame = 0;
    const el = activeEl;
    const point = lastPoint;
    if (!el || !point || !el.isConnected) return;
    const rect = el.getBoundingClientRect();
    if (rect.width < 1 || rect.height < 1) return;
    const relX = (point.x - rect.left) / rect.width;
    const relY = (point.y - rect.top) / rect.height;
    el.style.setProperty('--mx', `${(relX * 100).toFixed(1)}%`);
    el.style.setProperty('--my', `${(relY * 100).toFixed(1)}%`);
    if (el.matches(PULL_SELECTOR)) {
      const pullX = (relX - 0.5) * 2 * PULL_MAX;
      const pullY = (relY - 0.5) * 2 * PULL_MAX * 0.6;
      el.style.setProperty('--pull-x', `${pullX.toFixed(2)}px`);
      el.style.setProperty('--pull-y', `${pullY.toFixed(2)}px`);
    }
  }

  function schedule() {
    if (frame) return;
    frame = window.requestAnimationFrame(paint);
  }

  document.addEventListener(
    'pointermove',
    (event) => {
      if (event.pointerType === 'touch') return;
      const target = event.target instanceof Element ? event.target.closest(FOLLOW_SELECTOR) : null;
      if (target !== activeEl) {
        reset(activeEl);
        activeEl = target;
      }
      if (!activeEl) return;
      lastPoint = { x: event.clientX, y: event.clientY };
      schedule();
    },
    { passive: true },
  );

  document.addEventListener(
    'pointerleave',
    () => {
      reset(activeEl);
      activeEl = null;
    },
    { passive: true },
  );

  document.addEventListener(
    'pointerout',
    (event) => {
      if (!activeEl) return;
      const related = event.relatedTarget;
      if (related && related instanceof Element && activeEl.contains(related)) return;
      if (related === activeEl) return;
      reset(activeEl);
      activeEl = null;
    },
    { passive: true },
  );

  /* ---------- 2 · 按压回弹 ---------- */

  function release(el) {
    if (!el) return;
    el.classList.remove('is-release');
    void el.offsetWidth;
    el.classList.add('is-release');
    window.setTimeout(() => el.classList.remove('is-release'), 440);
  }

  document.addEventListener(
    'pointerup',
    (event) => {
      const target = event.target instanceof Element ? event.target.closest(FOLLOW_SELECTOR) : null;
      if (target) release(target);
    },
    { passive: true },
  );

  document.addEventListener('pointercancel', () => {
    document.querySelectorAll('.is-release').forEach((el) => el.classList.remove('is-release'));
  });

  /* ---------- 5/8 · 分段控件滑动底板 ---------- */

  function ensureThumb(segmented) {
    let thumb = segmented.querySelector(':scope > .seg-thumb');
    if (!thumb) {
      thumb = document.createElement('span');
      thumb.className = 'seg-thumb';
      thumb.setAttribute('aria-hidden', 'true');
      segmented.insertBefore(thumb, segmented.firstChild);
    }
    return thumb;
  }

  function syncThumb(segmented) {
    const thumb = ensureThumb(segmented);
    const active = segmented.querySelector('.seg-btn.is-active');
    if (!active) {
      thumb.style.width = '0px';
      thumb.style.opacity = '0';
      return;
    }
    thumb.style.opacity = '1';
    thumb.style.width = `${active.offsetWidth}px`;
    thumb.style.transform = `translateX(${active.offsetLeft - 2}px)`;
    const compact = segmented.classList.contains('compact');
    thumb.style.height = compact ? '36px' : '30px';
  }

  function syncAll() {
    document.querySelectorAll('.segmented').forEach(syncThumb);
  }

  document.addEventListener('click', () => window.requestAnimationFrame(syncAll), true);

  document.querySelectorAll('.segmented').forEach((segmented) => {
    ensureThumb(segmented);
    segmented.addEventListener('click', (event) => {
      const button = event.target.closest('.seg-btn');
      if (!button) return;
      window.requestAnimationFrame(() => {
        syncThumb(segmented);
        button.classList.remove('is-pulse');
        void button.offsetWidth;
        button.classList.add('is-pulse');
        window.setTimeout(() => button.classList.remove('is-pulse'), 540);
      });
    });
  });

  if (document.fonts && document.fonts.ready) {
    document.fonts.ready.then(syncAll);
  }

  window.addEventListener('load', syncAll);
  window.setTimeout(syncAll, 60);

  if (typeof ResizeObserver === 'function') {
    const observer = new ResizeObserver((entries) => {
      for (const entry of entries) {
        const segmented = entry.target;
        if (segmented.classList && segmented.classList.contains('segmented')) syncThumb(segmented);
      }
    });
    document.querySelectorAll('.segmented').forEach((segmented) => observer.observe(segmented));
  }

  window.addEventListener('resize', () => {
    window.clearTimeout(syncAll.timer);
    syncAll.timer = window.setTimeout(syncAll, 140);
  });

  /* ---------- 6 · 按钮状态确认 ---------- */

  function flash(button, ok) {
    if (!button) return;
    button.classList.remove('is-success', 'is-error');
    const old = button.querySelector('.btn-check');
    if (old) old.remove();
    if (ok) {
      button.classList.add('is-success');
      const check = document.createElement('span');
      check.className = 'btn-check';
      check.textContent = '✓';
      button.appendChild(check);
    } else {
      button.classList.add('is-error');
    }
    window.clearTimeout(flash.timer || 0);
    flash.timer = window.setTimeout(() => {
      button.classList.remove('is-success', 'is-error');
      const check = button.querySelector('.btn-check');
      if (check) check.remove();
    }, 1600);
  }

  document.addEventListener('pdfprint:done', (event) => {
    const detail = event.detail || {};
    if (detail.kind === 'build') flash(document.getElementById('buildBtn'), Boolean(detail.ok));
    else if (detail.kind === 'print') flash(document.getElementById('printBtn'), Boolean(detail.ok));
    else if (detail.kind === 'test') flash(document.getElementById('testPrintBtn'), Boolean(detail.ok));
  });

  /* ---------- 7 · 预览图从等待到完成的过渡 ---------- */

  const previewImg = document.getElementById('previewImg');
  if (previewImg) {
    const markLoaded = () => previewImg.classList.add('is-loaded');
    previewImg.addEventListener('load', markLoaded);
    if (previewImg.complete && previewImg.naturalWidth) markLoaded();
    new MutationObserver(() => {
      previewImg.classList.remove('is-loaded');
      if (previewImg.complete && previewImg.naturalWidth) markLoaded();
    }).observe(previewImg, { attributes: true, attributeFilter: ['src'] });
  }

  const ppImage = document.getElementById('ppImage');
  if (ppImage) {
    ppImage.addEventListener('load', () => ppImage.classList.add('is-loaded'));
    new MutationObserver(() => {
      if (ppImage.hidden) {
        ppImage.classList.remove('is-loaded');
        return;
      }
      if (ppImage.complete && ppImage.naturalWidth) ppImage.classList.add('is-loaded');
    }).observe(ppImage, { attributes: true, attributeFilter: ['hidden', 'src'] });
  }

  /* ---------- 8 · 卡片操作菜单的层叠与关闭辅助 ---------- */

  document.addEventListener('keydown', (event) => {
    if (event.key !== 'Escape') return;
    document.querySelectorAll('.card-more-wrap.is-open').forEach((wrap) => {
      wrap.classList.remove('is-open');
      const trigger = wrap.querySelector('.card-more');
      const menu = wrap.querySelector('.card-menu');
      if (trigger) trigger.setAttribute('aria-expanded', 'false');
      if (menu) menu.hidden = true;
    });
  });

  /* ---------- 9 · 滚动列表时保持菜单不飘 ---------- */

  const fileList = document.getElementById('fileList');
  if (fileList) {
    fileList.addEventListener(
      'scroll',
      () => {
        document.querySelectorAll('.card-more-wrap.is-open').forEach((wrap) => {
          wrap.classList.remove('is-open');
          const menu = wrap.querySelector('.card-menu');
          if (menu) menu.hidden = true;
        });
      },
      { passive: true },
    );
  }
})();

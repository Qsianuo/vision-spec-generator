/* 场景导览：机位预设 + 平滑镜头 + 自动环绕
 * 独立于页面业务逻辑，只通过 getCam/applyCam/setView 三个接口操作相机。
 * 页面只需提供 presets（id/label/view/target）即可获得按钮、数字键与 R 自动环绕。
 */
(function () {
  'use strict';

  function easeInOutCubic(t) {
    return t < 0.5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2;
  }

  function create(options) {
    var bar = options.bar;
    var presets = options.presets || [];
    var getCam = options.getCam;
    var applyCam = options.applyCam;
    var setView = options.setView;
    var getView = options.getView;
    var autoSpeed = options.autoSpeed || 0.16;
    var defaultDuration = options.tweenDuration || 0.65;
    if (!bar || !presets.length || !getCam || !applyCam) {
      throw new Error('SceneTour: 缺少导览容器、机位配置或相机接口');
    }

    var state = {
      tween: null,
      auto: false,
      activeId: '',
      last: 0,
      raf: 0,
      buttons: new Map()
    };

    function makeButton(id, num, label, onClick) {
      var btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'tour-btn';
      btn.dataset.tourId = id;
      btn.innerHTML = '<span class="num">' + num + '</span>' + label;
      btn.addEventListener('click', onClick);
      bar.appendChild(btn);
      state.buttons.set(id, btn);
      return btn;
    }

    function buildUI() {
      bar.innerHTML = '';
      presets.forEach(function (p, i) {
        makeButton(p.id, String(i + 1), p.label, function () { go(p.id); });
      });
      makeButton('auto', 'R', '自动环绕', toggleAuto);
    }

    function setActive(id) {
      state.activeId = id;
      state.buttons.forEach(function (btn, key) {
        var on = key === id || (key === 'auto' && state.auto);
        btn.classList.toggle('on', on);
      });
    }

    function snapshot(cam) {
      return {
        az: cam.az,
        el: cam.el,
        zoom: cam.zoom,
        look: cam.look.clone()
      };
    }

    function go(id) {
      var preset = null;
      for (var i = 0; i < presets.length; i++) {
        if (presets[i].id === id) { preset = presets[i]; break; }
      }
      if (!preset) return;
      state.auto = false;
      if (preset.view && typeof setView === 'function' && preset.view !== getView()) {
        setView(preset.view);
      }
      var cam = getCam();
      var target = preset.target(cam);
      state.tween = {
        from: snapshot(cam),
        to: target,
        elapsed: 0,
        duration: preset.duration || defaultDuration
      };
      setActive(id);
    }

    function tick(now) {
      if (!state.last) state.last = now;
      var dt = Math.min((now - state.last) / 1000, 0.05);
      state.last = now;
      var cam = getCam();
      var dirty = false;

      if (state.tween) {
        state.tween.elapsed += dt;
        var t = Math.min(1, state.tween.elapsed / state.tween.duration);
        var e = easeInOutCubic(t);
        var a = state.tween.from;
        var b = state.tween.to;
        cam.az = a.az + (b.az - a.az) * e;
        cam.el = a.el + (b.el - a.el) * e;
        cam.zoom = a.zoom + (b.zoom - a.zoom) * e;
        cam.look.lerpVectors(a.look, b.look, e);
        dirty = true;
        if (t >= 1) state.tween = null;
      } else if (state.auto) {
        cam.az += dt * autoSpeed;
        dirty = true;
      }

      if (dirty) applyCam();
      state.raf = requestAnimationFrame(tick);
    }

    function cancel() {
      state.tween = null;
      state.auto = false;
      setActive('');
    }

    function toggleAuto() {
      state.auto = !state.auto;
      state.tween = null;
      setActive(state.auto ? 'auto' : '');
    }

    function bindKeys() {
      window.addEventListener('keydown', function (e) {
        var tag = (e.target && e.target.tagName ? e.target.tagName : '').toLowerCase();
        if (tag === 'input' || tag === 'select' || tag === 'textarea' ||
            (e.target && e.target.isContentEditable)) return;
        if (e.key === 'r' || e.key === 'R') {
          e.preventDefault();
          toggleAuto();
          return;
        }
        var n = parseInt(e.key, 10);
        if (n >= 1 && n <= presets.length) {
          e.preventDefault();
          go(presets[n - 1].id);
        }
      });
    }

    buildUI();
    bindKeys();
    state.last = performance.now();
    state.raf = requestAnimationFrame(tick);

    return {
      go: go,
      cancel: cancel,
      toggleAuto: toggleAuto,
      getActive: function () { return state.activeId; },
      getPresets: function () { return presets.slice(); }
    };
  }

  window.SceneTour = { create: create };
})();
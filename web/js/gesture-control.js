/* 手势控制：摄像头 + MediaPipe HandLandmarker + 21 点骨架 + 少量稳定手势
 * 页面通过回调接收 rotate / zoom / explode / collapse 四个命令。
 * 资源全部本地化：/mediapipe/vision_bundle.mjs、/mediapipe/wasm/*、/mediapipe/hand_landmarker.task
 */
(function () {
  'use strict';

  var HAND_CONNECTIONS = [
    [0, 1], [1, 2], [2, 3], [3, 4],
    [0, 5], [5, 6], [6, 7], [7, 8],
    [5, 9], [9, 10], [10, 11], [11, 12],
    [9, 13], [13, 14], [14, 15], [15, 16],
    [13, 17], [17, 18], [18, 19], [19, 20],
    [0, 17]
  ];
  var TIPS = [8, 12, 16, 20];

  function dist(a, b) {
    var dx = a.x - b.x, dy = a.y - b.y;
    return Math.sqrt(dx * dx + dy * dy);
  }

  function handMetrics(lm) {
    var palm = Math.max(dist(lm[0], lm[9]), 1e-6);
    var sum = 0;
    for (var i = 0; i < TIPS.length; i++) sum += dist(lm[0], lm[TIPS[i]]);
    return { palm: palm, extension: sum / TIPS.length / palm };
  }

  function create(options) {
    var video = options.video;
    var canvas = options.canvas;
    var panel = options.panel;
    var statusEl = options.statusEl;
    var fpsEl = options.fpsEl;
    var handsEl = options.handsEl;
    var gestureEl = options.gestureEl;
    var onRotate = options.onRotate || function () {};
    var onZoom = options.onZoom || function () {};
    var onExplode = options.onExplode || function () {};
    var onCollapse = options.onCollapse || function () {};
    var onError = options.onError || function () {};
    var onStatus = options.onStatus || function () {};

    var active = false;
    var starting = false;
    var stream = null;
    var landmarker = null;
    var timer = 0;
    var lastVideoTime = -1;
    var lastHands = 0;
    var lastMid = null;
    var lastDist = null;
    var openFrames = 0;
    var fistFrames = 0;
    var stableOpen = false;
    var stableFist = false;
    var lastTrigger = 0;
    var frames = 0;
    var fpsAt = performance.now();
    var mockResult = null;
    var startSeq = 0;

    function setStatus(text) {
      if (statusEl) statusEl.textContent = text;
      onStatus(text);
    }

    function showPanel(show) {
      if (panel) panel.classList.toggle('show', !!show);
    }

    function clearCanvas() {
      if (!canvas) return;
      var ctx = canvas.getContext('2d');
      if (ctx) ctx.clearRect(0, 0, canvas.width, canvas.height);
    }

    function syncCanvas() {
      if (!canvas || !video) return;
      var w = video.videoWidth || 640;
      var h = video.videoHeight || 480;
      if (canvas.width !== w) canvas.width = w;
      if (canvas.height !== h) canvas.height = h;
    }

    function drawHands(result) {
      if (!canvas) return;
      syncCanvas();
      var ctx = canvas.getContext('2d');
      if (!ctx) return;
      ctx.clearRect(0, 0, canvas.width, canvas.height);
      if (!result || !result.landmarks) return;

      result.landmarks.forEach(function (lm, idx) {
        ctx.strokeStyle = idx === 0 ? 'rgba(196, 140, 255, .95)' : 'rgba(47, 211, 197, .92)';
        ctx.lineWidth = Math.max(2, canvas.width / 320);
        HAND_CONNECTIONS.forEach(function (pair) {
          var a = lm[pair[0]], b = lm[pair[1]];
          if (!a || !b) return;
          ctx.beginPath();
          ctx.moveTo((1 - a.x) * canvas.width, a.y * canvas.height);
          ctx.lineTo((1 - b.x) * canvas.width, b.y * canvas.height);
          ctx.stroke();
        });
        lm.forEach(function (p, i) {
          ctx.beginPath();
          ctx.fillStyle = i === 0 ? '#ffffff' : (TIPS.indexOf(i) >= 0 ? '#b7f7ef' : '#d7e2df');
          ctx.arc((1 - p.x) * canvas.width, p.y * canvas.height, i === 0 ? 4 : 2.6, 0, Math.PI * 2);
          ctx.fill();
        });
      });
    }

    function averagePoint(points) {
      var x = 0, y = 0;
      points.forEach(function (p) { x += p.x; y += p.y; });
      return { x: x / points.length, y: y / points.length };
    }

    function processResult(result, now) {
      var hands = result && result.landmarks ? result.landmarks.length : 0;
      if (handsEl) handsEl.textContent = hands + ' 手';
      if (!hands) {
        lastHands = 0;
        lastMid = null;
        lastDist = null;
        openFrames = 0;
        fistFrames = 0;
        stableOpen = false;
        stableFist = false;
        if (gestureEl) gestureEl.textContent = '—';
        drawHands(result);
        return;
      }

      drawHands(result);
      var metrics = result.landmarks.map(handMetrics);
      var open = false;
      var fist = false;
      metrics.forEach(function (m) {
        if (m.extension > 1.45) open = true;
        if (m.extension < 1.15) fist = true;
      });

      var label = hands >= 2 ? '双手' : (open ? '张开' : fist ? '握拳' : '跟踪');
      if (gestureEl) gestureEl.textContent = label;

      var centers = result.landmarks.map(function (lm) { return lm[9]; });
      var mid = averagePoint(centers);
      if (lastHands === hands && lastMid) {
        onRotate((mid.x - lastMid.x) * 2.2, (mid.y - lastMid.y) * 1.6);
      }
      lastMid = mid;
      lastHands = hands;

      if (hands >= 2) {
        var d = dist(result.landmarks[0][0], result.landmarks[1][0]);
        if (lastDist && d > 1e-6) onZoom(lastDist / d);
        lastDist = d;
      } else {
        lastDist = null;
      }

      if (open) {
        openFrames += 1;
        fistFrames = 0;
      } else if (fist) {
        fistFrames += 1;
        openFrames = 0;
      } else {
        openFrames = 0;
        fistFrames = 0;
      }

      if (openFrames >= 5 && !stableOpen && now - lastTrigger > 900) {
        stableOpen = true;
        lastTrigger = now;
        openFrames = 0;
        onExplode();
      }
      if (!open) stableOpen = false;

      if (fistFrames >= 5 && !stableFist && now - lastTrigger > 900) {
        stableFist = true;
        lastTrigger = now;
        fistFrames = 0;
        onCollapse();
      }
      if (!fist) stableFist = false;
    }

    function schedule() {
      if (!active) return;
      timer = setTimeout(detectOnce, 40);
    }

    function detectOnce() {
      if (!active) return;
      if (video && video.readyState >= 2 && landmarker) {
        try {
          var now = performance.now();
          if (video.currentTime !== lastVideoTime) {
            lastVideoTime = video.currentTime;
            var result = mockResult || landmarker.detectForVideo(video, now);
            processResult(result, now);
            frames += 1;
            if (now - fpsAt >= 1000) {
              var fps = Math.round(frames * 1000 / (now - fpsAt));
              if (fpsEl) fpsEl.textContent = fps + ' FPS';
              frames = 0;
              fpsAt = now;
            }
          }
        } catch (err) {
          setStatus('识别异常：' + String(err.message || err).slice(0, 48));
        }
      }
      schedule();
    }

    function cleanup() {
      if (timer) { clearTimeout(timer); timer = 0; }
      if (landmarker) {
        try { landmarker.close(); } catch (e) { /* 忽略关闭异常 */ }
        landmarker = null;
      }
      if (stream) {
        stream.getTracks().forEach(function (t) { t.stop(); });
        stream = null;
      }
      if (video) {
        try { video.pause(); } catch (e) { /* 忽略播放状态异常 */ }
        video.srcObject = null;
      }
      clearCanvas();
      if (fpsEl) fpsEl.textContent = '— FPS';
      if (handsEl) handsEl.textContent = '0 手';
      if (gestureEl) gestureEl.textContent = '—';
      lastVideoTime = -1;
      lastHands = 0;
      lastMid = null;
      lastDist = null;
      openFrames = fistFrames = 0;
      stableOpen = stableFist = false;
    }

    async function start() {
      if (active || starting) return true;
      var seq = ++startSeq;
      starting = true;
      showPanel(true);
      setStatus('正在打开摄像头…');
      try {
        if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
          throw new Error('当前浏览器不支持摄像头');
        }
        stream = await navigator.mediaDevices.getUserMedia({
          video: { width: { ideal: 960 }, height: { ideal: 540 }, facingMode: 'user' },
          audio: false
        });
        if (seq !== startSeq) {
          stream.getTracks().forEach(function (t) { t.stop(); });
          stream = null;
          return false;
        }
        video.srcObject = stream;
        await video.play();

        setStatus('正在加载手势模型…');
        var vision = await import('/mediapipe/vision_bundle.mjs');
        var fileset = await vision.FilesetResolver.forVisionTasks('/mediapipe/wasm');
        var baseOptions = {
          modelAssetPath: '/mediapipe/hand_landmarker.task',
          delegate: 'GPU'
        };
        try {
          landmarker = await vision.HandLandmarker.createFromOptions(fileset, {
            baseOptions: baseOptions,
            runningMode: 'VIDEO',
            numHands: 2,
            minHandDetectionConfidence: 0.5,
            minHandPresenceConfidence: 0.5,
            minTrackingConfidence: 0.5
          });
        } catch (gpuErr) {
          landmarker = await vision.HandLandmarker.createFromOptions(fileset, {
            baseOptions: {
              modelAssetPath: '/mediapipe/hand_landmarker.task',
              delegate: 'CPU'
            },
            runningMode: 'VIDEO',
            numHands: 2,
            minHandDetectionConfidence: 0.5,
            minHandPresenceConfidence: 0.5,
            minTrackingConfidence: 0.5
          });
        }

        if (seq !== startSeq) {
          try { landmarker.close(); } catch (closeErr) { /* 忽略关闭异常 */ }
          landmarker = null;
          cleanup();
          return false;
        }

        active = true;
        starting = false;
        setStatus('手势运行中');
        fpsAt = performance.now();
        frames = 0;
        detectOnce();
        return true;
      } catch (err) {
        if (seq !== startSeq) return false;
        starting = false;
        active = false;
        cleanup();
        showPanel(true);
        setStatus('启动失败：' + String(err.message || err).slice(0, 56));
        onError(err);
        return false;
      }
    }

    function stop() {
      startSeq += 1;
      active = false;
      starting = false;
      cleanup();
      showPanel(false);
      setStatus('未启用');
    }

    async function toggle() {
      if (active) {
        stop();
        return false;
      }
      return start();
    }

    function mockFrame(landmarks) {
      mockResult = landmarks && landmarks.length ? {
        landmarks: landmarks,
        handedness: landmarks.map(function () { return [{ categoryName: 'Right', score: 0.99 }]; })
      } : { landmarks: [] };
      processResult(mockResult, performance.now());
    }

    function getState() {
      return { active: active, starting: starting };
    }

    return {
      start: start,
      stop: stop,
      toggle: toggle,
      mockFrame: mockFrame,
      getState: getState
    };
  }

  window.GestureControl = { create: create };
})();
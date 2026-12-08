/* 产品图片 → 3D 轮廓工件
 *
 * 纯浏览器端实现，不依赖后端：
 *   PNG 透明通道 / 白底或纯色底 → 前景 mask → 最大连通域 → 外轮廓
 *   → Douglas-Peucker 简化 → THREE.Shape / ExtrudeGeometry
 *   → 正面贴图 + 侧面材质 → 自动居中放到实验台 partGroup。
 *
 * 失败时降级为“矩形贴图盒体”，并返回 warning，不阻塞实验室。
 */
(function (global) {
  'use strict';

  var DX = [1, 1, 0, -1, -1, -1, 0, 1];
  var DY = [0, 1, 1, 1, 0, -1, -1, -1];

  function clamp(v, lo, hi) { return Math.max(lo, Math.min(hi, v)); }
  function idx(x, y, w) { return y * w + x; }

  function loadImage(file) {
    return new Promise(function (resolve, reject) {
      var url = URL.createObjectURL(file);
      var img = new Image();
      img.onload = function () {
        URL.revokeObjectURL(url);
        resolve(img);
      };
      img.onerror = function () {
        URL.revokeObjectURL(url);
        reject(new Error('图片解码失败'));
      };
      img.src = url;
    });
  }

  function median(values) {
    values.sort(function (a, b) { return a - b; });
    return values[Math.floor(values.length / 2)] || 0;
  }

  function borderColor(data, w, h) {
    var rs = [], gs = [], bs = [];
    var step = Math.max(1, Math.floor(Math.max(w, h) / 160));
    function add(x, y) {
      var i = idx(x, y, w) * 4;
      rs.push(data[i]); gs.push(data[i + 1]); bs.push(data[i + 2]);
    }
    for (var x = 0; x < w; x += step) { add(x, 0); add(x, h - 1); }
    for (var y = 0; y < h; y += step) { add(0, y); add(w - 1, y); }
    return { r: median(rs), g: median(gs), b: median(bs) };
  }

  function morph(mask, w, h, mode) {
    var out = new Uint8Array(w * h);
    for (var y = 0; y < h; y++) {
      for (var x = 0; x < w; x++) {
        var count = 0;
        for (var dy = -1; dy <= 1; dy++) {
          for (var dx = -1; dx <= 1; dx++) {
            if (!dx && !dy) continue;
            var nx = x + dx, ny = y + dy;
            if (nx >= 0 && nx < w && ny >= 0 && ny < h && mask[idx(nx, ny, w)]) count++;
          }
        }
        var here = mask[idx(x, y, w)];
        out[idx(x, y, w)] = mode === 'erode'
          ? (here && count >= 5 ? 1 : 0)
          : (here || count >= 2 ? 1 : 0);
      }
    }
    return out;
  }

  function keepLargest(mask, w, h) {
    var labels = new Int32Array(w * h);
    labels.fill(-1);
    var sizes = [];
    var queue = new Int32Array(w * h);
    var label = 0;
    for (var y = 0; y < h; y++) {
      for (var x = 0; x < w; x++) {
        var start = idx(x, y, w);
        if (!mask[start] || labels[start] >= 0) continue;
        var head = 0, tail = 0;
        queue[tail++] = start;
        labels[start] = label;
        var size = 0;
        while (head < tail) {
          var cur = queue[head++];
          size++;
          var cx = cur % w, cy = (cur / w) | 0;
          if (cx > 0) {
            var a = cur - 1;
            if (mask[a] && labels[a] < 0) { labels[a] = label; queue[tail++] = a; }
          }
          if (cx < w - 1) {
            var b = cur + 1;
            if (mask[b] && labels[b] < 0) { labels[b] = label; queue[tail++] = b; }
          }
          if (cy > 0) {
            var c = cur - w;
            if (mask[c] && labels[c] < 0) { labels[c] = label; queue[tail++] = c; }
          }
          if (cy < h - 1) {
            var d = cur + w;
            if (mask[d] && labels[d] < 0) { labels[d] = label; queue[tail++] = d; }
          }
        }
        sizes.push(size);
        label++;
      }
    }
    if (!sizes.length) return { mask: new Uint8Array(w * h), bbox: null, area: 0 };
    var best = 0;
    for (var i = 1; i < sizes.length; i++) if (sizes[i] > sizes[best]) best = i;
    var out = new Uint8Array(w * h);
    var minX = w, minY = h, maxX = -1, maxY = -1;
    for (var p = 0; p < w * h; p++) {
      if (labels[p] === best) {
        out[p] = 1;
        var px = p % w, py = (p / w) | 0;
        if (px < minX) minX = px;
        if (px > maxX) maxX = px;
        if (py < minY) minY = py;
        if (py > maxY) maxY = py;
      }
    }
    return { mask: out, bbox: { x: minX, y: minY, w: maxX - minX + 1, h: maxY - minY + 1 }, area: sizes[best] };
  }

  function makeMask(data, w, h, options) {
    var i, n = w * h;
    var mask = new Uint8Array(n);
    var alphaPixels = 0;
    for (i = 0; i < n; i++) {
      if (data[i * 4 + 3] < 250) alphaPixels++;
    }
    var useAlpha = alphaPixels > n * 0.02;
    var bg = borderColor(data, w, h);
    var tolerance = Number(options.backgroundTolerance) || 30;
    var fg = 0;
    for (i = 0; i < n; i++) {
      var p = i * 4;
      if (useAlpha) {
        mask[i] = data[p + 3] > (Number(options.alphaThreshold) || 16) ? 1 : 0;
      } else {
        var dr = data[p] - bg.r, dg = data[p + 1] - bg.g, db = data[p + 2] - bg.b;
        var dist = Math.sqrt(dr * dr + dg * dg + db * db);
        mask[i] = dist > tolerance ? 1 : 0;
      }
      if (mask[i]) fg++;
    }

    // 开运算去噪，再做闭运算补小孔
    mask = morph(mask, w, h, 'erode');
    mask = morph(mask, w, h, 'dilate');
    var largest = keepLargest(mask, w, h);
    mask = largest.mask;
    fg = largest.area / n;

    var borderTouch = 0;
    if (largest.bbox) {
      var b = largest.bbox;
      if (b.x === 0) borderTouch++;
      if (b.y === 0) borderTouch++;
      if (b.x + b.w >= w) borderTouch++;
      if (b.y + b.h >= h) borderTouch++;
    }
    var warnings = [];
    var fallback = false;
    if (!largest.bbox || fg < 0.003 || fg > 0.92) {
      fallback = true;
      warnings.push('未检测到稳定产品轮廓，已退化为矩形贴图');
    } else if (borderTouch >= 3) {
      warnings.push('产品轮廓贴近图片边缘，建议使用透明 PNG 或更干净的背景');
    }
    return {
      mask: mask,
      bbox: largest.bbox,
      useAlpha: useAlpha,
      foregroundRatio: fg,
      fallback: fallback,
      warnings: warnings,
      background: bg
    };
  }

  function findStart(mask, w, h) {
    for (var y = 0; y < h; y++) {
      for (var x = 0; x < w; x++) {
        if (mask[idx(x, y, w)]) return { x: x, y: y };
      }
    }
    return null;
  }

  function traceContour(mask, w, h) {
    var start = findStart(mask, w, h);
    if (!start) return [];
    var cx = start.x, cy = start.y;
    var dir = 6; // 从西侧开始搜索，适合顺时针沿外边界行走
    var points = [];
    var guard = w * h * 4;
    while (guard-- > 0) {
      points.push({ x: cx, y: cy });
      var moved = false;
      for (var k = 0; k < 8; k++) {
        var nd = (dir + k) % 8;
        var nx = cx + DX[nd], ny = cy + DY[nd];
        if (nx >= 0 && nx < w && ny >= 0 && ny < h && mask[idx(nx, ny, w)]) {
          cx = nx; cy = ny;
          dir = (nd + 6) % 8;
          moved = true;
          break;
        }
      }
      if (!moved) break;
      if (cx === start.x && cy === start.y && points.length > 4) break;
    }
    return points;
  }

  function distToSegment(p, a, b) {
    var dx = b.x - a.x, dy = b.y - a.y;
    var l2 = dx * dx + dy * dy;
    if (!l2) return Math.hypot(p.x - a.x, p.y - a.y);
    var t = ((p.x - a.x) * dx + (p.y - a.y) * dy) / l2;
    t = clamp(t, 0, 1);
    return Math.hypot(p.x - (a.x + t * dx), p.y - (a.y + t * dy));
  }

  function rdp(points, eps) {
    if (points.length < 3) return points.slice();
    var first = points[0], last = points[points.length - 1];
    var maxD = -1, maxI = -1;
    for (var i = 1; i < points.length - 1; i++) {
      var d = distToSegment(points[i], first, last);
      if (d > maxD) { maxD = d; maxI = i; }
    }
    if (maxD > eps) {
      var left = rdp(points.slice(0, maxI + 1), eps);
      var right = rdp(points.slice(maxI), eps);
      return left.slice(0, -1).concat(right);
    }
    return [first, last];
  }

  function simplifyClosed(points, eps) {
    if (points.length < 4) return points.slice();
    var arr = points.concat([points[0]]);
    var simple = rdp(arr, eps);
    if (simple.length > 1) simple.pop();
    return simple;
  }

  function makeTexture(image, mask, w, h, bbox) {
    var sx = 0, sy = 0, sw = w, sh = h;
    if (bbox) {
      sx = Math.max(0, Math.floor(bbox.x));
      sy = Math.max(0, Math.floor(bbox.y));
      sw = Math.min(w - sx, Math.ceil(bbox.w));
      sh = Math.min(h - sy, Math.ceil(bbox.h));
      if (sw <= 0 || sh <= 0) { sx = 0; sy = 0; sw = w; sh = h; }
    }
    var clean = document.createElement('canvas');
    clean.width = sw; clean.height = sh;
    var c = clean.getContext('2d');
    var iw = image.naturalWidth || image.width || w;
    var ih = image.naturalHeight || image.height || h;
    var rx = iw / w;
    var ry = ih / h;
    c.drawImage(image, sx * rx, sy * ry, sw * rx, sh * ry, 0, 0, sw, sh);
    if (mask) {
      var alpha = document.createElement('canvas');
      alpha.width = sw; alpha.height = sh;
      var ac = alpha.getContext('2d');
      var imageData = ac.createImageData(sw, sh);
      for (var yy = 0; yy < sh; yy++) {
        for (var xx = 0; xx < sw; xx++) {
          var dst = (yy * sw + xx) * 4;
          var src = (sy + yy) * w + (sx + xx);
          imageData.data[dst + 0] = 255;
          imageData.data[dst + 1] = 255;
          imageData.data[dst + 2] = 255;
          imageData.data[dst + 3] = mask[src] ? 255 : 0;
        }
      }
      ac.putImageData(imageData, 0, 0);
      c.globalCompositeOperation = 'destination-in';
      c.drawImage(alpha, 0, 0);
      c.globalCompositeOperation = 'source-over';
    }
    return clean;
  }

  function makeCanvasTexture(canvas, THREE) {
    var texture = new THREE.CanvasTexture(canvas);
    texture.colorSpace = THREE.SRGBColorSpace;
    texture.anisotropy = 4;
    texture.needsUpdate = true;
    return texture;
  }

  function polygonArea(points) {
    var a = 0;
    for (var i = 0; i < points.length; i++) {
      var p = points[i], q = points[(i + 1) % points.length];
      a += p.x * q.y - q.x * p.y;
    }
    return Math.abs(a) / 2;
  }

  function detectTopView(maskInfo, contour) {
    var b = maskInfo.bbox;
    if (!b) return false;
    var aspect = b.h / b.w;
    if (aspect < 0.72 || aspect > 1.38) return false;
    var area = polygonArea(contour);
    var ellipse = Math.PI * (b.w / 2) * (b.h / 2);
    var roundness = ellipse ? area / ellipse : 0;
    // 圆盖/俯视件的轮廓面积接近椭圆面积；正视瓶身一般细长，会被排除
    return roundness > 0.68;
  }

  function buildTopProduct(image, maskInfo, options, THREE, sourceW, sourceH) {
    var bbox = maskInfo.bbox;
    var fovW = Number(options.fovW) || 15;
    var fovH = Number(options.fovH) || 12;
    var u = Number(options.unitsPerMm) || 10;
    var requestedW = Number(options.widthMm);
    var widthMm = requestedW > 0 ? requestedW : Math.min(fovW * 0.65, 80);
    var aspect = bbox.h / bbox.w;
    var heightMm = widthMm * aspect;
    if (widthMm > fovW * 0.82) { widthMm = fovW * 0.82; heightMm = widthMm * aspect; }
    if (heightMm > fovH * 0.82) { heightMm = fovH * 0.82; widthMm = heightMm / aspect; }
    var thicknessMm = Number(options.thicknessMm) || Math.max(2, widthMm * 0.08);
    var depth = thicknessMm / u;
    var sceneW = widthMm / u;
    var sceneH = heightMm / u;
    var contour = simplifyClosed(traceContour(maskInfo.mask, sourceW, sourceH), 1.2);
    var roundness = polygonArea(contour) / Math.max(1e-6, Math.PI * (bbox.w / 2) * (bbox.h / 2));
    var isRound = roundness > 0.82 && Math.abs(bbox.h / bbox.w - 1) < 0.22;
    var group = new THREE.Group();
    var sideMat = new THREE.MeshPhysicalMaterial({
      color: 0xf0f2f2, metalness: 0.06, roughness: 0.34,
      clearcoat: 0.35, clearcoatRoughness: 0.24,
      envMapIntensity: 0.9, side: THREE.DoubleSide
    });
    var texCanvas = makeTexture(image, maskInfo.mask, sourceW, sourceH, bbox);
    var tex = makeCanvasTexture(texCanvas, THREE);
    var topMat = new THREE.MeshPhysicalMaterial({
      map: tex, transparent: true, alphaTest: 0.02,
      roughness: options.colorMode === 'lit' ? 0.24 : 0.38,
      metalness: options.colorMode === 'lit' ? 0.12 : 0.04,
      clearcoat: 0.42, clearcoatRoughness: options.colorMode === 'lit' ? 0.12 : 0.22,
      envMapIntensity: 1.0, side: THREE.FrontSide
    });

    if (isRound) {
      var radius = Math.min(sceneW, sceneH) / 2;
      var side = new THREE.Mesh(new THREE.CylinderGeometry(radius, radius, depth, 64, 1, true), sideMat);
      side.position.y = depth / 2;
      side.castShadow = true;
      side.receiveShadow = true;
      var bottom = new THREE.Mesh(new THREE.CircleGeometry(radius, 64), sideMat);
      bottom.rotation.x = Math.PI / 2;
      bottom.position.y = 0;
      bottom.receiveShadow = true;
      var top = new THREE.Mesh(new THREE.CircleGeometry(radius, 64), topMat);
      top.rotation.x = -Math.PI / 2;
      top.position.y = depth + 0.002;
      top.receiveShadow = true;
      group.add(side, bottom, top);
    } else {
      var body = new THREE.Mesh(new THREE.BoxGeometry(sceneW, depth, sceneH), sideMat);
      body.position.y = depth / 2;
      body.castShadow = true;
      body.receiveShadow = true;
      var topPlane = new THREE.Mesh(new THREE.PlaneGeometry(sceneW, sceneH), topMat);
      topPlane.rotation.x = -Math.PI / 2;
      topPlane.position.y = depth + 0.002;
      topPlane.receiveShadow = true;
      group.add(body, topPlane);
    }

    // 盖口朝下 = 印面朝上、整体平放；面朝下时绕 X 翻转并重新落台
    if (options.capDirection === 'faceDown') {
      group.rotation.x = Math.PI;
      group.position.y = depth;
    }
    var meta = {
      widthPx: sourceW, heightPx: sourceH,
      bboxPx: { x: bbox.x, y: bbox.y, w: bbox.w, h: bbox.h },
      contourPoints: contour.length,
      widthMm: Number(widthMm.toFixed(2)),
      heightMm: Number(heightMm.toFixed(2)),
      thicknessMm: Number(thicknessMm.toFixed(2)),
      fallback: false,
      viewMode: 'top',
      shape: isRound ? 'disc' : 'plate',
      capDirection: options.capDirection || 'capDown',
      confidence: Number(clamp(maskInfo.foregroundRatio * 3, 0.05, 1).toFixed(2)),
      warnings: maskInfo.warnings || [],
      usedAlpha: !!maskInfo.useAlpha
    };
    group.userData.importMeta = meta;
    return { group: group, meta: meta };
  }

  function buildFallback(image, options, THREE, w, h, why) {
    var fovW = Number(options.fovW) || 15;
    var fovH = Number(options.fovH) || 12;
    var widthMm = Number(options.widthMm) || Math.min(fovW * 0.65, 80);
    var aspect = h / w;
    var heightMm = Number(options.heightMm) || widthMm * aspect;
    if (heightMm > fovH * 0.82) {
      heightMm = fovH * 0.82;
      widthMm = heightMm / aspect;
    }
    var u = Number(options.unitsPerMm) || 10;
    var sceneW = widthMm / u;
    var sceneH = heightMm / u;
    var thickness = Math.max(2, Number(options.thicknessMm) || widthMm * 0.08) / u;
    var group = new THREE.Group();
    var bodyGeo = new THREE.BoxGeometry(sceneW, sceneH, thickness);
    bodyGeo.translate(0, sceneH / 2, 0);
    var bodyMat = new THREE.MeshStandardMaterial({ color: 0x859194, metalness: 0.25, roughness: 0.62 });
    var body = new THREE.Mesh(bodyGeo, bodyMat);
    body.castShadow = true;
    body.receiveShadow = true;
    group.add(body);
    var texCanvas = makeTexture(image, null, w, h);
    var tex = makeCanvasTexture(texCanvas, THREE);
    var frontMat = new THREE.MeshStandardMaterial({
      map: tex, transparent: true, side: THREE.FrontSide, roughness: 0.55, metalness: 0.05
    });
    var front = new THREE.Mesh(new THREE.PlaneGeometry(sceneW, sceneH), frontMat);
    front.position.set(0, sceneH / 2, thickness / 2 + 0.002);
    group.add(front);
    var meta = {
      widthPx: w, heightPx: h, bboxPx: null, contourPoints: 0,
      widthMm: widthMm, heightMm: heightMm, thicknessMm: thickness * u,
      fallback: true, warnings: [why || '已使用矩形贴图'],
      confidence: 0
    };
    group.userData.importMeta = meta;
    return { group: group, meta: meta };
  }

  function buildMesh(image, maskInfo, options, THREE, sourceW, sourceH) {
    var bbox = maskInfo.bbox;
    var fovW = Number(options.fovW) || 15;
    var fovH = Number(options.fovH) || 12;
    var u = Number(options.unitsPerMm) || 10;
    var requestedW = Number(options.widthMm);
    var widthMm = requestedW > 0 ? requestedW : Math.min(fovW * 0.65, 80);
    if (!isFinite(widthMm) || widthMm <= 0) widthMm = Math.min(fovW * 0.65, 80);
    var aspect = bbox.h / bbox.w;
    var heightMm = Number(options.heightMm) > 0 ? Number(options.heightMm) : widthMm * aspect;
    if (widthMm > fovW * 0.82) {
      widthMm = fovW * 0.82;
      heightMm = widthMm * aspect;
    }
    if (heightMm > fovH * 0.82) {
      heightMm = fovH * 0.82;
      widthMm = heightMm / aspect;
    }
    var sceneW = widthMm / u;
    var sceneH = heightMm / u;
    var thicknessMm = Number(options.thicknessMm) || Math.max(2, widthMm * 0.08);
    var depth = thicknessMm / u;
    var pixelsPerScene = bbox.w / sceneW;
    var cx = bbox.x + bbox.w / 2;
    var cy = bbox.y + bbox.h / 2;

    // 简化轮廓；坐标从像素转换为场景单位，底部 y=0
    var contour = simplifyClosed(traceContour(maskInfo.mask, sourceW, sourceH), 1.2);
    if (contour.length < 5) return buildFallback(image, options, THREE, sourceW, sourceH, '轮廓点不足，已使用矩形贴图');
    var shape = new THREE.Shape();
    contour.forEach(function (p, i) {
      var x = (p.x - cx) / pixelsPerScene;
      var y = (cy - p.y) / pixelsPerScene;
      if (i === 0) shape.moveTo(x, y); else shape.lineTo(x, y);
    });
    shape.closePath();

    var extrude = new THREE.ExtrudeGeometry(shape, {
      depth: depth,
      steps: 1,
      bevelEnabled: true,
      bevelSegments: 2,
      bevelSize: Math.min(0.035, depth * 0.12),
      bevelThickness: Math.min(0.03, depth * 0.10)
    });
    extrude.computeBoundingBox();
    var yMin = extrude.boundingBox.min.y;
    extrude.translate(0, -yMin, -depth / 2);
    extrude.computeVertexNormals();

    var bodyMat = new THREE.MeshPhysicalMaterial({
      color: 0xf0f2f2, metalness: 0.06, roughness: 0.36,
      clearcoat: 0.3, clearcoatRoughness: 0.22, envMapIntensity: 0.9
    });
    var body = new THREE.Mesh(extrude, bodyMat);
    body.castShadow = true;
    body.receiveShadow = true;

    // 正面使用真实产品纹理；UV 以轮廓包围盒归一化，保证图案贴合
    var frontGeo = new THREE.ShapeGeometry(shape);
    frontGeo.computeBoundingBox();
    var bb = frontGeo.boundingBox;
    var pos = frontGeo.attributes.position;
    var uv = new Float32Array(pos.count * 2);
    for (var i = 0; i < pos.count; i++) {
      var px = pos.getX(i), py = pos.getY(i);
      uv[i * 2] = (px - bb.min.x) / Math.max(bb.max.x - bb.min.x, 1e-6);
      uv[i * 2 + 1] = (py - bb.min.y) / Math.max(bb.max.y - bb.min.y, 1e-6);
    }
    frontGeo.setAttribute('uv', new THREE.BufferAttribute(uv, 2));
    frontGeo.translate(0, -yMin, 0);
    var texCanvas = makeTexture(image, maskInfo.mask, sourceW, sourceH, bbox);
    var tex = makeCanvasTexture(texCanvas, THREE);
    var frontMat = new THREE.MeshPhysicalMaterial({
      map: tex, transparent: true, alphaTest: 0.02,
      roughness: options.colorMode === 'lit' ? 0.24 : 0.4,
      metalness: options.colorMode === 'lit' ? 0.12 : 0.03,
      clearcoat: 0.35, clearcoatRoughness: 0.2,
      envMapIntensity: 0.95, side: THREE.FrontSide
    });
    var front = new THREE.Mesh(frontGeo, frontMat);
    front.position.z = depth / 2 + 0.002;
    front.receiveShadow = true;
    front.castShadow = false;

    var group = new THREE.Group();
    group.add(body);
    group.add(front);
    var meta = {
      widthPx: sourceW, heightPx: sourceH,
      bboxPx: { x: bbox.x, y: bbox.y, w: bbox.w, h: bbox.h },
      contourPoints: contour.length,
      widthMm: Number(widthMm.toFixed(2)),
      heightMm: Number(heightMm.toFixed(2)),
      thicknessMm: Number(thicknessMm.toFixed(2)),
      fallback: false,
      viewMode: 'front',
      confidence: Number(clamp(maskInfo.foregroundRatio * 3, 0.05, 1).toFixed(2)),
      warnings: maskInfo.warnings || [],
      usedAlpha: !!maskInfo.useAlpha
    };
    group.userData.importMeta = meta;
    return { group: group, meta: meta };
  }

  function buildFromContour(points, options) {
    var THREE = options.THREE || global.THREE;
    if (!THREE) throw new Error('缺少 THREE');
    if (!points || points.length < 4) throw new Error('轮廓点不足');
    var fovW = Number(options.fovW) || 15;
    var fovH = Number(options.fovH) || 12;
    var u = Number(options.unitsPerMm) || 10;
    var widthMm = Number(options.widthMm) > 0 ? Number(options.widthMm) : Math.min(fovW * 0.65, 80);
    var minX = 1, maxX = 0, minY = 1, maxY = 0;
    points.forEach(function (p) {
      if (p[0] < minX) minX = p[0];
      if (p[0] > maxX) maxX = p[0];
      if (p[1] < minY) minY = p[1];
      if (p[1] > maxY) maxY = p[1];
    });
    var bw = Math.max(maxX - minX, 1e-6);
    var bh = Math.max(maxY - minY, 1e-6);
    var aspect = bh / bw;
    var heightMm = widthMm * aspect;
    if (widthMm > fovW * 0.82) { widthMm = fovW * 0.82; heightMm = widthMm * aspect; }
    if (heightMm > fovH * 0.82) { heightMm = fovH * 0.82; widthMm = heightMm / aspect; }
    var sceneW = widthMm / u;
    var sceneH = heightMm / u;
    var thicknessMm = Number(options.thicknessMm) || Math.max(2, widthMm * 0.08);
    var depth = thicknessMm / u;
    var cx = (minX + maxX) / 2;
    var cy = (minY + maxY) / 2;
    var shape = new THREE.Shape();
    points.forEach(function (p, i) {
      var x = (p[0] - cx) / bw * sceneW;
      var y = (cy - p[1]) / bh * sceneH;
      if (i === 0) shape.moveTo(x, y); else shape.lineTo(x, y);
    });
    shape.closePath();
    var geo = new THREE.ExtrudeGeometry(shape, {
      depth: depth, steps: 1, bevelEnabled: true, bevelSegments: 1,
      bevelSize: Math.min(0.03, depth * 0.1), bevelThickness: Math.min(0.025, depth * 0.08)
    });
    geo.computeBoundingBox();
    var yMin = geo.boundingBox.min.y;
    geo.translate(0, -yMin, -depth / 2);
    geo.computeVertexNormals();
    var mat = new THREE.MeshPhysicalMaterial({
      color: 0xf0f2f2, metalness: 0.04, roughness: 0.4,
      clearcoat: 0.25, clearcoatRoughness: 0.25, envMapIntensity: 0.85
    });
    var mesh = new THREE.Mesh(geo, mat);
    mesh.castShadow = true;
    mesh.receiveShadow = true;
    var group = new THREE.Group();
    group.add(mesh);
    var meta = {
      widthPx: 0, heightPx: 0, bboxPx: null,
      contourPoints: points.length,
      widthMm: Number(widthMm.toFixed(2)),
      heightMm: Number(heightMm.toFixed(2)),
      thicknessMm: Number(thicknessMm.toFixed(2)),
      fallback: false,
      viewMode: options.viewMode || 'drawing',
      shape: 'contour',
      confidence: 1,
      warnings: options.warnings || [],
      usedAlpha: false,
      source: options.source || 'pdf'
    };
    group.userData.importMeta = meta;
    return { group: group, meta: meta };
  }

  async function buildFromFile(file, options) {
    if (!file) throw new Error('没有选择图片');
    var img = await loadImage(file);
    var opts = Object.assign({}, options || {}, { fileName: file.name });
    return buildFromImage(img, opts);
  }

  function buildFromImage(image, options) {
    var THREE = options.THREE || global.THREE;
    if (!THREE) throw new Error('缺少 THREE');
    var maxDim = Number(options.maxDimension) || 1024;
    var nw = image.naturalWidth || image.width;
    var nh = image.naturalHeight || image.height;
    if (!nw || !nh) throw new Error('图片尺寸无效');
    var scale = Math.min(1, maxDim / Math.max(nw, nh));
    var w = Math.max(2, Math.round(nw * scale));
    var h = Math.max(2, Math.round(nh * scale));
    var canvas = document.createElement('canvas');
    canvas.width = w; canvas.height = h;
    var ctx = canvas.getContext('2d');
    ctx.drawImage(image, 0, 0, w, h);
    var data = ctx.getImageData(0, 0, w, h).data;
    var maskInfo = makeMask(data, w, h, options);
    if (maskInfo.fallback) {
      return buildFallback(image, options, THREE, w, h, maskInfo.warnings.join('；'));
    }
    var contourForView = simplifyClosed(traceContour(maskInfo.mask, w, h), 1.2);
    var viewMode = options.viewMode || 'auto';
    if (viewMode === 'auto') {
      viewMode = detectTopView(maskInfo, contourForView) ? 'top' : 'front';
    }
    try {
      if (viewMode === 'top') {
        return buildTopProduct(image, maskInfo, options, THREE, w, h);
      }
      return buildMesh(image, maskInfo, options, THREE, w, h);
    } catch (err) {
      return buildFallback(image, options, THREE, w, h, '轮廓三角化失败，已使用矩形贴图');
    }
  }

  global.ProductImport = {
    buildFromFile: buildFromFile,
    buildFromImage: buildFromImage,
    buildFromContour: buildFromContour,
    __debug: {
      makeMask: makeMask,
      morph: morph,
      keepLargest: keepLargest,
      traceContour: traceContour
    }
  };
})(window);
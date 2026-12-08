/* 光学实验室 · 本影/半影参数配置
 *
 * 参考数据：
 *   CST光源选型知识库.md §4.7
 *     阴影 = 物体背后的暗区；半影 = 暗区边缘的灰度过渡带；
 *     半影成因是光源有尺寸，边缘只被部分遮挡；
 *     过渡带宽度 ≈ 光源角直径 × 距离；COPS 平行光把过渡带压到近零；
 *     DS 圆顶光用多方向补光填满阴影。
 *   瑞科智能_打光选型总结.md §5.2 / §8.3 / §9
 *     暗场 d>2h、明场 d<h、d≈h 是边缘半影落入视野的坏位置；
 *     WD/(WD+wd)=FOV/L；远心背光 L≈FOV；条形光暗场 L>FOV；安装通常留 ±15mm。
 *   CST光源选型知识库.md §3
 *     2BS5718 发光面 57×18mm；COS80 80×80mm；COPS50 50×50mm；
 *     DS175 发光面 Ø116mm；TUG410270 发光带约 88×300mm。
 *   另参考：瑞科智能_筛选机电工装配总结.md（照明/光源继电器、支架安装）、
 *   瑞科智能_筛选机接线速查表.md（D11 光源控制）、
 *   瑞科智能_视觉软件使用总结.md（打光优先、曝光与 WD 约束）。
 *
 * 说明：Three.js 不是光线追迹器，这里是工程近似：
 * - 主光投影中心区域 = 本影；
 * - 光源发光面上多采样点的小强度投影叠加 = 半影；
 * - 半影宽度用参考数据的定性关系换算成 shadow.radius 初值，UI 可继续调节。
 */
(function (global) {
  'use strict';

  var PROFILES = {
    RS: {
      label: '环形光',
      samples: 4,
      castShadow: true,
      penumbraFactor: 1.0,
      umbraStrength: 0.82,
      fill: 0.18,
      mapSize: 1024,
      radiusScale: 1.0,
      minRadius: 0.8,
      maxRadius: 12,
      sourceHint: '环形光发光面外径'
    },
    '2BS': {
      label: '条形光',
      samples: 2,
      castShadow: true,
      penumbraFactor: 1.2,
      umbraStrength: 0.78,
      fill: 0.22,
      mapSize: 1024,
      radiusScale: 0.9,
      minRadius: 0.6,
      maxRadius: 14,
      sourceHint: 'CST 2BS5718 发光面 57×18mm'
    },
    HFS: {
      label: '面光源',
      samples: 1,
      castShadow: true,
      penumbraFactor: 0.35,
      umbraStrength: 0.88,
      fill: 0.12,
      mapSize: 1024,
      radiusScale: 0.8,
      minRadius: 0.4,
      maxRadius: 8,
      sourceHint: '底部面光，发光面按 FOV+30mm'
    },
    PHFS: {
      label: '平行面光源',
      samples: 1,
      castShadow: true,
      penumbraFactor: 0.05,
      umbraStrength: 0.94,
      fill: 0.06,
      mapSize: 2048,
      radiusScale: 0.4,
      minRadius: 0.2,
      maxRadius: 1.2,
      sourceHint: '平行背光，半影接近零（参考 COPS / PHFS）'
    },
    CO: {
      label: '同轴光',
      samples: 1,
      castShadow: true,
      penumbraFactor: 0.28,
      umbraStrength: 0.84,
      fill: 0.15,
      mapSize: 1024,
      radiusScale: 0.7,
      minRadius: 0.3,
      maxRadius: 6,
      sourceHint: 'COS80 / COPS50 同轴光源'
    },
    DS: {
      label: '圆顶光',
      samples: 0,
      castShadow: false,
      penumbraFactor: 0,
      umbraStrength: 0.1,
      fill: 1.0,
      mapSize: 512,
      radiusScale: 0.2,
      minRadius: 0,
      maxRadius: 0,
      sourceHint: 'DS175 发光面 Ø116mm，圆顶光填满阴影'
    },
    LPG: {
      label: '线光源',
      samples: 3,
      castShadow: true,
      penumbraFactor: 0.35,
      umbraStrength: 0.8,
      fill: 0.2,
      mapSize: 1024,
      radiusScale: 0.75,
      minRadius: 0.5,
      maxRadius: 10,
      sourceHint: '2LPG150 线光源，发光长度约 150mm'
    },
    TUG: {
      label: '隧道光',
      samples: 3,
      castShadow: true,
      penumbraFactor: 0.12,
      umbraStrength: 0.72,
      fill: 0.3,
      mapSize: 1024,
      radiusScale: 0.6,
      minRadius: 0.4,
      maxRadius: 8,
      sourceHint: 'TUG410270 发光带约 88×300mm'
    }
  };

  var FALLBACK = PROFILES.RS;

  function clamp(v, lo, hi) {
    return Math.max(lo, Math.min(hi, v));
  }

  function sourceDiameterMm(series, lightDim, fovW, fovH) {
    var fw = Number(fovW) || 15;
    var fh = Number(fovH) || 12;
    if (series === 'RS') {
      var r = lightDim && lightDim.r ? lightDim.r * 2 * 10 : fw;
      return clamp(r, 20, 160);
    }
    if (series === '2BS') return 57;
    if (series === 'HFS' || series === 'PHFS') return Math.max(fw + 30, fh + 30);
    if (series === 'CO') return fw < 30 ? 50 : 80;
    if (series === 'DS') return 116;
    if (series === 'LPG') return 150;
    if (series === 'TUG') return 300;
    return fw;
  }

  /**
   * 根据当前光型、安装高度、产品高度估算本影/半影。
   * 这是工程近似：用产品高度作为遮挡物到台面的有效高度，
   * 用光源角直径 × 距离作为参考数据的定性换算，再乘 profile 因子。
   */
  function computeMetrics(options) {
    var series = options.series || 'RS';
    var profile = PROFILES[series] || FALLBACK;
    var fovW = Number(options.fovW) || 15;
    var fovH = Number(options.fovH) || 12;
    var h = Number(options.h);
    if (!isFinite(h)) h = 80;
    var productW = Number(options.productWidthMm) || Math.min(fovW * 0.65, 60);
    var productH = Number(options.productHeightMm) || Math.max(5, productW * 0.4);
    var D = sourceDiameterMm(series, options.lightDim, fovW, fovH);
    var distance = h > 1 ? Math.max(h - productH, 10) : 50;
    var angular = 2 * Math.atan(D / (2 * Math.max(h, 1)));
    var penumbraMm = profile.castShadow
      ? D * productH / distance * profile.penumbraFactor
      : 0;
    penumbraMm = clamp(penumbraMm, 0, D * 1.5);
    var umbraWidthMm = profile.castShadow
      ? Math.max(0.4, productW - 2 * penumbraMm)
      : 0;
    var shadowRadius = profile.castShadow
      ? clamp(penumbraMm * profile.radiusScale, profile.minRadius, profile.maxRadius)
      : 0;
    return {
      series: series,
      label: profile.label,
      profile: profile,
      sourceDiameterMm: Number(D.toFixed(2)),
      angularDiameter: Number(angular.toFixed(3)),
      penumbraMm: Number(penumbraMm.toFixed(2)),
      umbraWidthMm: Number(umbraWidthMm.toFixed(2)),
      shadowRadius: Number(shadowRadius.toFixed(2)),
      shadowMapSize: profile.mapSize,
      castShadow: profile.castShadow && profile.samples > 0,
      samples: profile.samples,
      fill: profile.fill,
      umbraStrength: profile.umbraStrength
    };
  }

  global.ShadowProfile = {
    PROFILES: PROFILES,
    get: function (series) { return PROFILES[series] || FALLBACK; },
    sourceDiameterMm: sourceDiameterMm,
    computeMetrics: computeMetrics
  };
})(window);
# 机器视觉光源实验平台 · 地基架构设计（v0.7.0 修订版）
## Light Registry（三实体）与 测量 / 显示双管线

> 角色：架构师（architect-registry）　版本：v0.2 修订稿　日期：2026-11-24
> 基线：v0.6.7 收尾提交 `e0e72843fad0a2843b12dfad708f260d330d9344`
> 修订依据：总指挥第一轮评审意见（三问题 + Part B 七项审查 + 五问契约同步）。
> 性质：**只做设计，不修改任何 Python / HTML / JS / 测试代码，不 push / 不 PR / 不合并**。本文所有代码路径均为**只读复核结论**。
> 红线：**光源真实结构、光线方向、参数准确优先，绝不为画面炫酷牺牲真实性。不得把工程近似或视觉示意升级为真实物理参数；不得把"设计完成"描述为"功能完成"。**

---

## 0. 现状复核（只读，作为设计输入）

### 0.1 复核证据表（v0.6.7 基线，已逐文件核实）

| 证据点 | 文件 / 行号 | 复核结论 |
|---|---|---|
| 光源定义散落 ≥4 处 | `core/light.py` / `core/scene.py` / `web/lab.html` / `docs/lab-data.js` | 属实。另有第 5 处 `docs/opt-light-catalog.md`（语义真源但未结构化） |
| `TASK_TO_LIGHT` / `COMPLEMENT` / `LightSpec` / `recommend_light()` | `core/light.py:19/37/45/59` | 属实 |
| `FORM_SHAPE` / `LAB_LIGHTS` / `LAB_MOUNT` / `_light_geometry()` / `build_lab()` | `core/scene.py:28/35/48/128/60` | 属实。第 46 行注释「光源一律固定在相机支架上」与独立双滑块几何矛盾（文案错误，几何对） |
| `DEF` 与 `LAB_MOUNT` 双真源 | `web/lab.html:386-395` | 属实。DS 高度两处均为 26，但曾差点只改一处 |
| `buildLightModel()` 各 shape 分支 | `web/lab.html:1062` 起 | 属实。各分支硬编码发光面、emitter 阵列、光幕 |
| `emissives`/`softEmissives` 手动 push | `web/lab.html:984-985, 1075, 1146, 1153, 1229, 1308` | 属实。`updatePower()`（:1434）每帧只刷这两个表 |
| P0-1 faceMat 克隆未登记 | `web/lab.html:1140-1146` | 当前已修（`emissives.push(faceMat)`），但**登记依赖人肉 push，机制未变** |
| P0-3 小窗 try/finally 改 5 个量 | `web/lab.html:1659-1710` | 属实。改 `toneMappingExposure`/`environmentIntensity`/`rimFill`/`rimFill2`/`envMapIntensity` + finally 还原 |
| `updateFill()` 污染全局 | `web/lab.html:426-433` | 属实。按 `S.view` 设 `environmentIntensity` 0.62/0.30、`rimFill` 4.2/0.22 |
| 静态页第二份拷贝 | `docs/lab-data.js:12-35` | 属实。`LAB_LIGHTS`/`FORM_SHAPE`/`LAB_MOUNT`/`buildLab` 为 Python 的 JS 手工移植 |
| 生成链缺口 | `scripts/build_docs.py` | 关键发现：HTML 已是「web 真源→docs 生成物」，但 **lab-data.js 不在生成链内**，是手工第二份 |
| API | `demo_server.py:376-392` → `core.scene.build_lab()` | 后端只有 `/api/lab`，前端 `fetchLab()`（`web/lab.html:1824`）消费 |
| 边界声明 | `README.md:31, 396` / `opt-light-catalog.md:74-76` | 「不做光学仿真 / 不做定量照度仿真」，背光与圆顶均匀度 HUD 显示「—」 |
| **渲染器 / 场景 / composer 是否单例** | `web/lab.html:401 / 409 / 435` | **是**：单 `renderer`、单 `scene`、单 `composer`——本批审查的第 2、3 项串扰源头 |
| **全局色调映射与曝光** | `web/lab.html:405-406, 1690, 1700` | `renderer.toneMapping` 全局 ACES，`toneMappingExposure` 全局被 drawInset 临时改写 |
| **是否存在 readPixels / 渲染目标 / 显式色彩空间** | 全文件 grep | **全无**：无 `WebGLRenderTarget`、无 `HalfFloatType`、无 `readPixels`/`readRenderTargetPixels`、未显式设置 `outputColorSpace`（three 默认 sRGB） |
| three.js 版本 | `web/vendor/three.min.js`（含 `OutputPass`、deprecation「since r163」） | 现代版本（≥ r163），`EffectComposer` 默认用 HalfFloat 目标，末级 `OutputPass` 把线性→显示 sRGB |

### 0.2 病根诊断（与 v0.1 一致，不变）

不是 4 个独立 bug，而是同一结构缺陷的 4 次显形：
> 「光源的物理事实」没有唯一住所：Python 一份、JS 一份、HTML 渲染表达式一份、文档一份；且**形态代码被当成了产品型号**。
> 「测量（小窗读像素）」与「显示（主视图造型光/后处理）」共用**一个 scene、一个 renderer、一个 composer、一份全局曝光**，只能靠 try/finally 临时改全局量来隔离。

### 0.3 本次 v0.7.0 修订范围（导航）

| 修订问题 | 落点章节 |
|---|---|
| ① 拆分 LightType / LightModel / LabInstance | **A0、A2、A8、Part D** |
| ② 静态 Registry 与实验运行态分离 + 快照 | **A4、B2、A8** |
| ③ 光谱相对/绝对/辐亮度/T/QE 分级 | **A3、B6 Q4、Part D** |
| Part B 七项可验证性审查 | **B0**（逐项：现状事实 / 设计目标 / 未验证假设） |
| 五问契约同步 | **Part E**（现状判断保持不变，仅字段对齐补注） |

---

# Part A：Light Registry

## A0. v0.7.0 核心修正：三实体拆分（新增）

**问题**：v0.1 把 `RS / 2BS / HFS …` 这 8 个**形态代码**直接当成"光源记录"，隐含地把「形态代码 = 商品型号」。这在真实性上是错的：`RS` 只是"环形光这一类"，并不对应任何一家厂商的某一款产品；把 `RS` 写进规格表就是伪满足 Q1（见五问契约 1.2/1.3 的伪满足判定）。

**修正**：拆成三个独立实体，各自有主键、各自有真实性等级，通过外键引用：

| 实体 | 回答什么 | 主键 | 真实性主体 | 生命周期 |
|---|---|---|---|---|
| **LightType** | 这是什么**形态/类型**（分类学） | `type_id`（如 `RS`） | 一般为 C（结构示意） | 稳定、极少变 |
| **LightModel** | 这是哪一款**真实产品**（可采购/可标定） | `model_id`（如 `OPT-RS-7045`，或 `UNVERIFIED::RS`） | A/B/C | 随厂商/规格书变 |
| **LabInstance** | 实验台上**实际装了哪一台、装在什么位姿/约束**（静态安装配置） | `instance_id`（如 `bench-A/light-1`） | 安装约束可 A/C | 部署时定，运行期只读 |

> 运行时用户改的 `h / tilt / azim / enabled / power` **不属于这三个实体**——它们在 `ExperimentSession`（A4），见修订问题②。LabInstance 只持有"允许范围/基准位姿/默认值"这类**静态约束**。

### A0.1 关联关系与主键/引用

```
LightType (type_id) 1 ──< N  LightModel (model_id, type_id FK)
LightModel (model_id) 1 ──< N  LabInstance (instance_id, model_id FK)
LabInstance (instance_id) 1 ──1  SessionInstallState (运行时值，属 ExperimentSession)
ExperimentSession 1 ──< N SessionInstallState
ExperimentSession 1 ──0..1 ExperimentSnapshot（测量时冻结）
LightModel 1 ──< N SpectralCurve（spd 相对/绝对辐照度/绝对辐亮度）
Filter 1 ──< N SpectralCurve（T(λ)）; Sensor 1 ──< N SpectralCurve（QE(λ)）
```

- **外键完整性**：`LabInstance.model_id` 必须存在；`LightModel.type_id` 必须存在；`ExperimentSession.filter_id/material_id` 必须存在或为 null。
- **唯一性**：`type_id`、`model_id`、`instance_id`、`curve_id`、`filter_id` 各自全局唯一。
- **禁止静默回退**：旧代码 `if series not in LAB_LIGHTS: series = "RS"` 这种静默回退会掩盖不一致，新架构一律 `KeyError` + 显式报错。

### A0.2 无真实厂商型号时的降级运行（不伪装成真实产品）

没有真实型号，仍允许"结构示意"运行，但**必须显式降级**：
- 建立 `model_id = "UNVERIFIED::<type_id>"` 的占位 LightModel，`vendor=null, model_name=null, revision=null, reality_level="C"`；
- 该 model 的**所有绝对值光学字段强制为 null**（不得有辐亮度/光通量/绝对光谱）；
- 前端常驻徽标「结构示意 · 非真实产品型号」，且该 model 产生的任何数值只能进**相对量**通道；
- 一旦补齐 A 级数据，替换/升级该 model，`model_id` 变更，旧测量记录的 `model_id` 仍可追溯。

### A0.3 三实体字段表

#### LightType（形态/类型）

| 字段 | 类型 | 单位 | 必填 | 校验 | 说明 / 真实性 |
|---|---|---|---|---|---|
| `type_id` | string(enum) | — | ✅ | `^(RS\|2BS\|HFS\|PHFS\|CO\|DS\|LPG\|TUG)$`（+ 扩展需决策 D1） | 主键；延续现 8 形态 |
| `form_label` | string | — | ✅ | 非空 ≤16 字 | 环形光/条形光/… |
| `shape` | string(enum) | — | ✅ | `ring\|bars\|panel\|coax\|dome\|line\|tunnel\|aperture_panel?` | 渲染 shape 家族（见 A2.4） |
| `emitting_semantics` | string(enum) | — | ✅ | `downward_ring\|downward_bars\|upward_panel\|axial_coax\|dome_diffuse\|line_slit\|tunnel_arch` | 发光语义：朝下/朝上/轴向/腔内 |
| `allowed_install_types` | array(enum) | — | ✅ | ⊆ `{table_backlight, top_bracket, side_clamp, coax_front, dome_skirt}` | 该类型允许的安装位 |
| `geometry_template` | object | mm | ⬜ | 按 shape 子 schema（结构示意默认比例） | C 级；真实尺寸在 LightModel |
| `photometry_default` | string(enum) | — | ⬜ | `lambertian\|directional\|measured_table` | C 级默认，真实配光在 LightModel |
| `reality_level` | string(enum) | — | ✅ | 恒为 `C`（类型本身只是分类学） | — |
| `note` | string | — | ⬜ | 安装/结构要点 | 文案 |

#### LightModel（真实产品）

| 字段 | 类型 | 单位 | 必填 | 校验 | 说明 / 真实性 |
|---|---|---|---|---|---|
| `model_id` | string | — | ✅ | 全局唯一；未确认用 `UNVERIFIED::<type_id>` | 主键 |
| `type_id` | string | — | ✅ | FK→LightType | 归属形态 |
| `vendor` | string\|null | — | ⬜ | `reality_level∈{A,B}` 时非空 | 厂商 |
| `model_name` | string\|null | — | ⬜ | 同上 | 型号 |
| `revision` | string\|null | — | ⬜ | 同上 | 版本/批次 |
| `datasheet_ref` | string\|null | — | ⬜ | `reality_level=A` 时必填 | 规格书/图纸编号或链接 |
| `reality_level` | string(enum) | — | ✅ | `A\|B\|C` | **决定性分级**：A 真实可标定 / B 工程近似 / C 纯示意 |
| `geometry` | object\|null | mm | ⬜ | A 级必填；C 级为 null（回落 type 模板） | 实测发光区尺寸、灯珠排布（含公差），见 A2.4 |
| `emitting_surface.normal` | vec3 | — | ✅ | 单位向量 | 发光面朝向（几何事实） |
| `emitting_surface.origin_mm` | vec3 | mm | ⬜ | — | 相对灯体基准点 |
| `emitting_surface.area_mm2` | number\|null | mm² | ⬜ | >0；`reality_level=A` 时可非 null | 发光区面积（背光剪影需要） |
| `optical.photometry.kind` | string(enum) | — | ✅ | `lambertian\|directional\|measured_table` | 配光类型 |
| `optical.photometry.half_angle_deg` | number\|null | deg | ⬜ | 0–90；`measured_table` 时可配 `table` | 半角 |
| `optical.photometry.table` | array<{deg,rel}>\|null | deg/相对 | ⬜ | 升序、rel∈[0,1] | 实测配光曲线（A）或 null |
| `optical.polarization.enabled` | bool | — | ✅ | 默认 false | 是否含偏振片 |
| `optical.polarization.extinction_ratio` | number\|null | — | ⬜ | >1；无实测 null | 消光比 |
| `radiometry.flux_lm` | number\|null | lm | ⬜ | ≥0；`reality_level=C` 时**必须 null** | 整灯光通量（单位待裁决 D2） |
| `radiometry.radiance` | number\|null | W·sr⁻¹·m⁻² | ⬜ | ≥0；C 级必须 null | 辐亮度 |
| `radiometry.illuminance_lux` | number\|null | lx | ⬜ | ≥0；C 级必须 null | 工作距离处照度 |
| `radiometry.calibration` | object\|null | — | ⬜ | 绝对量必带 instrument/cal_date/geometry | 见 A3.2 |
| `spectral.curve_refs` | array<string> | — | ⬜ | FK→SpectralCurve（见 A3） | 该灯的光谱曲线引用 |
| `evidence.refs` | array<string> | — | ⬜ | — | 来源可追溯 |
| `evidence.unverified` | array<string> | — | ⬜ | 列出「待核实」字段路径 | 防编造 |
| `field_status` | object<path→status> | — | ⬜ | 逐字段 status | 细粒度分级 |
| `warnings` | array<string> | — | ⬜ | 展示用 | 如"非定量光谱" |

> **关键校验（reality_level 强约束，写入 schema 的 if/then）**：
> - `reality_level=C` ⇒ `radiometry.*`、`geometry`、`spectral.curve_refs`（若为绝对曲线）**必须为 null**；
> - `reality_level=A` ⇒ `vendor + model_name + revision + datasheet_ref` 非空，绝对光学量需带 `calibration`；
> - `reality_level=B` ⇒ 必须写 `approximation.method` 与 `failure_boundary`（工程近似方法与失效边界）。

#### LabInstance（静态安装配置；不含运行时值）

| 字段 | 类型 | 单位 | 必填 | 校验 | 说明 |
|---|---|---|---|---|---|
| `instance_id` | string | — | ✅ | 全局唯一 | 主键 |
| `model_id` | string | — | ✅ | FK→LightModel | 装的是哪一款 |
| `mount_type` | string(enum) | — | ✅ | ⊆ 对应 type 的 `allowed_install_types` | 安装位 |
| `mount_point` | object | illustrative(`*_u`) / measured_mm(`*_mm`) | ✅ | 含 `unit_kind`；示意几何字段禁用 `_mm`，实测才用 `_mm` | 安装基准点（多态几何；实际字段名以 schema/数据为准） |
| `baseline_orientation` | object | deg | ✅ | `{yaw_base_deg, pitch_base_deg}` | 安装基准姿态 |
| `allowed_h_range_mm` | [number,number] | mm | ✅ | lo≤hi；来自规格书或结构 | 高度行程 |
| `allowed_tilt_range_deg` | [number,number] | deg | ✅ | 0≤lo≤hi≤90 | 倾角范围 |
| `allowed_azimuth_range_deg` | [number,number] | deg | ✅ | 一般 [0,360) 或受限 | 方位角范围（P0-3 相关） |
| `default_h_mm` | number | mm | ✅ | 落在 allowed 内 | 默认值 |
| `default_tilt_deg` | number | deg | ✅ | 落在 allowed 内（不可倾则固定） | 默认值 |
| `default_azimuth_deg` | number | deg | ✅ | 落在 allowed 内 | 默认值 |
| `power_channel` | int | — | ⬜ | ≥0 | 接控制器哪一路 |
| `enabled_default` | bool | — | ✅ | 默认 true | 上电默认开关（运行时真值在 Session） |
| `reality_level` | string(enum) | — | ✅ | `A\|B\|C`（A 标定 / B 工程近似须带 `approximation.method`+`failure_boundary` / C 纯示意且绝对量全 null） | 安装约束真实性；与 `lab_instance.schema.json` 枚举一致 |
| `note` | string | — | ⬜ | — | 如"背光位发光面朝上" |

> **mount_point 多态与 CO 占位（v0.7.0 S1 定稿）**：按「示意几何字段禁用 `_mm`、实测才用 `_mm`」的规则，C 级实例用 `unit_kind:"illustrative"` + `x_u/y_u/z_u`（示意比例），只有 A 级型号几何才可用 `unit_kind:"measured_mm"` + `*_mm` 实测值；实现（schema/数据）是对的，此处对齐文档，不改动代码字段名。`LAB-01/CO` 的同轴光挂镜头前端、`h` 固定 0，其 `mount_point` 仅为占位（对应 `pending_review:["mount_point"]`），实际位姿由镜头工作距离 WD 决定，待总指挥裁决。

## A1. 设计原则（在 v0.1 基础上补充）

1. **一份数据、N 个派生**：`registry/` 为唯一真源；Python、浏览器、静态页、文档全部为派生消费者，禁止反向维护。
2. **事实与示意分级**：每个物理字段带 `reality_level` + `field_status`（A 真实可标定 / B 工程近似 / C 纯示意）。美术数值不得冒充物理量；未标定的绝对量必须显式 `null` 并显示「待核实」。
3. **单位进 schema**：带量纲字段强制 `value + unit` 成对，单位注明（mm、nm、K、lm、W、W·m⁻²、W·sr⁻¹·m⁻²·nm⁻¹…），禁止裸数字。
4. **类型 ≠ 型号 ≠ 实例（v0.7.0 新增）**：形态代码只做分类；产品型号承载真实规格；实验实例承载安装位姿约束。三者经外键关联，禁止混用。
5. **静态与运行态分离（v0.7.0 新增）**：Registry 只读；用户操作只写 `ExperimentSession`；测量靠冻结快照复算。
6. **相对/绝对光谱分离（v0.7.0 新增）**：相对 SPD 不得当绝对辐射量用；无绝对标定只出相对结论。
7. **向后兼容迁移**：先等价拷贝 + 一致性校验，再逐个切换消费者，每步可独立验证，不一次性重写。

## A2. Schema 组织（按三实体 + 多态几何）

- **A2.1–A2.3** 见 A0.3（三实体字段表）。
- **A2.4 `geometry` 多态子 schema**（LightModel.geometry 用 `unit_kind:"measured_mm"` 的实测毫米值；LightType.geometry_template 用 `unit_kind:"illustrative"` 的示意比例）。**强制 `unit_kind` 字段**：

  | `unit_kind` | 含义 | 数值来源 | 允许用途 | UI 要求 | 能否与 `lightDim` 毫米值互换 |
  |---|---|---|---|---|---|
  | `measured_mm` | 真实机械尺寸毫米值（可含公差） | 规格书/图纸/实测，reality_level=A | 规格表、验收结论、测量换算 | 显示数值 + 单位 + 来源/公差 | ✅ 可以 |
  | `illustrative` | 结构示意相对比例（非真实尺寸） | 由 `fov_w` 等推算（如 `core/scene.py::_light_geometry`、`buildLightModel` 的 `radius/length/PW/PD/BH`） | **只能**做几何可见性/遮挡/观感 | **必须**常驻「结构示意 · 非真实尺寸」徽标 | ❌ **禁止** |

  > 现状核对：`web/lab.html` 场景 1 单位 = 10 mm（`U=10`），但 `_light_geometry`/`buildLightModel` 的几何量是**按 `fov_w` 推算的示意比例**，不是实测毫米。故未标 real 的几何一律 `unit_kind:"illustrative"`，不得兑换成 `lightDim` 的毫米值，也不得写进规格表/验收结论。
  >
  > **校验规则（schema 强制）**：
  > 1. `unit_kind="illustrative"` 的几何对象内，**任一字段名匹配 `/_mm2?$/` → schema 非法**（示意值不得冒用 `_mm` 命名）。
  > 2. `unit_kind="measured_mm"` 的几何对象：所有尺寸字段**必须带 `_mm`/`_mm2`** 后缀，且所属 model `reality_level=A`。
  > 3. 换算：`U=10`（1 场景单位 = 10 mm）**仅用于渲染换算**（`_u × 10 = 渲染用 mm`），**不得据此把 `illustrative` 数值反标为 `measured_mm`**。

| shape | 示意字段名（`unit_kind=illustrative`，无量纲 `_u`） | 实测字段名（`unit_kind=measured_mm`，`_mm`） | 说明 | 现有代码对应 |
|---|---|---|---|---|
| `ring` | `radius_u`, `led_count`, `inward_tilt_deg` | `radius_mm`, `led_count`, `inward_tilt_deg` | 环半径/灯珠数/内倾角（`led_count`、角度无量纲，两套同名） | `_light_geometry` ring + `buildLightModel` ring |
| `bars` | `bar_count`, `spacing_u`, `length_u` | `bar_count`, `spacing_mm`, `length_mm` | 可对射/拉开（P0-3） | `bars` 分支 |
| `panel` | `width_u`, `depth_u`, `thickness_u`, `emits_upward`, `has_aperture` | `width_mm`, `depth_mm`, `thickness_mm`, `emits_upward`, `has_aperture` | 背光位 `emits_upward=true`；`has_aperture` 对应 FHFS 中孔（D1） | `panel` 分支 |
| `coax` | `beam_splitter_u` | `beam_splitter_mm` | 45° 半反镜 | `coax` 分支 |
| `dome` | `radius_u`, `aperture_u`, `inner_diffuse` | `radius_mm`, `aperture_mm`, `inner_diffuse` | 顶部镜头孔 + 内壁漫反射 | `dome` 分支 |
| `line` | `length_u`, `slit_width_u` | `length_mm`, `slit_width_mm` | 底部窄缝，配线阵 | `line` 分支 |
| `tunnel` | `length_u`, `arch_opening_u`, `end_caps` | `length_mm`, `arch_opening_mm`, `end_caps` | 拱顶纵向开口 + 端盖 + 风扇 | `tunnel` 分支 |

> **字段命名硬规则**：`illustrative` 几何对象**不得**出现任何 `_mm`/`_mm2` 后缀字段（否则 schema 非法）；尺寸类字段在 illustrative 下一律用无量纲 `_u`（`u` = 场景单位），`_mm` 只保留给 `measured_mm`。`led_count`/`bar_count`/角度/布尔量（`emits_upward`/`has_aperture`/`inner_diffuse`/`end_caps`）本身无量纲，两套同名。

> `geometry` 只描述形态与相对比例，**不是机械尺寸图**；`README.md:18` 免责声明继续生效。**几何量的真实性由 `unit_kind` 显式声明**：`measured_mm`（A 级、可入规格表/可与毫米互换）vs `illustrative`（C 级、仅示意、禁止入规格表、必须显示「结构示意」徽标）。A 级 model 的 `geometry` 用 `measured_mm` 且带公差；C 级 model / LightType 用 `geometry_template` 且 `unit_kind:"illustrative"`。**禁止把 `illustrative` 的相对比例当成真实机械尺寸**（这正是把 `fov×1.2` 推算值误当规格值的风险点，见契约 1.2）。

- **A2.5 真实性分级判定（原 A2.3，映射到三实体）**：

| 级别 | 判定 | 允许用途 | 在三实体中的典型落点 | UI |
|---|---|---|---|---|
| **A 真实可标定** | 规格书/图纸/本平台实测，带单位+来源+测量条件+不确定度 | 定量判据、规格表、与实测对标 | LightModel 绝对值光学；LabInstance 安装约束（若来自图纸） | 显示型号/来源/单位/不确定度 |
| **B 工程近似** | 有物理依据但简化，须写方法与失效边界 | 仅同会话相对/趋势 | LightModel 的 `reality_level=B`（如理想带通滤光片、`1/d²`照度） | 标「工程近似·仅相对量」+失效边界 |
| **C 纯示意** | 只为看懂结构/方向，不承载数值 | 只能看 | LightType 全部；`UNVERIFIED` model；LabInstance 示意安装 | 常驻「结构示意/非定量」徽标 |

> 特别强调：现状 `S.tint` 的 `[0.36,0.56,1.0]`、`emitMat` 的 `0.5+2.8*pow(...)`、`faceMat.gain=1.25` 都属**显示调色参数（C）**，不进 Registry 物理量，归 Part B 显示管线。

## A3. 光谱数据分级（新增，对应修订问题③）

**问题**：v0.1 把 `spectrum.samples` 混为一谈，未区分「相对趋势」与「可标定的绝对辐射」。相对 SPD 不能当绝对辐射测量数据；否则 Q4 会被伪满足（见契约 4.1/4.3）。

### A3.1 五类光谱数据各自独立 schema（统一 `SpectralCurve` 基类 + `kind` 判别）

```jsonc
// 公共结构 SpectralCurve
{
  "curve_id": "string (PK)",
  "kind": "relative_spd | absolute_spectral_irradiance | absolute_spectral_radiance | filter_transmittance | sensor_qe",
  "wavelength": { "unit": "nm", "range": [380, 780], "step_nm": null, "samples_nm": [400, 405, ...] },
  "values":     { "unit": "relative | W*m^-2*nm^-1 | W*sr^-1*m^-2*nm^-1 | 1 | e-/photon", "samples": [ ... ] },
  "source":     { "reality_level": "A|B|C", "ref": "string|null", "instrument": "string|null", "cal_date": "YYYY-MM-DD|null" },
  "conditions": { "geometry": { "distance_mm": null, "angle_deg": null, "area_mm2": null, "solid_angle_sr": null },
                  "temperature_K": null, "wavelength_resolution_nm": null },
  "uncertainty": { "kind": "relative|absolute", "value": null, "coverage": null }
}
```

| kind | 物理量 | 单位（强制） | 必填测量条件 | 允许的 reality_level | 用途 | Q4 门槛 |
|---|---|---|---|---|---|---|
| `relative_spd` | 相对光谱分布 | 相对（归一化，无量纲） | — | B（理想）/C（示意） | **仅**相对趋势比较 | 只出**相对变化**，禁止绝对光谱结论 |
| `absolute_spectral_irradiance` | 绝对光谱辐照度 E(λ) | `W·m⁻²·nm⁻¹` | `distance_mm`, `angle_deg`, `area_mm2`（或探测面） | **A**（须 calibration） | 可定量 E | 是绝对信号链的**必要起点**；能否升 A 级绝对估计见 A3.3 分级门槛 |
| `absolute_spectral_radiance` | 光谱辐亮度 L(λ) | `W·sr⁻¹·m⁻²·nm⁻¹` | `emitting_area_mm2`, `solid_angle_sr`, `angle_deg` | **A** | 可定量 L | 同 A3.3 分级门槛 |
| `filter_transmittance` | 滤光片透过率 T(λ) | 无量纲（0–1，可 %） | `incidence_angle_deg` | A（厂商曲线）/B（理想带通） | 光谱乘算 | 决定 Q4 是否可定量 |
| `sensor_qe` | 相机量子效率 QE(λ) | `e⁻/photon`（或 %） | `sensor_id` | A（厂商）/B（典型曲线） | 光谱乘算 | 同上 |

### A3.2 波长栅格、步长、单位、来源、真实性、兼容性校验

- **栅格约定**：每条曲线声明 `wavelength.range` 与 `step_nm`（或显式 `samples_nm`）。**不同曲线的栅格不必相同**，但在做乘法前必须 `resample(curves, λ_common)` 到会话声明的公共栅格：
  - `λ_common` 必须落在**所有**参与曲线 `range` 的交集内；
  - **禁止外推**：交集不足积分所需波段时，`validate_spectral_stack()` 直接报错并列出覆盖缺口；
  - 插值方法写进快照（如线性/最近邻），只允许 A 级曲线用线性插值并记录。
- **单位强制**：`values.unit` 必须与 `kind` 规定的单位一致，否则 schema 校验失败。
- **来源与真实性**：绝对类（辐照度/辐亮度）必须 `reality_level=A` 且带 `calibration`；相对类允许 B/C；T/QE 允许 A（厂商）/B（典型）。
- **兼容性校验 `validate_spectral_stack(spd, T, QE)`**：
  1. 波段交集 ⊇ 积分波段（否则拒绝，不给"看起来合理"的数）；
  2. 每条曲线单位合法；
  3. 若 `spd.kind == relative_spd`（或任一为 C）→ 结果强制降级为**相对**；
  4. **绝对合成按 A3.3 分级门槛判定**：`A SPD + B 滤光片或 B QE` **只能形成 B 级工程估计**（必须输出假设清单与不确定度，禁止标 A）；只有 `A SPD + A 滤光片 + A QE + A 光学透过率 + 已知几何/像元面积/曝光` 才可称 A 级绝对估计；缺任一环节 → 只输出相对。

### A3.3 Q4 门槛分级规则（修正：A SPD + B 滤光片/QE 不得标 A）

> v0.3 修正要点：旧稿「A 级 SPD 即可定量」不严谨。**A 级 SPD 只保证光源侧标定；若滤光片或 QE 仍是 B 级（典型曲线/理想带通），整链依旧含未标定环节，只能算 B 级工程估计，禁止标 A。**

**分级判定（`validate_spectral_stack` 输出 `grade`）：**

```
输入：spd, T_filter(λ), QE(λ), τ_lens(λ), material BRDF/反射率, geometry(F数/像元面积), exposure_t
1) 若 spd 为 relative_spd，或 缺材质 BRDF（无材质域） / 缺任一必要环节
      → grade = "relative"（输出相对变化，禁止绝对光谱结论；缺材质域时连 B 也不成立）
2) 否则若 {spd, T_filter, QE, τ_lens, material BRDF, geometry, t} 全为 A 级且几何/像元面积/曝光已知
      → grade = "A"（A 级绝对估计），输出带单位 + 不确定度传播。
3) 否则（spd 为 A 级，但 T_filter / QE / τ_lens / material BRDF 存在 B 级）
      → grade = "B"（B 级工程估计）
      必须输出：假设清单（哪几项是 B/理想/典型曲线）+ 不确定度 + 失效边界；
      **禁止标记为 A / 禁止作为"真实测量结果"。**
说明：材质 BRDF 存在但仅 B 级 → 最高 B 级工程估计；材质 BRDF 完全缺失（无材质域）→ 只能 relative（见 1）。
```

**绝对信号链（相机接收信号 → 绝对量的乘算关系，逐项列来源要求）：**

```
S_signal(λ) ≈ L_r(λ) · T_filter(λ) · τ_lens(λ) · (π/(4·F²)) · A_pix · QE(λ) · (t / E_photon(λ))
其中 E_photon(λ) = h·c / λ      （光子能量，h=6.626e-34 J·s, c=2.998e8 m/s, λ 用 m）
  T_filter(λ)：滤光片光谱透过率（无量纲，随 λ、随入射角变），来自 SpectralCurve.kind=filter_transmittance
  τ_lens(λ)  ：镜头/光学系统光谱透过率（含镀膜、镜片吸收；与滤光片分开存、分开标定、分开评级）
```

| 链路项 | 符号 | 单位 | 来源要求（要升级到 A） |
|---|---|---|---|
| 入射照度（光源侧起点） | `E(λ)`/`E(x,z)` | `W·m⁻²`·`nm⁻¹` 或 `lx` | A 级绝对 SPD + 标定几何（见 D1 口径裁决） |
| 工件表面反射辐亮度 | `L_r(λ)` | `W·sr⁻¹·m⁻²` | **依赖材质 BRDF/反射率**——A 级需材质 BRDF 来源；当前**无材质域**（D7 未决），故这一段现状**未具备** |
| 滤光片光谱透过率 | `T_filter(λ)` | 无量纲（0–1） | 来自 `SpectralCurve.kind=filter_transmittance`；A 级需厂商实测曲线 |
| 镜头/光学系统透过率 | `τ_lens(λ)` | 无量纲（0–1） | 含镀膜/镜片吸收，**与滤光片分开存/分开标定/分开评级**；A 级需实测 |
| 光学几何因子 | `π/(4·F²)`（F 数为光圈）或立体角 | 无量纲/`sr` | A 级需光圈 F 数与像元立体角已知 |
| 像元面积 | `A_pix` | `m²` | A 级需传感器像元尺寸实测/规格 |
| 量子效率 | `QE(λ)` | `e⁻/photon` | A 级需厂商/实测曲线；B 级则整链降 B |
| 曝光时间 | `t` | `s`（D6 待裁决） | A 级需快门/曝光实测 |
| 光子能量换算 | `h·c/λ` | J | 物理常量，确定性 |

> **Q4 现状结论**：当前项目**没有任何 A 级光谱曲线**（`S.tint`/`cct` 只是颜色参数），且**无 `T_filter(λ)`/`τ_lens(λ)` 的分级实测数据、无曝光单位、无材质 BRDF 域**，故按分级规则 **Q4 现状只能是 `relative`（相对/方向性）**——**当前亦无材质 BRDF 域，故按新门槛连 B 级工程估计都不成立，只能 relative**。这与五问契约 Q4「未具备真实光谱滤光片计算能力」的判断完全一致，不得因本设计改写为已实现。

## A4. 静态 Registry 与实验运行态分离（新增，对应修订问题②）

### A4.1 边界表（逐字段划定"谁能改"）

| 数据 | 归属 | 存放 | 运行期可变？ | 谁能写 |
|---|---|---|---|---|
| LightType（形态/分类/geometry_template） | **静态** | `registry/types.json` | ❌ 只读 | 离线维护 |
| LightModel（型号/绝对值光学/光谱引用/真实性） | **静态** | `registry/models.json` + `registry/spectra/` | ❌ 只读 | 离线维护 |
| LabInstance（安装位/允许范围/默认值/基准姿态） | **静态（配置）** | `registry/instances.json` | ❌ 只读（部署时定） | 离线维护 |
| Filter / Sensor QE / Material | **静态** | `registry/filters.json`/`sensors.json`/`materials.json` | ❌ 只读 | 离线维护 |
| 当前 `h / tilt / azim` | **运行态** | `ExperimentSession.installState[instance_id]` | ✅ | UI `setSession()` |
| `enabled / power` | **运行态** | `ExperimentSession` | ✅ | UI |
| 当前选择的光源实例 / 滤光片 / 材质 | **运行态** | `ExperimentSession.selected*` | ✅ | UI |
| 当前视图（rig/macro）/ 实验配置 | **运行态** | `ExperimentSession.view / config` | ✅ | UI |
| 曝光档、FOV、WD | **运行态** | `ExperimentSession.optics / exposure` | ✅ | UI |

**硬规则**：**用户操作实验台只写 `ExperimentSession`，永不写 Registry**。Registry 对象在加载后 `Object.freeze`（Python 用 `frozen dataclass` + `MappingProxyType`），任何运行期写入在开发期即抛错。

### A4.2 `ExperimentSession` schema（运行态，唯一可写状态）

| 字段 | 类型 | 单位 | 说明 |
|---|---|---|---|
| `session_id` | string(uuid) | — | 会话标识 |
| `registry_version` | string | — | 加载时锁定的 Registry 版本/内容哈希 |
| `selected_instance_id` | string | — | 当前选中实例（FK→LabInstance） |
| `install_state` | map<instance_id, {h_mm, tilt_deg, azimuth_deg, enabled, power_pct}> | mm/deg/% | **每个实例的当前值**（受 LabInstance 范围约束）。物理存储为 `SESSION_INSTALL_STATE` 行表，**复合主键 `(session_id, instance_id)`**，见 A4.2.1 |
| `view` | string(enum) | — | `rig\|macro`（**仅影响显示管线**） |
| `optics` | object | mm/deg | `{fovW, fovH, wd, sensor_id}` |
| `exposure` | object | 见 D6 | `{value, unit}`（物理曝光，待裁决单位） |
| `filter_id` | string\|null | — | 当前滤光片（FK→Filter） |
| `material_id` | string\|null | — | 工件材质（FK→Material） |
| `timestamp` | string(ISO8601) | — | 更新时间 |

**范围校验**：`setSession()` 对每个 `install_state` 值校验落在对应 `LabInstance.allowed_*_range` 内；越界则**钳制 + 记录 warning 进 session**（禁止静默越界），并把钳制写进快照。

### A4.2.1 `SESSION_INSTALL_STATE`（运行值的行表形态，复合主键）

| 字段 | 类型 | 主键/外键 | 说明 |
|---|---|---|---|
| `session_id` | string | **PK**（FK→ExperimentSession） | 属于哪次会话 |
| `instance_id` | string | **PK**（FK→LabInstance） | 对应哪台实例 |
| `h_mm` | number | — | 当前安装高度 |
| `tilt_deg` | number | — | 当前倾角 |
| `azimuth_deg` | number | — | 当前方位角 |
| `enabled` | bool | — | 当前开关 |
| `power_pct` | number | — | 当前功率 |

- **复合主键 `(session_id, instance_id)`**：同一 `LabInstance` 可被**多个** `ExperimentSession` 引用，运行值按 `session` 隔离（同一台灯在会话 A 和会话 B 里可以有不同的 `h/tilt/azim`，互不影响）。
- 关系：`ExperimentSession 1 ─< N SessionInstallState`；`LabInstance 1 ─< N SessionInstallState`（一台实例可在多个会话中各有一行）。

### A4.3 `ExperimentSnapshot`（测量时冻结，保证可复算）

```jsonc
{
  "snapshot_id": "uuid",
  "session_id": "uuid",                  // FK→ExperimentSession（一会话多快照）
  "registry_version": "abc123",          // 锁定静态数据版本
  "session": { /* A4.2 全量深拷贝 */ },
  "resolved": {                          // 快照时把 FK 解引用成当时的值，防止后续 Registry 变更影响复算
    "instance": { "instance_id": "...", "model_id": "...", "type_id": "RS" },
    "lamp": { "reality_level": "A", "radiometry": {...}, "spectral_curve_refs": [...] },
    "filter": { "filter_id": "...", "curve_id": "..." } | null,
    "sensor": { "sensor_id": "...", "qe_curve_id": "..." }
  },
  "stateHash": "sha256:...",             // = sha256(canonical_json(session)+registry_version+resolved)
  "created_at": "ISO8601"
}
```

- **关系（修正为一对多）**：`ExperimentSession 1 ─< N ExperimentSnapshot`。一次会话可多次测量，每次生成一个**冻结当时工况**的快照（0..N 个），不得假设"一会话只一个快照"。
- **可复算**：只要 `resolved` 与 `registry_version` 都在快照内，即可脱离当前 UI 状态重算同一测量值；重算结果与 `stateHash` 一并校验。
- **测量记录必须内嵌快照**（见 B6 对照格式），做到"当时是什么工况"零歧义。

### A4.4 禁止用户操作污染静态数据的机制

1. Registry 加载即冻结（`freeze`）；session 写入走唯一 `setSession()`，其入参类型不含任何静态字段。
2. 派生层（core/registry.py / LightRegistry JS）返回 `Readonly` 视图；对静态字段的赋值在开发期断言失败。
3. 一致性测试：随机操作 session 1000 次后，`registry/*.json` 的文件哈希不变。

## A5. 消费方读取与派生机制（原 A3，更新为三实体）

### A5.1 唯一真源与派生图

```
                 ┌─────────────────────────────────────────────┐
                 │ registry/  (唯一真源, 人工编辑, 进 git, 只读加载)  │
                 │  types.json / models.json / instances.json    │
                 │  spectra/*.json / filters.json / sensors.json │
                 │  materials.json / *.schema.json               │
                 └───────────────────┬─────────────────────────┘
                                     │ scripts/gen_registry.py（唯一生成脚本）
        ┌────────────────────────────┼──────────────────────────────┬──────────────────┐
        ▼                            ▼                              ▼                  ▼
 core/registry.py             docs/lab-data.js                docs/opt-light-      tests/test_registry.py
 load_types/models/           window.LightRegistry             catalog.md（表自动   FK/reality/spectral
 instances/session_io         （浏览器静态消费者）              生成）              一致性（CI 门禁）
        │                            │
        ▼                            ▼
 demo_server /api/lab          web/lab.html + docs/lab.html
 core.scene.build_lab()        fetchLab() → 几何/安装/型号/真实性
```

**关键改造**：`docs/lab-data.js`（现为手工移植）改为 `gen_registry.py` 生成物；`web/lab.html` 的 `DEF` 与 `buildLightModel()` 各分支改为消费 `fetchLab()` 返回的 Registry 派生数据，删除硬编码常量。

### A5.2 接口签名

**Python（`core/registry.py`）**

```python
DATA_DIR = "registry/"
SCHEMA_DIR = "registry/"

def load_types(*, validate=True) -> Mapping[str, LightType]: ...
def load_models(*, validate=True) -> Mapping[str, LightModel]: ...
def load_instances(*, validate=True) -> Mapping[str, LabInstance]: ...
def load_spectra(ids: list[str]) -> Mapping[str, SpectralCurve]: ...
def get_light(model_id: str) -> LightModel: ...            # 未知 id 抛 KeyError，不静默回退
def geometry_for(model_id: str, fov_w: float, scan: str) -> dict: ...   # A 用实测，C 用模板
def install_for(instance_id: str) -> LabInstance: ...
def physical_fields(model_id: str) -> dict: ...            # 只返回 reality_level∈{A,B} 的物理量
def validate_spectral_stack(spd_id, t_id, qe_id) -> SpectralStackResult: ...
```

**浏览器（生成物 `docs/lab-data.js`，全局 `LightRegistry`）**

```js
// 由 gen_registry.py 生成，文件头 // GENERATED — DO NOT EDIT
LightRegistry.types / .models / .instances      // 只读快照（Object.freeze）
LightRegistry.getModel(modelId)                 // → LightModel
LightRegistry.geometryFor(modelId, fovW, scan)  // 等价 Python
LightRegistry.installFor(instanceId)            // → LabInstance（只读约束）
LightRegistry.physicalFields(modelId)           // 只含 A/B 级物理量
LightRegistry.spectra(ids) / LightRegistry.validateSpectralStack(...)
LightRegistry.version                           // schema_version + 数据内容 hash
```

### A5.3 一致性校验的三道闸（+ v0.7.0 增补）

1. **Schema 校验**：`jsonschema` 校验字段类型/枚举/单位成对/reality_level 强约束（C 级绝对量为 null 等）。
2. **关系校验**：外键完整性（LabInstance→LightModel→LightType）、唯一性、范围合法。
3. **光谱兼容校验**：`validate_spectral_stack` 对预置组合跑波段交集/单位/真实性门槛。
4. **派生一致性**：`gen_registry.py --check` 确保 Python/JS/文档派生与真源逐字节一致。
5. **跨端等价测试**：`tests/test_registry.py` 用同一组 `(model_id, fov, wd)` 调 Python `build_lab()` 与 Node `LightRegistry.buildLab()`，逐字段比对（把现 24 组人工比对固化为自动化）。

## A6. 迁移路径（v0.6.7 → 新架构，分阶段、每步可独立验证、可回退）

| 阶段 | 动作 | 可独立验证 | 回退 |
|---|---|---|---|
| **S1 建库（等价）** | 新建 `registry/`；把现 8 形态建成 8 个 LightType + 8 个 `UNVERIFIED::<type>` LightModel（reality_level=C，绝对量全 null）+ 8 个默认 LabInstance（默认值/范围取自现 `LAB_MOUNT`/`DEF`）；加 `gen_registry.py --check` | `--check` 通过；跨端测试全绿；页面**行为零变化**（截图逐像素同） | 删新增文件 |
| **S2 Python 收敛** | `core/registry.py` 落地；`core/scene.py` 的 `LAB_LIGHTS`/`FORM_SHAPE`/`LAB_MOUNT` 改从 Registry 读（保留旧名只读别名 + deprecation）；`_light_geometry`/`build_lab` 改调 `geometry_for`/`install_for` | `/api/lab` 返回与 S1 逐字段一致；现 `tests/` 全绿 | 别名回退旧字面量 |
| **S3 浏览器收敛** | `web/lab.html` 删 `DEF`；`applyMount/updateHud` 读 mount 派生；`buildLightModel` 各分支几何从 `geo` 派生 | 静态页与本地页同参截图一致；P0-1 登记机制化（见 B4） | 恢复 `DEF` |
| **S4 静态页收敛** | `docs/lab-data.js` 改为生成物；纳入 `build_docs.py --check` | 双 `--check` 绿；GitHub Pages 行为不变 | 恢复手工 JS |
| **S5 运行态分离** | 引入 `ExperimentSession` + `setSession()` 范围校验；UI 改走 session，不碰 Registry | 1000 次随机操作后 `registry/*.json` 哈希不变；越界钳制有 warning | session 退回直接改 `S` |
| **S6 双管线骨架** | 建 `MeasurementPipeline`（独立 renderer/target，NoToneMapping）与 `DisplayPipeline`（现 composer 迁入）；`drawInset` 去 try/finally | B0 回归门禁：切 `view` 100 次 readback 哈希一致（**此步才可能真正验证隔离**） | 保留旧 `drawInset` 分支 |
| **S7 光谱/绝对量填充** | 总指挥裁决 D2/D3/D4 后，逐 model 补 A 级绝对曲线与标定；reality_level 升级 | 只有 A 级字段进测量；HUD 未标定显示「待核实」；Q4 仍按门槛只出相对（除非 A 齐备） | 保持 C 级 |
| **S8 文档收敛** | `opt-light-catalog.md` 表格由 Registry 生成；清 `scene.py:46` 文案 | 文档表与 Registry 一致 | 手写 + 校验警告 |

> 注：S6 是关键分水岭——**在此之前"双管线隔离"只是设计目标，S6 完成并通过回归门禁后才算"已验证"**。本报告不把 S6 完成前的一切描述为功能实现。

## A7. 扩展性论证（三实体版）

**新增一种光源类型/产品（如 FHFS 中孔前置面光）**：
- 复用现有 `shape=panel` + `has_aperture=true`：加 1 个 LightType（或复用 HFS 加 variant 标记，见 D1）+ 1 个 LightModel(**1 条 model 记录**) → 消费者零改动（`gen_registry --check` 自动覆盖）。
- 新 `shape`（如 `aperture_panel`）：LightType 登记 + `buildLightModel` 加 1 个几何分支 = **2 处**；schema 枚举强制登记，未实现则 `--check` 报错，防"数据有、渲染无"。

**新增一种材质**：`registry/materials.json` 加 1 条（含 `reality_level` 与 BRDF 来源）；测量管线材质查表自动可用；显示美术材质分离。**不属于 Light Registry**，是独立数据域（决策 D7）。

**对比现状**：现新增一种光源要改 `light.py`、`scene.py`（3 表）、`lab.html`（DEF + buildLightModel）、`lab-data.js`、`opt-light-catalog.md` **≥6 处**且无一致性保证。

## A8. 实体关系图

> Mermaid 源同 `v0.7.0-实体关系图.md`（单独文件），下方为内嵌版。

```mermaid
erDiagram
    LIGHT_TYPE ||--o{ LIGHT_MODEL : "has (type_id)"
    LIGHT_MODEL ||--o{ LAB_INSTANCE : "installed as (model_id)"
    LAB_INSTANCE ||--o{ SESSION_INSTALL_STATE : "runtime values (multi-session)"
    EXPERIMENT_SESSION ||--o{ SESSION_INSTALL_STATE : "contains (PK session+instance)"
    EXPERIMENT_SESSION ||--o{ EXPERIMENT_SNAPSHOT : "frozen as (1..N)"
    LIGHT_MODEL ||--o{ SPECTRAL_CURVE : "spd (spectral.curve_refs)"
    FILTER ||--o{ SPECTRAL_CURVE : "T(lambda)"
    SENSOR ||--o{ SPECTRAL_CURVE : "QE(lambda)"
    EXPERIMENT_SESSION }o--|| FILTER : "selects (filter_id)"
    EXPERIMENT_SESSION }o--|| MATERIAL : "workpiece (material_id)"
    EXPERIMENT_SESSION }o--|| LAB_INSTANCE : "selects (selected_instance_id)"
    EXPERIMENT_SNAPSHOT ||--o{ MEASUREMENT_RESULT : "embeds stateHash"

    LIGHT_TYPE {
        string type_id PK
        string shape
        string emitting_semantics
        string reality_level "C"
    }
    LIGHT_MODEL {
        string model_id PK
        string type_id FK
        string vendor
        string reality_level "A|B|C"
        number flux_lm "null if C"
    }
    LAB_INSTANCE {
        string instance_id PK
        string model_id FK
        string mount_type
        range allowed_h_range_mm
        range allowed_azimuth_range_deg
    }
    SESSION_INSTALL_STATE {
        string session_id PK "PK(session_id,instance_id)"
        string instance_id PK "PK(session_id,instance_id) FK"
        number h_mm
        number tilt_deg
        number azimuth_deg
        boolean enabled
        number power_pct
    }
    EXPERIMENT_SESSION {
        string session_id PK
        string selected_instance_id FK
        string view
        string filter_id FK
        string material_id FK
        string registry_version
    }
    EXPERIMENT_SNAPSHOT {
        string snapshot_id PK
        string stateHash
        string registry_version
    }
    SPECTRAL_CURVE {
        string curve_id PK
        string kind
        string unit
        string reality_level
    }
```

> **v0.3 关系修正（必须）**：
> - `ExperimentSession 1 ─< N ExperimentSnapshot`（**一对多**：一次会话可多次测量产生多个快照，此前误写为 `||--o|` 0..1，已改）。
> - `SessionInstallState` 复合主键 **`(session_id, instance_id)`**，两列均标注 PK；`instance_id` 同时是 FK→LabInstance。
> - **同一 `LabInstance` 可被多个 `ExperimentSession` 引用**，运行值（h/tilt/azim/enabled/power）按 `session_id` 隔离，互不影响。

---

# Part B：测量 / 显示双管线

## B0. v0.7.0 七项可验证性审查（逐项：现状事实 / 设计目标 / 未验证假设）

> 审查纪律：**当下代码能核对的写"现状事实"；尚未落地的写"设计目标"；技术上需先做最小验证才能确认的写"未验证假设"。不用概念替代技术方案。**

### 审查1：测量管线与显示管线是否真正隔离？

- **现状事实**：**未隔离**。`web/lab.html` 只有**一个** `renderer`(:401)、**一个** `scene`(:409)、**一个** `composer`(:435)。所谓"小窗测量" `drawInset()`(:1659) 直接用同一 `renderer.render(scene, camCam)` 出图。
- **设计目标**：两个 `WebGLRenderer` 实例——显示 renderer（可见 canvas + composer 后处理链）、测量 renderer（**离屏/独立 canvas**，无 composer，`toneMapping=NoToneMapping`，自带 HalfFloat target）。两 scene 独立。
- **未验证假设**：单页同时开 2 个 WebGL context 的兼容性/显存开销需最小 demo 验证（浏览器 context 上限、移动端）。**在此验证通过前，隔离只是设计目标。**

### 审查2：是否共享 renderer / composer / 全局曝光导致串扰？

- **现状事实**：**是，确实串扰**。`renderer.toneMapping` 全局 ACES(:405)，`renderer.toneMappingExposure` 全局被 `drawInset` 临时改 `S.exposure*0.86`(:1690) 后 `finally` 还原(:1700)；`updateFill()`(:426) 全局改 `environmentIntensity`/`rimFill`。`S.view` 切换实测 28.4–31.8 灰阶漂移（五问契约 M4）。
- **设计目标**：曝光/色调映射/造型光**只存在于各自 pipeline 的构造参数**，测量 pipeline 的 `setScene()` 入参类型不含这些字段；两 renderer 各自持有自己的 `toneMapping`，结构上无法互相改写。
- **结论**：串扰是**已确证的现状缺陷**；设计目标是从结构上消除，但**代码尚未实施**。

### 审查3：测量结果是否完全不受 Bloom / 色调映射 / AO / 自动曝光影响？

- **现状事实**：**受影响，且当前无测量能力**。全场景经 `ACESFilmicToneMapping` + `UnrealBloomPass`(:437) + `OutputPass`(:439) 才出屏；全文件 **grep 无 `readPixels`/`readRenderTargetPixels`**，没有任何线性读回路径。也就是说：**今天从画布取到的任何数都已被后处理污染，不能当测量值**。
- **设计目标**：测量在**独立 HalfFloat target** 上、`NoToneMapping`、无 bloom/AO/flare/自动曝光；`readRenderTargetPixels` 得线性 HDR，再乘校准得物理单位。
- **未验证假设**：`WebGLRenderTarget` + `readRenderTargetPixels` 在目标浏览器（含静态页 GPU 差异）返回的数值稳定性、HalfFloat 精度是否足够，需实测标定。

### 审查4：共享场景几何与隔离光照配置的边界是否明确？

- **现状事实**：全部对象在同一 scene，几何/光照/后处理无法分界。
- **设计目标（必须技术明确，不能含糊）**：three.js 中一个 `Object3D` 只能有一个 parent，不能同时挂两个 scene。因此"共享几何"落到：**共享 `BufferGeometry`（与只读几何定义）**，而 **`Object3D` 与 `Material` 各自独立 clone**（`mesh.clone()` 共享 `geometry` 引用但 material 可替换；测量 scene 用**物理材质**，显示 scene 用**美术材质**）。测量 scene 是**独立的简化物理场景**（工件受光面 + Registry emitters），不含机台/装饰/光幕。
- **未验证假设**：同一 `BufferGeometry` 被两个 renderer 上下文各自上传是否产生 warning/浪费可接受（three.js 按 renderer 分别上传），需最小 demo 验证。**这是本设计的核心技术假设，必须验证后才可写"已隔离"。**

### 审查5：半浮点 buffer、readPixels、色彩空间、曝光、单位是否一致？

- **现状事实**：three 现代版（≥r163，vendor 含 `OutputPass`）；`outputColorSpace` 未显式设（默认 sRGB）；`EffectComposer` 默认 HalfFloat 目标但**末级 `OutputPass` 把线性→显示 sRGB**；**无独立测量 target、无 readPixels、曝光无单位**。
- **设计目标（一致性契约）**：
  - 测量 target：`{ type: HalfFloatType, colorSpace: NoColorSpace（线性）, format: RGBAFormat }`，`renderer.toneMapping = NoToneMapping`；
  - `readRenderTargetPixels` 得**线性**浮点；**读回值 = 相对辐射量**（引擎归一化单位）；
  - 转物理单位：`physical = readback × calibration_scale`，`calibration_scale` 由 A 级绝对量反推并写进快照；**无 A 级标定则单位退化为"relative DN"**；
  - 曝光：测量用**固定物理曝光**（`exposure{value,unit}`，单位待 D6），写入快照与 stateHash；显示曝光与测量曝光**互不引用**；
  - 色彩空间：测量链全程线性，**只在最终给人看时**一次性映射到 sRGB（映射参数不回流数值）。
- **未验证假设**：跨 GPU 的 HalfFloat readback 位级一致性、sRGB/线性边界是否被 `WebGLRenderer` 默认设置暗中改写，需实测。

### 审查6：Inset 与主视图是否还需要临时修改全局状态？

- **现状事实**：**需要**。`drawInset()`(:1659–1710) 用 try/finally 改 5 个全局量。这就是 P0-4 补丁。
- **设计目标**：**不需要**。测量走独立 pipeline（读自己的 target），显示 inset（若保留视觉小窗）走显示 pipeline 的独立 `vmCam`+独立 target；两路径都不碰对方全局量。
- **未验证假设**：无（此为目标，S6 完成后才可验证"确实不再需要"）。

### 审查7：测量数据能否携带完整会话元数据并重复计算？

- **现状事实**：**不能**。无 session 概念、无 readback、无快照；元数据靠 QA 脚本手工标注（五问契约 5.2 ❌）。
- **设计目标**：`ExperimentSnapshot`（A4.3）内嵌 `resolved` + `registry_version` + `stateHash`；`MeasurementResult` 内嵌快照；只要快照在，即可脱离 UI 重算并校验 stateHash 一致。
- **未验证假设**：canonical JSON 的浮点序列化稳定性（需固定精度/舍入约定）才能保证 stateHash 跨端一致，需实现时验证。

> **B0 总结（诚实的现状判断）**：**七项中，1/2/3/6 现状均为"未隔离/有串扰/无测量能力/需临时全局改"——即当前项目在这几项上是"设计未落地"而非"已具备"。4/5/7 属于"设计已给技术方案但未实施验证"。因此本设计**不能**把双管线描述为已实现，只能描述为"已给出可实施、可验证的设计方案"。**

## B1. 职责边界（保留 v0.1，修正 renderer/scene 技术方案）

| 维度 | 测量管线 `MeasurementPipeline` | 显示管线 `DisplayPipeline` |
|---|---|---|
| 目的 | 产出「数字 + 状态证据」，可复现、可对照实测 | 产出「视觉证据」，给人看清结构与光路 |
| **Renderer** | **独立第 2 个 `WebGLRenderer`**（离屏 canvas），`toneMapping=NoToneMapping` | 现有 renderer（可见 canvas） |
| 渲染目标 | `WebGLRenderTarget{HalfFloat, colorSpace:Linear/NoColorSpace}` | 屏幕 canvas（经 composer） |
| 场景图 | **独立简化物理 scene**：工件受光面 + Registry emitters（共享 BufferGeometry，独立 Object3D+物理 Material） | display scene：机台 + 灯体壳 + 造型光 + 标注 + 光幕 |
| 相机 | 由光学参数定（fov/wd/sensor），**与 `S.view` 无关** | `mainCam`（rig/macro 由 session.view 决定） |
| 光照集合 | **仅** Registry `physicalFields()` 的灯（开/关可控） | `rimFill`/`rimFill2` + 环境 + 灯体发光面 |
| 色调映射 | `NoToneMapping` | `ACESFilmicToneMapping` + bloom + OutputPass |
| 曝光 | 固定物理曝光（写进快照/hash） | 显示曝光（含 view 调色） |
| 后处理 | **无** bloom/flare/SSAO/电影调色/自动曝光 | 允许 bloom/标注/剖面/exploded |
| 输出 | `MeasurementResult{value,unit,uncertainty,stateHash}` | 像素画面（仅人眼判读） |
| 数值来源 | `readRenderTargetPixels` 读线性值 | **禁止**从显示像素反推任何数值 |

## B2. 状态归属：谁设置、谁读取（更新为 ExperimentSession）

```
        ┌───────────────────────────────────────────────┐
        │  ExperimentSession（唯一可写运行态）              │
        │  selected_instance_id, install_state[], view,   │
        │  optics, exposure, filter_id, material_id       │
        │  —— 由 UI setSession() 写（含范围钳制）           │
        └───────────────────┬───────────────────────────┘
                            │ 只读快照（freeze）
              ┌─────────────┴─────────────┐
              ▼                           ▼
   MeasurementPipeline.setSession()  DisplayPipeline.setSession()
   读 Registry physicalFields + 几何   读几何 + 显示配置（含 view）
   写自有 HalfFloat target            写屏幕 canvas
              │                           │
              ▼                           ▼
   MeasurementResult（数值+快照+hash）  DisplayFrame（画面）
   （只读，不回写 session）             （只读，不回写 session）
```

**硬规则**：
1. `MeasurementPipeline.setSession()` 参数**类型上不含** `view`/`rimFill`/`envIntensity`/`toneMapping`。
2. 测量管线**禁止**引用显示 scene / 显示 renderer / composer。
3. `stateHash = sha256(canonical_json(snapshot))`，浮点按固定精度序列化。

## B3. 根治 P0-4 式补丁（保留 + 更新）

现状 `drawInset()` 的 try/finally 本质：**临时篡改全局显示态，再渲染"伪测量"画面**。缺陷：与主视图共用 scene/renderer（一改全局就漂移，实测 31.8 灰阶）；临时量（0.30/0.86/envMapIntensity=0.35）是为对齐画面的美术常数；finally 只保证还原，不保证隔离。

**架构根治**：
1. **废掉 try/finally**：测量走 `MeasurementPipeline.readback()` 读独立 target；视觉小窗走显示管线独立 `vmCam`+独立 target。两条路都不改对方全局量。
2. **造型光物理隔离**：`rimFill`/`rimFill2`/`RoomEnvironment` 只属显示 pipeline；`updateFill()` 改名 `setDisplayViewFill()`，只写显示对象。
3. **测量态不可写**：`ExperimentSession` 冻结快照；测量 `RenderConfig` 构造后 freeze。
4. **回归门禁**：约束测试「切 `session.view` 100 次，`MeasurementPipeline.readback()` 的 stateHash/数值必须完全一致」——把 P0-4 从"靠人记得还原"变成"机制上不可能发生"。**该门禁在 S6 完成后才可执行。**

## B4. 顺带根治 P0-1 / P0-3（保留）

- **P0-1（emissives 漏登记）**：显示管线把「灯体发光面材质」登记做成**构建期自动收集**——遍历 `LightModel` 的 emitting_surface，每建一个发光 mesh 调 `registerEmissive(mesh)`；`--check` 阶段用「shape 分支发光面数量 vs 登记表数量」断言捕获漏登记。
- **P0-3（2BS 方位角灯体与夹座脱开）**：`install_state.azimuth` 为单一变换源，`lightGroup` 与 `bracket` 同属 `rigAssembly` 父节点，旋转施加父节点，子件不各自转。

## B5. 技术实现细节：双 renderer + 几何共享 + 半浮点/色彩/曝光/单位（新增，回应审查 4/5）

```ts
// —— 状态容器 ——
interface ExperimentSession { /* A4.2 */ }
interface ExperimentSnapshot { /* A4.3 */ }
function setSession(patch: Partial<ExperimentSession>): Readonly<ExperimentSession>; // 唯一写入口，带范围钳制

// —— 测量管线（独立 renderer + 独立物理 scene）——
class MeasurementPipeline {
  private renderer: WebGLRenderer;          // 第 2 个 context（离屏），toneMapping=NoToneMapping
  private target: WebGLRenderTarget;        // HalfFloat, colorSpace=NoColorSpace, RGBA
  private scene: Scene;                      // 简化物理 scene
  private camera: PerspectiveCamera;         // 由 optics 定，与 view 无关
  constructor(registry: LightRegistry, opts: { w: number; h: number });
  setSession(s: Readonly<ExperimentSession>): void;  // 不含 view/rimFill/env
  // —— Q3 三层，禁止跨层混用（详见 B6.1）——
  sampleIrradiance(grid: GridSpec): IrradianceSample[];        // ① 入射照度 E(x,z)，与材质无关
  sampleReflectedRadiance(grid: GridSpec, materialId: string): RadianceSample[];  // ② 反射辐亮度 L_r（依赖 BRDF，现未具备）
  cameraSignal(): CameraSignal;                                 // ③ 相机图像信号（依赖曝光/QE/光学）
  // —— Q4 ——
  imageGray(filterId?: string): GrayFrame;
  readback(): MeasurementResult;             // readRenderTargetPixels + snapshot + stateHash
}

// —— 显示管线（现有 renderer/composer 迁入）——
class DisplayPipeline {
  constructor(registry: LightRegistry, canvas: HTMLCanvasElement);
  setSession(s: Readonly<ExperimentSession>): void;
  setView(v: 'rig' | 'macro'): void;         // 仅此生效
  render(): void;                            // composer.render()（ACES+bloom+OutputPass）
  exportVisualEvidence(): Blob;
}
```

**一致性契约（写死）**：
- 测量 target `toneMapping=NoToneMapping`、`colorSpace=NoColorSpace`（线性）；**只在最终展示映射到 sRGB，映射参数不入数值**。
- 读回值 = 引擎线性相对量；`physical = readback × calibration_scale`（A 级有标定才有单位，否则 `relative DN`）。
- 曝光：`session.exposure{value,unit}` 固定写入快照；显示曝光独立。
- 几何共享：`BufferGeometry`（只读）共享；`Object3D`/`Material` 各自独立（测量用物理材质，显示用美术材质）。

## B6. 可验证性：5 问题落点（保留 + Q4 按 A3 门槛细化）

| # | 问题 | 落地接口 | 输出（带单位/不确定度） |
|---|---|---|---|
| 1 | 真实结构？ | `registry.getModel(model_id)` → geometry + emitting_surface + install + reality_level | 结构记录 + 型号来源 + 「示意/已标定」标记 |
| 2 | 光线来向？ | `emitting_surface.normal` 经 session/install 变换到世界；`photometry` 定方向分布 | `RaySet{origin_mm, direction, intensity_rel}`，可追溯字段 |
| 3 | 收到多少光？ | 三层链路 **①+②+③（详见 B6.1）**：`sampleIrradiance`(①入射照度) → `sampleReflectedRadiance`(②反射辐亮度) → `cameraSignal`(③图像信号) | ① `IrradianceSample{x,y,E_W_m2\|lux\|relative,u_rel,status}`（**无 A 标定返回 relative，不编造 W/m²**）；②③ 见 B6.1 |
| 4 | 换滤光片？ | `imageGray(filter)`：按 `validate_spectral_stack` 判定 | **相对门（spd 非绝对/T 为 B/C/缺 A）→ 只出相对变化**；绝对门（A 齐备）→ 绝对信号 + 不确定度 |
| 5 | 能否实测验证？ | `MeasurementResult` + `ExperimentSnapshot{stateHash}` + 对照格式 | 见下 |

### B6.1 Q3 三层落地接口与 BRDF 隔离

> Q3「工件表面接收到多少光」不是单一量，必须拆成**三层**，每层单位/真实性不同，且**不得跨层混用**。接口签名见 B5。

**① 入射照度 `E(x,z)` / `E(λ)` —— 与材质无关**
- 接口：`sampleIrradiance(grid: GridSpec): IrradianceSample[]`
- 物理量：工件表面**入射照度**，`lx` 或 `W·m⁻²`（口径待 D1）。
- 只依赖：光源 SPD / 配光曲线 / 几何距离与入射角（`1/d²` + cos + 配光权重积分）+ 遮挡（射线命中）。**完全不依赖工件材质**。
- 返回：`IrradianceSample{ x_mm, z_mm, E_W_m2 | E_lux | relative, u_rel, status }`。
- 真实性门槛：**无 A 级标定 → `status="relative"`，禁止编造 `W/m²` 绝对值**。

**② 工件表面反射辐亮度 `L_r` —— 依赖 BRDF（当前不可产出）**
- 接口：`sampleReflectedRadiance(grid: GridSpec, materialId: string): RadianceSample[]`
- 物理量：反射辐亮度 `W·sr⁻¹·m⁻²`。
- 物理式（**BRDF 在固定波长下对入射方向立体角 `dω_i` 积分，不是对波长 `dλ` 积分**）：
  `L_r(λ,θr,φr) = ∫_Ωi L_i(λ,θi,φi) · BRDF(λ,θi,φi,θr,φr) · cosθi dω_i`
  - **口径说明**：若 ① 层给的是**辐照度** `E(λ)`（已含 cosθ 与立体角积分）而非入射辐亮度 `L_i`，则在入射分布已知时可写 `L_r = ∫ BRDF · dE_i`；仅当**入射辐亮度均匀且 BRDF 与方向弱相关**时才退化为 `L_r ≈ BRDF·E`。**两种口径不得混写。**
  - **波长是外层参数**：逐波长分别积分得到 `L_r(λ)`；`dλ` 只出现在把 `L_r(λ)` 与 `QE(λ)`、`T_filter(λ)` 相乘后的**最终信号积分**里（见 ③），不出现在 BRDF 角度积分中。
- 依赖：①的 `E` + **工件材质 BRDF / 反射率**。
- 现状：**无 `materials.json`（决策 D7 未决），材质域缺失 → `status="unavailable"`**：接口存在但**不可产出数值**，不得用默认漫反射率蒙混。

**③ 相机图像信号 —— 依赖曝光 / QE / 光学系统**
- 接口：`cameraSignal(): CameraSignal`
- 物理量：传感器线性 DN / 相对线性量（**非物理单位**，直到 A 级标定）。
- 物理式：`S_signal(λ) ≈ L_r(λ) · T_filter(λ) · τ_lens(λ) · (π/(4·F²)) · A_pix · QE(λ) · (t / E_photon(λ))`，`E_photon(λ)=h·c/λ`。其中 `T_filter(λ)` 为**滤光片**透过率（`filter_transmittance`），`τ_lens(λ)` 为**镜头/光学系统**透过率（含镀膜/镜片吸收；与滤光片分开存/分开标定/分开评级）。
- 依赖：②的 `L_r` + 滤光片 `T_filter(λ)` + 镜头 `τ_lens(λ)` + 光圈 F 数/立体角 + 像元面积 `A_pix` + `QE(λ)` + 曝光 `t`。
- 真实性：全链 A 级才可升绝对（见 A3.3 分级，缺环节只出相对）。

**硬规则（写死，实现时按越层判错处理）**：
1. **BRDF 只作用于 ②③ 这一段**：`E(x,z)`(①) →（BRDF）→ `L_r`(②) →（T_filter·τ_lens·几何·A_pix·QE·t）→ `S_signal`(③)。
2. **BRDF 不得回灌 ①**：入射照度 `E(x,z)` 必须与材质无关。任何把材质反射率/BRDF 乘进入射照度的实现，一律判为**越层错误**（伪满足 Q3 的典型手法，须在 code review / 测试中拒绝）。
3. ② 在材质域缺失时返回 `unavailable`，不得以 ① 的 `E` 冒充"表面受光"结案，也不得跳过 ② 直接给 ③。

**与实测设备对照的数据格式（新增 `registry/measurement-schema.json`）**

```jsonc
{
  "session_id": "uuid",
  "snapshot_id": "uuid",
  "stateHash": "sha256:...",              // 关联 ExperimentSnapshot
  "registry_version": "abc123",
  "conditions": { "instance_id": "...", "model_id": "...", "filter_id": "BP450",
                  "exposure": {"value":0.01,"unit":"s?"}, "view":"macro", "dpr":2, "f":..., "h":...,"tilt":...,"azim":... },
  "samples": [{
    "point_id":"P-07","x_mm":-3.2,"y_mm":1.5,
    "sim": { "value":0.152, "unit":"W/m2", "u_rel":0.08, "status":"A" },
    "device": { "value":0.147, "unit":"W/m2", "u_rel":0.03, "instrument":"照度计#01","cal_date":"2026-10-01" },
    "delta":0.005,"delta_rel":0.034,"within_union_uncertainty":true
  }]
}
```

## B7. 真实仿真 / 工程近似 / 禁止项边界（保留）

| 能力 | 归类 | 说明 / 红线 |
|---|---|---|
| 几何结构、发光面朝向、安装位/高度/行程 | A 或明确示意 | 来自 Registry；示意量不参与定量 |
| 光线方向=法线×配光；`1/d²`+cos | B 工程近似 | 几何光学主干，无多次反射/衍射 |
| 光谱×T×QE→灰度 | B 工程近似 | 有 A 级齐备才量化；否则方向性 |
| 色温→RGB | B/显示近似 | 保留 `lampRGB()`，不作光谱真值 |
| 背光/圆顶均匀度、腔内多次漫反射 | 不仿真 | `uni` 留 0、HUD「—」，诚实边界 |
| bloom/flare/SSAO/电影调色/自动曝光/夸大半影 | 禁止进测量 | 显示可用但不产数值 |
| 线阵行频-运动匹配、镜头像差、渐晕 | 不仿真（P2） | 见 `README.md:420` |

---

# Part C：对 5 个验收问题的总回答（**设计支持 ≠ 功能实现**）

> **纪律声明**：以下只说明"设计在字段/接口层如何**支撑**回答"，**不代表功能已实现**。当前项目在不写代码前，Q1–Q5 的现状判断维持五问契约原值：**Q1 部分具备 / Q2 部分具备 / Q3 未具备真实定量受光 / Q4 未具备真实光谱滤光片计算 / Q5 部分具备（缺完整产品化实测闭环）**。

1. **真实结构？** → `getModel(model_id)` 区分 LightType/LightModel，带 reality_level 与 vendor/revision；示意与实测分级。**现状仍是 UNVERIFIED/C 级**（无真实型号数据）。
2. **光线来向？** → `emitting_surface.normal` + `photometry` 经 install 变换；P0-3 方位角父节点统一。**现状无导出、无单位**。
3. **收到多少光？** → `sampleIrradiance()`(①入射照度) → `sampleReflectedRadiance()`(②反射辐亮度，材质域缺失→`unavailable`) → `cameraSignal()`(③图像信号)；现状为无量纲 `w*…*1e4/d²`，**仍未具备定量受光能力**。
4. **换滤光片？** → `imageGray()` + `validate_spectral_stack` + A3.3 门槛；**现无 A 级光谱，只能相对**。
5. **实测验证？** → `MeasurementResult`+`ExperimentSnapshot`+对照格式。**现无 session/readback/导入入口**。

---

# Part D：架构决策清单（四类，明确归属）

## D-1 已确定（本次评审已认可、作为设计基线）
- 采用三实体 LightType / LightModel / LabInstance，形态代码不得冒充产品型号（修订问题①）。
- 静态 Registry 只读，运行态归 ExperimentSession，测量靠 ExperimentSnapshot 复算（修订问题②）。
- 光谱分五类（相对 SPD / 绝对辐照度 / 绝对辐亮度 / T / QE），相对不得冒充绝对；无 A 级只出相对（修订问题③）。
- 测量与显示须结构隔离（独立 renderer / target / scene / 无后处理进测量）。
- 真实仿真 / 工程近似 / 禁止项边界（B7）。

## D-2 待总指挥决策（沿用 v0.1 D1–D10，不替用户拍板）
| ID | 决策点 | 选项 | 未裁决默认 |
|---|---|---|---|
| D1 | FHFS 是否独立 type 还是 HFS 的 `has_aperture` variant | 独立 type / variant | 先 variant，待决 |
| D2 | 光通量主单位 lm / W / 两者存 | 三选一 | 都存、都不填 |
| D3 | 光谱波长范围与采样步长（380–780? 5/10 nm?） | 选项 | `samples=null` |
| D4 | CCT→光谱模型（普朗克近似 / 实测库 / 暂不做） | 选项 | 仅显示近似 |
| D5 | 滤光片 T(λ) 数据来源与归属（独立 filters.json / 用户导入 / 暂缓） | 选项 | 接口预留、数据待决 |
| D6 | 物理曝光单位与读回量纲（秒+W/m² / 归一化档+相对 DN） | 选项 | 快照记录占位 |
| D7 | 工件材质是否同批建 materials.json | 同批 / 后续 | 仅留 schema 约定 |
| D8 | 静态 GitHub Pages 是否要测量管线（HalfFloat+readPixels 兼容） | 要 / 只视觉 | 先只视觉证据 |
| D9 | 不确定度来源（统一默认 / 逐设备标定） | 选项 | 留 null |
| D10 | `scene.py:46` 与 README v0.6.0 同句文案是否同步修正 | 是 / 否 | 标记待改，不擅改仓库 |

## D-3 待实测数据（必须先有测量/标定数据才能定）
- 各光源 A 级绝对光谱/辐亮度/光通量（决定 reality_level 能否升 A）。
- 滤光片厂商实测 T(λ) 曲线（决定 Q4 能否从相对升绝对）。
- 相机/传感器 QE(λ) 实测曲线。
- 工件材质 BRDF / 反射率（决定 Q3 是否含材质）。
- 照度计型号/探头/校准证书/测量几何（决定 Q5 绝对判据与不确定度）。

## D-4 尚未验证（技术假设，须最小 demo / 实施验证）
- 双 WebGL context 的兼容性与显存开销（审查1）。
- 同一 `BufferGeometry` 跨两 renderer 上传的 warning/浪费（审查4）。
- HalfFloat `readRenderTargetPixels` 跨 GPU 的数值/精度稳定性（审查3、5）。
- `outputColorSpace`/线性边界是否被默认设置暗中改写（审查5）。
- canonical JSON 浮点序列化能否保证 stateHash 跨端一致（审查7）。
- `drawInset` 去 try/finally 后，视觉小窗是否真无需任何全局临时量（审查6，S6 验证）。

---

# Part E：本次修订说明摘要 + 五问契约同步声明

- **修改了哪些设计内容**：
  1. 新增 A0 三实体（LightType/LightModel/LabInstance），把原"LightRecord 单表"拆为三表 + 外键 + reality_level 强约束；给出无真实型号的 `UNVERIFIED` 降级运行。
  2. 新增 A4 静态/运行态分离 + ExperimentSession + ExperimentSnapshot（快照 + stateHash + 可复算）+ 冻结机制。
  3. 新增 A3 五类光谱数据 schema + 波长栅格/兼容性校验 + Q4 门槛（无绝标只出相对）。
  4. 新增 B0 七项可验证性审查（逐项区分现状事实/设计目标/未验证假设）；B5 明确双 renderer + 几何共享 + 半浮点/色彩/曝光/单位一致性契约。
  5. 扩展 A6 迁移为 S1–S8 八阶段，标注 S6 为"隔离已验证"的分水岭。
  6. 重构 Part D 为四类决策清单（已确定/待总指挥/待实测/尚未验证）。
- **未改动**：真实仿真/工程近似/禁止项边界（B7）、P0-1/P0-3/P0-4 根治思路、五问契约的现状判断（Q1–Q5 维持原值）。
- **五问契约同步**：已在 `需求-五问验收契约.md` 末尾追加**非破坏性「v0.7.0 架构对齐补注」**，仅映射新字段到契约条款，**不修改任何 ❌/⚠️/✅ 现状判定**。

## 自我约束检查
- ✅ 未修改任何 Python / HTML / JS / 测试代码，未 push / PR / merge。
- ✅ 三实体含主键/外键/引用/校验（A0、A5.3）。
- ✅ 静态/运行态边界逐字段划定 + 快照可复算（A4）。
- ✅ 光谱五类含单位/波段/步长/来源/真实性/兼容校验（A3）。
- ✅ Part B 七项审查逐项区分现状/设计/未验证假设，不掩盖"未实现"（B0）。
- ✅ 五问现状判断保持不变（Part C + Part E）。
- ✅ 决策点四类分栏，未替用户拍板 D2/D6 等（Part D）。
- ✅ 未把设计完成描述为功能完成（Part C 纪律声明、S6 分水岭）。
- ✅ B5 三层接口（①`sampleIrradiance`/②`sampleReflectedRadiance`/③`cameraSignal`）与 B6 表、Part C Q3 措辞已一致；**B6.1 已落地，无悬空引用**；`sampleIrradiance()` 不再被单独当作完整 Q3 答案。

---

# Part F：S1 最终收尾口径同步（本文件已纳入 Git 正式版本管理）

本文件与同目录 `v0.7.0-实体关系图.md`、`v0.7.0-架构修订说明.md`、`需求-五问验收契约.md` 一起迁入
`docs/architecture/v0.7.0/`，成为随分支进入 patch 的正式设计文档；工作区根目录的同名文件为编写期草稿，
如有差异以本目录为准。索引与纪律声明见 `README.md`。

S1 最终收尾确认的三项口径，权威落点对照见 **`S1-最终收尾口径对照.md`**：

1. **`mount_point` 多态语义**：`illustrative`（`*_u`，字段名禁用 `/_mm2?$/`，C 级，仅结构示意）与
   `measured_mm`（`*_mm`，须 A 级测量溯源，可入规格表）是设计上的两支；**S1 Schema 只开放 `illustrative` 分支**，
   8 个实例全部为示意坐标，`LAB-01/CO` 为占位。本文 A2.4 / A0 表格中的多态描述与此一致，
   「多态」不等于「S1 已支持实测分支」。
2. **`reality_level` 为 A / B / C**：A 真实可标定、B 工程近似、C 结构示意（绝对量全 `null`）。
   `LightType.reality_level` 恒 `C` 是分类学实体的**刻意例外**，不是遗漏。S1 数据全部为 C 级。
3. **B 级 `approximation`**：必须提供 `method` 与 `failure_boundary`；已落到 `light_model.schema.json`、
   `lab_instance.schema.json`（并同步 `spectral_curve.schema.json`）的真实 Schema 与
   `registry/validation.py::_reality_b`，不再只是内存 dict 测试。合法 B 级数据须真实通过 Schema Validator。
   **绝对量双层兜底（S1 最终收尾补齐）**：B 级 `then` 与 C 级分支共用同一套绝对量约束
   （`geometry` / `radiometry.*` / `optical.photometry.table` / `optical.polarization.extinction_ratio` 必须为 `null`），
   因此 B 级携带 A 级绝对量时**纯 Schema 层即拒绝**，与一致性层同口径。
4. **SpectralCurve 的 B 级只允许相对量（P0 补齐）**：S1 **支持** B 级 SpectralCurve（A3 口径「相对类允许 B/C；T/QE 允许 A/B」，
   且 `_reality_b` 已对该实体生效，不回退已有能力），但准入条件收紧为：`kind ∈ {relative_spd, filter_transmittance, sensor_qe}`、
   `values.unit == "relative"`（**只允许相对量单位**）、`uncertainty.kind == "relative"`。绝对光谱辐照度 / 绝对光谱辐亮度 / 绝对不确定度必须 **A 级**（**A 级 Schema 的绝对单位与绝对 kind 定义全部保留不变**）
   并带 `source.ref` + `instrument` + `cal_date` 标定溯源。该规则在 Schema（`allOf.if/then`）与一致性层（`B_LEVEL_RULES`）**双层同口径**；
   `registry/data/spectral_curves.json` 保持**空集合**，不填入任何曲线。详见 `S1-最终收尾口径对照.md` §1.4。
5. **A 级 LightModel 的最小测量集（P1 收口）**：A 级的几何**必须是真实实测**——`geometry.unit_kind == "measured_mm"`，**禁止 `illustrative`**；实测尺寸字段须用 `_mm` 命名且为非负数值（计数类字段除外），**且至少要存在一个这样的实测尺寸字段**（`unit_kind` / `note` / 计数字段都不算）；不确定度的 `value` / `coverage` **必须是非负数值，不允许 `null`**。绝对量须满足最小测量集：`flux_lm` / `radiance` / `illuminance_lux` **至少一项被实测**，且带**数值 + 单位（`calibration.units`）+ 校准溯源（`calibration.instrument` / `cal_date`）+ 不确定度（`radiometry.uncertainty`）**，`evidence.refs` 非空。Schema 与业务一致性层双层同口径。详见 `S1-最终收尾口径对照.md` §2.1。

此外，该对照文件还钉死两项本轮设计口径：

- **A 级证据按实体类型分别定义**（`registry/validation.py::A_LEVEL_EVIDENCE_RULES`）：
  `LightType` 不适用 A 级；`LightModel` 用型号级证据（厂商手册 + 定标溯源 + evidence.refs + 几何单位）；
  `LabInstance` 应为安装实测（`measured_mm` + 溯源，S1 未开放）；`SpectralCurve` 应为曲线级绝标证据
  （仪器 / 日期 / 参考 / 不确定度 / 测量条件，S1 集合为空）。**禁止把型号字段机械套用到其它实体**。
- **迁移门禁口径**：有旧值来源的 6 项可做逐字段对照（仅此范围可称 `0 mismatch` / 零漂移）；
  无旧值来源的 5 项只做存在性、Schema 合规与自身定义一致性校验，**不得表述成零漂移**。

纪律不变：**设计完成 ≠ 功能完成**。S1 只交付静态 Registry 基础数据层，Registry 尚未成为前端消费者；
五问契约 Q1–Q5 现状判定未被本轮修改；8 光源视觉反馈是显示层相对状态，不是真实照度或光谱测量；
DS 局部过曝保留为 P2 Known Issue。本轮不启动 S2 / S3–S8。

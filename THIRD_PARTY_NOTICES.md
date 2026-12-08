# 第三方组件与素材声明 · Third-Party Notices

本仓库自身以 GNU GPL v3 授权（见根目录 `LICENSE`）。下列第三方内容不适用该许可，仍受各自许可证约束。
本文件只声明**确有其物**的第三方内容，每条都给出可复核的文件路径或依赖清单依据。

---

## 1. 随仓库分发的第三方代码

### three.js（r186）

| 项 | 值 |
|---|---|
| 文件 | `web/vendor/three.min.js`、`docs/vendor/three.min.js` |
| 版本 | **r186** |
| 许可证 | MIT |
| 版权 | Copyright © 2010-2026 three.js authors |
| 上游许可 | <https://github.com/mrdoob/three.js/blob/r186/LICENSE> |

**版本核验方式**（不依赖文件名与目录名）：两份文件内的 `REVISION` 导出均指向常量 `Nf="186"`，
即 `THREE.REVISION === "186"`。

**两份文件的差异**：内容一致，仅换行符不同。

- `web/vendor/three.min.js`：868,783 字节，含 4,586 个 CRLF（因 `.gitattributes` 将 `web/vendor/*.js` 标记为 `binary`，不做换行归一）
- `docs/vendor/three.min.js`：864,197 字节，全部 LF（受 `* text=auto eol=lf` 归一）
- 去除 CR 后两者 SHA-256 相同：`ec9d18ffe1cad8c392ede99a6c4ea158b85b5762237f5aee261c40b40af71135`

**版权横幅缺失**：该 minified 构建已剥离版权注释，两份文件内均不含 `Copyright` 字样。
MIT 许可要求「上述版权声明与许可声明应包含在软件的所有副本或实质性部分中」，故在此补全全文。
分发本仓库或其构建产物时，须一并保留本文件。

```
MIT License

Copyright © 2010-2026 three.js authors

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```

### MediaPipe Tasks Vision（@mediapipe/tasks-vision 1.3.0）

| 项 | 值 |
|---|---|
| 文件 | `web/vendor/mediapipe/vision_bundle.mjs`、`web/vendor/mediapipe/wasm/vision_wasm_internal.js`、`web/vendor/mediapipe/wasm/vision_wasm_internal.wasm`、`web/vendor/mediapipe/hand_landmarker.task` |
| 版本 | `@mediapipe/tasks-vision` **1.3.0**；手部模型 `hand_landmarker` float16 |
| 许可证 | Apache-2.0 |
| 版权 | Copyright © Google LLC |
| 上游许可 | <https://github.com/google-ai-edge/mediapipe/blob/master/LICENSE> |
| 用途 | 浏览器端手部 21 点关键点检测（`/exploded` 手势模式） |

随包附带的 `LICENSE` 与 `NOTICE` 已复制到 `web/vendor/mediapipe/`。
手部模型文件来自 MediaPipe Model Garden，分发时按上游 Apache-2.0 许可保留声明。

---

## 2. 前端构建期依赖（不随仓库分发）

`ui/` 是 Vite + React 前端。依赖由 `ui/package-lock.json` 锁定，`ui/node_modules/` 与 `ui/dist/` 均**未被 Git 跟踪**
（`ui/dist` 从未进入提交历史），因此这些包的代码不随本仓库分发。
下列信息取自 lock 文件（`lockfileVersion 3`）：**56 个 `packages` entries（含根条目）／55 条 `node_modules` 安装路径／54 个唯一包名／直接依赖 12 个**，
用于说明构建环境；若将来开始分发 `ui/dist`，需按下表补全声明。

| 包 | 声明版本 | lock 锁定版本 | 许可证 | 用途 |
|---|---|---|---|---|
| react | ^19.3.1 | 19.3.1 | MIT | 运行时 |
| react-dom | ^19.3.1 | 19.3.1 | MIT | 运行时 |
| react-router-dom | ^7.18.6 | 7.18.6 | MIT | 运行时 |
| framer-motion | ^14.14.0 | 14.14.0 | MIT | 运行时 |
| lucide-react | ^1.77.0 | 1.77.0 | **ISC** | 运行时（图标） |
| tailwindcss | ^4.3.5 | 4.3.5 | MIT | 构建期 |
| @tailwindcss/vite | ^4.3.5 | 4.3.5 | MIT | 构建期 |
| vite | ^8.3.6 | 8.3.8 | MIT | 构建期 |
| @vitejs/plugin-react | ^6.1.2 | 6.3.0 | MIT | 构建期 |
| oxlint | ^1.90.0 | 1.94.0 | MIT | 构建期 |
| @types/react | ^19.3.0 | 19.3.0 | MIT | 类型 |
| @types/react-dom | ^19.3.0 | 19.3.0 | MIT | 类型 |

全部 55 条 `node_modules` 条目的许可证分布（**含 12 个直接依赖**）：MIT 46、MPL-2.0 2、0BSD 2、ISC 2、Apache-2.0 1、BSD-3-Clause 1、BlueOak-1.0.0 1。
其中纯传递 43 条为：MIT 35、MPL-2.0 2、0BSD 2、ISC 1、Apache-2.0 1、BSD-3-Clause 1、BlueOak-1.0.0 1。
**分发时的义务**（仅当将来 `ui/dist` 入库并对外分发时适用；当前未入库，暂不触发）：

| 许可证 | 分发时需要做什么 |
|---|---|
| Apache-2.0 | ① 随产物提供 **Apache License 2.0 许可证全文**；② 保留该组件适用的原**版权、专利、商标及署名声明**；③ 对被修改过的文件作出**显著的修改说明**；④ **仅当**原始发行包内自带 `NOTICE` 文件时，才按其要求保留适用的 NOTICE 内容；上游未提供 NOTICE 的，不得自行编造或补写 |
| MPL-2.0 | ① 以可执行形式分发时，应使接收者能够获得**对应源代码形式**，并以合理方式**及时告知获取途径**，费用不超过分发成本；② 该源代码形式本身、以及对 MPL 覆盖文件的修改，须遵守 MPL 的要求（被修改文件继续适用 MPL）；③ 保留许可证文本与文件级声明 |
| ISC / BSD-3-Clause / 0BSD / BlueOak-1.0.0 | 保留版权声明与许可证文本 |
| MIT | 保留版权声明与许可证文本（同第 1 节对 three.js 的处理） |

**口径声明**：上表的 `license` 字段取自 `ui/package-lock.json` 的元数据，**仅代表 lockfile 中记录的许可证声明**。
本仓库**未**逐包下载并核验上游 `LICENSE` 全文，因此不得据此宣称「已完成逐包许可核验」。
正式对外分发前，应以实际安装后的 `node_modules/<pkg>/LICENSE` 为准逐包复核；若发现 lockfile 记录与上游不一致，以**上游实际许可文本**为准，并更新本文件。

**运行时外部脚本**：`web/*.html`、`docs/*.html` 中不含第三方 CDN 脚本引用（仅 `w3.org` 命名空间声明与仓库自身链接），
three.js 全部走仓库内 `vendor/` 文件。

---

## 3. 素材与数据（更正此前表述）

此前版本的本文件曾写「`data/`、`docs/` 中引用的厂商规格、试验台参数、课程文档截图等，相关素材已在 `.gitignore` 中排除」。
经逐文件核对，该表述不准确，现按实际情况更正。

### 3.1 仓库实际跟踪的素材文件（共 2 个，均为合成素材）

| 文件 | 性质 | 依据 |
|---|---|---|
| `data/samples/sample_part.png` | 合成示意图，非厂商照片 | 900×700、3.5 KB、纯几何色块、无厂商标识 |
| `data/samples/sample_drawing.txt` | 合成图纸文本 | 文件首行即 `CONNECTOR HOUSING - SYNTHETIC SAMPLE DRAWING` / `GENERATED FOR DEMONSTRATION ONLY. NOT A REAL PRODUCT DRAWING.` |

这两个文件由项目自行生成，不含第三方版权内容，**无需第三方声明**。

### 3.2 项目自撰、引用厂商公开事实的文档（版权归本项目）

| 文件 | 性质 |
|---|---|
| `docs/opt-light-catalog.md` | 自撰品类对照说明，逐项标注 OPT 官网链接与课程讲义来源 |
| `docs/area-array-bench-catalog.md` | 自撰试验台参考目录，标注 CST / BMT / LOTS 官方页面链接，并明确「不构成供应商背书、采购承诺或机械设计图」 |

这类文档引用的是厂商**公开事实**（型号、外形尺寸、结构描述）并给出出处链接，文字与表格为项目自行组织，
不构成对厂商文档的复制。厂商名称与型号为其各自商标，仅用于指称与对照。

### 3.3 仓库中**不存在**的第三方素材

- 无厂商图纸原件（PDF / DWG / 扫描件）
- 无课程讲义截图或扫描页
- 无厂商产品照片

`.gitignore` 中的 `data/samples/*.png`（白名单保留 `sample_part.png`）与 `data/samples/drawing_*.txt` 是**面向将来的防护规则**，
用于阻止开发期临时放入的厂商图纸与截图被误提交。当前工作区中不存在被这些规则挡下的文件，
因此不能用它们来「证明」某份素材已被排除——**已跟踪的文件只能通过提交删除，`gitignore` 对已跟踪文件无效**。

---

## 4. 维护与复核

改动 `web/vendor/`、`docs/vendor/` 或 `ui/package.json` 时，应同步更新本文件。复核命令：

```bash
# 版本核验（应输出 REVISION 常量）
grep -oE 'REVISION:\(\)=>[A-Za-z0-9_$]+' web/vendor/three.min.js
grep -oE '[A-Za-z_$][A-Za-z0-9_$]{0,3}="1[0-9]{2}"' web/vendor/three.min.js

# 两份文件是否仅换行不同
python -c "import hashlib;f=lambda p:hashlib.sha256(open(p,'rb').read().replace(b'\r\n',b'\n')).hexdigest();print(f('web/vendor/three.min.js')==f('docs/vendor/three.min.js'))"

# 依赖许可
python -c "import json;d=json.load(open('ui/package-lock.json',encoding='utf-8'))['packages'];print({k:v.get('license') for k,v in d.items() if k.startswith('node_modules/')})"
```

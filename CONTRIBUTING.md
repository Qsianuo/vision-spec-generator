# 参与贡献

这个项目解决的是「换一个产品就要重选一次相机镜头光源」的重复劳动，所以最需要的贡献是**让它算得更准、边界说得更清楚**。

## 可以先做的三件事

1. **挑错**：拿你手上真实的项目参数跑一遍，看方案是否落得了地。算错的、结论反直觉的，开 Issue 并附上输入参数与输出方案书。
2. **补边界**：`core/` 里各处的估算假设（景深、弥散圆、照度均匀性）如果与你实际经验不符，指出具体是哪一条、差多少。
3. **对厂商资料**：`docs/` 里的品类对照表如果有过时型号或错误规格，附上官方页面链接即可。

## 本地开发

```bash
git clone https://github.com/Qsianuo/vision-spec-generator.git
cd vision-spec-generator

# 零第三方依赖，Python 3.10+ 即可
python -m unittest discover -s tests -v      # 69 个用例
python scripts/build_docs.py --check         # 静态产物是否同步
```

改了 `web/lab.html` 之后必须重新生成静态版，否则 CI 会失败：

```bash
python scripts/build_docs.py
```

## 提交约定

- 提交信息用 `feat|fix|docs|chore|test(scope): 说明` 格式，中文即可。
- 一次提交只做一件事；改动计算逻辑的，必须同时补一条回归用例（`tests/test_course_regression.py`）。
- 不提交 `out/`、`ui/node_modules/`、`ui/dist/` 与厂商图纸/截图（见 `.gitignore`）。

## 不接受的贡献

- **厂商素材**：图纸原件、课程讲义截图、产品照片。版权不属于本项目，请只提交链接与你自己的复述。
- **闭源依赖**：本项目坚持零第三方依赖，计算一律用标准库。
- **只改视觉不改测量**：三维场景的观感调整可以，但不能让光晕、后处理影响覆盖率/均匀度等测量数值。

## 许可

提交即表示同意以 [GPL-3.0](LICENSE) 授权你的贡献。

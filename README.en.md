# vision-spec-generator · machine vision imaging plan generator

[![tests](https://github.com/Qsianuo/vision-spec-generator/actions/workflows/tests.yml/badge.svg)](https://github.com/Qsianuo/vision-spec-generator/actions/workflows/tests.yml)
[![license: GPL-3.0](https://img.shields.io/badge/license-GPL--3.0-blue.svg)](LICENSE)
[![demo](https://img.shields.io/badge/demo-online-2ea44f.svg)](https://qsianuo.github.io/vision-spec-generator/)

[中文](README.md) · **English**

Give it a sample image and four lines of inspection requirements; it returns a buildable imaging
plan — camera, lens, lighting, controller — with the calculation behind every number, its source,
and a self-check verdict.

**Live demo (3D lighting lab, no backend):** <https://qsianuo.github.io/vision-spec-generator/>

---

## The problem

On a high-mix, low-volume line, every new product means re-selecting camera, lens and light.
Today that is manual work: flipping through vendor catalogs, guessing, then proving it with a
physical sample. A skilled engineer spends 30–45 minutes per plan, and the reasoning stays in
that engineer's head.

This project turns that process into a repeatable program: objective inputs in, an auditable
plan out.

```bash
python run.py --task 表面划痕 --accuracy 0.01 --fov 12x10 --wd 130
```

Output is a single HTML spec sheet (print to PDF) plus a console summary.

## What makes it different

Most selection tools are parameter forms that never look at an image. Most vision software does
algorithms but no selection. The gap is between "calculated" and "actually builds".

| Common practice | Here |
|---|---|
| Fill in a form, never inspect the sample | Diagnose the image first (contrast, clipping, focus) and let that evidence adjust the plan |
| Emit the result and find the mistake during assembly | Feed the result **back into the formulas** and check DOF, working distance, exposure, sensor coverage, channel conflicts |
| Conclusions you cannot audit | Every step cites its formula and derivation |
| Tied to one vendor's software | The same plan is exported under four vision-platform naming conventions (naming only — this is not a project-file converter) |

**The core addition is a self-check layer.** Conflicts are not just reported — the tool solves for
the correction: stop the aperture down to a specific F-number, cap the speed at a given value,
switch to another focal length. That closed loop ("plan → recompute → find conflict → solve for
the fix") is the part worth reading the source for.

## Pipeline

```
input      sample image + requirements (task / accuracy / FOV / moving or not)
  ↓
diagnose   image quality: contrast, clipping, Laplacian variance, strong-edge ratio
  ↓
compute    camera   (resolution, exposure, frame rate)
           lens     (focal length, working distance, FOV angle, DOF, telecentric check)
           lighting (direction, color, size, polarization)
           control  (series, voltage/power/channels, interface)
  ↓
self-check recompute from the formulas, detect conflicts
           (DOF / working distance / exposure / sensor coverage / channels)
           solve repair direction (aperture, speed cap, focal length)
  ↓
output     one-page HTML spec sheet + console summary
```

Line-scan cameras follow a separate path — resolution comes from scan width only, the second
dimension comes from line rate, and a wrong line rate turns circles into ellipses. Both paths are
covered by the regression suite.

## Quick start

Requires Python 3.10+. No third-party packages. Image diagnosis uses the system `ffmpeg` if present
and is skipped otherwise.

```bash
git clone https://github.com/Qsianuo/vision-spec-generator.git
cd vision-spec-generator

python run.py --task 表面划痕 --accuracy 0.01 --fov 12x10 --wd 130
python run.py --image data/samples/sample_part.png --task 平面字符 --accuracy 0.05 --fov 40x33 --wd 300
python run.py --task 表面划痕 --accuracy 0.02 --fov 30x20 --moving --speed 200 --wd 200
```

`python run.py -h` lists all flags. Spec sheets are written to `out/spec_<timestamp>.html`.

For the interactive workbench (React UI + 3D lab):

```bash
python demo_server.py 8848     # then open http://127.0.0.1:8848/
```

## What it does not do

Being explicit about the boundary is part of the design:

- **No optical simulation.** The 3D lab is interactive and qualitative, not an illuminance solver.
- **No hardware control.** It cannot drive a physical light or trigger a camera.
- **Not a substitute for a real sample shot.** Every plan is a starting point to be verified on hardware.
- **DOF is an estimate**, dependent on the assumed F-number and circle of confusion.
- **Sensor tiers are industry-typical specs**, not any single vendor's catalog.
- The 3D structures in the lab are schematics — not mechanical drawings, dimensions, travel or repeatability.

## Tests

```bash
python -m unittest discover -s tests -v     # 69 cases
python scripts/build_docs.py --check        # static artifacts in sync
```

CI runs both on every push and pull request. The suite is case-based regression: each course
example pins the expected selection, so a formula change that breaks a known-good answer fails CI.

## License

GPL-3.0. See [LICENSE](LICENSE). Third-party components (three.js r186, MIT) are listed in
[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).

## Contributing

The most useful contribution is running it on a real project and telling me where the numbers are
wrong. See [CONTRIBUTING.md](CONTRIBUTING.md).

# Tifxyz tools for verified renders and faster patch planning

Two tools for the Vesuvius Challenge. [Render recovery](render/README.md) keeps old pixels from acquiring new slice coordinates. The [CPU planner patch](planner/README.md) reduces the setup time for sparse native-volume inference. They operate independently on standard tifxyz inputs.

## 1. Recover local VC3D renders

Changing the distance between slices while resuming a render can leave a perfectly readable array with the wrong depth labels. On three disjoint fields of PHerc. 9B, **233,232 of 518,400 values** differed from a clean render after that change. The wrapper rebuilt those outputs with **zero differences**. With the settings held fixed, it also recovered a truncated tile and a missing tile in each field while keeping the other three tiles.

![Each row compares a positive-offset slice after changing the spacing, the verified rebuild, the fixed-setting control and a scaled difference map.](render/visual/comparison.png)

The experiment used a real Windows build of [vc_render_tifxyz](https://github.com/ScrollPrize/villa/blob/c8f4980/volume-cartographer/apps/src/vc_render_tifxyz.cpp#L455-L460). Its documented resume policy skips existing chunks. That works for an absent tile with unchanged settings, as the control shows. The wrapper checks whether reuse remains appropriate and invokes the renderer to fix the output. It costs extra time. Use it for small, complete, local volumes and consume the level-zero Zarr array only.

[Try the three cases](render/README.md) · [Measured values and times](render/evidence.json) · [Four scales and CT cross-sections](render/visual/README.md)

## 2. Plan native patches faster

The [patch](planner/planner.patch) applied to [villa 9adb258](https://github.com/ScrollPrize/villa/tree/9adb258d71716921549a73e20a0c6a15cc195cf9) produced matching plan signatures for 544,206 patches across PHerc. 0139, 0814 and 1667. CPU planning took 32.64 s in total before the patch and 12.31 s after it, summing per-field medians. Geometric mean speedup was **2.77×**. This measures the planning function in isolation. Whole-command and GPU times remain unmeasured.

[Inspect the change and reproduce both tests](planner/README.md)

## Scope and credits

The work concerns the integrity of rendered layers and the cost of constructing a plan. The experiments do not establish greater text legibility or verify the anatomical accuracy of a surface. Implementation, experiments and documentation used AI coding assistance. This is an independent contribution, with no claim of upstream acceptance.

Original code is available under [MIT](LICENSE). The planner modification preserves the [Vesuvius Challenge license](planner/LICENSE). The renderer and raw scans are obtained separately. Derived render figures are **CC BY-NC 4.0**. See [visual credits](render/visual/README.md#data-credit) and [dataset terms](https://scrollprize.org/data#licenses). Data credit goes to G. Angelotti, S. Parsons, S. Johnson and colleagues, *Vesuvius Challenge – CT Scans of Herculaneum Papyri*, Vesuvius Challenge, including ESRF Grenoble for PHerc. 9B.

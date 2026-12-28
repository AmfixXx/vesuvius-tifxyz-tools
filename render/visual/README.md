# Verifying a change in slice spacing

The figures compare three disjoint crops of **one** PHerc. 9B scan. They document render integrity. They cannot establish better ink detection, better surface tracing, or independent replication on three manuscripts.

## Reading the figures

The overview `comparison.png` shows the positive slice of all three fields. Its step-2 control uses the independently recovered output after one missing tile and unchanged settings. The plotting script checks this array against the pristine step-2 digest and every value of the protected output.

Each field has three additional views.

* **Render** shows the preserved step-1 output, the result of native `--resume` after requesting step 2, the verified replacement, and their absolute difference. The rightmost display multiplies the absolute error by three and clips it at 255. Counts use the original bytes. All measurements include the entire 3 × 240 × 240 array. Empty render margins account for 17,600 positions in each 57,600-pixel frame. The central slice serves as the unchanged control.
* **Offsets** pairs the negative and positive slices at four magnifications. Each step is measured along the local surface normal. At the native CT pitch, one voxel represents 8.64 µm and two represent 17.28 µm.
* **Sections** shows the shared central slice and the XY, XZ and YZ CT planes through one mesh vertex at four scales. The first letter names the horizontal axis and the second names the vertical axis. Each axis increases with image index. Edge ticks lie outside the measured image. Grey-blue regions mark unavailable coverage. `measurements.json` reports the extent and truncation in source samples for each panel.

The test deliberately damages a fresh output after recording the control digest. The plotted step-2 image is the final protected output. The plotting script checks its decoded bytes against the SHA-256 of the pristine fresh render. The first recovered step-1 backup must equal the recorded step-1 digest. The plots use no estimates of damaged pixel values. Pixel values are displayed as 8-bit grey levels with nearest-neighbour scaling.

## Registration and physical scale

Every case uses local row 3, column 3 on the 6 × 6 vertex grid, fixed by geometry without inspecting results. At scale 2 and group 0, the full 240 × 240 canvas has centre (119.5, 119.5) in pixel-centre coordinates. The renderer maps pixel index p to nominal grid coordinate (p + 0.5) / 40 along each axis. Vertex 3 lies between pixels 119 and 120. The supported pixel indices run from 0 to 199. The 40 trailing rows and columns lie outside the mesh.

The coordinate mapping follows [the renderer](https://github.com/ScrollPrize/villa/blob/c8f4980/volume-cartographer/apps/src/vc_render_tifxyz.cpp#L464-L469), [the mesh centre](https://github.com/ScrollPrize/villa/blob/c8f4980/volume-cartographer/core/src/QuadSurface.cpp#L102-L116), and [the mesh raster](https://github.com/ScrollPrize/villa/blob/c8f4980/volume-cartographer/core/src/QuadSurface.cpp#L380-L393). The renderer uses floating-point coordinates.

Surface spans approximate the length of the central row and column by connecting adjacent mesh nodes in 3D and weighting partial edges by their covered fractions. The native 8.64 µm isotropic CT pitch sets the physical scale. For a section at a fractional coordinate, the script interpolates linearly between the two adjacent CT planes and rounds to 8 bits. In-plane samples remain on the native lattice. The script clips each view at the data boundary without moving the chosen centre.

## Reproduction

Run `python -B visual/plates.py` from the directory containing the measured fixtures and evaluation. Use Python 3.12 with NumPy, Pillow, tifffile and Zarr. The script reads the measurements without invoking the renderer. It checks hashes and fails on a pixel mismatch. The labels use Arial with DejaVu Sans as fallback. Font versions may change PNG hashes.

## Data credit

Derived, cropped and rescaled views from [Vesuvius Challenge, PHerc. 9B](https://scrollprize.org/data_browser/PHerc0009B), ESRF Grenoble, 116 keV, scan `20250509053741`, reconstructed volume `20250521125136`, segment `20250919125754-auto_grown_20250919055754487_inp_hr`. Source data and derived figures are available under [CC BY-NC 4.0](https://creativecommons.org/licenses/by-nc/4.0/). The display annotations and error maps were added for this comparison.


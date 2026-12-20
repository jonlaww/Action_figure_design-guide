# R11 | P2S camera and caliper comparison

Start with CAPTURE.md for Mac setup and the printable target. This package includes the R10 observer and the R09 Blender tools. You need no Blender installation to run the camera tests. Observation remains local. The new script reads existing pilot image pairs and a CSV. It has no printer or desktop control.

## First experiment

1. Install the dependencies in CAPTURE.md. From the repository root, run python test_calibration.py to check the workflow on synthetic data. For a worked example open examples/calibration/report/comparison.png. The synthetic benchmark is not a P2S measurement.
2. Print pilot/targets.stl as a single layout at 100%. Preserve the gaps between its 16 individual targets. Do not allow a brim or raft to obscure the top outlines. Check pilot/map.png. Use good contrast. Keep the same crop, lighting and view for every cycle.
3. For the first baseline, collect five pairs at the same print stage with all features complete, before removal, on a stationary bed. If printing is already complete, use the camera view at its final bed position and register that position. Do not mix heights or stages in one report. For a run during printing, all targets must be visible and comparable at each observation. No automatic layer syncing is included.
4. Use the actual x, y, width and height of your visible camera rectangle in place of the four example values below. Inspect the preview first. Select the four large square centers in map order. Keep all other windows and sensitive information away from the selected screen region. Use --dark with configure for dark material on a light plate.

       python monitor.py preview first.png --rect 100 140 960 540
       python monitor.py configure first.png profile01 --mode pilot --checkpoint top01
       python monitor.py capture profile01 run01 --rect 100 140 960 540 --cycles 5 --interval 5 --gap 1.5

5. Preserve target IDs and orientation before removal. X runs from A1 to A2, Y from A1 to A4. Each disk has two perpendicular diameter measurements. Each square has two opposite-face widths. Copy pilot/calipers.csv to readings01.csv and fill reading1 to reading3 in mm, repositioning the jaws between measurements. Use the same physical print as run01. Avoid bottom flare where feasible. Record whether you measured the top or the widest point. Leave unavailable readings blank. Use a fresh output directory per analysis.

       python calibrate.py run01 report01 --calipers readings01.csv

   If you have no gauge data yet, run python calibrate.py run01 preliminary01 to see camera estimates and repeatability only. The code returns null aggregate errors if no axes qualify. If the capture loop exits early, inspect the log before starting another run. No decision changes printer operation.

## Reading the report

- pairs.csv records separate estimates from A and B, the pair mean or a rejection reason. Do not count two frames as independent runs. Inspect exclusions before accepting a result.
- dimensions.csv gives each feature and axis equal weight. The camera column is the average of retained pair means. Pair SD measures variability within a run. The caliper mean and SD summarize repeated physical readings. Camera minus caliper assesses apparent inspection error. Caliper minus nominal CAD measures print deviation including gauge error.
- summary.json includes an axis only with at least three usable pairs and one caliper reading. Three gauge readings are preferred. Bias is mean signed error. MAE averages absolute errors. RMSE takes the square root of mean squared errors. Check the denominator and excluded count alongside any aggregate. Errors may look smaller when difficult features drop out.
- comparison.png plots signed errors with ±1 sample SD of pair means. Whiskers are not confidence bounds. Keep a separate report per physical print and compare across prints before setting any limits.

## Assumptions and limits

Four clicked centers and their nominal 100 × 70 mm spacing establish a planar homography. This assumes a pinhole approximation, negligible distortion and one common feature plane. Printed anchor spacing errors can bias the scale. The system will not independently detect uniform shrinkage of the whole layout. An independent dimension standard is required to establish absolute scale. C1 and C2 check approximate alignment only.

The algorithm samples horizontal and vertical center lines at 0.05 mm computational intervals, interpolating grayscale between camera pixels. It estimates edges at half the local contrast. The sample spacing is not a resolution or precision claim. Low contrast, multiple crossings, off-center features, mismatched geometry, duplicate frames, missing frames or pair disagreement above 0.35 mm are screened out. These are experimental gates. Visible sidewalls, toolhead coverage, lighting, focus, lens distortion, screen rescaling and changing plane height can bias both frames. The camera does not measure hidden geometry or joint fit. No results qualify 0.10 mm tolerances.

The included synthetic test intentionally adds 0.16 mm to feature widths, simulates different noise, uses three simulated caliper readings, repeats one pair and removes a frame from another. Results are logic checks only. Live Mac screenshot capture, actual P2S camera accuracy and the external cv-measure repository remain unverified. The code is standalone.

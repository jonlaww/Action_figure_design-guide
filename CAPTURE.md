# R10 | P2S observation-only inspection

R09 Blender → sliced job in Bambu Studio → P2S chamber view → manually started Mac capture → local image comparison → JSON and CSV review. There is no path back to the printer. The observer has no printer credentials, command transport, automatic pause, job upload, G-code modification or parameter adjustment. Stopping the Mac process only stops observation. The Blender tools remain available separately.

## First run without a printer

From the repository root on your Mac, use Python 3.12. These commands install the observer dependencies and replay a synthetic missing 10 mm disk.

    python3 -m venv .venv
    source .venv/bin/activate
    python -m pip install -r requirements.txt
    python monitor.py replay inbox/demo replay_01
    python test_observer.py
    python config.py

The replay should return REVIEW on D10. Use a new destination each run. The test uses a simulated capture function and a real local MCP client session. For nine offline controls run python demo.py demo_new. Precomputed evidence is in examples/test1. No Blender installation is required for the observer. CadQuery is only needed if you regenerate the supplied pilot with make_pilot.py.

## Live pilot on the Mac

1. Print pilot/targets.stl as a single layout at 100% in Bambu Studio. Preserve relative placement. It contains 16 detached shapes in one mesh file, 112 × 82 mm overall and 1.6 mm high. Center it as a group. Use contrasting opaque filament on the bed. Avoid a brim connecting separate targets. Verify all objects and adhesion in the slicer. The six registration squares and ten features share a top plane. The full profile is useful only once all targets are visible.
2. Open the printer camera in Bambu Studio. Keep the live image unobstructed on the primary display. Use macOS screenshot selection to identify the video rectangle. The numbers below are examples in display coordinates. Replace all four with your actual left, top, width and height. Authorize screen recording for the terminal if requested. The capture uses the Mac's screencapture command. It records whatever occupies the rectangle, including unrelated windows. Keep sensitive content away. No upload or stream credentials are needed. Review preview.png before proceeding. A black or incorrect image means stop and correct the selection or use saved PNGs. Screen pixels may differ from source video pixels.

    python monitor.py preview preview.png --rect 100 140 960 540

3. While the target tops are visible, capture a clear preview and configure a profile using pilot/map.png. Click the four large square centers in A1, A2, A3, A4 order. Use the size progression of the features to establish orientation. Add --dark for dark material on a bright bed. A perspective image can rotate the map. The four clicks must form a clockwise loop in image coordinates. Leave at least 10 mm of visible bed beyond each center.

    python monitor.py configure preview.png pilot_profile --mode pilot --checkpoint pilot_top

4. Begin with one supervised pair, taken 1.5 seconds apart. The second example samples four pairs, starting 30 seconds apart. Choose the interval to stay within a comparable process stage. Use Ctrl-C to end the Mac loop. A capture error or a failed registration check ends the local loop. No result affects the printer.

    python monitor.py capture pilot_profile run_01 --rect 100 140 960 540
    python monitor.py capture pilot_profile run_02 --rect 100 140 960 540 --gap 1.5 --interval 30 --cycles 4

Each pair saves A.png, B.png, timestamps, configuration and result/report.json with metrics in measurements.csv when available. The run folder also contains events.jsonl. Keep geometry and lighting fixed. Reconfigure after changing zoom, camera, bed position, layer plane or display scale. A time gap does not guarantee a clear toolhead or different source frames. The observer does not read layer telemetry. The checkpoint is a label you supply. If the toolhead blocks a feature in both images, the result can be wrong.

## Observing an Aurora part

Use reference mode for a single visible region of an actual job. Capture a known-good PNG using the same camera crop, matched printed layer, build position, lighting, material and toolpath. Use a prior observed good run. Select two opposite corners of the area tightly around the feature and leave at least 10% of the image outside. Compare only a corresponding checkpoint on a repeat print.

    python monitor.py configure good.png armor_profile --mode reference --checkpoint chest_L12
    python monitor.py capture armor_profile armor_run --rect 100 140 960 540 --cycles 1 --publish

Without a known-good reference, collect samples first and refrain from treating normal changes during a print as defects. The static reference does not follow layer growth. For saved images, copy a profile folder and place the two matching PNGs inside as A.png and B.png, then run monitor.py replay with that folder and a new output path. No external camera is used.

## Reading results

- NO_FLAG means no configured discrepancy was found in visible regions. It cannot certify quality or tolerance.
- REVIEW means at least one discrepancy persisted in the pair. Inspect the source images manually. A stable obstruction or a changed print stage can cause this.
- INCONCLUSIVE means the pair or reference may be unreliable. Check focus, glare, obstructions, layer, registration and timestamps. Duplicate frames and missing inputs also produce this state. For mixed results the overall REVIEW takes precedence over individual inconclusive rows. Read each feature row.

Pilot mode fits a four-point planar homography. A1–A4 locate the layout, C1 and C2 provide additional checks. A 4 sample/mm analysis grid only resamples the image. No new optical resolution is gained. The score is visible foreground overlap divided by union with each CAD footprint within a 2 mm margin. Provisional thresholds are 0.65 on registration squares and 0.70 per target, with a 20% disagreement allowance relative to target area. The system ignores unrelated objects outside tested areas. No lens correction or full 3D calibration is applied.

Reference mode subtracts median background brightness change, then counts differences above 40 grayscale levels. More than 12% changed context or 5% transient region pixels gives INCONCLUSIVE. Above 6% persistent region change gives REVIEW if the pair is otherwise usable. These are experimental thresholds, unvalidated on a real P2S. No detection of actual displacement magnitude or 0.1 mm clearance is claimed. Use physical gauges for joint qualification.

## Blender and observation MCP

config.py prints separate local stdio entries. Keep your existing Blender entry or use the bundled one. Add p2s_observer to the local client. The observer exposes only list_pairs and inspect_pair. To test, request inspect_pair with pair set to demo. The --publish option explicitly copies pairs into the local inbox for MCP. Omit it to keep captures outside MCP. The model can request scores and the supplied checkpoint label, but it cannot trigger screen capture, access printer controls or directly receive images through these tools. The observer stores local reports. Remove old captures and inbox copies manually when no longer needed.

BLENDER.md covers the unchanged R09 modeling tools. Its test_mcp.py tests the Blender server only. This observer is standalone and does not depend on the external cv-measure repository. The live Mac capture has not been tested against your machine. The synthetic tests check logic, not optical performance.

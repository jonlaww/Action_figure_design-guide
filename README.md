# Action figure design guide

Build **Aurora**, a 152 mm articulated figure, and run an optional camera inspection experiment on a Bambu Lab P2S. Start with one joint or the offline image demo. The printer stays under your control.

<img src="example/Aurora.png" alt="Blender render of Aurora with orange helmet and replacement chest plate" width="320">

| Goal | Start here | What you need |
|---|---|---|
| Combine silhouettes or render six views | [Local turnaround tools](turnaround/) | Transparent PNGs or an existing Blender scene |
| Turn your own rigged character into jointed parts | [Rig to figure tools](figure/) | A rigged FBX, glTF or Blender file, and Blender |
| Size a body in millimetres from its torso length and pick a body type | [Body studio](figure/#start-from-a-generated-body) | Python 3. Blender to build and cut it |
| Print a joint | [Fit samples](R07_reference/fit_first/) and [assembly order](ASSEMBLY.md) | Bambu Studio, printer and filament |
| Build the figure | [Eight Aurora print layouts](example/plates/) · [Parts and hardware](example/BOM.csv) | Retained axles, M2 hardware and pads |
| Edit or pose the model | [Blender guide](BLENDER.md) · [Aurora scene](example/Aurora.blend) | Blender, optional local MCP client |
| Test the observer | [Offline demo below](#offline-test-on-a-mac) | Python 3.12, no printer required |
| Inspect a print | [Camera capture](CAPTURE.md) · [Calibration and analysis](CALIBRATION.md) | Mac, built-in P2S camera, optional calipers |

## Get the project

Choose **Code → Download ZIP** on GitHub and extract it, or run the following in Terminal.

~~~bash
git clone https://github.com/jonlaww/Action_figure_design-guide.git
cd Action_figure_design-guide
~~~

Run commands from the folder containing this README. If you downloaded the ZIP, open Terminal in the extracted folder. No Python installation is needed to open the prebuilt print layouts or Blender scene.

## First print

1. Open [the 6 mm ball](R07_reference/fit_first/B06_ball.stl) and [matching socket](R07_reference/fit_first/B06_cavity_plus_10.stl) together at **100% scale**. Choose the actual printer, nozzle and filament profile. Preview the sphere, socket opening, slits and support removal before printing.
2. Check that the ball seats without visible damage, rotates and holds a pose. The nominal 6.10 mm cavity gives 0.10 mm diametral clearance. Print error, friction and creep affect actual fit. If the test fails, stop before printing the whole body. Alternate coupons do not change the integrated sockets.
3. Test one elbow with retained 3 mm axles. Then follow [the assembly guide](ASSEMBLY.md). Use **example/plates** for Aurora. The 40 STLs in [example/STL](example/STL/) are an alternative in assembly coordinates. Do not print both sets or the assembled STEP.
4. The plate files contain generic geometry. Inspect supports, hardware fit and motion by hand. The STEP, legacy layouts and drawings in R07_reference describe Tern, the earlier version. Aurora replaces its front chest panel. This engineering prototype contains small detachable parts and has not been qualified for children.

## Offline test on a Mac

~~~bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
mkdir -p private
python monitor.py replay inbox/demo private/replay01
python test_observer.py
python test_calibration.py
~~~

Look for **REVIEW** on **D10**, the intentionally missing 10 mm disk. Read [the expected output](examples/test1/missing_feature/result/measurements.csv). The tests use synthetic images. Use a fresh output folder on each replay. In a new Terminal session reactivate with `source .venv/bin/activate`.

## Observe the P2S without controlling it

The Mac captures two stills of the visible Bambu Studio camera region when you explicitly start the capture command. No direct printer login, printer commands, automatic pause, G-code edits or layer synchronization are included. MCP can inspect local pairs only. Stopping observation leaves the print running.

[Printable test layout](pilot/targets.stl) · [Full-size map](pilot/map.png) · [Caliper sheet](pilot/calipers.csv)

![Calibration layout with four corner anchors and two check squares](pilot/map.png)

1. Print the target as one layout. Leave it in place. Follow [the capture guide](CAPTURE.md) to select the camera area, then register A1 through A4. Keep other windows out of the crop.
2. Collect five pairs at a comparable stage. For real figure parts, use reference mode with a matched known-good view of the same print stage. Pilot dimensions apply only to the target.
3. Follow [the calibration guide](CALIBRATION.md) to enter X and Y readings from the same physical print. Check excluded frames before interpreting bias, mean absolute error or repeatability.
4. **NO_FLAG** means no screened discrepancy. **REVIEW** means inspect the pictures. **INCONCLUSIVE** means check the view and recapture. None authorizes a manufacturing decision. A stable obstruction can fool both frames.

Keep screenshots and caliper logs under **private/**. This repository is public. The `--publish` option copies frames into a local MCP inbox only. Never commit personal captures, machine credentials or local client settings.

## Optional Blender and MCP setup

Open [example/Aurora.blend](example/Aurora.blend) for manual inspection. The local servers use the saved [Tern.blend](Tern.blend) as their input. Use [BLENDER.md](BLENDER.md) for the modeling tools. Run `python config.py` to print local configuration entries and add only the servers you want. Use `python test_mcp.py` with Blender installed to exercise the modeling workflow. The observer test is separate.

## Troubleshooting

| Symptom | Next check |
|---|---|
| Output directory exists | Choose a new destination. Keep previous evidence intact. |
| Black preview or unrelated window | Stop capture, check macOS screen recording permission and the crop, then reopen Terminal if needed. |
| Repeated or missing frames | Confirm the stream is live. Try a longer gap within the same print stage. |
| Registration failure | Recheck corner order, lighting and zoom. Use `--dark` for dark targets on a light bed. |
| Blank error metrics | Supply caliper values and at least three usable pairs per axis. Missing data is never counted as zero error. |
| Blender executable missing | Set `BLENDER_BIN` to the executable before generating the local MCP config. |

## Evidence and limits

[Blender test log](example/mcp_test.txt) · [Sampled poses](example/sweep.csv) · [Synthetic camera results](examples/calibration/report/summary.json)

The geometry and offline software have been tested digitally. Live macOS capture, actual P2S measurement accuracy, joint retention and fatigue still require physical trials. Screen sampling, perspective, printed anchor spacing and visible sidewalls can bias results. Use independent gauges for critical fits. The observer runs independently of cv-measure.

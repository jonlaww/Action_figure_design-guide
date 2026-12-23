# Action figure design guide

Turn a picture of a character into a posable, 3D-printable figure. The pipeline traces the picture, places the joints, builds the parts, checks them, and writes Bambu Studio plates with supports already switched on. No metal parts are needed.

![A front picture, the joints found in it, and the jointed parts built from it](photo2figure/result.png)

*Left to right: the picture, the joints found in it, and the parts that were built. This sample is a drawn mannequin, with the example hair cap and stand added.*

| Step | What happens | Who does it |
|---|---|---|
| 1. Trace | The front picture sets widths and the side picture sets depths. Fourteen joints are placed. | Automatic |
| 2. Look | You check the joints on `spec_check.png` and correct any that are off. | You |
| 3. Build | Fifteen body parts are made with snap balls, slotted sockets and printed hinge pins. | Automatic |
| 4. Character | Face, hair, clothing and accessories are added. | You, an artist or an AI assistant |
| 5. Check | Closed solids, overlaps, joint gaps and movement. Any failure stops the build. | Automatic |
| 6. Plates | Wide spacing, rafts, tree supports and settings stored in each file. Each plate is sliced twice. | Automatic |
| 7. Before Send | `check_print.py` compares the real print job with the tested plate. | You run it |

**What to expect:** the automatic result is a posable body in your character's proportions. It is not a finished likeness. Step 4 is where the character comes from, and it takes real modelling work.

## Get the project

Choose **Code → Download ZIP** on GitHub and extract it, or run the following in Terminal.

~~~bash
git clone https://github.com/jonlaww/Action_figure_design-guide.git
cd Action_figure_design-guide
~~~

Run commands from the folder containing this README. If you downloaded the ZIP, open Terminal in the extracted folder. Opening the prebuilt Aurora layouts needs no Python.

## Picture to figure

You need Python 3.12 or newer, and Bambu Studio for the plates. Tested on a Mac.

~~~bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r photo2figure/requirements.txt
~~~

**1. Try it with the sample drawing.**

~~~bash
python photo2figure/example.py private/sample
python photo2figure/make.py trace private/sample_figure --front private/sample/front.png --side private/sample/side.png
python photo2figure/make.py build private/sample_figure
~~~

**2. Use your own pictures.** Best results come from:

- the whole body, facing straight ahead, arms held away from the sides, legs apart
- a plain background, or a cut-out saved as a transparent PNG
- a side picture in the same pose. Without one, depth is estimated

~~~bash
python photo2figure/make.py trace private/my_figure --front front.png --side side.png --height 270
~~~

**3. Open `private/my_figure/spec_check.png`.** If a joint is off, correct its `[x, y, z]` in `spec.json` and trace again into a new folder. The parts are then measured around your joints.

~~~bash
python photo2figure/make.py trace private/my_figure2 --front front.png --side side.png --joints private/my_figure/spec.json
~~~

**4. Build it, then open `preview.png` in the same folder.** Leave out `--details` for the plain body.

~~~bash
python photo2figure/make.py build private/my_figure2 --details my_details.py
~~~

[How to add the character, change sizes and settings](photo2figure/)

## Print it

1. Open `plates/1_right_arm_leg_and_pins.3mf` in Bambu Studio. It holds one arm, one leg and all the pins, so every limb joint is proven before the long prints.
2. Slice it. In the preview, look for the raft and the tree supports.
3. Choose **File → Export → Export plate sliced file**, then run the check below. Do not send the job if it says **DO NOT SEND**.
4. Test each joint by hand. If one is too tight, too loose or cracks, change the gap in `photo2figure/settings.json` and print plate 1 again before the others.

~~~bash
python photo2figure/check_print.py private/my_figure2 sliced_plate.3mf
~~~

This check exists because a job was once sent with supports off, although the plate file had them on. The time, weight and layer count gave it away.

## What has been proven

| Claim | State |
|---|---|
| Sample drawing to sliced plates, with every check passing | Tested on a Mac with Bambu Studio 2.9 |
| Clothed character drawing to a posable body | Tested as a cut-out. The coat was detected and reported, not modelled |
| Joint design: 8 mm snap balls in PLA | Test pieces printed and worked. The 6 mm set was too brittle, so joints here are 7.5 mm or larger at 270 mm |
| A 270 mm figure from this pipeline | **Not printed yet** |
| Real photographs of people | **Not tested yet.** Only drawings have been tried |
| Strength, wear and long-term grip | **Not tested.** |

Have someone experienced check a figure before it is used. It has small parts that can come off and is not suitable for young children. Use pictures you have the right to use, and keep them under **private/**, which Git ignores.

## Also in this repository

The earlier work is still here: **Aurora**, a 152 mm figure with steel axles and M2 hardware, and an optional camera inspection experiment for the P2S. Those tools never control the printer.

| Goal | Start here | What you need |
|---|---|---|
| Combine silhouettes or render six views | [Local turnaround tools](turnaround/) | Transparent PNGs or an existing Blender scene |
| Print a joint | [Fit samples](R07_reference/fit_first/) and [assembly order](ASSEMBLY.md) | Bambu Studio, printer and filament |
| Build the figure | [Eight Aurora print layouts](example/plates/) · [Parts and hardware](example/BOM.csv) | Retained axles, M2 hardware and pads |
| Edit or pose the model | [Blender guide](BLENDER.md) · [Aurora scene](example/Aurora.blend) | Blender, optional local MCP client |
| Test the observer | [Offline demo below](#offline-test-on-a-mac) | Python 3.12, no printer required |
| Inspect a print | [Camera capture](CAPTURE.md) · [Calibration and analysis](CALIBRATION.md) | Mac, built-in P2S camera, optional calipers |

## Aurora: first print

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
| "The background is not plain" or "The outline has a break" | Cut the figure out and save it as a transparent PNG. |
| "No arms found" | Use a picture with a visible gap between arms and body. |
| "Clothing hides the tops of the legs" | The body underneath is estimated. Check it, then add the clothing as detail. |
| "STOPPED. No plates were made" | Read the listed parts. Usually a joint sits outside its limb: correct it and trace again. |
| "Bambu Studio not found" | Set `BAMBU_STUDIO` to the full path of the program, or add `--no-slice`. |
| Output directory exists | Choose a new destination. Keep previous evidence intact. |
| Black preview or unrelated window | Stop capture, check macOS screen recording permission and the crop, then reopen Terminal if needed. |
| Repeated or missing frames | Confirm the stream is live. Try a longer gap within the same print stage. |
| Registration failure | Recheck corner order, lighting and zoom. Use `--dark` for dark targets on a light bed. |
| Blank error metrics | Supply caliper values and at least three usable pairs per axis. Missing data is never counted as zero error. |
| Blender executable missing | Set `BLENDER_BIN` to the executable before generating the local MCP config. |

## Aurora and observer: evidence and limits

[Blender test log](example/mcp_test.txt) · [Sampled poses](example/sweep.csv) · [Synthetic camera results](examples/calibration/report/summary.json)

The geometry and offline software have been tested digitally. Live macOS capture, actual P2S measurement accuracy, joint retention and fatigue still require physical trials. Screen sampling, perspective, printed anchor spacing and visible sidewalls can bias results. Use independent gauges for critical fits. The observer runs independently of cv-measure.

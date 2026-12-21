# Build a reference sheet from one model

Start in the repository root. Keep artwork, fitted meshes, and outputs under the ignored `private/` directory. The tools use local files and run without a printer or network connection once installed. Use a new directory for each build.

## Try the existing figure

Run with Blender 4.3 and Python 3.12. On Linux, set BLENDER_BIN to the path returned by `command -v blender`. The macOS default is shown below.

~~~bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r turnaround/requirements.txt
export BLENDER_BIN=/Applications/Blender.app/Contents/MacOS/Blender
python turnaround/test_turnaround.py
"$BLENDER_BIN" -b --disable-autoexec example/Aurora.blend --python-exit-code 1 \
  -P turnaround/render.py -- private/aurora --exclude Guide_ --exclude Test_socket
python turnaround/check.py private/aurora
python turnaround/sheet.py private/aurora --title Aurora
~~~

Open `private/aurora/sheet.svg` in a browser. It embeds the six projections at common scale, with a 10 mm grid and 50 mm scale bar. The folder also contains individual transparent PNGs, an isometric inspection render and camera.json. The source scene stays intact. The SVG is a reference drawing. Verify scale against the bar after printing.

For another Blender file, keep the mesh visible in both viewport and render, set scene units, lights and +Z up, and remove unrelated geometry. Apply instances and convert visible curves to meshes before measuring. Use repeated `--exclude` flags to skip mesh name prefixes. Framing uses visible evaluated mesh vertices at the saved frame. Render-only modifiers, collections, instances or a mismatch between viewport and render visibility can invalidate extents.

## Combine multiple interpretations

1. Isolate the same subject in each drawing, full height in the same pose. Use transparent PNGs or grayscale masks with white foreground, black background and an empty margin. Remove grids, captions and shadows. Flat opaque color photographs require segmentation first.
2. Put files under `private/refs/front/`, `rear/`, `right/` and `left/` inside the same refs directory. Use one PNG per interpretation. Supply at least one front or rear and one profile. Use true orthographic views. Exclude angled illustrations, top, bottom, and duplicate montages from this fit.
3. Set the target height in millimetres. The example below uses 150 mm. A single assumed height sets the scale of all axes.

~~~bash
python turnaround/consensus.py private/refs private/form --height 150 --rows 192
"$BLENDER_BIN" -b --factory-startup --python-exit-code 1 -P turnaround/render.py \
  -- private/views --obj private/form/hull.obj
python turnaround/check.py private/views
python turnaround/sheet.py private/views --title "Silhouette study"
~~~

The OBJ uses millimetres and Z up. Inspect it as an initial volume for sculpting. Open `private/form/fit.json` to see how much each input silhouette overlaps the reconstructed volume at the sampled resolution. The tool normalizes height and aligns horizontal bounding-box centers. For asymmetric designs, supply `private/refs/anchors.json` with per-image horizontal pixel coordinates of a shared physical axis, for example `{"front/a.png": 450, "rear/b.png": 463}`. Include the extension and use zero-based coordinates. The figure must fit inside a square of side equal to the figure height.

Each mask casts one vote. The fitter mirrors opposite directions into shared axes, takes the pixelwise median of signed distance fields per axis, and intersects the resulting front and side extrusions. With two observations the median is their mean. Add independent references to reduce outlier influence. A visual hull can bridge limbs and overfill concavities. Features hidden in both silhouettes, color, topology, joints and manufacturing clearances require separate work. The OBJ has no automatic rig or print qualification.

## Check the result

| Camera | Position relative to the model |
|---|---|
| Front / rear | +Y / −Y |
| Left / right | −X / +X |
| Top / bottom | +Z / −Z |

Orthographic projection preserves each shared axis when geometry, pose and scale are fixed. The check compares occupied spans across views and mirrored alpha silhouettes between opposite cameras. Intersection over union equals the pixel count in both masks divided by the count in either. The checker uses a 50% alpha threshold. It exits with an error for empty or clipped frames, and returns REVIEW with exit code 1 for more than two pixels of span disagreement or overlap below 98%. These are raster screening thresholds. Increase `--pixels` and `--samples` for thin parts before changing geometry. A PASS only establishes internal projection consistency. Compare against independent references for shape accuracy.

Tested with the repository Aurora scene at 1200 pixels, eight samples and its two exclusions. Evaluated bounds were 58 × 25 × 152 mm. The six images agreed on shared spans within two pixels. The tools leave the existing Blender MCP and observer workflows unchanged.

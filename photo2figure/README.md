# Picture to figure: details

Start with the [main README](../README.md). This page covers adding the character and changing settings.

## Adding the character

The traced body carries the proportions and joints. Everything that makes it a particular character goes in a small Python file, passed with `--details`. Copy [example_details.py](example_details.py), which adds a hair cap and a stand.

- `detail(name, solid, spec)` changes a body part. It runs before the joints are cut, so detail can never fill a socket.
- `extras(spec, parts)` adds separate pieces, such as a coat, bag or stand. They get their own plate.

Extra pieces are checked for overlap in the standing pose only. A long coat can still block the legs when posed, so test that by hand.

You can also sculpt over the files in `STL/` in Blender. Those edits skip the checks and plates here.

### The order that worked best

This came from our most detailed figure so far, a clothed character made outside this pipeline with Blender and an AI assistant:

1. Get front, side and back drawings at the same scale. Keep them as the only reference.
2. Trace each colour area separately, such as skin, coat, hair and shoes. The front gives width and the side gives depth.
3. Place joints on the traced shapes where the limbs bend.
4. Model smooth surfaces from those outlines. Avoid stacking simple blocks.
5. Lay the outline over the drawing after each change and fix the largest mismatch first.
6. Cut the joints last, then run every check again.

An AI assistant can write the details file from your drawings. Give it `spec.json`, the drawings and `example_details.py`, and ask it to compare `preview.png` with the drawings after each change.

## Settings

All in [settings.json](settings.json).

| Setting | Meaning |
|---|---|
| `height_mm` | Finished height. Joints scale with it. Heights where the wrist ball falls below 5 mm are refused |
| `ball_gap_mm` | Total free space around each ball. Does not scale |
| `pin_press_gap_mm`, `pin_turn_gap_mm` | How much larger the holes are than the pin, where it grips and where it turns |
| `printer`, `process`, `filament` | Exact names of Bambu Studio system presets. Only the P2S with a 0.4 mm nozzle and PLA has been tried |
| `process_changes` | Changes to that preset: 5 walls, 40% infill, raft, tree supports with a 0.18 mm release gap |

270 mm is the default because larger joints are less brittle and larger parts are easier to free from their supports. Heights near 180 mm pass the digital checks, but their wrist and ankle balls are 5 mm, smaller than the 6 mm test pieces that proved too brittle.

## Output

| File | Use |
|---|---|
| `spec.json`, `spec_check.png` | Joints and measurements, and the picture to check them on |
| `preview.png` | The parts from four directions |
| `fit_report.json` | Measured gaps and how far each joint moves |
| `STL/` | Parts in assembly position |
| `plates/` | Ready to open in Bambu Studio. **Print these** |
| `raw/` | Layouts with no settings and **no supports**. Do not print these directly |
| `prints.json` | Time, weight and layers of the tested plates, used by `check_print.py` |

## Tests

~~~bash
cd photo2figure
python -m unittest test_photo2figure
~~~

Ten tests, about a minute, no slicer needed.

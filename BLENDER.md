# R09 | Aurora — local Blender MCP tools

Open example/Aurora.blend directly to inspect the new front plate, controls and assembly. See example/Aurora.png for the render. One Blender unit represents one mm. Tern.blend is the original neutral input. Keep it intact. R07_reference contains the earlier STEP assembly, plate layouts, dimensions and fit coupons. Only the example folder contains updated Aurora print layouts. There is no updated parametric STEP for the Aurora plate.

## Print a pilot

1. Start with example/Test_socket.stl and R07_reference/fit_first/B06_ball.stl. This is a standalone slotted coupon. The example targets a 6.10 mm cavity, 5.50 mm mouth and 6 mm ball. Test insertion, holding torque and cracking in your own material and print orientation. The coupon is separate from the figure.
2. Use example/plates/character.3mf to select Aurora_plate and utility_back. Select chest from core.3mf, then dry-fit the front and back to it with four M2 through-bolts and nuts. The front plate has 2.2 mm holes, 14 × 14 mm center spacing, 2 mm base and raised decoration. Measure stack before choosing fasteners. Check clearance and nut seating.
3. For a complete build use the eight example/plates files once, at 100% in Bambu Studio. Choose your P2S profile and review supports, orientation, cavity access, adhesion and bridges. The layouts contain geometry only. The 40 loose STLs use world assembly coordinates and require reorientation. Aurora_plate.stl outside STL is a duplicate convenience copy. Avoid printing both.
4. Follow example/BOM.csv and ASSEMBLY.md for assembly. Replace the old tern_chest with Aurora_plate. All earlier drawings, comparison scores and STEP geometry under R07_reference describe the prior Tern design. The example still needs physical qualification. Keep small prototype parts away from children.

## Local server on macOS

Use a terminal opened in the repository root. The default Blender executable is /Applications/Blender.app/Contents/MacOS/Blender. If yours differs, set BLENDER_BIN to its full executable path first. Use a writable folder.

    python3 -m venv .venv
    source .venv/bin/activate
    python -m pip install -r requirements.txt
    python test_mcp.py
    python config.py

The test exercises all 13 tools and writes copies to jobs/. Use the JSON printed by config.py as an example for a local client with stdio support. Merge only the tern entry using the client's configuration format. Replace the R08 entry if desired. No account or Mac has been connected automatically. The MCP server runs headless Blender locally and exposes fixed operations. It cannot see unsaved edits in an open Blender window. Tested with Blender 4.3.2, Python 3.12 and MCP 1.29.0 on Linux.

## Tool guide

Each call starts from the saved Tern.blend. Calls are independent. Use build_aurora for a complete neutral build in one folder. It creates the new plate, wall report, sweep, STL set, segment collections, guides, image planes and coupon. It deliberately leaves the skeleton at the original origin. Run the fit tool separately for an aligned copy. The prebuilt 3MF layouts are specific to this example. The MCP export tools produce individual STLs and an STL ZIP. plates.py is a packaging utility only for the supplied example, reusing the other 39 original R07 plate meshes.

| Tool | Result and scope |
|---|---|
| inspect_tern | Original dimensions, parent controls and topology warnings |
| pose_tern | Four bend inputs in degrees, each split evenly across the two pivots. Saves a posed copy and preview of Tern |
| export_shell | One original exterior object by name, e.g. tern_chest |
| import_character_reference | Packs four image planes from references. Use 320 × 130 head and 320 × 230 torso masks at 10 pixels/mm, +Y front, +X side, Z up. Enable Extras in viewport overlays to see them |
| generate_anatomical_mesh | Eleven procedural wire guides in collection 07. Enable the collection for sculpting. These are approximate proportion guides, excluded from render and printing |
| fit_mechanical_skeleton | Least-squares rotation and translation from three or more non-collinear control coordinates in references/landmarks.json. The supplied synthetic test translates by [4,2,1] mm. No scaling or automatic landmark detection |
| segment_body_components | Groups existing parented mesh objects by rigid segment. Does not split arbitrary scans or segment photographs |
| generate_joint_cavities | Independent test socket with diameter 4, 6, 8 or 10, clearance 0.05 to 0.30 mm diametral. No automatic cut into a limb |
| create_interchangeable_armor | Replaces the Tern chest in a new scene with the Aurora plate |
| check_wall_thickness | Base mesh inward normal ray lengths from triangle centers. Default Aurora_plate, threshold 1.2 mm. Set part to any original mesh name to change target |
| simulate_articulation | Aurora dry sweep, four joints × seven discrete positions |
| export_manufacturing_package | Neutral Aurora STL ZIP and volume manifest |
| build_aurora | Combined neutral build with reports and preview |

## Interpret the checks

The wall test samples face-normal chord lengths. Short samples can occur at solid decorative edges, and unsampled thin areas can remain. The 1.2 mm threshold is an experimental screen. A global minimum wall thickness is unproven. The 28 poses each move a single elbow or knee through 0°, ±60°, ±120° and ±150° with equal pivot sharing. BVH triangle intersection compares moving parts with stationary ones. It excludes pins, fastener heads, pads, internal collisions within the moving group, containment without surface intersections, simultaneous poses and all ball-joint sweeps. It cannot certify torque, strength or durability. Recheck modified objects and slicer results after every change. Topology checks cover base meshes before modifiers. Do not export the posed assembly as one solid.

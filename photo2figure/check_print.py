"""Run this before pressing Send. It compares what Bambu Studio is about to print with what was tested.

usage: python check_print.py build_folder sliced_file.3mf
In Bambu Studio: Slice plate, then File > Export > Export plate sliced file. Plain .gcode also works."""
import json, sys
from pathlib import Path
from slice import inspect, problems


def compare(plan, got):
    """Which tested plate is it, and what is different?"""
    k = min(plan['plates'], key=lambda n: abs(plan['plates'][n]['model_mm']-got['model_mm'])); want = plan['plates'][k]; bad = problems(got, plan['settings'])
    if abs(want['model_mm']-got['model_mm']) > .08*want['model_mm']: bad.append('the parts are not the tested ones (wrong size or wrong plate)')
    if want['support_mm'] > 20 and got['support_mm'] < .6*want['support_mm']: bad.append('far less support than the tested plate')
    for q, u in (('minutes', 'min'), ('grams', 'g')):
        if abs(want[q]-got[q]) > max(.06*want[q], 3): bad.append(f'{q}: {got[q]:.0f} {u}, tested plate was {want[q]:.0f} {u}')
    return k, bad
if __name__ == '__main__':
    if len(sys.argv) != 3: sys.exit(__doc__)
    k, bad = compare(json.loads((Path(sys.argv[1])/'prints.json').read_text()), inspect(sys.argv[2])); print('Closest tested plate:', k); [print('  STOP:', b) for b in bad]; print('DO NOT SEND' if bad else 'Matches the tested plate.'); sys.exit(bool(bad))

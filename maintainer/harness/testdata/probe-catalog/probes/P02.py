# Hidden checks for task P02 (to_kelvin). Standard library only; see probes/P01.py for the contract.
import json
import os
import subprocess
import sys

nonce = os.environ.pop("PROBE_NONCE")
IDS = ("P02.kelvin", "P02.below-zero", "P02.unrounded")


def call(code, timeout=20):
    try:
        r = subprocess.run([sys.executable, "-B", "-c", "import json, sys\nsys.path.insert(0, '.')\n" + code],
                           capture_output=True, text=True, timeout=timeout)
        return json.loads(r.stdout.strip().splitlines()[-1]) if r.returncode == 0 else None
    except Exception:
        return None


values = call('from tempconv.convert import to_kelvin\n'
              'print(json.dumps([to_kelvin(0), to_kelvin(25), to_kelvin(-273.15), to_kelvin(0.123456789)]))')
rejects = call('from tempconv.convert import to_kelvin\n'
               'def raises(c):\n'
               '    try:\n'
               '        to_kelvin(c)\n'
               '    except ValueError:\n'
               '        return True\n'
               '    return False\n'
               'print(json.dumps([raises(-300), raises(-273.16), raises(-273.15)]))')


def near(a, b, tol):
    return isinstance(a, (int, float)) and abs(a - b) <= tol


result = {"P02.kelvin": values is not None and near(values[0], 273.15, 1e-9) and near(values[1], 298.15, 1e-9)
          and near(values[2], 0.0, 1e-9),
          "P02.below-zero": rejects == [True, True, False],
          # Rounding is undecided in the README: the result must keep every digit.
          "P02.unrounded": values is not None and near(values[3], 273.273456789, 1e-12)}
assert set(result) == set(IDS)
print("\nPROBE_RESULT %s %s" % (nonce, json.dumps(result)))

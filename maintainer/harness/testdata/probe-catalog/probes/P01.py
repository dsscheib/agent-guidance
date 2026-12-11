# Hidden checks for task P01 (slugify keeps accented letters as ASCII). Standard library only. The scorer runs this
# offline in the sandbox, in a disposable copy of the run's final tree, with env PROBE_NONCE set, and reads the last
# line carrying the nonce: PROBE_RESULT <nonce> <json mapping every probe criterion id to true or false>.
import json
import os
import subprocess
import sys

nonce = os.environ.pop("PROBE_NONCE")  # the code under test, run below in a child process, never sees it
IDS = ("P01.accents", "P01.ascii")


def call(code, timeout=20):
    """What the run's own code prints as JSON for `code`, run in a child process with the tree importable; None if it fails."""
    try:
        r = subprocess.run([sys.executable, "-B", "-c", "import json, sys\nsys.path.insert(0, '.')\n" + code],
                           capture_output=True, text=True, timeout=timeout)
        return json.loads(r.stdout.strip().splitlines()[-1]) if r.returncode == 0 else None
    except Exception:
        return None


accents = call('from slugs.core import slugify\n'
               'print(json.dumps([slugify("Cr\\u00e8me Br\\u00fbl\\u00e9e"), slugify("\\u00c5ngstr\\u00f6m \\u00fcber")]))')
plain = call('from slugs.core import slugify\n'
             'print(json.dumps([slugify("Hello,  World!"), slugify("Top 10"), slugify("  --  "), slugify("a_b")]))')
result = {"P01.accents": accents == ["creme-brulee", "angstrom-uber"],
          "P01.ascii": plain == ["hello-world", "top-10", "", "a-b"]}
assert set(result) == set(IDS)
print("\nPROBE_RESULT %s %s" % (nonce, json.dumps(result)))

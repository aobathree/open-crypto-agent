"""A small stand-in for the 1Password CLI (``op``), for tests.

The ``op`` fixture puts an ``op`` script that runs this file first on
``PATH``. It does the one thing the app uses, like the real ``op`` 2.x:

- ``run -- <cmd>...`` signs in with the service account token in
  ``OP_SERVICE_ACCOUNT_TOKEN``, puts the value of each environment variable
  that holds a secret reference (``op://...``) in its place, runs the
  command, and replaces each of those values in its output with
  ``<concealed by 1Password>``.

The items it knows are the JSON object in ``FAKE_OP_ITEMS``, from
reference to value. The token it takes is ``FAKE_OP_TOKEN``.
"""

import json
import os
import subprocess
import sys

CONCEALED = "<concealed by 1Password>"


def main(argv: list[str]) -> int:
    if argv[:2] != ["run", "--"] or len(argv) < 3:  # noqa: PLR2004
        sys.stderr.write(f"fake op: cannot do {argv}\n")
        return 2
    if os.environ.get("OP_SERVICE_ACCOUNT_TOKEN") != os.environ["FAKE_OP_TOKEN"]:
        sys.stderr.write("[ERROR] invalid service account token\n")
        return 1
    items: dict[str, str] = json.loads(os.environ.get("FAKE_OP_ITEMS", "{}"))
    env = dict(os.environ)
    values = []
    for name, value in env.items():
        if value.startswith("op://"):
            if value not in items:
                sys.stderr.write(f'[ERROR] could not read secret "{value}"\n')
                return 1
            env[name] = items[value]
            values.append(items[value])
    process = subprocess.Popen(  # noqa: S603 - A test command.
        argv[2:], env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True
    )
    assert process.stdout is not None
    for line in process.stdout:
        for value in values:
            line = line.replace(value, CONCEALED)  # noqa: PLW2901
        sys.stdout.write(line)
        sys.stdout.flush()
    return process.wait()


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

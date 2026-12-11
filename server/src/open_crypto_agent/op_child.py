"""Run a bot command without the 1Password service account token.

For a bot that uses secrets kept in 1Password, the bot runner starts::

    op run -- python -m open_crypto_agent.op_child -- <command>...

``op run`` needs the token in ``OP_SERVICE_ACCOUNT_TOKEN``, and passes its
whole environment to its child. With the token, the bot could read every
item the service account can read, not only its own secrets. So this
removes the token first, then becomes the bot command.
"""

import os
import sys

TOKEN_VAR = "OP_SERVICE_ACCOUNT_TOKEN"  # noqa: S105 - A variable name.


def main(argv: list[str]) -> None:
    command = argv[1:] if argv[:1] == ["--"] else argv
    if not command:
        sys.stderr.write("op_child: no command\n")
        raise SystemExit(2)
    os.environ.pop(TOKEN_VAR, None)
    os.execvp(command[0], command)  # noqa: S606 - The command comes from the app.


if __name__ == "__main__":
    main(sys.argv[1:])

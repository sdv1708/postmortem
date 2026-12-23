from __future__ import annotations

import os
import subprocess
import sys

IMPORT_APP = """
import os
import sys

from sqlalchemy import event
from sqlalchemy.engine import Engine

@event.listens_for(Engine, "do_connect")
def refuse(*_):
    print("import opened a database connection", file=sys.stderr, flush=True)
    os._exit(1)  # SystemExit ends only the calling thread.

import postmortem.app
print("import finished")
"""


def test_importing_the_app_module_opens_no_database():
    # A new process is necessary because conftest imports the module.
    url = "postgresql+psycopg://u:p@127.0.0.1:1/unreachable"
    env = {**os.environ, "POSTMORTEM_DATABASE_URL": url}

    result = subprocess.run(
        [sys.executable, "-c", IMPORT_APP], env=env, capture_output=True, text=True, timeout=60
    )

    assert result.returncode == 0, result.stderr
    assert "import finished" in result.stdout, result.stderr

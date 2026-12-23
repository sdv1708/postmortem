from __future__ import annotations

import os
import subprocess
import sys

IMPORT_APP = """
from sqlalchemy import event
from sqlalchemy.engine import Engine

@event.listens_for(Engine, "do_connect")
def refuse(*_):
    raise SystemExit("import opened a database connection")

import postmortem.app
"""


def test_importing_the_app_module_opens_no_database():
    # Port 1 refuses connections. A new process is necessary because conftest imports the module.
    url = "postgresql+psycopg://u:p@127.0.0.1:1/unreachable"
    env = {**os.environ, "POSTMORTEM_DATABASE_URL": url}

    result = subprocess.run(
        [sys.executable, "-c", IMPORT_APP], env=env, capture_output=True, text=True, timeout=60
    )

    assert result.returncode == 0, result.stderr

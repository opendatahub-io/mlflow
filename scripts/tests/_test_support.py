from __future__ import annotations

import os
import shutil
import unittest
import uuid
from pathlib import Path


def make_temp_dir(case: unittest.TestCase) -> Path:
    base = Path(os.environ.get("RUNNER_TEMP", Path.cwd()))
    path = base / f"mlflow-konflux-tests-{os.getpid()}-{uuid.uuid4().hex}"
    path.mkdir(parents=True)
    case.addCleanup(shutil.rmtree, path, True)
    return path

import base64
import json
import os
from pathlib import Path

import pytest

from mlflow.exceptions import MlflowException
from mlflow.genai.skill_content.digest import compute_tree_digest

# Shared with digest implementations in other languages, which run the same cases.
VECTORS = json.loads(
    (Path(__file__).parents[2] / "resources" / "skill_content" / "digest_vectors.json").read_text()
)


def _bytes(value):
    return base64.b64decode(value["base64"]) if isinstance(value, dict) else value.encode("utf-8")


def _materialize(root, case):
    root.mkdir()
    for path, content in case["files"].items():
        target = root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        try:
            # Exclusive creation: a filesystem that folds case or Unicode normalization would
            # otherwise merge two of the case's names into one file without saying so.
            with target.open("xb") as f:
                f.write(_bytes(content))
        except FileExistsError:
            pytest.skip("this filesystem cannot hold names that differ only in case or form")
    for link, target in case.get("symlinks", {}).items():
        (root / link).symlink_to(root / target)
    for fifo in case.get("fifos", []):
        os.mkfifo(root / fifo)


@pytest.mark.parametrize("case", VECTORS["digest"], ids=lambda case: case["name"])
def test_digest_vectors(case, tmp_path):
    if (case.get("symlinks") or case.get("fifos")) and os.name == "nt":
        pytest.skip("symbolic links and FIFOs need a POSIX filesystem")
    _materialize(tmp_path / "tree", case)
    if case.get("error") == "collision":
        with pytest.raises(MlflowException, match="normalize to the same path|only by letter case"):
            compute_tree_digest(tmp_path / "tree")
    else:
        assert compute_tree_digest(tmp_path / "tree") == case["digest"]

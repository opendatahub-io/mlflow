# ruff: noqa: PT009

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import kubernetes_api_stub
from _test_support import make_temp_dir

SCRIPTS = Path(__file__).resolve().parents[1]


@unittest.skipUnless(shutil.which("bash") and shutil.which("jq"), "requires Bash and jq")
class PublishedImageScriptTest(unittest.TestCase):
    def run_script(self, conclusion: str) -> subprocess.CompletedProcess[str]:
        root = make_temp_dir(self)
        scripts = root / "scripts"
        scripts.mkdir()
        for name in ("validate-konflux-image.sh", "konflux_contract.py"):
            shutil.copy2(SCRIPTS / name, scripts / name)
        (scripts / "validate-build.sh").write_text(
            'set -eu\nprintf "checked %s %s\\n" "$1" "$KONFLUX_IMAGE_REF"\n', encoding="utf-8"
        )
        bin_dir = root / "bin"
        bin_dir.mkdir()
        for name, script in {
            "timeout": 'shift\nexec "$@"\n',
            "gh": 'printf "%s\\n" "$CHECK_RUNS"\n',
            "docker": (
                'case "$1" in\n'
                "  pull) exit 0 ;;\n"
                '  buildx) printf \'{"digest":"sha256:%s"}\\n\' '
                '"0000000000000000000000000000000000000000000000000000000000000000" ;;\n'
                '  image) printf "%s\\n" "$HEAD_SHA" ;;\n'
                "  *) exit 1 ;;\n"
                "esac\n"
            ),
        }.items():
            path = bin_dir / name
            path.write_text("#!/usr/bin/env bash\n" + script, encoding="utf-8")
            path.chmod(0o755)

        check_runs = [
            {"app": {"slug": None}, "name": "mlflow-on-pull-request"},
            {"app": {"slug": "red-hat-konflux"}, "name": None},
            {"app": {"slug": 1}, "name": "mlflow-on-pull-request"},
            {
                "app": {"slug": "red-hat-konflux"},
                "name": "mlflow-on-pull-request",
                "status": "completed",
                "conclusion": conclusion,
            },
        ]
        env = {
            **os.environ,
            "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
            "GH_TOKEN": "test-token",
            "REPO": "example/mlflow",
            "HEAD_SHA": "a" * 40,
            "PR_NUMBER": "1",
            "KONFLUX_TARGET": "opendatahub",
            "CHECK_RUNS": json.dumps([{"check_runs": check_runs}]),
            "GITHUB_OUTPUT": "",
            "GITHUB_STEP_SUMMARY": str(root / "summary"),
        }
        return subprocess.run(
            ["bash", str(scripts / "validate-konflux-image.sh")],
            cwd=bin_dir,
            env=env,
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )

    def test_malformed_checks_do_not_hide_success_and_validator_uses_repo_root(self) -> None:
        result = self.run_script("success")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("checked image-existing quay.io/opendatahub/mlflow@sha256:", result.stdout)

    def test_malformed_checks_do_not_hide_failure(self) -> None:
        result = self.run_script("failure")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Konflux build completed with conclusion: failure", result.stderr)
        self.assertNotIn("checked image-existing", result.stdout)


class KubernetesStubTest(unittest.TestCase):
    def test_ephemeral_port_is_written_to_kubeconfig_and_reported(self) -> None:
        kubeconfig = make_temp_dir(self) / "kubeconfig"
        with (
            patch.object(sys, "argv", ["stub", "--port", "0", "--kubeconfig", str(kubeconfig)]),
            patch.object(kubernetes_api_stub, "ThreadingHTTPServer") as server,
            patch.object(kubernetes_api_stub.signal, "signal"),
            patch.object(sys, "stdout") as stdout,
        ):
            server.return_value.server_address = ("0.0.0.0", 45678)
            self.assertEqual(kubernetes_api_stub.main(), 0)
            self.assertEqual(server.call_args.args[0], ("0.0.0.0", 0))
            stdout.write.assert_called_once_with(
                f"READY stub listening on 0.0.0.0:45678; kubeconfig={kubeconfig}\n"
            )
        self.assertIn("server: http://host.docker.internal:45678", kubeconfig.read_text())


if __name__ == "__main__":
    unittest.main()

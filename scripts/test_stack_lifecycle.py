"""Check the disk guard and the non-ToA Compose entry points without Docker."""

from datetime import date
import os
from pathlib import Path
import shutil
import socket
import subprocess
import tempfile
import unittest


REPO = Path(__file__).resolve().parents[1]
PRODUCTION = Path("scripts/check_prod_compose.sh")
T184 = Path("docs/qa/t184-2026-11-29/run-gate.sh")
MIN_KIB = 15 * 1024 * 1024


class TestStackLifecycle(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix=f"{date.today()}-stack-tests-")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.bin = self.root / "bin"
        self.bin.mkdir()
        self.temporary_path = self.root / "tmp with spaces"
        self.temporary_path.mkdir()
        self.calls = self.root / "calls"
        docker_root = self.root / "docker data"
        docker_root.mkdir()
        docker_socket = self.root / "docker.sock"
        listener = socket.socket(socket.AF_UNIX)
        self.addCleanup(listener.close)
        listener.bind(str(docker_socket))
        self.env = {
            "HOME": str(self.root),
            "PATH": f"{self.bin}:{os.environ['PATH']}",
            "TMPDIR": str(self.temporary_path),
            "CALLS": str(self.calls),
            "T184_PYTHON": "/fixture/python",
            "COMPOSE_PROJECT_NAME": "resident",
            "DOCKER_HOST": f"unix://{docker_socket}",
            "DOCKER_ROOT": str(docker_root),
        }
        self.write_script(
            "bin/df",
            r'''
[ "$#" -eq 2 ] && [ "$1" = "-kP" ] && [ "$LC_ALL" = C ] || exit 9
[ "${DF_RESULT:-}" != error ] || exit 7
printf '%s\n' 'Filesystem 1024-blocks Used Available Capacity Mounted on'
if [ "${DF_RESULT:-}" = malformed ]; then
  printf '%s\n' '/dev/fixture 20000000 1000 UNKNOWN 1% /mount'
else
  available=${AVAILABLE:-20000000}
  if [ "$2" = "${LOW_PATH:-}" ]; then available=1; fi
  printf '/dev/fixture 20000000 1000 %s 1%% %s\n' "$available" "$2"
fi
''',
        )
        self.write_script(
            "bin/docker",
            r'''
if [ "$1" = info ]; then
  case "$3" in
    '{{.OperatingSystem}}') printf '%s\n' "${DOCKER_OS-Fixture Linux}" ;;
    '{{.Name}}') printf '%s\n' "${DOCKER_NAME-fixture-host}" ;;
    '{{.DockerRootDir}}') printf '%s\n' "$DOCKER_ROOT" ;;
    *) exit 9 ;;
  esac
  exit 0
fi
project=${COMPOSE_PROJECT_NAME:-}
if [ "$1" = compose ]; then
  for arg do
    if [ "${previous:-}" = -p ]; then project=$arg; fi
    previous=$arg
  done
fi
printf '%s|%s\n' "$project" "$*" >> "$CALLS"
case " $* " in
  *" config --environment "*) echo 'ZHIDECK_DOMAIN=localhost' ;;
  *" up "*) exit "${UP_STATUS:-0}" ;;
  *" down "*) exit "${DOWN_STATUS:-0}" ;;
esac
''',
        )
        self.write_script("bin/uname", "printf 'Linux\n'\n")
        self.write_script("bin/hostname", "printf 'fixture-host\n'\n")
        self.write_script("bin/curl", "exit 0\n")
        for relative in ("scripts/test-stack-lib.sh", PRODUCTION, T184):
            destination = self.root / relative
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(REPO / relative, destination)
        self.write_script("scripts/test-postgres.sh", 'exit "${CHECK_STATUS:-0}"\n')
        (self.root / ".env.prod").write_text("ZHIDECK_DOMAIN=localhost\n")

    def write_script(self, relative, body):
        target = self.root / relative
        target.write_text(f"#!/bin/sh\n{body}")
        target.chmod(0o700)

    def guard(self, **env):
        return subprocess.run(
            ["sh", "-ec", '. ./scripts/test-stack-lib.sh; require_test_stack_space "$HOME" "$TMPDIR"'],
            cwd=self.root, env=self.env | env, capture_output=True, text=True, timeout=10,
        )

    def run_entry(self, entry, **env):
        self.calls.write_text("")
        result = subprocess.run(
            [self.root / entry], cwd=self.root, env=self.env | env,
            capture_output=True, text=True, timeout=10,
        )
        return result, self.calls.read_text().splitlines()

    def test_exactly_15_gib_is_allowed(self):
        self.assertEqual(self.guard(AVAILABLE=str(MIN_KIB)).returncode, 0)

    def test_above_15_gib_is_allowed(self):
        self.assertEqual(self.guard(AVAILABLE=str(MIN_KIB + 1)).returncode, 0)

    def test_one_kib_below_15_gib_is_rejected(self):
        result = self.guard(AVAILABLE=str(MIN_KIB - 1))
        self.assertEqual(result.returncode, 1)
        self.assertIn(f"{MIN_KIB - 1} KiB", result.stderr)
        self.assertIn("15 GiB", result.stderr)

    def test_low_space_on_second_filesystem_is_rejected(self):
        result = self.guard(LOW_PATH=str(self.temporary_path))
        self.assertEqual(result.returncode, 1)
        self.assertIn(str(self.temporary_path), result.stderr)

    def test_df_error_is_rejected(self):
        result = self.guard(DF_RESULT="error")
        self.assertEqual(result.returncode, 1)
        self.assertIn("df", result.stderr)

    def test_malformed_df_result_is_rejected(self):
        result = self.guard(DF_RESULT="malformed")
        self.assertEqual(result.returncode, 1)
        self.assertIn("df", result.stderr)

    def test_both_entry_points_reject_before_any_compose_command(self):
        for entry in (PRODUCTION, T184):
            with self.subTest(entry=entry):
                result, calls = self.run_entry(entry, AVAILABLE="1")
                self.assertEqual(result.returncode, 1)
                self.assertIn("15 GiB", result.stderr)
                self.assertEqual(calls, [])
                self.assertEqual(list(self.temporary_path.iterdir()), [])

    def test_both_entry_points_require_measurable_local_docker_storage(self):
        checks = (
            ({"DOCKER_ROOT": str(self.root / "missing")}, "Docker 数据目录"),
            ({"DOCKER_ROOT": ""}, "Docker 数据目录"),
            ({"DOCKER_OS": "Docker Desktop"}, "Docker 数据目录"),
            ({"DOCKER_NAME": "vm-host"}, "Docker 数据目录"),
            ({"DOCKER_HOST": "ssh://remote.invalid"}, "Docker 数据目录"),
            ({"LOW_PATH": self.env["DOCKER_ROOT"]}, "15 GiB"),
        )
        for entry in (PRODUCTION, T184):
            for env, message in checks:
                with self.subTest(entry=entry, env=env):
                    result, calls = self.run_entry(entry, **env)
                    self.assertEqual(result.returncode, 1, result.stderr)
                    self.assertIn(message, result.stderr)
                    self.assertEqual(calls, [])
                    self.assertEqual(list(self.temporary_path.iterdir()), [])

    def assert_cleaned(self, calls):
        [up] = [call for call in calls if " up " in call]
        [down] = [call for call in calls if " down " in call]
        project = up.split("|", 1)[0]
        self.assertTrue(project.startswith(f"zhideck-{date.today()}-"))
        self.assertTrue(down.startswith(project + "|"))
        self.assertIn(" down --volumes", down)
        self.assertEqual(list(self.temporary_path.iterdir()), [])
        return project

    def test_production_smoke_cleans_its_own_project_and_images(self):
        result, calls = self.run_entry(PRODUCTION)
        self.assertEqual(result.returncode, 0, result.stderr)
        project = self.assert_cleaned(calls)
        self.assertTrue(any(" down --volumes --rmi local" in call for call in calls))
        self.assertTrue(any(call.endswith(f"|image rm {project}-web") for call in calls))

    def test_failed_production_up_still_cleans_its_project(self):
        result, calls = self.run_entry(PRODUCTION, UP_STATUS="7")
        self.assertEqual(result.returncode, 7, result.stderr)
        self.assert_cleaned(calls)

    def test_failed_postgres_gate_still_cleans_its_project(self):
        result, calls = self.run_entry(T184, CHECK_STATUS="8")
        self.assertEqual(result.returncode, 8, result.stderr)
        self.assert_cleaned(calls)

    def test_failed_compose_down_returns_failure_and_releases_temp_dir(self):
        result, calls = self.run_entry(T184, DOWN_STATUS="9")
        self.assertEqual(result.returncode, 1)
        self.assert_cleaned(calls)


if __name__ == "__main__":
    unittest.main()

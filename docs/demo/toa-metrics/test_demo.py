"""Exercise the demo entry point without sending requests or modifying Docker resources."""

from datetime import date
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import unittest


DEMO = Path(__file__).resolve().with_name("demo.sh")
REPO = DEMO.parents[3]
PROJECT = "zhideck-toa-metrics-demo"
RUN = "a" * 32
DAEMON = "test-t205-144"
VOLUME = f"{PROJECT}_{RUN}_postgres_data"

FAKE_COMMAND = r"""
import json
import os
from pathlib import Path
import socket
import sys

name = Path(sys.argv[0]).name
args = sys.argv[1:]
root = Path(__file__).parent
fixture = json.loads((root / "fixture").read_text())
with (root / "calls").open("a") as calls:
    calls.write(json.dumps([name, *args]) + "\n")

if name == "docker":
    if args == ["context", "show"]:
        print(fixture["active_context"])
        sys.exit()
    if args[:2] == ["context", "inspect"]:
        print(fixture["context"])
        sys.exit()
    assert args[:2] == ["--host", fixture["socket"]], args
    args = args[2:]
    if args[0] == "info":
        print({
            "{{.ID}}": "test-t205-144",
            "{{.OperatingSystem}}": fixture.get("docker_os", "Fixture Linux"),
            "{{.Name}}": socket.gethostname(),
            "{{.DockerRootDir}}": fixture["docker_root"],
        }[args[-1]])
    elif args[:2] == ["ps", "-aq"]:
        print(fixture.get("containers", ""))
    elif args[:2] == ["container", "inspect"]:
        print(fixture.get("owner", "foreign"))
    elif args[:2] == ["network", "ls"]:
        print(fixture.get("networks", ""))
    elif args[:2] == ["network", "inspect"]:
        print(fixture.get("owner", "foreign"))
    elif args[:2] == ["volume", "ls"]:
        print(fixture["volumes"])
    elif args[:2] == ["volume", "inspect"]:
        print(fixture["volume_labels"])
    elif args[:2] == ["volume", "rm"]:
        pass
    elif args[:2] == ["image", "inspect"]:
        sys.exit(args[-1] in (root / "removed_images").read_text().splitlines())
    elif args[:2] == ["image", "rm"]:
        with (root / "removed_images").open("a") as images:
            images.write(args[-1] + "\n")
    elif args[0] == "compose":
        project = args[args.index("-p") + 1]
        run = os.environ["TOA_DEMO_RUN_ID"]
        assert project in ("zhideck-toa-metrics-demo", f"zhideck-toa-metrics-smoke-{run}"), args
        if "config" in args:
            print(os.environ["TOA_DEMO_API_IMAGE"])
            print(os.environ["TOA_DEMO_WORKER_IMAGE"])
            print(f"{project}-web:{run}")
            print(f"{project}-toa:{run}")
        elif "up" in args:
            (root / "nonce").write_text(os.environ["TOA_DEMO_TARGET"])
            if fixture.get("interrupt_up"):
                import signal
                os.kill(os.getppid(), signal.SIGTERM)
            sys.exit(fixture.get("up_status", 0))
        elif "port" in args:
            print(fixture["web_binding"] if args[-2] == "web" else fixture["toa_binding"])
        else:
            assert "down" in args or "logs" in args, args
    else:
        raise AssertionError(args)
elif name == "curl":
    url = args[-1]
    if url == "http://localhost:5173/":
        print("200")
    else:
        assert "--noproxy" in args and "-q" in args, args
        nonce = (root / "nonce").read_text()
        status = fixture.get("http_status", {}).get(url, 200)
        print(f"HTTP/1.1 {status}")
        if url != fixture.get("wrong_target"):
            print(f"X-ZhiDeck-Demo-Target: {nonce}")
        print(f"\n{status}")
elif name == "df":
    path = args[-1]
    available = 1 if path == fixture.get("low_path") else fixture.get("available", 18000000)
    print("Filesystem 1024-blocks Used Available Capacity Mounted on")
    print(f"/dev/test 20000000 1000 {available} 1% {path}")
elif name == "uname":
    print("Linux")
elif name == "git":
    if "archive" in args:
        import tarfile
        with tarfile.open(fileobj=sys.stdout.buffer, mode="w|"):
            pass
elif name == "npm":
    playwright = Path(args[args.index("--prefix") + 1]) / "node_modules/.bin/playwright"
    playwright.parent.mkdir(parents=True)
    playwright.write_text("#!/bin/sh\nexit 0\n")
    playwright.chmod(0o700)
elif name == "node" and args[1] == "smoke":
    output = Path(args[2])
    assert Path(os.environ["PLAYWRIGHT_BROWSERS_PATH"]) == output / "browsers"
    (output / "metrics.json").write_text("{}")
    (output / "metrics-disclosure.png").write_bytes(b"demo screenshot")

"""


class DemoIsolationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="t205-", dir="/tmp")
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name).resolve()
        self.socket = socket.socket(socket.AF_UNIX)
        self.addCleanup(self.socket.close)
        sock_path = self.root / "docker.sock"
        self.socket.bind(str(sock_path))
        bin_path = self.root / "bin"
        bin_path.mkdir()
        for name in ("docker", "curl", "node", "df", "git", "npm", "uname"):
            stub = bin_path / name
            stub.write_text(f"#!{sys.executable}\n{FAKE_COMMAND}")
            stub.chmod(0o700)
        (bin_path / "removed_images").touch()
        docker_root = self.root / "Docker data"
        docker_root.mkdir()
        self.output = self.root / "toa-demo-data"
        self.output.mkdir()
        password = "Demo-" + "f" * 32 + "!"
        (self.output / "state").write_text(
            f"{self.output}\n{REPO}\n{DAEMON}\n{RUN}\n15173\n{password}\n{password}\n"
        )
        for entry in (
            "tools/node_modules/playwright/package.json",
            "source/tests/fixtures/FX-METRIC-1.json",
        ):
            path = self.output / entry
            path.parent.mkdir(parents=True)
            path.touch()
        self.fixture = {
            "socket": f"unix://{sock_path}",
            "docker_root": str(docker_root),
            "volumes": VOLUME + f"\n{PROJECT}_{'b' * 32}_postgres_data\nbeework_postgres_data",
            "volume_labels": f"{RUN}:{PROJECT}:postgres_data",
            "web_binding": "127.0.0.1:15173",
            "toa_binding": "127.0.0.1:19180",
        }

    def run_demo(self, *args, **overrides):
        (self.root / "bin/fixture").write_text(json.dumps(self.fixture))
        calls_path = self.root / "bin/calls"
        calls_path.write_text("")
        env = {
            "HOME": str(self.root),
            "PATH": f"{self.root / 'bin'}:{os.environ['PATH']}",
            "DOCKER_HOST": self.fixture["socket"],
            "TMPDIR": str(self.root),
        } | overrides
        result = subprocess.run([DEMO, *args], env=env, capture_output=True, text=True, timeout=15)
        calls = [json.loads(line) for line in calls_path.read_text().splitlines()]
        return result, calls

    def assert_rejected(self, result, calls):
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertTrue(all("down" not in call and "rm" not in call for call in calls))
        self.assertTrue(all(call[0] != "node" for call in calls))

    def assert_smoke_cleaned(self, result, calls, status):
        self.assertEqual(result.returncode, status, result.stderr)
        output_line = next(line for line in result.stdout.splitlines() if "，演示目录 " in line)
        output = Path(output_line.split("，演示目录 ", 1)[1])
        self.assertTrue(output.name.startswith(f"{date.today()}-toa-demo."))
        self.assertFalse(output.exists())
        commands = [call for call in calls if "up" in call or "down" in call]
        self.assertEqual(len(commands), 2)
        self.assertIn("up", commands[0])
        project = commands[0][commands[0].index("-p") + 1]
        prefix = "zhideck-toa-metrics-smoke-"
        self.assertTrue(project.startswith(prefix))
        run = project[len(prefix):]
        self.assertRegex(run, "^[0-9a-f]{32}$")
        self.assertEqual(commands[1][commands[1].index("-p") + 1], project)
        self.assertEqual(commands[1][-2:], ["down", "--volumes"])
        self.assertEqual(
            {call[-1] for call in calls if call[3:5] == ["image", "rm"]},
            {f"{project}-{service}:{run}" for service in ("api", "worker", "web", "toa")},
        )

    def test_low_space_blocks_smoke_before_work_or_compose(self):
        self.fixture["available"] = 15 * 1024 * 1024 - 1
        result, calls = self.run_demo("smoke")
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn("15 GiB", result.stderr)
        self.assertFalse(any("compose" in call or call[0] in ("git", "npm") for call in calls))
        self.assertEqual(list(self.root.glob("*-toa-demo.*")), [])

    def test_low_space_blocks_reset_before_down_or_volume_removal(self):
        self.fixture["available"] = 1
        result, calls = self.run_demo("reset", self.output)
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertFalse(any("compose" in call or "rm" in call for call in calls))

    def test_unknown_docker_storage_blocks_smoke_but_not_down(self):
        self.fixture["docker_root"] = str(self.root / "missing")
        result, calls = self.run_demo("smoke")
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn("Docker 数据目录", result.stderr)
        self.assertFalse(any("compose" in call or call[0] in ("git", "npm") for call in calls))
        result, calls = self.run_demo("down", self.output)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(any("down" in call for call in calls))

    def test_low_docker_storage_blocks_smoke_even_when_host_has_space(self):
        self.fixture["low_path"] = self.fixture["docker_root"]
        result, calls = self.run_demo("smoke")
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn(self.fixture["docker_root"], result.stderr)
        self.assertFalse(any("compose" in call for call in calls))

    def test_smoke_keeps_images_for_reset_of_closed_demo(self):
        for per_run in (False, True):
            with self.subTest(per_run=per_run):
                if per_run:
                    with (self.output / "state").open("a") as state:
                        state.write("per-run\n")
                result, calls = self.run_demo("down", self.output)
                self.assertEqual(result.returncode, 0, result.stderr)
                result, calls = self.run_demo("smoke")
                self.assert_smoke_cleaned(result, calls, 0)
                result, calls = self.run_demo("reset", self.output)
                self.assertEqual(result.returncode, 0, result.stderr)
                suffix = f":{RUN}" if per_run else ""
                self.assertEqual(
                    {call[-1] for call in calls if call[3:5] == ["image", "inspect"]},
                    {f"{PROJECT}-api{suffix}", f"{PROJECT}-worker{suffix}",
                     f"{PROJECT}-web:{RUN}", f"{PROJECT}-toa:{RUN}"},
                )

    def test_successful_smoke_cleans_run_and_exports_only_requested_evidence(self):
        self.fixture["available"] = 15 * 1024 * 1024
        result, calls = self.run_demo("smoke", TOA_DEMO_EVIDENCE_DIR=self.root)
        self.assert_smoke_cleaned(result, calls, 0)
        [evidence] = self.root.glob("*-toa-evidence.*")
        self.assertEqual(
            sorted(path.name for path in evidence.iterdir()), ["metrics-disclosure.png", "metrics.json"],
        )
        self.assertEqual((evidence / "metrics-disclosure.png").read_bytes(), b"demo screenshot")

    def test_failed_up_still_cleans_smoke(self):
        self.fixture["up_status"] = 7
        result, calls = self.run_demo("smoke")
        self.assert_smoke_cleaned(result, calls, 7)
        self.assertTrue(any("logs" in call for call in calls))

    def test_terminated_up_still_cleans_smoke(self):
        self.fixture["interrupt_up"] = True
        result, calls = self.run_demo("smoke")
        self.assert_smoke_cleaned(result, calls, 143)

    def test_remote_host_is_rejected_before_docker_or_http(self):
        result, calls = self.run_demo("seed", DOCKER_HOST="tcp://127.0.0.1:2375")
        self.assert_rejected(result, calls)
        self.assertEqual(calls, [])

    def test_remote_context_overrides_local_socket_and_is_rejected(self):
        self.fixture["context"] = "ssh://demo.invalid"
        result, calls = self.run_demo("smoke", DOCKER_CONTEXT="remote-demo")
        self.assert_rejected(result, calls)
        self.assertEqual(calls, [["docker", "context", "inspect", "--format",
                                  "{{.Endpoints.docker.Host}}", "remote-demo"]])

    def test_default_context_respects_remote_host(self):
        result, calls = self.run_demo(
            "seed", DOCKER_CONTEXT="default", DOCKER_HOST="tcp://127.0.0.1:2375"
        )
        self.assert_rejected(result, calls)
        self.assertEqual(calls, [])

    def test_saved_remote_context_is_rejected_without_environment_overrides(self):
        self.fixture.update(active_context="remote-demo", context="ssh://demo.invalid")
        result, calls = self.run_demo("seed", DOCKER_HOST="")
        self.assert_rejected(result, calls)
        self.assertEqual([call[1:3] for call in calls], [["context", "show"], ["context", "inspect"]])

    def test_renamed_directory_is_rejected(self):
        moved = self.output.rename(self.root / f"toa-demo-data-{'b' * 20}")
        result, calls = self.run_demo("reset", moved)
        self.assert_rejected(result, calls)

    def test_copied_state_is_rejected_for_down(self):
        copy = self.root / f"toa-demo-data-{'b' * 20}"
        copy.mkdir()
        (copy / "state").write_bytes((self.output / "state").read_bytes())
        result, calls = self.run_demo("down", copy)
        self.assert_rejected(result, calls)

    def test_stale_state_without_owned_volumes_is_rejected(self):
        self.fixture["volumes"] = "beework_postgres_data"
        result, calls = self.run_demo("reset", self.output)
        self.assert_rejected(result, calls)

    def test_state_from_another_daemon_is_rejected(self):
        state = self.output / "state"
        state.write_text(state.read_text().replace(DAEMON, "foreign-daemon"))
        result, calls = self.run_demo("reset", self.output)
        self.assert_rejected(result, calls)

    def test_foreign_volume_with_expected_name_is_rejected(self):
        self.fixture["volume_labels"] = f"{RUN}:other-project:postgres_data"
        result, calls = self.run_demo("reset", self.output)
        self.assert_rejected(result, calls)

    def test_foreign_container_in_fixed_project_is_rejected(self):
        self.fixture["containers"] = "foreign-container"
        result, calls = self.run_demo("down", self.output)
        self.assert_rejected(result, calls)

    def test_foreign_network_in_fixed_project_is_rejected(self):
        self.fixture["networks"] = f"{PROJECT}_default"
        result, calls = self.run_demo("reset", self.output)
        self.assert_rejected(result, calls)

    def test_reset_removes_only_the_owned_allowlisted_volume(self):
        self.fixture["volumes"] += f"\n{PROJECT}_{RUN}_extra"
        result, calls = self.run_demo("reset", self.output, COMPOSE_PROJECT_NAME="beework")
        self.assertEqual(result.returncode, 0, result.stderr)
        deletes = [call for call in calls if "down" in call or "rm" in call]
        self.assertEqual(len(deletes), 2)
        self.assertNotIn("--volumes", deletes[0])
        self.assertEqual(deletes[1][-3:], ["volume", "rm", VOLUME])
        node = [call for call in calls if call[0] == "node"]
        self.assertEqual(len(node), 1)
        self.assertEqual(node[0][-2:], ["http://127.0.0.1:15173", "http://127.0.0.1:19180"])

    def test_down_preserves_owned_volumes(self):
        self.fixture["available"] = 1
        result, calls = self.run_demo("down", self.output)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(len([call for call in calls if "down" in call]), 1)
        self.assertTrue(all("--volumes" not in call and "rm" not in call for call in calls))

    def test_unexpected_web_binding_blocks_business_client(self):
        self.fixture["web_binding"] = "127.0.0.1:15175"
        result, calls = self.run_demo("reset", self.output)
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertTrue(all(call[0] != "node" for call in calls))

    def test_non_loopback_toa_binding_blocks_business_client(self):
        self.fixture["toa_binding"] = "0.0.0.0:19180"
        result, calls = self.run_demo("reset", self.output)
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertTrue(all(call[0] != "node" for call in calls))

    def test_missing_web_nonce_blocks_business_client(self):
        self.fixture["wrong_target"] = "http://127.0.0.1:15173/"
        result, calls = self.run_demo("reset", self.output)
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertTrue(all(call[0] != "node" for call in calls))

    def test_missing_toa_nonce_blocks_business_client(self):
        self.fixture["wrong_target"] = "http://127.0.0.1:19180/readyz"
        result, calls = self.run_demo("reset", self.output)
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertTrue(all(call[0] != "node" for call in calls))

    def test_target_redirect_is_rejected_even_with_correct_nonce(self):
        self.fixture["http_status"] = {"http://127.0.0.1:15173/": 302}
        result, calls = self.run_demo("reset", self.output)
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertIn("演示地址归属校验失败", result.stderr)
        self.assertTrue(all(call[0] != "node" for call in calls))


if __name__ == "__main__":
    unittest.main()

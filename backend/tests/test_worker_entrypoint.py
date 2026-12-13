import runpy
import unittest
from unittest.mock import patch


class WorkerEntrypointTests(unittest.TestCase):
    def test_running_worker_package_starts_the_runner_once(self) -> None:
        with patch("zhideck.worker.runner.main", autospec=True) as main:
            runpy.run_module("zhideck.worker", run_name="__main__")

        main.assert_called_once_with()

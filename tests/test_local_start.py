import subprocess
import sys
import unittest
from unittest.mock import patch

import start_local


class LocalRuntimeTests(unittest.TestCase):
    def test_checks_dependencies_with_same_interpreter(self):
        with patch('start_local.subprocess.run', return_value=subprocess.CompletedProcess([], 0)) as run:
            start_local.check_runtime()
        self.assertEqual(run.call_args.args[0][0], sys.executable)

    def test_missing_dependency_explains_exact_install_command(self):
        result = subprocess.CompletedProcess([], 1, stderr="No module named 'fastapi'")
        with patch('start_local.subprocess.run', return_value=result):
            with self.assertRaises(RuntimeError) as error:
                start_local.check_runtime()
        self.assertIn(sys.executable, str(error.exception))
        self.assertIn('-m pip install -r', str(error.exception))
        self.assertIn("No module named 'fastapi'", str(error.exception))

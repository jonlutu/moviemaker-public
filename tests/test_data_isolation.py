"""Regression tests for a past incident: a unit-test run wrote into the REAL data folder
(lib/engines/__init__.py imported config before tests/__init__.py could redirect it) and wiped
the Cast list. These tests prove that cannot happen again, whatever the import order."""
import tests                      # noqa: F401  FIRST: points the data folder at a throw-away place
import os
import subprocess
import sys
import tempfile
import unittest

import config
from lib import store

ROOT = config.ROOT
REAL = os.path.realpath(os.path.join(ROOT, "data"))


def run_python(code):
    """Run a snippet in a fresh interpreter started in the app folder. Returns (exit code, output)."""
    env = {k: v for k, v in os.environ.items() if k != "MOVIEMAKER_DATA"}       # like a plain shell
    r = subprocess.run([sys.executable, "-c", code], cwd=ROOT, env=env, capture_output=True, text=True, timeout=60)
    return r.returncode, (r.stdout + r.stderr).strip()


class DataIsolation(unittest.TestCase):
    def test_this_run_uses_the_throw_away_folder(self):
        tests.assert_safe()
        here = os.path.realpath(config.DATA)
        self.assertNotEqual(here, REAL)
        self.assertTrue(here.startswith(os.path.realpath(tempfile.gettempdir()) + os.sep))
        self.assertTrue(store.data_path("cast.json").startswith(here + os.sep))

    def test_no_package_init_imports_config(self):
        """Test discovery imports every package __init__ (alphabetically, so before 'tests')."""
        code = ("import os, sys, importlib\n"
                "for folder, _dirs, files in os.walk('lib'):\n"
                "    if '__init__.py' in files:\n"
                "        importlib.import_module(folder.replace(os.sep, '.'))\n"
                "print('config' in sys.modules)")
        rc, out = run_python(code)
        self.assertEqual((rc, out), (0, "False"), out)

    def test_tests_package_redirects_even_when_config_was_imported_first(self):
        code = ("import os, config\n"
                "real = os.path.realpath(config.DATA)\n"
                "import tests\n"
                "from lib import store\n"
                "now = os.path.realpath(store.data_path())\n"
                "print(real == os.path.realpath(os.path.join(config.ROOT, 'data')), now != real, now == os.path.realpath(tests.TEST_DATA))")
        rc, out = run_python(code)
        self.assertEqual((rc, out), (0, "True True True"), out)

    def test_tripwire_blocks_the_real_folder_while_unittest_is_loaded(self):
        """The worst case: the redirect never happened at all. store.data_path must refuse."""
        code = ("import unittest, config\n"
                "from lib import store, cast\n"
                "for name, call in (('data_path', lambda: store.data_path('cast.json')),\n"
                "                   ('write', lambda: store.write_json(store.data_path('cast.json'), [])),\n"
                "                   ('cast', lambda: cast.load())):\n"
                "    try:\n"
                "        call(); print(name, 'NOT BLOCKED')\n"
                "    except RuntimeError as e:\n"
                "        print(name, 'blocked')")
        rc, out = run_python(code)
        self.assertEqual(rc, 0, out)
        self.assertEqual(out.splitlines(), ["data_path blocked", "write blocked", "cast blocked"])

    def test_phase3_modules_are_behind_the_same_tripwire(self):
        """Timeline, exports and music reach the disk only through store, so the tripwire covers them too."""
        code = ("import unittest, config\n"
                "from lib import timeline, timeline_ops, exports, movie_render, package\n"
                "pid = 'abcdef1234'\n"
                "for name, call in (('load', lambda: timeline.load(pid)),\n"
                "                   ('op', lambda: timeline_ops.apply(pid, {'op': 'build'})),\n"
                "                   ('exports', lambda: exports.listing(pid)),\n"
                "                   ('render', lambda: movie_render.start(pid, {'preset': 'draft'})),\n"
                "                   ('package', lambda: package.start(pid))):\n"
                "    try:\n"
                "        call(); print(name, 'NOT BLOCKED')\n"
                "    except RuntimeError as e:\n"
                "        print(name, 'blocked')")
        rc, out = run_python(code)
        self.assertEqual(rc, 0, out)
        self.assertEqual(out.splitlines(), ["load blocked", "op blocked", "exports blocked", "render blocked", "package blocked"])

    def test_tests_never_write_into_studio_or_read_the_telegram_token(self):
        self.assertTrue(config.STUDIO_VIDEO_DIR.startswith(tests.TEST_DATA + os.sep))
        self.assertTrue(config.STUDIO_MUSIC_ROOT.startswith(tests.TEST_DATA + os.sep))
        self.assertTrue(config.TELEGRAM_SHARE["token_file"].startswith(tests.TEST_DATA + os.sep))
        self.assertNotIn("telegram.org", config.TELEGRAM_SHARE["api"])

    def test_every_test_file_imports_the_tests_package_first(self):
        folder = os.path.dirname(os.path.abspath(__file__))
        for name in sorted(os.listdir(folder)):
            if not (name.startswith("test_") and name.endswith(".py")):
                continue
            with open(os.path.join(folder, name), encoding="utf-8") as f:
                imports = [line.split("#")[0].strip() for line in f if line.startswith(("import ", "from "))]
            self.assertEqual(imports[0], "import tests", "%s must start with 'import tests'" % name)

    def test_the_service_itself_is_not_blocked(self):
        """Without the test runner loaded, the real folder works as always (read-only check)."""
        rc, out = run_python("import config\nfrom lib import store\nprint(store.data_path() == store.REAL_DATA)")
        self.assertEqual((rc, out), (0, "True"), out)

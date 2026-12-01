"""Tests run against a throw-away data folder, never the real data/.

    cd ~/ai/moviemaker && python3 -m unittest -v

The data folder is forced here in TWO ways: the environment variable (for a config that is not
imported yet) and config.DATA itself (in case something imported config first - test discovery
imports package __init__ files in alphabetical order, so "lib" comes before "tests").
Every test module starts with `import tests` being loaded, and tests/test_store_safety.py checks
that the data folder really is the throw-away one before anything else writes.
"""
import atexit
import os
import shutil
import sys
import tempfile

TEST_DATA = tempfile.mkdtemp(prefix="moviemaker_test_")
os.environ["MOVIEMAKER_DATA"] = TEST_DATA
atexit.register(shutil.rmtree, TEST_DATA, True)

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import config                                                # noqa: E402

config.DATA = TEST_DATA
# Phase 3 writes to two places outside data/ and reads one secret: point all three at the throw-away folder too.
config.STUDIO_VIDEO_DIR = os.path.join(TEST_DATA, "studio_out", "video")       # "Add to Studio library"
config.STUDIO_MUSIC_ROOT = os.path.join(TEST_DATA, "studio_out")               # Studio's music library
config.TELEGRAM_SHARE = dict(config.TELEGRAM_SHARE, token_file=os.path.join(TEST_DATA, "no-such-token"),
                             api="http://127.0.0.1:9")                        # nothing listens there
REAL_DATA = os.path.join(config.ROOT, "data")


def assert_safe():
    """Stop at once if the tests would write into the real data folder."""
    here = os.path.realpath(config.DATA)
    if here == os.path.realpath(REAL_DATA) or not here.startswith(os.path.realpath(tempfile.gettempdir()) + os.sep):
        raise RuntimeError("tests must never run against the real data folder (%s)" % here)


assert_safe()

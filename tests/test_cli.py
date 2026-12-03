import os
import subprocess
import sys
import time
import urllib.request

from tests.e2e.conftest import free_port


def test_version():
    out = subprocess.run([sys.executable, "-m", "lexicon_companion", "--version"], capture_output=True, text=True)
    assert out.stdout.strip() == "lexicon-companion 0.1.10.1"


# Bug (fresh-clone check): with output redirected to a log, the startup lines (where
# the data lives, the phone address) were buffered and never appeared while running.
def test_startup_lines_appear_immediately_in_a_log(tmp_path):
    port = free_port()
    log = open(tmp_path / "run.log", "w")
    env = {**os.environ, "PYTHONUNBUFFERED": ""}
    env.pop("PYTHONUNBUFFERED")
    proc = subprocess.Popen([sys.executable, "-m", "lexicon_companion", "--port", str(port), "--data-dir", str(tmp_path / "d"),
                             "--dictionary", "off"], stdout=log, stderr=subprocess.STDOUT, env=env)
    try:
        for _ in range(100):
            try:
                urllib.request.urlopen(f"http://127.0.0.1:{port}/api/ping", timeout=1)
                break
            except OSError:
                time.sleep(0.1)
        text = (tmp_path / "run.log").read_text()
        assert "lexicon-companion 0.1.10.1" in text and f"http://localhost:{port}" in text
        assert (tmp_path / "d" / "accounts.sqlite").exists()
    finally:
        proc.terminate()
        proc.wait(10)
        log.close()

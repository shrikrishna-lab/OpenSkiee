"""Regression checks for OpenSkiee Windows shortcuts and bundle startup."""

from pathlib import Path
import subprocess
import sys
import xml.etree.ElementTree as ET

import pytest

from freefall.instant import WINDOWS_PHRASES, match
from freefall.winapp.session_client import launch_app


@pytest.mark.parametrize(("phrase", "translation"), WINDOWS_PHRASES)
def test_every_shortcut_in_catalog_has_a_local_route(phrase, translation):
    command = match(phrase.lower(), platform="windows")
    assert command and command == match(translation, platform="windows")
    assert match(translation + " and send a message", platform="windows") is None


@pytest.mark.parametrize("name", ["cmd", "chrome --incognito", "../notepad", "calc.exe", "https://example.org"])
def test_launch_only_accepts_exact_names(monkeypatch, name):
    monkeypatch.setenv("SystemRoot", "C:/Windows")
    monkeypatch.setattr(subprocess, "Popen", lambda *a, **kw: pytest.fail("unexpected launch"))
    with pytest.raises(FileNotFoundError):
        launch_app(name)


def test_legacy_freefall_family_is_detection_only():
    package = ET.parse(Path(__file__).parents[1] / "clients/windows/packaging/Freefall.wxs").find("{*}Package")
    assert package.get("UpgradeCode") != "8CE23E8A-4ACA-422D-93C7-FC73103F1D20"
    assert package.find("{*}Upgrade/{*}UpgradeVersion").get("OnlyDetect") == "yes"


@pytest.mark.skipif(sys.platform != "win32", reason="Windows inherited pipe and native DLL initialization")
def test_shutdown_pipe_allows_native_imports_and_exits_on_eof(tmp_path):
    pytest.importorskip("numpy")
    ready = tmp_path / "ready"
    program = """
from freefall.cli import exit_with_app
from pathlib import Path
import time, sys
exit_with_app()
time.sleep(.3)
import numpy
from PIL import Image
Image.preinit()
Path(sys.argv[1]).touch()
time.sleep(40)
"""
    import time

    with subprocess.Popen([sys.executable, "-c", program, str(ready)], stdin=subprocess.PIPE) as child:
        try:
            deadline = time.monotonic() + 15
            while not ready.exists() and child.poll() is None and time.monotonic() < deadline:
                time.sleep(0.1)
            assert ready.exists() and child.poll() is None
            child.stdin.close()
            child.wait(timeout=4)
        finally:
            if child.poll() is None:
                child.terminate()

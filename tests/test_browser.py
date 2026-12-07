"""Host browser selection and WSL launcher failure handling."""

import base64
import subprocess
from types import SimpleNamespace

import pytest

from enersyslab import browser


def test_native_desktop_and_explicit_browser(tmp_path, monkeypatch):
    path = tmp_path / "plot.html"
    opened = []
    monkeypatch.setattr(
        browser.webbrowser, "open", lambda uri: opened.append(uri) or True
    )
    monkeypatch.setattr(browser, "_is_wsl", lambda: False)
    assert browser.open_html(path)
    monkeypatch.setattr(browser, "_is_wsl", lambda: True)
    monkeypatch.setenv("BROWSER", "custom-browser")
    assert browser.open_html(path)
    assert opened == [path.as_uri(), path.as_uri()]


def test_wsl_windows_path_is_quoted_without_shell(tmp_path, monkeypatch):
    monkeypatch.delenv("BROWSER", raising=False)
    monkeypatch.setattr(browser, "_is_wsl", lambda: True)
    monkeypatch.setattr(
        browser.shutil,
        "which",
        lambda name: None if name == "wslview" else name,
    )
    calls = []
    windows_path = r"\\wsl.localhost\Ubuntu\home\a b's & $(test)\plot.html"

    def run(command, **options):
        calls.append((command, options))
        return SimpleNamespace(returncode=0, stdout=windows_path + "\n")

    monkeypatch.setattr(browser.subprocess, "run", run)
    assert browser.open_html(tmp_path / "plot.html")
    assert calls[0][0] == ["wslpath", "-w", str(tmp_path / "plot.html")]
    command, options = calls[1]
    script = base64.b64decode(command[-1]).decode("utf-16-le")
    assert (
        script
        == "Start-Process -FilePath '"
        + windows_path.replace("'", "''")
        + "' -ErrorAction Stop"
    )
    assert command[:-1] == [
        "powershell.exe",
        "-NoProfile",
        "-NonInteractive",
        "-EncodedCommand",
    ]
    assert options["capture_output"] is True
    assert not options.get("shell")


@pytest.mark.parametrize(
    "failure", [None, OSError(), subprocess.TimeoutExpired("wslview", 15)]
)
def test_wslview_and_failed_launcher(tmp_path, monkeypatch, failure):
    monkeypatch.delenv("BROWSER", raising=False)
    monkeypatch.setattr(browser, "_is_wsl", lambda: True)
    monkeypatch.setattr(browser.shutil, "which", lambda name: name)
    calls = []

    def run(command, **options):
        calls.append(command)
        if failure:
            raise failure
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr(browser.subprocess, "run", run)
    assert browser.open_html(tmp_path / "plot.html") == (failure is None)
    assert calls == [["wslview", str(tmp_path / "plot.html")]]


def test_missing_wsl_tools_do_not_try_linux_browsers(tmp_path, monkeypatch):
    monkeypatch.delenv("BROWSER", raising=False)
    monkeypatch.setattr(browser, "_is_wsl", lambda: True)
    monkeypatch.setattr(browser.shutil, "which", lambda name: None)
    monkeypatch.setattr(
        browser.webbrowser, "open", lambda uri: pytest.fail(uri)
    )
    assert not browser.open_html(tmp_path / "plot.html")

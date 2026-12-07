"""Open local reports using the host desktop, including Windows from WSL."""

import base64
import os
import platform
import shutil
import subprocess
import webbrowser
from pathlib import Path


def _is_wsl():
    return platform.system() == "Linux" and "microsoft" in (
        platform.release().lower()
    )


def open_html(path):
    """Return whether the desktop accepted the open request.

    WSL's Linux MIME handlers often point at missing Linux browsers. Prefer
    Windows file associations there, unless BROWSER explicitly overrides them.
    Capture launcher errors so one failed request does not flood the terminal.
    """
    path = Path(path).resolve()
    try:
        if not _is_wsl() or os.environ.get("BROWSER"):
            return webbrowser.open(path.as_uri())
        if launcher := shutil.which("wslview"):
            command = [launcher, str(path)]
        else:
            converter = shutil.which("wslpath")
            powershell = shutil.which("powershell.exe")
            if not converter or not powershell:
                return False
            converted = subprocess.run(
                [converter, "-w", str(path)],
                capture_output=True,
                text=True,
                check=True,
                timeout=15,
            ).stdout.strip()
            if not converted:
                return False
            # A PowerShell single-quoted literal safely handles spaces, quotes
            # and shell metacharacters, including in WSL UNC paths.
            script = (
                "Start-Process -FilePath '"
                + converted.replace("'", "''")
                + "' -ErrorAction Stop"
            )
            encoded = base64.b64encode(script.encode("utf-16-le")).decode()
            command = [
                powershell,
                "-NoProfile",
                "-NonInteractive",
                "-EncodedCommand",
                encoded,
            ]
        result = subprocess.run(
            command,
            capture_output=True,
            check=False,
            timeout=15,
        )
        return result.returncode == 0
    except (OSError, subprocess.SubprocessError, webbrowser.Error):
        return False

"""Entry point for Roblox Multi-Account Manager (supports both source & PyInstaller .exe)."""

from __future__ import annotations

import ctypes
import sys
from pathlib import Path


def _init_windows_shell() -> None:
    if sys.platform == "win32":
        try:
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(
                "RobloxMultiAccountManager.Neon.1"
            )
        except Exception:
            pass
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except Exception:
            try:
                ctypes.windll.user32.SetProcessDPIAware()
            except Exception:
                pass


def _resolve_dirs() -> tuple[Path, Path]:
    """Returns (writable_app_dir, bundled_resource_dir)."""
    if getattr(sys, "frozen", False):
        app_dir = Path(sys.executable).resolve().parent
        resource_dir = Path(getattr(sys, "_MEIPASS", app_dir))
    else:
        app_dir = Path(__file__).resolve().parent
        resource_dir = app_dir
    return app_dir, resource_dir


def main() -> None:
    _init_windows_shell()
    app_dir, resource_dir = _resolve_dirs()
    from ui.app import RobloxManagerApp

    app = RobloxManagerApp(app_dir, resource_dir=resource_dir)
    app.mainloop()


if __name__ == "__main__":
    main()

"""Disk cleaner and NTFS Junction redirector to move Roblox cache/logs off Drive C: to Drive D:."""

from __future__ import annotations

import os
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path


@dataclass
class FolderStat:
    label: str
    path: Path
    size_mb: float
    is_redirected: bool
    target_path: str = ""


def _get_dir_size_bytes(path: Path) -> int:
    total = 0
    if not path.exists():
        return 0
    for root, _dirs, files in os.walk(path):
        for fname in files:
            try:
                total += os.path.getsize(os.path.join(root, fname))
            except OSError:
                continue
    return total


def _is_junction_or_symlink(path: Path) -> bool:
    try:
        return path.is_symlink() or os.path.isjunction(path)  # Python 3.12+ has os.path.isjunction
    except Exception:
        return False


def _clear_directory_contents(directory: Path) -> tuple[int, int]:
    """Deletes files/subfolders inside directory safely. Returns (freed_bytes, skipped_count)."""
    if not directory.exists():
        return 0, 0
    freed = 0
    skipped = 0
    for item in list(directory.iterdir()):
        try:
            if item.is_file() or item.is_symlink():
                sz = item.stat().st_size if item.exists() else 0
                item.unlink()
                freed += sz
            elif item.is_dir():
                sz = _get_dir_size_bytes(item)
                shutil.rmtree(item)
                freed += sz
        except OSError:
            skipped += 1
    return freed, skipped


class RobloxStorageManager:
    """Manages cleaning Roblox logs/cache and redirecting them to the app's drive (D:)."""

    def __init__(self, app_base_dir: Path) -> None:
        self.app_base_dir = app_base_dir
        self.d_cache_root = app_base_dir / "roblox_data"
        self.d_temp_dir = self.d_cache_root / "Temp"
        self.d_logs_dir = self.d_cache_root / "logs"
        self.d_downloads_dir = self.d_cache_root / "Downloads"
        self.d_temp_roblox_dir = self.d_cache_root / "TempRoblox"

        local_app = Path(os.environ.get("LOCALAPPDATA", ""))
        self.c_roblox_root = local_app / "Roblox"
        self.c_logs_dir = self.c_roblox_root / "logs"
        self.c_downloads_dir = self.c_roblox_root / "Downloads"
        self.c_temp_roblox_dir = local_app / "Temp" / "Roblox"

    def ensure_d_temp_dir(self) -> Path:
        self.d_temp_dir.mkdir(parents=True, exist_ok=True)
        (self.d_temp_dir / "Roblox" / "http").mkdir(parents=True, exist_ok=True)
        return self.d_temp_dir

    def get_stats(self) -> list[FolderStat]:
        items = [
            ("Nhật ký Roblox (logs)", self.c_logs_dir),
            ("Cache tải game (Downloads)", self.c_downloads_dir),
            ("File tạm Roblox (Temp\\Roblox)", self.c_temp_roblox_dir),
            ("Thư mục tạm trên ổ D (Temp)", self.d_temp_dir),
        ]
        stats: list[FolderStat] = []
        for label, path in items:
            is_junc = _is_junction_or_symlink(path)
            target = ""
            if is_junc:
                try:
                    target = str(os.readlink(path))
                except OSError:
                    target = str(self.d_cache_root)
            size_mb = round(_get_dir_size_bytes(path) / (1024 * 1024), 2)
            stats.append(
                FolderStat(
                    label=label,
                    path=path,
                    size_mb=size_mb,
                    is_redirected=is_junc,
                    target_path=target,
                )
            )
        return stats

    def is_redirected_to_app_drive(self) -> bool:
        return _is_junction_or_symlink(self.c_downloads_dir) and _is_junction_or_symlink(self.c_logs_dir)

    def clean_logs_and_cache(self, include_downloads: bool = False) -> tuple[float, int]:
        """Cleans Roblox logs and temp cache. Returns (freed_mb, skipped_files)."""
        targets = [self.c_logs_dir, self.c_temp_roblox_dir, self.d_temp_dir]
        if include_downloads:
            targets.append(self.c_downloads_dir)

        total_freed = 0
        total_skipped = 0
        for folder in targets:
            freed, skipped = _clear_directory_contents(folder)
            total_freed += freed
            total_skipped += skipped
        return round(total_freed / (1024 * 1024), 2), total_skipped

    def redirect_to_app_drive(self) -> tuple[bool, str]:
        """Moves Roblox logs, Downloads, and Temp\\Roblox to app drive (D:) using NTFS Junctions."""
        pairs = [
            (self.c_logs_dir, self.d_logs_dir),
            (self.c_downloads_dir, self.d_downloads_dir),
            (self.c_temp_roblox_dir, self.d_temp_roblox_dir),
        ]

        moved_names: list[str] = []
        errors: list[str] = []

        for src, dst in pairs:
            dst.mkdir(parents=True, exist_ok=True)
            if _is_junction_or_symlink(src):
                moved_names.append(src.name)
                continue

            # Ensure parent exists on C:
            src.parent.mkdir(parents=True, exist_ok=True)

            # Move existing contents from C: to D: if source exists
            if src.exists():
                for item in list(src.iterdir()):
                    target_item = dst / item.name
                    try:
                        if target_item.exists():
                            if target_item.is_dir():
                                shutil.rmtree(target_item, ignore_errors=True)
                            else:
                                target_item.unlink(missing_ok=True)
                        shutil.move(str(item), str(target_item))
                    except OSError:
                        pass
                try:
                    shutil.rmtree(src)
                except OSError as exc:
                    errors.append(f"{src.name}: đang có file bị khóa ({exc.strerror or 'đang chạy Roblox'})")
                    continue

            # Create NTFS directory junction (does NOT require Administrator rights)
            proc = subprocess.run(
                ["cmd", "/c", "mklink", "/J", str(src), str(dst)],
                capture_output=True,
                text=True,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            if proc.returncode == 0:
                moved_names.append(src.name)
            else:
                errors.append(f"{src.name}: {proc.stderr.strip() or proc.stdout.strip()}")

        if errors:
            return (
                False,
                "Một số thư mục chưa chuyển được (hãy đóng hết Roblox rồi bấm thử lại): " + "; ".join(errors),
            )
        return (
            True,
            f"Đã chuyển thành công {', '.join(moved_names)} sang {self.d_cache_root}! Ổ C sẽ không còn bị phình cache Roblox nữa.",
        )

    def restore_to_c_drive(self) -> tuple[bool, str]:
        """Removes junctions and restores regular folders on Drive C:."""
        pairs = [
            (self.c_logs_dir, self.d_logs_dir),
            (self.c_downloads_dir, self.d_downloads_dir),
            (self.c_temp_roblox_dir, self.d_temp_roblox_dir),
        ]
        errors: list[str] = []
        for src, _dst in pairs:
            if _is_junction_or_symlink(src):
                proc = subprocess.run(
                    ["cmd", "/c", "rmdir", str(src)],
                    capture_output=True,
                    text=True,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )
                if proc.returncode != 0:
                    errors.append(f"{src.name}: {proc.stderr.strip()}")
                else:
                    src.mkdir(parents=True, exist_ok=True)

        if errors:
            return False, "Không thể khôi phục: " + "; ".join(errors)
        return True, "Đã khôi phục thư mục cache/log Roblox về lại ổ C mặc định."

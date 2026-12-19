"""Main CustomTkinter application window for Roblox Multi-Account Manager."""

from __future__ import annotations

import datetime
import math
import threading
import time
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox

import customtkinter as ctk
from PIL import Image, ImageDraw

from core.auto_healer import LaunchAutoHealer
from core.launcher import RobloxLauncher
from core.multi_instance import MultiInstanceManager, RobloxProcessInfo
from core.optimizer import PerformanceOptimizer
from core.roblox_api import RobloxAPI, RobloxAPIError, parse_game_input
from core.storage import Account, DataStore
from core.storage_cleaner import RobloxStorageManager
from ui.dialogs import (
    AccountInspectorDialog,
    AddCookieDialog,
    EditAccountDialog,
    QuickLoginDialog,
)
from ui.theme import COLORS, FONT_FAMILY, NEON_CYCLE_COLORS, neon_btn


def _format_uptime(seconds: float) -> str:
    secs = int(max(0, seconds))
    h, rem = divmod(secs, 3600)
    m, s = divmod(rem, 60)
    if h > 0:
        return f"{h}g {m:02d}p"
    if m > 0:
        return f"{m}p {s:02d}s"
    return f"{s}s"


def _make_placeholder_avatar(username: str, size: int = 40) -> ctk.CTkImage:
    """Creates a clean circular monogram avatar when Roblox headshot isn't cached yet."""
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    palette = [
        (59, 130, 246, 255),
        (16, 185, 129, 255),
        (139, 92, 246, 255),
        (245, 158, 11, 255),
        (236, 72, 153, 255),
    ]
    color = palette[sum(ord(c) for c in username) % len(palette)]
    draw.ellipse((0, 0, size - 1, size - 1), fill=color)
    return ctk.CTkImage(light_image=img, dark_image=img, size=(size, size))


class RobloxManagerApp(ctk.CTk):
    """Main desktop GUI for managing & running multiple Roblox accounts."""

    def __init__(self, base_dir: Path, resource_dir: Path | None = None) -> None:
        super().__init__()
        self.base_dir = base_dir
        self.resource_dir = resource_dir or base_dir
        self.store = DataStore(base_dir)
        self.api = RobloxAPI()
        self.multi_mgr = MultiInstanceManager()
        self.launcher = RobloxLauncher(self.api, self.multi_mgr)
        self.healer = LaunchAutoHealer(self.api, self.multi_mgr, self.launcher)
        self.storage_mgr = RobloxStorageManager(base_dir)
        self.optimizer = PerformanceOptimizer(self.multi_mgr)

        self._selected_ids: set[int] = set()
        self._checkbox_vars: dict[int, ctk.BooleanVar] = {}
        self._avatar_cache: dict[int, ctk.CTkImage] = {}
        self._app_logo_img: ctk.CTkImage | None = None
        self._neon_phase: float = 0.0
        self._batch_running = False
        self._polling_procs = False
        self._rendered_proc_pids: tuple[int, ...] = ()
        self._last_processes: list[RobloxProcessInfo] = []
        self._tracked_sessions: dict[int, dict] = {}  # user_id -> launch target & pid
        self._rejoining_ids: set[int] = set()

        ctk.set_appearance_mode("dark")
        ctk.set_default_color_theme("blue")

        self.title("Roblox Multi-Account Manager — Neon Edition")
        self.geometry("1180x770")
        self.minsize(980, 640)
        self.configure(fg_color=COLORS["bg_root"])
        self.protocol("WM_DELETE_WINDOW", self._on_close)

        self._apply_window_icon()
        self._build_layout()
        self._start_neon_animation()
        self._init_multi_instance()
        self._refresh_accounts_list()
        self._refresh_recent_games_menu()
        self._schedule_process_poll()
        self._schedule_auto_optimize()
        self._schedule_keep_alive_check()
        self._refresh_storage_stats_async()

        if self.store.settings.auto_clean_logs_on_start:
            threading.Thread(target=self._auto_clean_startup_worker, daemon=True).start()

        # Pre-fetch missing avatars in background
        threading.Thread(target=self._background_fetch_avatars, daemon=True).start()

    # ------------------------------------------------------------------ UI BUILD
    def _apply_window_icon(self) -> None:
        ico_path = self.resource_dir / "assets" / "app_icon.ico"
        if not ico_path.is_file():
            ico_path = self.base_dir / "assets" / "app_icon.ico"
        if ico_path.is_file():
            def _set_ico() -> None:
                if self.winfo_exists():
                    try:
                        self.iconbitmap(str(ico_path))
                    except Exception:
                        pass

            _set_ico()
            self.after(220, _set_ico)

    def _load_app_logo(self) -> ctk.CTkImage | None:
        if self._app_logo_img is not None:
            return self._app_logo_img
        png_path = self.resource_dir / "assets" / "app_logo.png"
        if not png_path.is_file():
            png_path = self.base_dir / "assets" / "app_logo.png"
        if png_path.is_file():
            try:
                pil_img = Image.open(png_path).convert("RGBA")
                self._app_logo_img = ctk.CTkImage(light_image=pil_img, dark_image=pil_img, size=(44, 44))
                return self._app_logo_img
            except Exception:
                return None
        return None

    def _build_layout(self) -> None:
        self._build_neon_top_strip()
        self._build_header()
        self._build_conflict_banner()
        self._build_game_target_bar()
        self._build_tabs()
        self._build_footer()

    def _build_neon_top_strip(self) -> None:
        self.neon_canvas = tk.Canvas(
            self,
            height=4,
            bg=COLORS["bg_root"],
            highlightthickness=0,
            bd=0,
        )
        self.neon_canvas.pack(fill="x", side="top")

    @staticmethod
    def _rgb_to_hex(r: int, g: int, b: int) -> str:
        return f"#{max(0, min(255, r)):02x}{max(0, min(255, g)):02x}{max(0, min(255, b)):02x}"

    def _sample_neon_color(self, t: float) -> str:
        """Smoothly interpolates cyber neon hues: Cyan -> Blue -> Purple -> Pink -> Emerald."""
        stops = [
            (0, 229, 255),    # Neon Cyan
            (181, 23, 255),   # Neon Purple
            (255, 42, 133),   # Neon Pink
            (0, 255, 157),    # Neon Emerald
        ]
        n = len(stops)
        pos = (t % 1.0) * n
        i0 = int(pos) % n
        i1 = (i0 + 1) % n
        frac = pos - int(pos)
        r = int(stops[i0][0] + (stops[i1][0] - stops[i0][0]) * frac)
        g = int(stops[i0][1] + (stops[i1][1] - stops[i0][1]) * frac)
        b = int(stops[i0][2] + (stops[i1][2] - stops[i0][2]) * frac)
        return self._rgb_to_hex(r, g, b)

    def _start_neon_animation(self) -> None:
        if not self.winfo_exists():
            return
        self._neon_phase = (self._neon_phase + 0.012) % 1.0
        try:
            w = max(200, self.neon_canvas.winfo_width())
            segments = 24
            seg_w = w / segments
            self.neon_canvas.delete("all")
            for i in range(segments):
                col = self._sample_neon_color(self._neon_phase + (i / segments) * 0.75)
                self.neon_canvas.create_rectangle(
                    i * seg_w,
                    0,
                    (i + 1) * seg_w + 1,
                    4,
                    fill=col,
                    outline="",
                )
        except Exception:
            pass
        self.after(180, self._start_neon_animation)

    def _build_header(self) -> None:
        header = ctk.CTkFrame(
            self,
            fg_color=COLORS["bg_surface"],
            corner_radius=0,
            height=72,
        )
        self.header_frame = header
        header.pack(fill="x", side="top")
        header.pack_propagate(False)

        left = ctk.CTkFrame(header, fg_color="transparent")
        left.pack(side="left", padx=18, pady=10)

        logo_img = self._load_app_logo()
        if logo_img is not None:
            logo_wrap = ctk.CTkFrame(
                left,
                fg_color=COLORS["bg_root"],
                border_color=COLORS["border_neon_cyan"],
                border_width=2,
                corner_radius=12,
                width=50,
                height=50,
            )
            logo_wrap.pack(side="left", padx=(0, 12))
            logo_wrap.pack_propagate(False)
            ctk.CTkLabel(logo_wrap, text="", image=logo_img).pack(expand=True)

        title_col = ctk.CTkFrame(left, fg_color="transparent")
        title_col.pack(side="left")

        ctk.CTkLabel(
            title_col,
            text="ROBLOX MULTI-ACCOUNT MANAGER",
            font=(FONT_FAMILY, 17, "bold"),
            text_color=COLORS["border_neon_cyan"],
        ).pack(anchor="w")

        self.proc_summary_label = ctk.CTkLabel(
            title_col,
            text="Roblox đang chạy: 0 cửa sổ  •  RAM: 0 MB",
            font=(FONT_FAMILY, 12),
            text_color=COLORS["text_secondary"],
        )
        self.proc_summary_label.pack(anchor="w")

        # Right side controls: Multi-Instance pill + Add Account buttons
        right = ctk.CTkFrame(header, fg_color="transparent")
        right.pack(side="right", padx=18, pady=10)

        self.multi_pill = ctk.CTkFrame(
            right,
            fg_color=COLORS["bg_card"],
            border_color=COLORS["border"],
            border_width=1,
            corner_radius=10,
        )
        self.multi_pill.pack(side="left", padx=(0, 12))

        self.multi_status_dot = ctk.CTkLabel(
            self.multi_pill,
            text="● Multi-Instance",
            font=(FONT_FAMILY, 12, "bold"),
            text_color=COLORS["text_secondary"],
        )
        self.multi_status_dot.pack(side="left", padx=(10, 8), pady=6)

        self.multi_switch_var = ctk.BooleanVar(value=self.store.settings.multi_instance_enabled)
        self.multi_switch = ctk.CTkSwitch(
            self.multi_pill,
            text="",
            width=42,
            variable=self.multi_switch_var,
            progress_color=COLORS["success"],
            command=self._toggle_multi_instance,
        )
        self.multi_switch.pack(side="left", padx=(0, 8), pady=6)

        ctk.CTkButton(
            right,
            text="+ Tab Roblox",
            width=96,
            height=32,
            font=(FONT_FAMILY, 12, "bold"),
            command=self._open_blank_roblox_tab,
            **neon_btn("green"),
        ).pack(side="left", padx=(0, 6))

        ctk.CTkButton(
            right,
            text="⚡ Mã 6 số",
            width=96,
            height=32,
            font=(FONT_FAMILY, 12, "bold"),
            command=self._open_quick_login_dialog,
            **neon_btn("purple"),
        ).pack(side="left", padx=(0, 6))

        ctk.CTkButton(
            right,
            text="+ Cookie",
            width=86,
            height=32,
            font=(FONT_FAMILY, 12, "bold"),
            command=self._open_add_cookie_dialog,
            **neon_btn("cyan"),
        ).pack(side="left", padx=(0, 6))

        self.anti_lag_btn = ctk.CTkButton(
            right,
            text="🚀 Giảm Lag: BẬT" if self.store.settings.continuous_anti_lag else "🚀 Giảm Lag: TẮT",
            width=126,
            height=32,
            font=(FONT_FAMILY, 12, "bold"),
            command=self._toggle_continuous_anti_lag,
            **neon_btn("green" if self.store.settings.continuous_anti_lag else "amber"),
        )
        self.anti_lag_btn.pack(side="left", padx=(0, 6))

        ctk.CTkButton(
            right,
            text="⊞ Chia lưới",
            width=96,
            height=32,
            font=(FONT_FAMILY, 12, "bold"),
            command=self._tile_windows,
            **neon_btn("ghost"),
        ).pack(side="left")

    def _build_conflict_banner(self) -> None:
        self.conflict_banner = ctk.CTkFrame(
            self,
            fg_color=COLORS["warning_bg"],
            border_color=COLORS["warning"],
            border_width=1,
            corner_radius=8,
        )
        # Hidden by default; packed only on mutex conflict
        inner = ctk.CTkFrame(self.conflict_banner, fg_color="transparent")
        inner.pack(fill="x", padx=14, pady=8)

        self.conflict_label = ctk.CTkLabel(
            inner,
            text=(
                "⚠ Phát hiện có cửa sổ Roblox đã chạy trước khi mở phần mềm này! "
                "Để mở được nhiều tài khoản cùng lúc, hãy đóng các cửa sổ Roblox cũ trước."
            ),
            font=(FONT_FAMILY, 12, "bold"),
            text_color="#FDE68A",
            anchor="w",
        )
        self.conflict_label.pack(side="left", fill="x", expand=True)

        ctk.CTkButton(
            inner,
            text="Đóng Roblox cũ & Bật lại Multi-Instance",
            height=30,
            fg_color=COLORS["warning"],
            hover_color=COLORS["warning_hover"],
            text_color="#111827",
            font=(FONT_FAMILY, 12, "bold"),
            command=self._fix_mutex_conflict,
        ).pack(side="right", padx=(10, 0))

    def _build_game_target_bar(self) -> None:
        bar = ctk.CTkFrame(
            self,
            fg_color=COLORS["bg_card"],
            border_color=COLORS["border_neon_cyan"],
            border_width=2,
            corner_radius=12,
        )
        self.game_bar_frame = bar
        bar.pack(fill="x", padx=16, pady=(12, 8))

        top_row = ctk.CTkFrame(bar, fg_color="transparent")
        top_row.pack(fill="x", padx=14, pady=(12, 6))

        ctk.CTkLabel(
            top_row,
            text="Place ID / Link Game / Link VIP:",
            font=(FONT_FAMILY, 12, "bold"),
            text_color=COLORS["text_primary"],
        ).pack(side="left", padx=(0, 8))

        self.place_entry = ctk.CTkEntry(
            top_row,
            placeholder_text="Dán Place ID (VD: 2753915549) hoặc link game / link VIP server...",
            width=360,
            height=34,
            fg_color=COLORS["bg_input"],
            border_color=COLORS["border"],
        )
        if self.store.settings.last_place_id:
            self.place_entry.insert(0, self.store.settings.last_place_id)
        self.place_entry.pack(side="left", fill="x", expand=True, padx=(0, 8))

        ctk.CTkButton(
            top_row,
            text="🔍 Kiểm tra",
            width=96,
            height=32,
            font=(FONT_FAMILY, 12, "bold"),
            command=self._lookup_game_info,
            **neon_btn("cyan"),
        ).pack(side="left", padx=(0, 10))

        ctk.CTkLabel(
            top_row,
            text="Job ID:",
            font=(FONT_FAMILY, 12, "bold"),
            text_color=COLORS["text_secondary"],
        ).pack(side="left", padx=(0, 6))

        self.job_entry = ctk.CTkEntry(
            top_row,
            placeholder_text="Tùy chọn (Server cụ thể)",
            width=190,
            height=34,
            fg_color=COLORS["bg_input"],
            border_color=COLORS["border"],
        )
        if self.store.settings.last_job_id:
            self.job_entry.insert(0, self.store.settings.last_job_id)
        self.job_entry.pack(side="left", padx=(0, 10))

        self.recent_game_menu = ctk.CTkOptionMenu(
            top_row,
            values=["Game gần đây..."],
            width=170,
            height=34,
            fg_color=COLORS["bg_input"],
            button_color=COLORS["neutral_btn"],
            button_hover_color=COLORS["neutral_btn_hover"],
            command=self._on_recent_game_selected,
        )
        self.recent_game_menu.pack(side="left")

        bottom_row = ctk.CTkFrame(bar, fg_color="transparent")
        bottom_row.pack(fill="x", padx=14, pady=(2, 12))

        self.game_info_label = ctk.CTkLabel(
            bottom_row,
            text="Mẹo: Nhập Place ID hoặc để trống nếu chỉ muốn mở trang chủ Roblox.",
            font=(FONT_FAMILY, 12),
            text_color=COLORS["text_secondary"],
            anchor="w",
        )
        self.game_info_label.pack(side="left", fill="x", expand=True)

        self.batch_home_btn = ctk.CTkButton(
            bottom_row,
            text="🏠 Mở Home",
            height=32,
            width=118,
            font=(FONT_FAMILY, 12, "bold"),
            command=lambda: self._launch_selected(home_only=True),
            **neon_btn("ghost"),
        )
        self.batch_home_btn.pack(side="right", padx=(6, 0))

        self.batch_play_btn = ctk.CTkButton(
            bottom_row,
            text="▶ MỞ GAME (ĐÃ CHỌN)",
            height=32,
            width=210,
            font=(FONT_FAMILY, 12, "bold"),
            command=lambda: self._launch_selected(home_only=False),
            **neon_btn("green"),
        )
        self.batch_play_btn.pack(side="right")

    def _build_tabs(self) -> None:
        self.tabview = ctk.CTkTabview(
            self,
            fg_color=COLORS["bg_surface"],
            border_color=COLORS["border_neon_purple"],
            border_width=2,
            segmented_button_fg_color=COLORS["bg_root"],
            segmented_button_selected_color="#0B2E4F",
            segmented_button_selected_hover_color="#0F4475",
            segmented_button_unselected_color=COLORS["bg_card"],
            segmented_button_unselected_hover_color=COLORS["bg_card_hover"],
            corner_radius=12,
        )
        self.tabview.pack(fill="both", expand=True, padx=16, pady=(4, 8))

        self.tab_accounts = self.tabview.add("👥 Tài khoản")
        self.tab_processes = self.tabview.add("🖥 Roblox đang chạy")
        self.tab_settings = self.tabview.add("⚙ Cài đặt & Bảo mật")
        self.tab_logs = self.tabview.add("📋 Nhật ký")

        self._build_accounts_tab()
        self._build_processes_tab()
        self._build_settings_tab()
        self._build_logs_tab()

    def _build_accounts_tab(self) -> None:
        toolbar = ctk.CTkFrame(self.tab_accounts, fg_color="transparent")
        toolbar.pack(fill="x", padx=8, pady=(6, 8))

        self.search_var = ctk.StringVar()
        self.search_var.trace_add("write", lambda *_: self._refresh_accounts_list())

        ctk.CTkEntry(
            toolbar,
            textvariable=self.search_var,
            placeholder_text="🔍 Tìm theo tên tài khoản, DisplayName hoặc ghi chú...",
            width=310,
            height=32,
            fg_color=COLORS["bg_input"],
            border_color=COLORS["border"],
        ).pack(side="left", padx=(0, 8))

        self.group_filter_var = ctk.StringVar(value="Tất cả nhóm")
        self.group_filter_menu = ctk.CTkOptionMenu(
            toolbar,
            variable=self.group_filter_var,
            values=["Tất cả nhóm"],
            width=155,
            height=32,
            fg_color=COLORS["bg_input"],
            button_color=COLORS["neutral_btn"],
            command=lambda _: self._refresh_accounts_list(),
        )
        self.group_filter_menu.pack(side="left", padx=(0, 8))

        ctk.CTkButton(
            toolbar,
            text="Chọn hết",
            width=82,
            height=30,
            font=(FONT_FAMILY, 11, "bold"),
            command=self._select_all_visible,
            **neon_btn("ghost"),
        ).pack(side="left", padx=(0, 5))

        ctk.CTkButton(
            toolbar,
            text="Bỏ chọn",
            width=74,
            height=30,
            font=(FONT_FAMILY, 11),
            command=self._deselect_all,
            **neon_btn("ghost"),
        ).pack(side="left", padx=(0, 5))

        self.check_all_btn = ctk.CTkButton(
            toolbar,
            text="↻ Kiểm tra Cookie",
            width=136,
            height=30,
            font=(FONT_FAMILY, 11, "bold"),
            command=self._check_all_cookies,
            **neon_btn("cyan"),
        )
        self.check_all_btn.pack(side="right")

        self.selected_count_label = ctk.CTkLabel(
            toolbar,
            text="Đã chọn: 0",
            font=(FONT_FAMILY, 12, "bold"),
            text_color=COLORS["text_secondary"],
        )
        self.selected_count_label.pack(side="right", padx=(0, 12))

        self.accounts_scroll = ctk.CTkScrollableFrame(
            self.tab_accounts,
            fg_color=COLORS["bg_root"],
            corner_radius=10,
        )
        self.accounts_scroll.pack(fill="both", expand=True, padx=8, pady=(0, 8))

    def _build_processes_tab(self) -> None:
        toolbar = ctk.CTkFrame(self.tab_processes, fg_color="transparent")
        toolbar.pack(fill="x", padx=8, pady=(6, 8))

        ctk.CTkLabel(
            toolbar,
            text="Cửa sổ Roblox đang chạy:",
            font=(FONT_FAMILY, 13, "bold"),
            text_color=COLORS["text_primary"],
        ).pack(side="left", padx=(0, 12))

        self.keep_alive_var = ctk.BooleanVar(value=self.store.settings.keep_alive_auto_rejoin)
        ctk.CTkSwitch(
            toolbar,
            text="🔄 Giữ Acc (Tự mở lại nếu tắt)",
            variable=self.keep_alive_var,
            progress_color=COLORS["border_neon_green"],
            font=(FONT_FAMILY, 11, "bold"),
            command=self._toggle_keep_alive,
        ).pack(side="left")

        ctk.CTkButton(
            toolbar,
            text="✕ Đóng hết",
            width=98,
            height=30,
            font=(FONT_FAMILY, 11, "bold"),
            command=self._kill_all_roblox,
            **neon_btn("danger"),
        ).pack(side="right", padx=(6, 0))

        ctk.CTkButton(
            toolbar,
            text="⊞ Chia lưới",
            width=94,
            height=30,
            font=(FONT_FAMILY, 11, "bold"),
            command=self._tile_windows,
            **neon_btn("cyan"),
        ).pack(side="right", padx=(6, 0))

        ctk.CTkButton(
            toolbar,
            text="📐 Thu nhỏ AFK",
            width=114,
            height=30,
            font=(FONT_FAMILY, 11, "bold"),
            command=self._shrink_afk_windows,
            **neon_btn("purple"),
        ).pack(side="right", padx=(6, 0))

        ctk.CTkButton(
            toolbar,
            text="⚡ Tối ưu RAM",
            width=110,
            height=30,
            font=(FONT_FAMILY, 11, "bold"),
            command=self._quick_boost_performance,
            **neon_btn("amber"),
        ).pack(side="right", padx=(6, 0))

        ctk.CTkButton(
            toolbar,
            text="↻",
            width=34,
            height=30,
            font=(FONT_FAMILY, 13, "bold"),
            command=self._refresh_processes_ui,
            **neon_btn("ghost"),
        ).pack(side="right")

        self.processes_scroll = ctk.CTkScrollableFrame(
            self.tab_processes,
            fg_color=COLORS["bg_root"],
            corner_radius=10,
        )
        self.processes_scroll.pack(fill="both", expand=True, padx=8, pady=(0, 8))

    def _build_settings_tab(self) -> None:
        scroll = ctk.CTkScrollableFrame(self.tab_settings, fg_color="transparent")
        scroll.pack(fill="both", expand=True, padx=10, pady=8)

        # Card -1: Anti-Lag & Multi-Account AFK Performance Optimizer
        card_perf = ctk.CTkFrame(
            scroll,
            fg_color=COLORS["bg_card"],
            border_color=COLORS["warning"],
            border_width=1,
            corner_radius=10,
        )
        card_perf.pack(fill="x", pady=(0, 12))

        ctk.CTkLabel(
            card_perf,
            text="🚀 Chế Độ Siêu Nhẹ & Giảm Lag (Treo Nhiều Tài Khoản)",
            font=(FONT_FAMILY, 15, "bold"),
            text_color=COLORS["text_primary"],
        ).pack(anchor="w", padx=16, pady=(14, 6))

        roblox_exe = self.launcher.find_roblox_executable(self.store.settings.custom_roblox_path)
        low_on, current_fps = self.optimizer.is_low_spec_enabled(roblox_exe)
        status_txt = (
            f"Trạng thái đồ họa Roblox: ● ĐANG BẬT CHẾ ĐỘ SIÊU NHẸ ({current_fps or self.store.settings.low_spec_fps} FPS)"
            if low_on
            else "Trạng thái đồ họa Roblox: ○ Mặc định (60 FPS, hiệu ứng đầy đủ — tốn nhiều CPU/GPU)"
        )
        self.low_spec_status_label = ctk.CTkLabel(
            card_perf,
            text=status_txt,
            font=(FONT_FAMILY, 12, "bold"),
            text_color=COLORS["success"] if low_on else COLORS["text_secondary"],
            anchor="w",
        )
        self.low_spec_status_label.pack(fill="x", padx=16, pady=(0, 8))

        fps_row = ctk.CTkFrame(card_perf, fg_color="transparent")
        fps_row.pack(fill="x", padx=16, pady=(0, 8))

        ctk.CTkLabel(
            fps_row,
            text="Giới hạn FPS khi treo nhiều acc (khuyên dùng 10–15 FPS để giảm ~75% tải GPU/CPU):",
            font=(FONT_FAMILY, 12),
            text_color=COLORS["text_primary"],
        ).pack(side="left", padx=(0, 10))

        self.fps_var = ctk.StringVar(value=str(self.store.settings.low_spec_fps))
        ctk.CTkOptionMenu(
            fps_row,
            variable=self.fps_var,
            values=["10", "15", "20", "30", "60"],
            width=85,
            fg_color=COLORS["bg_input"],
            button_color=COLORS["neutral_btn"],
            command=self._on_fps_selected,
        ).pack(side="left")

        perf_btns = ctk.CTkFrame(card_perf, fg_color="transparent")
        perf_btns.pack(fill="x", padx=16, pady=(0, 8))

        ctk.CTkButton(
            perf_btns,
            text="🚀 Bật Siêu Nhẹ",
            width=136,
            height=32,
            font=(FONT_FAMILY, 12, "bold"),
            command=self._enable_low_spec_graphics,
            **neon_btn("green"),
        ).pack(side="left", padx=(0, 6))

        ctk.CTkButton(
            perf_btns,
            text="↩ Đồ họa gốc",
            width=122,
            height=32,
            font=(FONT_FAMILY, 12),
            command=self._disable_low_spec_graphics,
            **neon_btn("ghost"),
        ).pack(side="left", padx=(0, 6))

        ctk.CTkButton(
            perf_btns,
            text="⚡ Dọn RAM & Thu nhỏ AFK",
            width=185,
            height=32,
            font=(FONT_FAMILY, 12, "bold"),
            command=self._boost_and_shrink_all,
            **neon_btn("amber"),
        ).pack(side="left")

        self.auto_trim_ram_var = ctk.BooleanVar(value=self.store.settings.auto_trim_ram)
        ctk.CTkSwitch(
            card_perf,
            text="Tự động giải phóng RAM nhẹ nhàng (chỉ dọn từng cửa sổ nền khi RAM máy ≥ 82%, không gây treo Not Responding)",
            variable=self.auto_trim_ram_var,
            progress_color=COLORS["success"],
            command=self._save_ui_settings,
        ).pack(anchor="w", padx=16, pady=4)

        self.auto_low_prio_var = ctk.BooleanVar(value=self.store.settings.auto_low_priority)
        ctk.CTkSwitch(
            card_perf,
            text="Tự động hạ ưu tiên CPU (Below Normal) liên tục cho các cửa sổ Roblox để máy luôn mượt",
            variable=self.auto_low_prio_var,
            progress_color=COLORS["success"],
            command=self._save_ui_settings,
        ).pack(anchor="w", padx=16, pady=(4, 14))

        # Card 0: Disk / Cache Cleanup & Redirect to Drive D:
        card0 = ctk.CTkFrame(
            scroll,
            fg_color=COLORS["bg_card"],
            border_color=COLORS["primary"],
            border_width=1,
            corner_radius=10,
        )
        card0.pack(fill="x", pady=(0, 12))

        ctk.CTkLabel(
            card0,
            text="💾 Dọn Nhật Ký & File Tạm Roblox (Giữ Ổ C Luôn Nhẹ — An Toàn 100%)",
            font=(FONT_FAMILY, 15, "bold"),
            text_color=COLORS["text_primary"],
        ).pack(anchor="w", padx=16, pady=(14, 6))

        self.disk_stats_label = ctk.CTkLabel(
            card0,
            text="Đang kiểm tra dung lượng thư mục log & cache của Roblox...",
            font=("Consolas", 11),
            text_color=COLORS["text_secondary"],
            justify="left",
            anchor="w",
        )
        self.disk_stats_label.pack(fill="x", padx=16, pady=(0, 8))

        self.use_d_temp_var = ctk.BooleanVar(value=self.store.settings.use_app_drive_temp)
        ctk.CTkSwitch(
            card0,
            text=f"Tự động trỏ thư mục TEMP/TMP của Roblox sang {self.storage_mgr.d_temp_dir} khi mở game",
            variable=self.use_d_temp_var,
            progress_color=COLORS["success"],
            command=self._save_ui_settings,
        ).pack(anchor="w", padx=16, pady=4)

        self.auto_clean_logs_var = ctk.BooleanVar(value=self.store.settings.auto_clean_logs_on_start)
        ctk.CTkSwitch(
            card0,
            text="Tự động xóa nhật ký (logs) & file tạm Roblox mỗi khi mở phần mềm",
            variable=self.auto_clean_logs_var,
            progress_color=COLORS["success"],
            command=self._save_ui_settings,
        ).pack(anchor="w", padx=16, pady=4)

        self.auto_clean_exit_var = ctk.BooleanVar(value=self.store.settings.auto_clean_logs_on_exit)
        ctk.CTkSwitch(
            card0,
            text="🧹 Tự động xóa nhật ký (logs) & file tạm Roblox mỗi khi tắt phần mềm",
            variable=self.auto_clean_exit_var,
            progress_color=COLORS["border_neon_green"],
            command=self._save_ui_settings,
        ).pack(anchor="w", padx=16, pady=(4, 10))

        disk_btn_row = ctk.CTkFrame(card0, fg_color="transparent")
        disk_btn_row.pack(fill="x", padx=16, pady=(0, 8))

        ctk.CTkButton(
            disk_btn_row,
            text="🧹 Xóa Log & Temp",
            width=142,
            height=32,
            font=(FONT_FAMILY, 12, "bold"),
            command=lambda: self._clean_roblox_junk(include_downloads=False),
            **neon_btn("cyan"),
        ).pack(side="left", padx=(0, 6))

        ctk.CTkButton(
            disk_btn_row,
            text="🗑 Xóa Cache Downloads",
            width=165,
            height=32,
            font=(FONT_FAMILY, 12, "bold"),
            command=lambda: self._clean_roblox_junk(include_downloads=True),
            **neon_btn("amber"),
        ).pack(side="left", padx=(0, 6))

        ctk.CTkButton(
            disk_btn_row,
            text="↻",
            width=34,
            height=32,
            font=(FONT_FAMILY, 13, "bold"),
            command=self._refresh_storage_stats_async,
            **neon_btn("ghost"),
        ).pack(side="right")

        ctk.CTkLabel(
            card0,
            text=(
                "Lưu ý an toàn: Roblox chặn liên kết thư mục Junction cho logs/Downloads nên phần mềm chỉ dùng biến TEMP/TMP sang ổ D\n"
                "và dọn rác trực tiếp. Nếu muốn chuyển cả RAM ảo (pagefile.sys) sang ổ D: nhấn Win+R → SystemPropertiesAdvanced → Performance → Virtual Memory."
            ),
            font=(FONT_FAMILY, 11),
            text_color=COLORS["text_muted"],
            justify="left",
            anchor="w",
        ).pack(fill="x", padx=16, pady=(0, 12))

        # Card 1: Launch settings
        card1 = ctk.CTkFrame(scroll, fg_color=COLORS["bg_card"], corner_radius=10)
        card1.pack(fill="x", pady=(0, 12))

        ctk.CTkLabel(
            card1,
            text="Tùy chọn khởi chạy nhiều tài khoản",
            font=(FONT_FAMILY, 15, "bold"),
            text_color=COLORS["text_primary"],
        ).pack(anchor="w", padx=16, pady=(14, 10))

        delay_row = ctk.CTkFrame(card1, fg_color="transparent")
        delay_row.pack(fill="x", padx=16, pady=(0, 10))

        self.delay_label = ctk.CTkLabel(
            delay_row,
            text=f"Độ trễ giữa mỗi tài khoản khi mở hàng loạt: {self.store.settings.launch_delay_seconds:.1f} giây",
            font=(FONT_FAMILY, 12),
            text_color=COLORS["text_primary"],
        )
        self.delay_label.pack(anchor="w")

        self.delay_slider = ctk.CTkSlider(
            delay_row,
            from_=1.0,
            to=15.0,
            number_of_steps=28,
            command=self._on_delay_changed,
        )
        self.delay_slider.set(self.store.settings.launch_delay_seconds)
        self.delay_slider.pack(fill="x", pady=(6, 0))

        self.rename_win_var = ctk.BooleanVar(value=self.store.settings.rename_window_title)
        ctk.CTkSwitch(
            card1,
            text="Tự động đổi tiêu đề cửa sổ Roblox thành 'Roblox - @username' để dễ phân biệt",
            variable=self.rename_win_var,
            progress_color=COLORS["success"],
            command=self._save_ui_settings,
        ).pack(anchor="w", padx=16, pady=6)

        self.auto_tile_var = ctk.BooleanVar(value=self.store.settings.auto_tile_after_batch)
        ctk.CTkSwitch(
            card1,
            text="Tự động chia lưới sắp xếp các cửa sổ Roblox sau khi mở hàng loạt",
            variable=self.auto_tile_var,
            progress_color=COLORS["success"],
            command=self._save_ui_settings,
        ).pack(anchor="w", padx=16, pady=6)

        self.auto_heal_var = ctk.BooleanVar(value=self.store.settings.auto_heal_launch)
        ctk.CTkSwitch(
            card1,
            text="🩺 Tự chẩn đoán nguyên nhân, tự sửa lỗi & tự mở lại nếu game không lên (tối đa 3 lần)",
            variable=self.auto_heal_var,
            progress_color=COLORS["border_neon_green"],
            command=self._save_ui_settings,
        ).pack(anchor="w", padx=16, pady=(6, 14))

        # Card 2: Roblox Path
        card2 = ctk.CTkFrame(scroll, fg_color=COLORS["bg_card"], corner_radius=10)
        card2.pack(fill="x", pady=(0, 12))

        ctk.CTkLabel(
            card2,
            text="Đường dẫn RobloxPlayerBeta.exe",
            font=(FONT_FAMILY, 15, "bold"),
            text_color=COLORS["text_primary"],
        ).pack(anchor="w", padx=16, pady=(14, 6))

        detected = self.launcher.find_roblox_executable(self.store.settings.custom_roblox_path)
        self.detected_path_label = ctk.CTkLabel(
            card2,
            text=f"Đang dùng: {detected if detected else 'Chưa phát hiện (sẽ dùng giao thức roblox-player:)'}",
            font=("Consolas", 11),
            text_color=COLORS["success"] if detected else COLORS["warning"],
            anchor="w",
        )
        self.detected_path_label.pack(fill="x", padx=16, pady=(0, 8))

        path_row = ctk.CTkFrame(card2, fg_color="transparent")
        path_row.pack(fill="x", padx=16, pady=(0, 14))

        self.custom_path_entry = ctk.CTkEntry(
            path_row,
            placeholder_text="Để trống để tự động nhận phiên bản Roblox mới nhất...",
            fg_color=COLORS["bg_input"],
            border_color=COLORS["border"],
        )
        if self.store.settings.custom_roblox_path:
            self.custom_path_entry.insert(0, self.store.settings.custom_roblox_path)
        self.custom_path_entry.pack(side="left", fill="x", expand=True, padx=(0, 8))

        ctk.CTkButton(
            path_row,
            text="Chọn file...",
            width=100,
            fg_color=COLORS["neutral_btn"],
            hover_color=COLORS["neutral_btn_hover"],
            command=self._browse_roblox_exe,
        ).pack(side="left", padx=(0, 6))

        ctk.CTkButton(
            path_row,
            text="Lưu",
            width=75,
            fg_color=COLORS["primary"],
            hover_color=COLORS["primary_hover"],
            command=self._save_custom_roblox_path,
        ).pack(side="left")

        # Card 3: Security Info
        card3 = ctk.CTkFrame(scroll, fg_color=COLORS["bg_card"], corner_radius=10)
        card3.pack(fill="x")

        ctk.CTkLabel(
            card3,
            text="🔒 Thông tin Bảo mật & Cơ chế hoạt động",
            font=(FONT_FAMILY, 15, "bold"),
            text_color=COLORS["text_primary"],
        ).pack(anchor="w", padx=16, pady=(14, 6))

        sec_text = (
            "• Mã hóa cục bộ bằng Windows DPAPI: Toàn bộ cookie .ROBLOSECURITY được mã hóa gắn với tài khoản\n"
            "  Windows hiện tại trong thư mục data/accounts.json. Không bao giờ lưu cookie dạng văn bản thuần.\n"
            "• Không can thiệp game: Phần mềm chỉ giữ khóa phiên bản đơn (ROBLOX_singletonEvent / ROBLOX_singletonMutex)\n"
            "  của Windows và gọi API chính thức của Roblox để xin Authentication Ticket khi mở game.\n"
            "• Lưu ý quan trọng: Luôn mở phần mềm này TRƯỚC KHI mở bất kỳ cửa sổ Roblox nào khác,\n"
            "  và giữ phần mềm chạy trong suốt thời gian bạn mở thêm tài khoản mới."
        )
        ctk.CTkLabel(
            card3,
            text=sec_text,
            font=(FONT_FAMILY, 12),
            text_color=COLORS["text_secondary"],
            justify="left",
            anchor="w",
        ).pack(fill="x", padx=16, pady=(0, 14))

    def _build_logs_tab(self) -> None:
        bar = ctk.CTkFrame(self.tab_logs, fg_color="transparent")
        bar.pack(fill="x", padx=8, pady=(6, 6))

        ctk.CTkLabel(
            bar,
            text="Nhật ký hoạt động theo thời gian thực",
            font=(FONT_FAMILY, 13, "bold"),
        ).pack(side="left")

        ctk.CTkButton(
            bar,
            text="🧹 Xóa cả nhật ký Roblox trên ổ đĩa",
            width=225,
            height=28,
            fg_color=COLORS["primary"],
            hover_color=COLORS["primary_hover"],
            font=(FONT_FAMILY, 11, "bold"),
            command=lambda: self._clean_roblox_junk(include_downloads=False),
        ).pack(side="right", padx=(8, 0))

        ctk.CTkButton(
            bar,
            text="Xóa nhật ký app",
            width=115,
            height=28,
            fg_color=COLORS["neutral_btn"],
            hover_color=COLORS["neutral_btn_hover"],
            command=self._clear_logs,
        ).pack(side="right")

        self.log_box = ctk.CTkTextbox(
            self.tab_logs,
            fg_color=COLORS["bg_root"],
            font=("Consolas", 11),
            text_color=COLORS["text_secondary"],
            state="disabled",
        )
        self.log_box.pack(fill="both", expand=True, padx=8, pady=(0, 8))

    def _build_footer(self) -> None:
        footer = ctk.CTkFrame(self, fg_color=COLORS["bg_surface"], corner_radius=0, height=32)
        footer.pack(fill="x", side="bottom")
        footer.pack_propagate(False)

        self.footer_status = ctk.CTkLabel(
            footer,
            text="Sẵn sàng.",
            font=(FONT_FAMILY, 11),
            text_color=COLORS["text_secondary"],
            anchor="w",
        )
        self.footer_status.pack(side="left", padx=16)

        ctk.CTkLabel(
            footer,
            text="Lưu trữ mã hóa DPAPI • v1.0",
            font=(FONT_FAMILY, 11),
            text_color=COLORS["text_muted"],
        ).pack(side="right", padx=16)

    # -------------------------------------------------------------- LOGGING
    def log(self, message: str, status_bar: bool = True) -> None:
        ts = datetime.datetime.now().strftime("%H:%M:%S")
        line = f"[{ts}] {message}\n"

        def _append() -> None:
            if not self.winfo_exists():
                return
            self.log_box.configure(state="normal")
            self.log_box.insert("end", line)
            self.log_box.see("end")
            self.log_box.configure(state="disabled")
            if status_bar:
                self.footer_status.configure(text=message)

        self.after(0, _append)

    def _clear_logs(self) -> None:
        self.log_box.configure(state="normal")
        self.log_box.delete("1.0", "end")
        self.log_box.configure(state="disabled")

    # -------------------------------------------------------- MULTI-INSTANCE
    def _init_multi_instance(self) -> None:
        if self.store.settings.multi_instance_enabled:
            ok, msg = self.multi_mgr.enable()
            self.log(msg)
            cnt, sc_msg = self.multi_mgr.configure_external_roblox_shortcuts(enable_multi_arg=True)
            if cnt > 0:
                self.log(f"🖥 {sc_msg}", status_bar=False)
        else:
            self.multi_mgr.disable()
            self.log("Multi-Instance đang tắt theo cài đặt.")
        self._update_multi_instance_badge()

    def _toggle_multi_instance(self) -> None:
        want_on = bool(self.multi_switch_var.get())
        self.store.settings.multi_instance_enabled = want_on
        self.store.save_settings()
        if want_on:
            _, msg = self.multi_mgr.enable()
            self.multi_mgr.configure_external_roblox_shortcuts(enable_multi_arg=True)
            self.log(msg)
        else:
            self.multi_mgr.disable()
            self.log("Đã tắt chế độ Multi-Instance.")
        self._update_multi_instance_badge()

    def _update_multi_instance_badge(self) -> None:
        code = self.multi_mgr.status_code
        if code == "active":
            self.multi_status_dot.configure(
                text="● Multi-Instance: BẬT",
                text_color=COLORS["success"],
            )
            self.multi_pill.configure(border_color=COLORS["success"])
            self.conflict_banner.pack_forget()
        elif code == "conflict":
            self.multi_status_dot.configure(
                text="⚠ Xung đột Roblox cũ",
                text_color=COLORS["warning"],
            )
            self.multi_pill.configure(border_color=COLORS["warning"])
            if not self.conflict_banner.winfo_ismapped():
                self.conflict_banner.pack(fill="x", padx=16, pady=(10, 0), after=self.header_frame)
        else:
            self.multi_status_dot.configure(
                text="○ Multi-Instance: TẮT",
                text_color=COLORS["text_muted"],
            )
            self.multi_pill.configure(border_color=COLORS["border"])
            self.conflict_banner.pack_forget()

    def _fix_mutex_conflict(self) -> None:
        killed = self.multi_mgr.kill_all_roblox()
        self.log(f"Đã đóng {killed} tiến trình Roblox cũ. Đang kích hoạt lại Multi-Instance...")
        time.sleep(0.5)
        ok, msg = self.multi_mgr.enable()
        self.multi_switch_var.set(True)
        self.store.settings.multi_instance_enabled = True
        self.store.save_settings()
        self._update_multi_instance_badge()
        self._refresh_processes_ui()
        self.log(msg)
        if not ok:
            messagebox.showwarning(
                "Vẫn phát hiện xung đột",
                "Một tiến trình khác (ví dụ: MultiRoblox, Bloxstrap hoặc Roblox đang ẩn) vẫn đang giữ khóa ROBLOX_singletonEvent.\n"
                "Hãy đóng hoàn toàn ứng dụng đó rồi thử lại.",
            )

    # ------------------------------------------------------- ACCOUNTS LIST UI
    def _get_avatar_image(self, acc: Account) -> ctk.CTkImage:
        if acc.user_id in self._avatar_cache:
            return self._avatar_cache[acc.user_id]
        path = self.store.avatar_path(acc.user_id)
        if path.is_file():
            try:
                pil_img = Image.open(path).convert("RGBA")
                ctk_img = ctk.CTkImage(light_image=pil_img, dark_image=pil_img, size=(42, 42))
                self._avatar_cache[acc.user_id] = ctk_img
                return ctk_img
            except Exception:
                pass
        return _make_placeholder_avatar(acc.username, size=42)

    def _background_fetch_avatars(self) -> None:
        updated = False
        for acc in list(self.store.accounts):
            path = self.store.avatar_path(acc.user_id)
            if not path.is_file():
                url = self.api.fetch_avatar_headshot(acc.user_id, path)
                if url:
                    acc.avatar_url = url
                    self._avatar_cache.pop(acc.user_id, None)
                    updated = True
        if updated:
            self.store.save_accounts()
            self.after(0, self._refresh_accounts_list)

    def _filtered_accounts(self) -> list[Account]:
        q = self.search_var.get().strip().lower()
        group_filter = self.group_filter_var.get()
        result: list[Account] = []
        for acc in self.store.accounts:
            if group_filter != "Tất cả nhóm" and acc.group != group_filter:
                continue
            if q:
                haystack = f"{acc.username} {acc.display_name} {acc.note} {acc.group} {acc.user_id}".lower()
                if q not in haystack:
                    continue
            result.append(acc)
        return result

    def _refresh_group_filter_values(self) -> None:
        groups = ["Tất cả nhóm"] + self.store.get_groups()
        self.group_filter_menu.configure(values=groups)
        if self.group_filter_var.get() not in groups:
            self.group_filter_var.set("Tất cả nhóm")

    def _refresh_accounts_list(self) -> None:
        self._refresh_group_filter_values()
        for child in self.accounts_scroll.winfo_children():
            child.destroy()
        self._checkbox_vars.clear()

        accounts = self._filtered_accounts()
        if not accounts:
            empty = ctk.CTkFrame(self.accounts_scroll, fg_color="transparent")
            empty.pack(fill="both", expand=True, pady=60)
            ctk.CTkLabel(
                empty,
                text="Chưa có tài khoản Roblox nào" if not self.store.accounts else "Không tìm thấy tài khoản phù hợp",
                font=(FONT_FAMILY, 16, "bold"),
                text_color=COLORS["text_primary"],
            ).pack()
            ctk.CTkLabel(
                empty,
                text="Bấm '⚡ Đăng nhập nhanh' (nhập mã 6 số) hoặc '+ Thêm bằng Cookie' ở góc trên để thêm tài khoản.",
                font=(FONT_FAMILY, 12),
                text_color=COLORS["text_secondary"],
            ).pack(pady=(6, 16))
            if not self.store.accounts:
                btn_box = ctk.CTkFrame(empty, fg_color="transparent")
                btn_box.pack()
                ctk.CTkButton(
                    btn_box,
                    text="⚡ Đăng nhập nhanh (Mã 6 số)",
                    height=38,
                    fg_color=COLORS["purple"],
                    hover_color=COLORS["purple_hover"],
                    font=(FONT_FAMILY, 13, "bold"),
                    command=self._open_quick_login_dialog,
                ).pack(side="left", padx=6)
                ctk.CTkButton(
                    btn_box,
                    text="+ Thêm bằng Cookie",
                    height=38,
                    fg_color=COLORS["primary"],
                    hover_color=COLORS["primary_hover"],
                    font=(FONT_FAMILY, 13, "bold"),
                    command=self._open_add_cookie_dialog,
                ).pack(side="left", padx=6)
            self._update_selected_counter()
            return

        for acc in accounts:
            self._render_account_row(acc)
        self._update_selected_counter()

    def _render_account_row(self, acc: Account) -> None:
        card = ctk.CTkFrame(
            self.accounts_scroll,
            fg_color=COLORS["bg_card"],
            border_color=COLORS["border_neon_cyan"] if acc.user_id in self._selected_ids else COLORS["border"],
            border_width=2 if acc.user_id in self._selected_ids else 1,
            corner_radius=10,
            height=68,
        )
        card.pack(fill="x", padx=6, pady=4)
        card.pack_propagate(False)

        var = ctk.BooleanVar(value=acc.user_id in self._selected_ids)
        self._checkbox_vars[acc.user_id] = var

        cb = ctk.CTkCheckBox(
            card,
            text="",
            width=24,
            variable=var,
            checkbox_width=20,
            checkbox_height=20,
            command=lambda uid=acc.user_id, v=var: self._on_checkbox_toggle(uid, v),
        )
        cb.pack(side="left", padx=(12, 8))

        avatar_img = self._get_avatar_image(acc)
        ctk.CTkLabel(card, text="", image=avatar_img).pack(side="left", padx=(0, 10))

        # Account identity block
        info_col = ctk.CTkFrame(card, fg_color="transparent")
        info_col.pack(side="left", fill="both", expand=True, pady=8)

        top_line = ctk.CTkFrame(info_col, fg_color="transparent")
        top_line.pack(fill="x")

        ctk.CTkLabel(
            top_line,
            text=acc.display_name,
            font=(FONT_FAMILY, 13, "bold"),
            text_color=COLORS["text_primary"],
        ).pack(side="left")

        ctk.CTkLabel(
            top_line,
            text=f"  @{acc.username}",
            font=(FONT_FAMILY, 12),
            text_color=COLORS["text_secondary"],
        ).pack(side="left")

        group_pill = ctk.CTkLabel(
            top_line,
            text=f"  {acc.group}  ",
            font=(FONT_FAMILY, 10, "bold"),
            fg_color=COLORS["bg_input"],
            text_color=COLORS["primary"],
            corner_radius=6,
        )
        group_pill.pack(side="left", padx=(10, 0))

        status_text = "● Hợp lệ" if acc.valid else "● Cookie hết hạn"
        status_color = COLORS["success"] if acc.valid else COLORS["danger"]
        ctk.CTkLabel(
            top_line,
            text=status_text,
            font=(FONT_FAMILY, 11, "bold"),
            text_color=status_color,
        ).pack(side="left", padx=(10, 0))

        sub_parts = [f"ID: {acc.user_id}"]
        if acc.note:
            sub_parts.append(f"Ghi chú: {acc.note}")
        ctk.CTkLabel(
            info_col,
            text="  •  ".join(sub_parts),
            font=(FONT_FAMILY, 11),
            text_color=COLORS["text_muted"],
            anchor="w",
        ).pack(fill="x")

        # Right action buttons (compact Cyber-Neon pill style)
        actions = ctk.CTkFrame(card, fg_color="transparent")
        actions.pack(side="right", padx=10)

        ctk.CTkButton(
            actions,
            text="▶ Chơi",
            width=66,
            height=30,
            font=(FONT_FAMILY, 11, "bold"),
            command=lambda a=acc: self._launch_single(a, home_only=False),
            **neon_btn("green"),
        ).pack(side="left", padx=2)

        ctk.CTkButton(
            actions,
            text="📦 Đồ",
            width=62,
            height=30,
            font=(FONT_FAMILY, 11, "bold"),
            command=lambda a=acc: self._open_inspector_dialog(a),
            **neon_btn("cyan"),
        ).pack(side="left", padx=2)

        ctk.CTkButton(
            actions,
            text="🏠",
            width=32,
            height=30,
            font=(FONT_FAMILY, 12),
            command=lambda a=acc: self._launch_single(a, home_only=True),
            **neon_btn("ghost"),
        ).pack(side="left", padx=2)

        ctk.CTkButton(
            actions,
            text="↻",
            width=32,
            height=30,
            font=(FONT_FAMILY, 13, "bold"),
            command=lambda a=acc: self._check_single_cookie(a),
            **neon_btn("ghost"),
        ).pack(side="left", padx=2)

        ctk.CTkButton(
            actions,
            text="✎",
            width=32,
            height=30,
            font=(FONT_FAMILY, 12),
            command=lambda a=acc: self._open_edit_dialog(a),
            **neon_btn("ghost"),
        ).pack(side="left", padx=2)

        ctk.CTkButton(
            actions,
            text="🗑",
            width=32,
            height=30,
            font=(FONT_FAMILY, 12),
            command=lambda a=acc: self._delete_account(a),
            **neon_btn("danger"),
        ).pack(side="left", padx=2)

    def _on_checkbox_toggle(self, user_id: int, var: ctk.BooleanVar) -> None:
        if var.get():
            self._selected_ids.add(user_id)
        else:
            self._selected_ids.discard(user_id)
        self._update_selected_counter()

    def _select_all_visible(self) -> None:
        for acc in self._filtered_accounts():
            self._selected_ids.add(acc.user_id)
            if acc.user_id in self._checkbox_vars:
                self._checkbox_vars[acc.user_id].set(True)
        self._update_selected_counter()

    def _deselect_all(self) -> None:
        self._selected_ids.clear()
        for var in self._checkbox_vars.values():
            var.set(False)
        self._update_selected_counter()

    def _update_selected_counter(self) -> None:
        valid_ids = {a.user_id for a in self.store.accounts}
        self._selected_ids.intersection_update(valid_ids)
        count = len(self._selected_ids)
        self.selected_count_label.configure(text=f"Đã chọn: {count}")
        self.batch_play_btn.configure(
            text=f"▶ MỞ GAME ({count} ACC ĐÃ CHỌN)" if count else "▶ MỞ GAME (CÁC ACC ĐÃ CHỌN)"
        )

    # --------------------------------------------------------- DIALOG ACTIONS
    def _open_blank_roblox_tab(self) -> None:
        """Opens a fresh independent Roblox Player window directly (no saved account needed)."""
        if self.multi_mgr.status_code == "conflict":
            self._ensure_multi_ready_prompt(1)
        exe = self.launcher.find_roblox_executable(self.store.settings.custom_roblox_path)
        if not exe or not exe.is_file():
            messagebox.showwarning("Không tìm thấy Roblox", "Không tìm thấy RobloxPlayerBeta.exe trên máy.")
            return
        try:
            import subprocess
            self.launcher.prepare_clean_auth_state()
            temp_dir = self.storage_mgr.ensure_d_temp_dir() if self.store.settings.use_app_drive_temp else None
            launch_env = None
            if temp_dir is not None:
                import os
                launch_env = dict(os.environ)
                launch_env["TEMP"] = str(temp_dir)
                launch_env["TMP"] = str(temp_dir)
            proc = subprocess.Popen(
                [str(exe), "--app"],
                cwd=str(exe.parent),
                env=launch_env,
                creationflags=getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0),
            )
            self.log(f"✓ Đã mở thêm 1 tab Roblox độc lập (PID {proc.pid}).")
        except Exception as exc:
            self.log(f"✕ Không thể mở tab Roblox mới: {exc}")

    def _open_add_cookie_dialog(self) -> None:
        AddCookieDialog(
            self,
            api=self.api,
            groups=self.store.get_groups(),
            on_accounts_added=self._on_accounts_added,
        )

    def _open_quick_login_dialog(self) -> None:
        QuickLoginDialog(
            self,
            api=self.api,
            groups=self.store.get_groups(),
            on_account_added=lambda acc: self._on_accounts_added([acc]),
        )

    def _open_edit_dialog(self, acc: Account) -> None:
        EditAccountDialog(
            self,
            account=acc,
            groups=self.store.get_groups(),
            api=self.api,
            on_saved=self._on_account_edited,
        )

    def _open_inspector_dialog(self, acc: Account) -> None:
        AccountInspectorDialog(
            self,
            account=acc,
            api=self.api,
            initial_place_input=self.place_entry.get().strip(),
            on_note_saved=self._on_account_edited,
        )

    def _on_accounts_added(self, new_accounts: list[Account]) -> None:
        for acc in new_accounts:
            saved, is_new = self.store.upsert_account(acc)
            verb = "Đã thêm mới" if is_new else "Đã cập nhật"
            self.log(f"{verb} tài khoản @{saved.username} (ID: {saved.user_id}).")
        self._refresh_accounts_list()
        threading.Thread(target=self._background_fetch_avatars, daemon=True).start()

    def _on_account_edited(self, acc: Account) -> None:
        self.store.save_accounts()
        self.log(f"Đã cập nhật thông tin cho @{acc.username}.")
        self._refresh_accounts_list()

    def _delete_account(self, acc: Account) -> None:
        if not messagebox.askyesno(
            "Xác nhận xóa tài khoản",
            f"Bạn có chắc muốn xóa tài khoản @{acc.username} khỏi danh sách?",
        ):
            return
        self.store.delete_account(acc.user_id)
        self._selected_ids.discard(acc.user_id)
        self.log(f"Đã xóa tài khoản @{acc.username}.")
        self._refresh_accounts_list()

    # -------------------------------------------------------- COOKIE CHECKING
    def _check_single_cookie(self, acc: Account) -> None:
        self.log(f"Đang kiểm tra cookie cho @{acc.username}...")

        def _worker() -> None:
            try:
                info = self.api.validate_cookie(acc.cookie)
                acc.username = info.username
                acc.display_name = info.display_name
                acc.valid = True
                acc.last_checked = time.time()
                self.store.save_accounts()
                self.log(f"✓ Cookie của @{acc.username} vẫn hợp lệ!")
            except RobloxAPIError as exc:
                acc.valid = False
                acc.last_checked = time.time()
                self.store.save_accounts()
                self.log(f"✕ @{acc.username}: {exc}")
            self.after(0, self._refresh_accounts_list)

        threading.Thread(target=_worker, daemon=True).start()

    def _check_all_cookies(self) -> None:
        if not self.store.accounts:
            return
        self.check_all_btn.configure(state="disabled", text="Đang kiểm tra...")
        self.log(f"Bắt đầu kiểm tra {len(self.store.accounts)} tài khoản...")

        def _worker() -> None:
            ok_cnt = 0
            bad_cnt = 0
            for acc in list(self.store.accounts):
                try:
                    info = self.api.validate_cookie(acc.cookie)
                    acc.username = info.username
                    acc.display_name = info.display_name
                    acc.valid = True
                    ok_cnt += 1
                except RobloxAPIError:
                    acc.valid = False
                    bad_cnt += 1
                acc.last_checked = time.time()
            self.store.save_accounts()
            self.log(f"Hoàn tất kiểm tra: {ok_cnt} hợp lệ, {bad_cnt} hết hạn.")

            def _done() -> None:
                self.check_all_btn.configure(state="normal", text="↻ Kiểm tra tất cả Cookie")
                self._refresh_accounts_list()

            self.after(0, _done)

        threading.Thread(target=_worker, daemon=True).start()

    # --------------------------------------------------------- GAME TARGETING
    def _parse_current_target(self) -> tuple[str, str, str]:
        """Returns (place_id, job_id, private_code) from the top game bar."""
        raw_place = self.place_entry.get().strip()
        raw_job = self.job_entry.get().strip()
        parsed = parse_game_input(raw_place)
        place_id = parsed.place_id
        job_id = raw_job or parsed.job_id
        private_code = parsed.private_code

        self.store.settings.last_place_id = raw_place
        self.store.settings.last_job_id = raw_job
        self.store.save_settings()
        return place_id, job_id, private_code

    def _lookup_game_info(self) -> None:
        place_id, _job, pcode = self._parse_current_target()
        if not place_id:
            self.game_info_label.configure(
                text="⚠ Không nhận diện được Place ID hợp lệ từ ô nhập.",
                text_color=COLORS["warning"],
            )
            return

        self.game_info_label.configure(text=f"Đang tra cứu thông tin Place {place_id}...", text_color=COLORS["primary"])

        def _worker() -> None:
            try:
                info = self.api.fetch_game_info(place_id)
                name = info["name"]
                playing = info.get("playing", 0)
                self.store.add_recent_game(place_id, name)
                vip_tag = "  •  [VIP/Private Server]" if pcode else ""
                text = f"✓ {name} (Place ID: {place_id})  •  {playing:,} người đang chơi{vip_tag}"
                self.after(0, lambda: self._on_game_info_loaded(text))
            except RobloxAPIError as exc:
                self.after(
                    0,
                    lambda: self.game_info_label.configure(text=f"✕ {exc}", text_color=COLORS["danger"]),
                )

        threading.Thread(target=_worker, daemon=True).start()

    def _on_game_info_loaded(self, label_text: str) -> None:
        self.game_info_label.configure(text=label_text, text_color=COLORS["success"])
        self._refresh_recent_games_menu()

    def _refresh_recent_games_menu(self) -> None:
        games = self.store.settings.saved_games
        if not games:
            self.recent_game_menu.configure(values=["Game gần đây..."])
            self.recent_game_menu.set("Game gần đây...")
            return
        labels = [f"{g['name'][:22]} ({g['place_id']})" for g in games]
        self.recent_game_menu.configure(values=labels)
        self.recent_game_menu.set("Game gần đây...")

    def _on_recent_game_selected(self, choice: str) -> None:
        for g in self.store.settings.saved_games:
            label = f"{g['name'][:22]} ({g['place_id']})"
            if label == choice:
                self.place_entry.delete(0, "end")
                self.place_entry.insert(0, str(g["place_id"]))
                self.game_info_label.configure(
                    text=f"✓ Đã chọn: {g['name']} (Place ID: {g['place_id']})",
                    text_color=COLORS["success"],
                )
                break

    # ------------------------------------------------------------ LAUNCHING
    def _ensure_multi_ready_prompt(self, launching_count: int) -> bool:
        if self.multi_mgr.status_code == "conflict" and launching_count >= 1:
            ans = messagebox.askyesno(
                "Cảnh báo Multi-Instance",
                "Đang có cửa sổ Roblox chạy trước khi mở phần mềm này nên mở thêm tài khoản có thể bị tự đóng.\n\n"
                "Bạn có muốn ĐÓNG các cửa sổ Roblox cũ và kích hoạt Multi-Instance ngay bây giờ không?",
            )
            if ans:
                self._fix_mutex_conflict()
        return True

    def _launch_single(self, acc: Account, home_only: bool = False) -> None:
        self._ensure_multi_ready_prompt(1)
        place_id, job_id, private_code = ("", "", "") if home_only else self._parse_current_target()
        self.log(f"Đang xin Auth Ticket và khởi chạy @{acc.username}...")

        def _worker() -> None:
            temp_dir = self.storage_mgr.ensure_d_temp_dir() if self.store.settings.use_app_drive_temp else None
            if self.store.settings.auto_heal_launch:
                ok, pid, msg = self.healer.launch_with_self_heal(
                    account=acc,
                    place_id=place_id,
                    job_id=job_id,
                    private_code=private_code,
                    launch_home_only=home_only,
                    custom_roblox_path=self.store.settings.custom_roblox_path,
                    rename_window_title=self.store.settings.rename_window_title,
                    temp_dir=temp_dir,
                    max_attempts=3,
                    on_log=self.log,
                )
            else:
                res = self.launcher.launch_account(
                    account=acc,
                    place_id=place_id,
                    job_id=job_id,
                    private_code=private_code,
                    launch_home_only=home_only,
                    custom_roblox_path=self.store.settings.custom_roblox_path,
                    rename_window_title=self.store.settings.rename_window_title,
                    temp_dir=temp_dir,
                )
                ok, pid, msg = res.success, res.pid, res.message

            if ok:
                acc.last_launched = time.time()
                self.store.save_accounts()
                if pid:
                    self._tracked_sessions[acc.user_id] = {
                        "pid": pid,
                        "place_id": place_id,
                        "job_id": job_id,
                        "private_code": private_code,
                        "home_only": home_only,
                        "last_rejoin_at": time.time(),
                    }
                if place_id:
                    info = self.api.fetch_game_info(place_id)
                    self.store.add_recent_game(place_id, info["name"])
                    self.after(0, self._refresh_recent_games_menu)
                self.log(f"✓ {msg}")
            else:
                self.store.save_accounts()
                self.after(0, self._refresh_accounts_list)
                self.log(f"✕ Lỗi mở @{acc.username}: {msg}")
                self.after(0, lambda m=msg: messagebox.showerror("Không thể khởi chạy", m))

        threading.Thread(target=_worker, daemon=True).start()

    def _launch_selected(self, home_only: bool = False) -> None:
        if self._batch_running:
            messagebox.showinfo("Đang chạy", "Đang trong quá trình mở hàng loạt, vui lòng đợi hoàn tất.")
            return

        selected = [a for a in self.store.accounts if a.user_id in self._selected_ids]
        if not selected:
            messagebox.showwarning(
                "Chưa chọn tài khoản",
                "Hãy tick chọn ít nhất 1 tài khoản trong danh sách (hoặc bấm nút '▶ Chơi' trên từng tài khoản).",
            )
            return

        self._ensure_multi_ready_prompt(len(selected))
        place_id, job_id, private_code = ("", "", "") if home_only else self._parse_current_target()
        delay = max(1.0, float(self.store.settings.launch_delay_seconds))

        self._batch_running = True
        self.batch_play_btn.configure(state="disabled")
        self.batch_home_btn.configure(state="disabled")
        self.log(f"Bắt đầu mở hàng loạt {len(selected)} tài khoản (cách nhau {delay:.1f}s)...")

        def _worker() -> None:
            ok_count = 0
            temp_dir = self.storage_mgr.ensure_d_temp_dir() if self.store.settings.use_app_drive_temp else None
            for idx, acc in enumerate(selected, start=1):
                self.log(f"[{idx}/{len(selected)}] Đang khởi chạy @{acc.username}...")
                if self.store.settings.auto_heal_launch:
                    ok, pid, msg = self.healer.launch_with_self_heal(
                        account=acc,
                        place_id=place_id,
                        job_id=job_id,
                        private_code=private_code,
                        launch_home_only=home_only,
                        custom_roblox_path=self.store.settings.custom_roblox_path,
                        rename_window_title=self.store.settings.rename_window_title,
                        temp_dir=temp_dir,
                        max_attempts=3,
                        on_log=self.log,
                    )
                else:
                    res = self.launcher.launch_account(
                        account=acc,
                        place_id=place_id,
                        job_id=job_id,
                        private_code=private_code,
                        launch_home_only=home_only,
                        custom_roblox_path=self.store.settings.custom_roblox_path,
                        rename_window_title=self.store.settings.rename_window_title,
                        temp_dir=temp_dir,
                    )
                    ok, pid, msg = res.success, res.pid, res.message

                if ok:
                    ok_count += 1
                    acc.last_launched = time.time()
                    if pid:
                        self._tracked_sessions[acc.user_id] = {
                            "pid": pid,
                            "place_id": place_id,
                            "job_id": job_id,
                            "private_code": private_code,
                            "home_only": home_only,
                            "last_rejoin_at": time.time(),
                        }
                    self.log(f"✓ {msg}")
                else:
                    self.log(f"✕ @{acc.username}: {msg}")

                if idx < len(selected):
                    time.sleep(delay)

            self.store.save_accounts()
            if place_id:
                info = self.api.fetch_game_info(place_id)
                self.store.add_recent_game(place_id, info["name"])
                self.after(0, self._refresh_recent_games_menu)

            self.log(f"Hoàn tất mở hàng loạt: {ok_count}/{len(selected)} tài khoản đã khởi chạy.")

            if self.store.settings.auto_tile_after_batch and ok_count > 1:
                time.sleep(4.0)
                arranged = self.multi_mgr.tile_roblox_windows()
                self.log(f"Đã tự động chia lưới {arranged} cửa sổ Roblox.")

            def _done() -> None:
                self._batch_running = False
                self.batch_play_btn.configure(state="normal")
                self.batch_home_btn.configure(state="normal")
                self._refresh_processes_ui()

            self.after(0, _done)

        threading.Thread(target=_worker, daemon=True).start()

    # ---------------------------------------------------- PROCESSES & WINDOWS
    def _schedule_process_poll(self) -> None:
        if not self.winfo_exists():
            return
        self._refresh_processes_ui()
        self.after(4000, self._schedule_process_poll)

    def _refresh_processes_ui(self, force_render: bool = False) -> None:
        if self._polling_procs:
            return
        self._polling_procs = True

        def _worker() -> None:
            try:
                procs = self.multi_mgr.list_roblox_processes()
                ram_info = self.optimizer.get_system_ram_info()
            except Exception:
                procs = []
                ram_info = (0.0, 0.0, 0.0)
            finally:
                self._polling_procs = False
            if self.winfo_exists():
                self.after(0, lambda: self._apply_processes_snapshot(procs, ram_info, force_render))

        threading.Thread(target=_worker, daemon=True).start()

    def _apply_processes_snapshot(
        self,
        procs: list[RobloxProcessInfo],
        ram_info: tuple[float, float, float],
        force_render: bool = False,
    ) -> None:
        if not self.winfo_exists():
            return
        self._last_processes = procs
        total_ram = sum(p.memory_mb for p in procs)
        used_gb, total_gb, ram_pct = ram_info
        self.proc_summary_label.configure(
            text=f"Roblox đang chạy: {len(procs)} cửa sổ ({total_ram:,.0f} MB)  •  RAM máy: {used_gb:.1f}/{total_gb:.0f} GB ({ram_pct:.0f}%)"
        )

        # Avoid destroying/rebuilding widgets when user isn't viewing Processes tab and PIDs didn't change
        current_pids = tuple(p.pid for p in procs)
        try:
            on_proc_tab = self.tabview.get() == "🖥 Roblox đang chạy"
        except Exception:
            on_proc_tab = False
        if not force_render and not on_proc_tab and current_pids == self._rendered_proc_pids:
            return
        self._rendered_proc_pids = current_pids

        for child in self.processes_scroll.winfo_children():
            child.destroy()

        if not procs:
            ctk.CTkLabel(
                self.processes_scroll,
                text="Hiện không có cửa sổ Roblox nào đang chạy.",
                font=(FONT_FAMILY, 13),
                text_color=COLORS["text_muted"],
            ).pack(pady=50)
            return

        for proc in procs:
            row = ctk.CTkFrame(
                self.processes_scroll,
                fg_color=COLORS["bg_card"],
                border_color=COLORS["border"],
                border_width=1,
                corner_radius=10,
                height=58,
            )
            row.pack(fill="x", padx=6, pady=4)
            row.pack_propagate(False)

            left = ctk.CTkFrame(row, fg_color="transparent")
            left.pack(side="left", fill="both", expand=True, padx=14, pady=8)

            acc_prefix = f"@{proc.account_name}  •  " if proc.account_name else ""
            title_text = proc.window_title or "Roblox (Đang tải cửa sổ...)"
            ctk.CTkLabel(
                left,
                text=f"{acc_prefix}{title_text}",
                font=(FONT_FAMILY, 13, "bold"),
                text_color=COLORS["text_primary"],
                anchor="w",
            ).pack(fill="x")

            ctk.CTkLabel(
                left,
                text=f"PID: {proc.pid}  •  RAM: {proc.memory_mb:,.1f} MB  •  Thời gian chạy: {_format_uptime(proc.uptime_seconds)}",
                font=(FONT_FAMILY, 11),
                text_color=COLORS["text_secondary"],
                anchor="w",
            ).pack(fill="x")

            btns = ctk.CTkFrame(row, fg_color="transparent")
            btns.pack(side="right", padx=12)

            ctk.CTkButton(
                btns,
                text="Hiện cửa sổ",
                width=98,
                height=30,
                fg_color=COLORS["primary"],
                hover_color=COLORS["primary_hover"],
                state="normal" if proc.hwnd else "disabled",
                command=lambda h=proc.hwnd: self.multi_mgr.focus_window(h),
            ).pack(side="left", padx=4)

            ctk.CTkButton(
                btns,
                text="Đóng",
                width=70,
                height=30,
                fg_color=COLORS["danger"],
                hover_color=COLORS["danger_hover"],
                command=lambda pid=proc.pid: self._kill_single_process(pid),
            ).pack(side="left", padx=4)

    def _kill_single_process(self, pid: int) -> None:
        # Remove from Keep-Alive tracking because user explicitly closed it
        for uid, sess in list(self._tracked_sessions.items()):
            if sess.get("pid") == pid:
                self._tracked_sessions.pop(uid, None)
        if self.multi_mgr.kill_process(pid):
            self.log(f"Đã đóng cửa sổ Roblox (PID {pid}).")
        self._refresh_processes_ui()

    def _kill_all_roblox(self) -> None:
        if not self._last_processes:
            self.log("Không có tiến trình Roblox nào đang chạy.")
            return
        if not messagebox.askyesno(
            "Đóng tất cả Roblox",
            f"Bạn có chắc muốn đóng toàn bộ {len(self._last_processes)} cửa sổ Roblox đang chạy?",
        ):
            return
        self._tracked_sessions.clear()
        killed = self.multi_mgr.kill_all_roblox()
        self.log(f"Đã đóng {killed} tiến trình Roblox.")
        self._refresh_processes_ui()

    def _toggle_keep_alive(self) -> None:
        val = bool(self.keep_alive_var.get())
        self.store.settings.keep_alive_auto_rejoin = val
        self.store.save_settings()
        if val:
            self.log("🔄 Đã BẬT chế độ Giữ Acc (tự động mở lại tài khoản nếu cửa sổ Roblox bị văng bất ngờ).")
        else:
            self.log("Đã TẮT chế độ Giữ Acc tự động mở lại.")

    def _schedule_keep_alive_check(self) -> None:
        if not self.winfo_exists():
            return
        if self.store.settings.keep_alive_auto_rejoin and self._tracked_sessions:
            alive_pids = {p.pid for p in self._last_processes}
            now = time.time()
            for uid, sess in list(self._tracked_sessions.items()):
                pid = sess.get("pid")
                if pid in alive_pids or uid in self._rejoining_ids:
                    continue
                if now - float(sess.get("last_rejoin_at", 0)) < 25.0:
                    continue
                acc = self.store.get_account(uid)
                if not acc or not acc.cookie:
                    self._tracked_sessions.pop(uid, None)
                    continue
                self._rejoining_ids.add(uid)
                sess["last_rejoin_at"] = now
                threading.Thread(
                    target=self._rejoin_worker,
                    args=(acc, dict(sess)),
                    daemon=True,
                ).start()
        self.after(15000, self._schedule_keep_alive_check)

    def _rejoin_worker(self, acc: Account, sess: dict) -> None:
        try:
            self.log(f"🔄 Phát hiện @{acc.username} bị tắt bất ngờ — đang tự chẩn đoán & mở lại...")
            temp_dir = self.storage_mgr.ensure_d_temp_dir() if self.store.settings.use_app_drive_temp else None
            ok, pid, msg = self.healer.launch_with_self_heal(
                account=acc,
                place_id=str(sess.get("place_id") or ""),
                job_id=str(sess.get("job_id") or ""),
                private_code=str(sess.get("private_code") or ""),
                launch_home_only=bool(sess.get("home_only", False)),
                custom_roblox_path=self.store.settings.custom_roblox_path,
                rename_window_title=self.store.settings.rename_window_title,
                temp_dir=temp_dir,
                max_attempts=3,
                on_log=self.log,
            )
            if ok and pid:
                if acc.user_id in self._tracked_sessions:
                    self._tracked_sessions[acc.user_id]["pid"] = pid
                    self._tracked_sessions[acc.user_id]["last_rejoin_at"] = time.time()
                self.log(f"✓ Đã tự động mở lại {msg}")
            else:
                self.log(f"✕ Không thể tự mở lại @{acc.username}: {msg}")
        finally:
            self._rejoining_ids.discard(acc.user_id)

    def _tile_windows(self) -> None:
        arranged = self.multi_mgr.tile_roblox_windows()
        if arranged == 0:
            self.log("Không tìm thấy cửa sổ Roblox nào đang hiển thị để chia lưới.")
        else:
            self.log(f"Đã sắp xếp chia lưới {arranged} cửa sổ Roblox gọn gàng trên màn hình.")

    # ------------------------------------------------------------- SETTINGS
    def _on_delay_changed(self, value: float) -> None:
        rounded = round(float(value) * 2) / 2
        self.delay_label.configure(
            text=f"Độ trễ giữa mỗi tài khoản khi mở hàng loạt: {rounded:.1f} giây"
        )
        self.store.settings.launch_delay_seconds = rounded
        self.store.save_settings()

    def _save_ui_settings(self) -> None:
        self.store.settings.rename_window_title = bool(self.rename_win_var.get())
        self.store.settings.auto_tile_after_batch = bool(self.auto_tile_var.get())
        self.store.settings.use_app_drive_temp = bool(self.use_d_temp_var.get())
        self.store.settings.auto_clean_logs_on_start = bool(self.auto_clean_logs_var.get())
        self.store.settings.auto_clean_logs_on_exit = bool(self.auto_clean_exit_var.get())
        self.store.settings.auto_trim_ram = bool(self.auto_trim_ram_var.get())
        self.store.settings.auto_low_priority = bool(self.auto_low_prio_var.get())
        self.store.settings.auto_heal_launch = bool(self.auto_heal_var.get())
        self.store.save_settings()
        self.log("Đã lưu cài đặt.")

    # ---------------------------------------------------- PERFORMANCE / ANTI-LAG
    def _update_anti_lag_button_style(self) -> None:
        if not hasattr(self, "anti_lag_btn") or not self.winfo_exists():
            return
        on = bool(self.store.settings.continuous_anti_lag)
        style = neon_btn("green" if on else "amber")
        self.anti_lag_btn.configure(
            text="🚀 Giảm Lag: BẬT" if on else "🚀 Giảm Lag: TẮT",
            **style,
        )

    def _toggle_continuous_anti_lag(self) -> None:
        new_state = not bool(self.store.settings.continuous_anti_lag)
        self.store.settings.continuous_anti_lag = new_state
        self.store.settings.auto_trim_ram = new_state
        self.store.settings.auto_low_priority = new_state
        self.store.save_settings()

        if hasattr(self, "auto_trim_ram_var"):
            self.auto_trim_ram_var.set(new_state)
        if hasattr(self, "auto_low_prio_var"):
            self.auto_low_prio_var.set(new_state)
        self._update_anti_lag_button_style()

        if new_state:
            self.log("🚀 Đã BẬT chế độ Giảm Lag LIÊN TỤC (tự động tối ưu RAM + CPU mỗi 25s & đồng bộ đồ họa siêu nhẹ).")
            self._sync_low_spec_for_latest_roblox(silent=True)
            self._quick_boost_performance()
        else:
            self.log("Đã TẮT chế độ Giảm Lag liên tục.")

    def _sync_low_spec_for_latest_roblox(self, silent: bool = True) -> None:
        exe = self.launcher.find_roblox_executable(self.store.settings.custom_roblox_path)
        if not exe:
            return
        low_on, current_fps = self.optimizer.is_low_spec_enabled(exe)
        target_fps = int(self.store.settings.low_spec_fps or 15)
        if not low_on or current_fps != target_fps:
            ok, msg = self.optimizer.apply_low_spec_graphics(exe, target_fps=target_fps)
            if ok:
                self.after(
                    0,
                    lambda: self.low_spec_status_label.configure(
                        text=f"Trạng thái đồ họa Roblox: ● ĐANG BẬT CHẾ ĐỘ SIÊU NHẸ ({target_fps} FPS)",
                        text_color=COLORS["success"],
                    )
                    if hasattr(self, "low_spec_status_label") and self.winfo_exists()
                    else None,
                )
                if not silent:
                    self.log(f"🚀 {msg}")
                else:
                    self.log(f"🚀 Đã tự đồng bộ Chế độ Siêu Nhẹ ({target_fps} FPS) cho phiên bản Roblox mới nhất.", status_bar=False)

    def _schedule_auto_optimize(self) -> None:
        if not self.winfo_exists():
            return
        if self.store.settings.continuous_anti_lag:
            # Keep Low-Spec synced even if Roblox auto-updates to a new version folder
            threading.Thread(target=self._continuous_optimize_tick, daemon=True).start()
        elif self._last_processes:
            if self.store.settings.auto_low_priority:
                threading.Thread(
                    target=lambda: self.optimizer.set_roblox_low_priority(idle=False, min_uptime_sec=15.0),
                    daemon=True,
                ).start()
            if self.store.settings.auto_trim_ram:
                threading.Thread(target=self._silent_auto_trim, daemon=True).start()
        self.after(45000, self._schedule_auto_optimize)

    def _continuous_optimize_tick(self) -> None:
        self._sync_low_spec_for_latest_roblox(silent=True)
        if not self._last_processes:
            return
        if self.store.settings.auto_low_priority or self.store.settings.continuous_anti_lag:
            self.optimizer.set_roblox_low_priority(idle=False, min_uptime_sec=15.0)
        if self.store.settings.auto_trim_ram or self.store.settings.continuous_anti_lag:
            self._silent_auto_trim()

    def _silent_auto_trim(self) -> None:
        res = self.optimizer.trim_roblox_ram(
            min_uptime_sec=35.0,
            min_proc_mb=500.0,
            only_if_sys_ram_pct=82.0,
            max_procs_per_tick=1,
            per_pid_cooldown_sec=180.0,
            skip_foreground=True,
        )
        if res.processes_affected > 0 and (res.ram_before_mb - res.ram_after_mb) >= 35:
            self.log(f"⚡ Giảm Lag liên tục (nhẹ): {res.message}", status_bar=False)

    def _on_fps_selected(self, val: str) -> None:
        try:
            self.store.settings.low_spec_fps = int(val)
            self.store.save_settings()
        except ValueError:
            pass

    def _enable_low_spec_graphics(self) -> None:
        exe = self.launcher.find_roblox_executable(self.store.settings.custom_roblox_path)
        fps = int(self.fps_var.get() or 15)
        self.store.settings.low_spec_fps = fps
        self.store.save_settings()
        ok, msg = self.optimizer.apply_low_spec_graphics(exe, target_fps=fps)
        self.log(msg)
        if ok:
            self.low_spec_status_label.configure(
                text=f"Trạng thái đồ họa Roblox: ● ĐANG BẬT CHẾ ĐỘ SIÊU NHẸ ({fps} FPS)",
                text_color=COLORS["success"],
            )
            messagebox.showinfo("Đã bật Chế độ Siêu Nhẹ", msg)
        else:
            messagebox.showwarning("Không thể áp dụng", msg)

    def _disable_low_spec_graphics(self) -> None:
        exe = self.launcher.find_roblox_executable(self.store.settings.custom_roblox_path)
        ok, msg = self.optimizer.restore_default_graphics(exe)
        self.log(msg)
        if ok:
            self.low_spec_status_label.configure(
                text="Trạng thái đồ họa Roblox: ○ Mặc định (60 FPS, hiệu ứng đầy đủ — tốn nhiều CPU/GPU)",
                text_color=COLORS["text_secondary"],
            )
            messagebox.showinfo("Đã khôi phục", msg)
        else:
            messagebox.showwarning("Lỗi", msg)

    def _quick_boost_performance(self) -> None:
        def _worker() -> None:
            prio_cnt = self.optimizer.set_roblox_low_priority(idle=False)
            res = self.optimizer.trim_roblox_ram()
            if res.processes_affected == 0:
                self.log("Chưa có cửa sổ Roblox nào đang chạy để tối ưu RAM.")
            else:
                self.log(f"🚀 {res.message} (Đã hạ ưu tiên CPU cho {prio_cnt} cửa sổ)")
            self.after(0, self._refresh_processes_ui)

        threading.Thread(target=_worker, daemon=True).start()

    def _shrink_afk_windows(self) -> None:
        cnt = self.optimizer.shrink_all_roblox_windows(width=340, height=230)
        if cnt == 0:
            self.log("Không tìm thấy cửa sổ Roblox nào đang hiển thị để thu nhỏ.")
        else:
            self.log(f"📐 Đã thu nhỏ {cnt} cửa sổ Roblox về kích thước treo AFK (340×230) để giảm tải GPU.")

    def _boost_and_shrink_all(self) -> None:
        self._shrink_afk_windows()
        self._quick_boost_performance()

    # ---------------------------------------------------- STORAGE & CLEANER
    def _auto_clean_startup_worker(self) -> None:
        freed_mb, _ = self.storage_mgr.clean_logs_and_cache(include_downloads=False)
        if freed_mb > 0:
            self.log(f"🧹 Tự động dọn nhật ký & file tạm Roblox lúc khởi động: giải phóng {freed_mb:.1f} MB.")
        self._refresh_storage_stats_async()

    def _refresh_storage_stats_async(self) -> None:
        def _worker() -> None:
            stats = self.storage_mgr.get_stats()
            lines = []
            for st in stats:
                tag = f" [→ Đã chuyển sang Ổ D]" if st.is_redirected else " [Đang ở Ổ C]"
                if "ổ D" in st.label:
                    tag = ""
                lines.append(f"• {st.label}: {st.size_mb:,.1f} MB{tag}")
            text = "\n".join(lines)
            self.after(0, lambda t=text: self._update_disk_stats_label(t))

        threading.Thread(target=_worker, daemon=True).start()

    def _update_disk_stats_label(self, text: str) -> None:
        if self.winfo_exists() and hasattr(self, "disk_stats_label"):
            self.disk_stats_label.configure(text=text)

    def _clean_roblox_junk(self, include_downloads: bool = False) -> None:
        self._clear_logs()

        def _worker() -> None:
            freed_mb, skipped = self.storage_mgr.clean_logs_and_cache(include_downloads=include_downloads)
            skip_msg = f" (bỏ qua {skipped} file đang được Roblox sử dụng)" if skipped else ""
            self.log(f"🧹 Đã xóa nhật ký & cache Roblox — Giải phóng {freed_mb:,.1f} MB{skip_msg}.")
            self._refresh_storage_stats_async()

        threading.Thread(target=_worker, daemon=True).start()

    def _redirect_cache_to_d(self) -> None:
        procs = self.multi_mgr.list_roblox_processes()
        if procs:
            ans = messagebox.askyesno(
                "Cần đóng Roblox trước khi chuyển thư mục",
                f"Đang có {len(procs)} cửa sổ Roblox chạy nên một số file log/cache đang bị khóa.\n\n"
                "Bạn có muốn ĐÓNG tất cả Roblox rồi chuyển toàn bộ Cache & Log sang Ổ D ngay không?",
            )
            if not ans:
                return
            self.multi_mgr.kill_all_roblox()
            time.sleep(0.8)

        ok, msg = self.storage_mgr.redirect_to_app_drive()
        self.log(msg)
        self._refresh_storage_stats_async()
        self._refresh_processes_ui()
        if ok:
            messagebox.showinfo("Chuyển sang Ổ D thành công", msg)
        else:
            messagebox.showwarning("Chưa chuyển hết", msg)

    def _restore_cache_to_c(self) -> None:
        procs = self.multi_mgr.list_roblox_processes()
        if procs:
            messagebox.showwarning("Đang chạy Roblox", "Hãy đóng tất cả cửa sổ Roblox trước khi khôi phục thư mục về ổ C.")
            return
        ok, msg = self.storage_mgr.restore_to_c_drive()
        self.log(msg)
        self._refresh_storage_stats_async()
        if ok:
            messagebox.showinfo("Đã khôi phục", msg)
        else:
            messagebox.showwarning("Lỗi khôi phục", msg)

    def _browse_roblox_exe(self) -> None:
        chosen = filedialog.askopenfilename(
            title="Chọn file RobloxPlayerBeta.exe",
            filetypes=[("Roblox Executable", "*.exe"), ("All files", "*.*")],
        )
        if chosen:
            self.custom_path_entry.delete(0, "end")
            self.custom_path_entry.insert(0, chosen)
            self._save_custom_roblox_path()

    def _save_custom_roblox_path(self) -> None:
        path_val = self.custom_path_entry.get().strip()
        self.store.settings.custom_roblox_path = path_val
        self.store.save_settings()
        detected = self.launcher.find_roblox_executable(path_val)
        self.detected_path_label.configure(
            text=f"Đang dùng: {detected if detected else 'Chưa phát hiện (sẽ dùng giao thức roblox-player:)'}",
            text_color=COLORS["success"] if detected else COLORS["warning"],
        )
        self.log(f"Đã cập nhật đường dẫn Roblox: {detected or 'Mặc định hệ thống'}")

    # ------------------------------------------------------------- SHUTDOWN
    def report_callback_exception(self, exc, val, tb) -> None:  # type: ignore[override]
        self.log(f"⚠ Bắt được lỗi nội bộ (phần mềm vẫn tiếp tục chạy): {val}")

    def _on_close(self, force: bool = False) -> None:
        if not force and (self._last_processes or self.store.settings.keep_alive_auto_rejoin):
            running_cnt = len(self._last_processes)
            ans = messagebox.askyesno(
                "Xác nhận tắt phần mềm",
                f"Hiện đang có {running_cnt} cửa sổ Roblox chạy (hoặc chế độ Giữ Acc đang bật).\n"
                "Nếu tắt phần mềm quản lý, Multi-Instance và chế độ tự mở lại sẽ tạm dừng.\n\n"
                "Bạn có chắc chắn muốn tắt phần mềm không?",
            )
            if not ans:
                return
        if self.store.settings.auto_clean_logs_on_exit:
            try:
                self.storage_mgr.clean_logs_and_cache(include_downloads=False)
            except Exception:
                pass
        self.multi_mgr.disable()
        self.destroy()

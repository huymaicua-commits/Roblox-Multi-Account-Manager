"""Modal dialogs: Add by Cookie (single/bulk), Quick Login (6-char code), and Edit Account."""

from __future__ import annotations

import threading
import time
import webbrowser
from typing import Callable

import customtkinter as ctk

from core.roblox_api import (
    AccountInspectReport,
    QuickLoginSession,
    RobloxAPI,
    RobloxAPIError,
    normalize_cookie,
    parse_game_input,
)
from core.storage import Account
from ui.theme import COLORS, FONT_FAMILY


class AddCookieDialog(ctk.CTkToplevel):
    """Dialog to add one or multiple accounts by pasting .ROBLOSECURITY cookies."""

    def __init__(
        self,
        parent: ctk.CTk,
        api: RobloxAPI,
        groups: list[str],
        on_accounts_added: Callable[[list[Account]], None],
    ) -> None:
        super().__init__(parent)
        self.api = api
        self.on_accounts_added = on_accounts_added
        self._busy = False

        self.title("Thêm tài khoản bằng Cookie (.ROBLOSECURITY)")
        self.geometry("640x520")
        self.resizable(False, False)
        self.configure(fg_color=COLORS["bg_surface"])
        self.transient(parent)
        self.grab_set()

        self._build_ui(groups)
        self._center_on_parent(parent)

    def _center_on_parent(self, parent: ctk.CTk) -> None:
        self.update_idletasks()
        px = parent.winfo_x() + (parent.winfo_width() - self.winfo_width()) // 2
        py = parent.winfo_y() + (parent.winfo_height() - self.winfo_height()) // 2
        self.geometry(f"+{max(40, px)}+{max(40, py)}")

    def _build_ui(self, groups: list[str]) -> None:
        container = ctk.CTkFrame(self, fg_color="transparent")
        container.pack(fill="both", expand=True, padx=20, pady=18)

        ctk.CTkLabel(
            container,
            text="Thêm tài khoản Roblox bằng Cookie",
            font=(FONT_FAMILY, 18, "bold"),
            text_color=COLORS["text_primary"],
        ).pack(anchor="w")

        guide_box = ctk.CTkFrame(container, fg_color=COLORS["bg_card"], corner_radius=10)
        guide_box.pack(fill="x", pady=(10, 12))
        guide_text = (
            "Cách lấy Cookie nhanh trên Chrome / Edge:\n"
            "1. Đăng nhập Roblox trên trình duyệt → nhấn F12 → chọn tab Application (Ứng dụng).\n"
            "2. Mục Storage → Cookies → https://www.roblox.com → tìm dòng .ROBLOSECURITY.\n"
            "3. Copy toàn bộ Value (bắt đầu bằng _|WARNING:-DO-NOT-SHARE...) rồi dán vào ô dưới.\n"
            "• Mẹo: Có thể dán NHIỀU dòng (mỗi dòng 1 cookie hoặc dạng user:pass:cookie) để thêm hàng loạt!"
        )
        ctk.CTkLabel(
            guide_box,
            text=guide_text,
            font=(FONT_FAMILY, 12),
            text_color=COLORS["text_secondary"],
            justify="left",
            anchor="w",
        ).pack(fill="x", padx=12, pady=10)

        # Group & note row
        meta_row = ctk.CTkFrame(container, fg_color="transparent")
        meta_row.pack(fill="x", pady=(0, 8))

        ctk.CTkLabel(
            meta_row,
            text="Nhóm:",
            font=(FONT_FAMILY, 12, "bold"),
            text_color=COLORS["text_primary"],
        ).pack(side="left", padx=(0, 6))

        self.group_combo = ctk.CTkComboBox(
            meta_row,
            values=groups or ["Mặc định"],
            width=180,
            fg_color=COLORS["bg_input"],
            border_color=COLORS["border"],
        )
        self.group_combo.set("Mặc định")
        self.group_combo.pack(side="left", padx=(0, 16))

        ctk.CTkLabel(
            meta_row,
            text="Ghi chú:",
            font=(FONT_FAMILY, 12, "bold"),
            text_color=COLORS["text_primary"],
        ).pack(side="left", padx=(0, 6))

        self.note_entry = ctk.CTkEntry(
            meta_row,
            placeholder_text="VD: Acc farm chính, Acc clone 1...",
            fg_color=COLORS["bg_input"],
            border_color=COLORS["border"],
        )
        self.note_entry.pack(side="left", fill="x", expand=True)

        ctk.CTkLabel(
            container,
            text="Dán Cookie .ROBLOSECURITY (mỗi dòng 1 tài khoản):",
            font=(FONT_FAMILY, 12, "bold"),
            text_color=COLORS["text_primary"],
        ).pack(anchor="w", pady=(4, 4))

        self.cookie_box = ctk.CTkTextbox(
            container,
            height=175,
            fg_color=COLORS["bg_input"],
            border_color=COLORS["border"],
            border_width=1,
            font=("Consolas", 11),
            text_color=COLORS["text_primary"],
        )
        self.cookie_box.pack(fill="both", expand=True)

        self.status_label = ctk.CTkLabel(
            container,
            text="Cookie sẽ được mã hóa an toàn bằng Windows DPAPI trên máy bạn.",
            font=(FONT_FAMILY, 12),
            text_color=COLORS["text_secondary"],
            anchor="w",
        )
        self.status_label.pack(fill="x", pady=(8, 10))

        btn_row = ctk.CTkFrame(container, fg_color="transparent")
        btn_row.pack(fill="x")

        self.cancel_btn = ctk.CTkButton(
            btn_row,
            text="Hủy",
            width=100,
            fg_color=COLORS["neutral_btn"],
            hover_color=COLORS["neutral_btn_hover"],
            command=self.destroy,
        )
        self.cancel_btn.pack(side="right", padx=(8, 0))

        self.submit_btn = ctk.CTkButton(
            btn_row,
            text="Kiểm tra & Thêm tài khoản",
            width=210,
            fg_color=COLORS["success"],
            hover_color=COLORS["success_hover"],
            font=(FONT_FAMILY, 13, "bold"),
            command=self._start_import,
        )
        self.submit_btn.pack(side="right")

    def _start_import(self) -> None:
        if self._busy:
            return
        raw_text = self.cookie_box.get("1.0", "end").strip()
        lines = [ln.strip() for ln in raw_text.splitlines() if ln.strip()]
        if not lines:
            self.status_label.configure(
                text="⚠ Vui lòng dán ít nhất 1 Cookie .ROBLOSECURITY.",
                text_color=COLORS["warning"],
            )
            return

        group = self.group_combo.get().strip() or "Mặc định"
        note = self.note_entry.get().strip()

        self._busy = True
        self.submit_btn.configure(state="disabled", text="Đang xác thực với Roblox...")
        self.status_label.configure(
            text=f"Đang kiểm tra {len(lines)} cookie...",
            text_color=COLORS["primary"],
        )

        threading.Thread(
            target=self._worker_validate,
            args=(lines, group, note),
            daemon=True,
        ).start()

    def _worker_validate(self, lines: list[str], group: str, note: str) -> None:
        added: list[Account] = []
        errors: list[str] = []

        for idx, line in enumerate(lines, start=1):
            cookie = normalize_cookie(line)
            if not cookie:
                errors.append(f"Dòng {idx}: Cookie rỗng")
                continue
            try:
                info = self.api.validate_cookie(cookie)
                acc = Account(
                    user_id=info.user_id,
                    username=info.username,
                    display_name=info.display_name,
                    cookie=cookie,
                    group=group,
                    note=note,
                    valid=True,
                    last_checked=time.time(),
                )
                added.append(acc)
            except RobloxAPIError as exc:
                errors.append(f"Dòng {idx}: {exc}")

        self.after(0, lambda: self._finish_import(added, errors))

    def _finish_import(self, added: list[Account], errors: list[str]) -> None:
        self._busy = False
        self.submit_btn.configure(state="normal", text="Kiểm tra & Thêm tài khoản")

        if added:
            self.on_accounts_added(added)

        if errors and not added:
            self.status_label.configure(
                text=f"✕ Thất bại: {errors[0]}",
                text_color=COLORS["danger"],
            )
            return

        if errors and added:
            self.status_label.configure(
                text=f"✓ Đã thêm {len(added)} tài khoản | ⚠ Lỗi {len(errors)} dòng ({errors[0]})",
                text_color=COLORS["warning"],
            )
            return

        self.destroy()


class QuickLoginDialog(ctk.CTkToplevel):
    """Official Roblox Quick Login (6-character code) flow — no password or DevTools needed."""

    def __init__(
        self,
        parent: ctk.CTk,
        api: RobloxAPI,
        groups: list[str],
        on_account_added: Callable[[Account], None],
    ) -> None:
        super().__init__(parent)
        self.api = api
        self.on_account_added = on_account_added
        self._session: QuickLoginSession | None = None
        self._raw_code: str = ""
        self._stop_event = threading.Event()

        self.title("Đăng nhập nhanh (Roblox Quick Login)")
        self.geometry("540x465")
        self.resizable(False, False)
        self.configure(fg_color=COLORS["bg_surface"])
        self.transient(parent)
        self.grab_set()
        self.protocol("WM_DELETE_WINDOW", self._on_close)

        self._build_ui(groups)
        self._center_on_parent(parent)
        self._request_new_code()

    def _center_on_parent(self, parent: ctk.CTk) -> None:
        self.update_idletasks()
        px = parent.winfo_x() + (parent.winfo_width() - self.winfo_width()) // 2
        py = parent.winfo_y() + (parent.winfo_height() - self.winfo_height()) // 2
        self.geometry(f"+{max(40, px)}+{max(40, py)}")

    def _build_ui(self, groups: list[str]) -> None:
        container = ctk.CTkFrame(self, fg_color="transparent")
        container.pack(fill="both", expand=True, padx=22, pady=18)

        ctk.CTkLabel(
            container,
            text="⚡ Đăng nhập nhanh bằng mã 6 ký tự",
            font=(FONT_FAMILY, 18, "bold"),
            text_color=COLORS["text_primary"],
        ).pack(anchor="w")

        ctk.CTkLabel(
            container,
            text=(
                "Không cần nhập mật khẩu, không cần mở F12! Trên trình duyệt hoặc điện thoại\n"
                "đã đăng nhập tài khoản Roblox, vào Cài đặt → Đăng nhập nhanh (Quick Login)\n"
                "rồi nhập mã bên dưới và bấm Xác nhận:"
            ),
            font=(FONT_FAMILY, 12),
            text_color=COLORS["text_secondary"],
            justify="left",
        ).pack(anchor="w", pady=(6, 12))

        code_card = ctk.CTkFrame(
            container,
            fg_color=COLORS["bg_card"],
            border_color=COLORS["primary"],
            border_width=2,
            corner_radius=12,
        )
        code_card.pack(fill="x", pady=(0, 12))

        code_row = ctk.CTkFrame(code_card, fg_color="transparent")
        code_row.pack(pady=(14, 4))

        self.code_label = ctk.CTkLabel(
            code_row,
            text="Đang tạo mã...",
            font=("Consolas", 34, "bold"),
            text_color=COLORS["text_primary"],
            cursor="hand2",
        )
        self.code_label.pack(side="left", padx=(0, 14))
        self.code_label.bind("<Button-1>", lambda _e: self._copy_code())

        self.copy_btn = ctk.CTkButton(
            code_row,
            text="📋 Copy mã",
            width=115,
            height=36,
            fg_color=COLORS["success"],
            hover_color=COLORS["success_hover"],
            font=(FONT_FAMILY, 13, "bold"),
            state="disabled",
            command=self._copy_code,
        )
        self.copy_btn.pack(side="left")

        self.status_label = ctk.CTkLabel(
            code_card,
            text="Đang kết nối tới máy chủ Roblox...",
            font=(FONT_FAMILY, 12),
            text_color=COLORS["text_secondary"],
        )
        self.status_label.pack(pady=(2, 14))

        # Group / Note options
        opt_row = ctk.CTkFrame(container, fg_color="transparent")
        opt_row.pack(fill="x", pady=(4, 12))

        ctk.CTkLabel(opt_row, text="Nhóm:", font=(FONT_FAMILY, 12, "bold")).pack(side="left", padx=(0, 6))
        self.group_combo = ctk.CTkComboBox(
            opt_row,
            values=groups or ["Mặc định"],
            width=150,
            fg_color=COLORS["bg_input"],
            border_color=COLORS["border"],
        )
        self.group_combo.set("Mặc định")
        self.group_combo.pack(side="left", padx=(0, 12))

        ctk.CTkLabel(opt_row, text="Ghi chú:", font=(FONT_FAMILY, 12, "bold")).pack(side="left", padx=(0, 6))
        self.note_entry = ctk.CTkEntry(
            opt_row,
            placeholder_text="Tùy chọn",
            fg_color=COLORS["bg_input"],
            border_color=COLORS["border"],
        )
        self.note_entry.pack(side="left", fill="x", expand=True)

        # Quick link to Roblox Quick Login web page
        action_row = ctk.CTkFrame(container, fg_color="transparent")
        action_row.pack(fill="x", pady=(4, 12))

        ctk.CTkButton(
            action_row,
            text="🌐 Copy mã & Mở trang Roblox",
            fg_color=COLORS["primary"],
            hover_color=COLORS["primary_hover"],
            font=(FONT_FAMILY, 12, "bold"),
            command=self._copy_and_open_roblox,
        ).pack(side="left", fill="x", expand=True, padx=(0, 8))

        self.refresh_btn = ctk.CTkButton(
            action_row,
            text="↻ Tạo mã mới",
            width=130,
            fg_color=COLORS["neutral_btn"],
            hover_color=COLORS["neutral_btn_hover"],
            command=self._request_new_code,
        )
        self.refresh_btn.pack(side="right")

        ctk.CTkButton(
            container,
            text="Đóng",
            width=100,
            fg_color=COLORS["neutral_btn"],
            hover_color=COLORS["neutral_btn_hover"],
            command=self._on_close,
        ).pack(side="right")

    def _on_close(self) -> None:
        self._stop_event.set()
        self.destroy()

    def _request_new_code(self) -> None:
        self._stop_event.set()
        self._stop_event = threading.Event()
        self._raw_code = ""
        self.code_label.configure(text="Đang tạo mã...")
        self.copy_btn.configure(state="disabled", text="📋 Copy mã")
        self.status_label.configure(
            text="Đang yêu cầu mã Quick Login từ Roblox...",
            text_color=COLORS["primary"],
        )
        self.refresh_btn.configure(state="disabled")
        stop_ev = self._stop_event
        threading.Thread(target=self._worker_flow, args=(stop_ev,), daemon=True).start()

    def _copy_code(self, auto: bool = False) -> None:
        if not self._raw_code or not self.winfo_exists():
            return
        try:
            self.clipboard_clear()
            self.clipboard_append(self._raw_code)
            self.update_idletasks()
        except Exception:
            return

        self.copy_btn.configure(text="✓ Đã copy!")
        if auto:
            self.status_label.configure(
                text=f"✓ Đã tự động copy mã ({self._raw_code}) — chỉ cần Ctrl+V dán vào trang Roblox!",
                text_color=COLORS["success"],
            )
        else:
            self.status_label.configure(
                text=f"✓ Đã copy mã ({self._raw_code}) vào clipboard — dán (Ctrl+V) để xác nhận!",
                text_color=COLORS["success"],
            )

        def _reset_btn() -> None:
            if self.winfo_exists() and self._raw_code:
                self.copy_btn.configure(text="📋 Copy mã")

        self.after(1800, _reset_btn)

    def _copy_and_open_roblox(self) -> None:
        if self._raw_code:
            self._copy_code(auto=False)
        webbrowser.open("https://www.roblox.com/crossdevicelogin/ConfirmCode")

    def _worker_flow(self, stop_ev: threading.Event) -> None:
        try:
            session = self.api.create_quick_login()
        except RobloxAPIError as exc:
            self.after(0, lambda: self._show_error(str(exc)))
            return

        self._session = session
        formatted_code = (
            f"{session.code[:3]}-{session.code[3:]}"
            if len(session.code) == 6
            else session.code
        )
        self.after(0, lambda raw=session.code, fmt=formatted_code: self._show_code(raw, fmt))

        # Poll until validated / cancelled / expired / closed
        deadline = time.time() + 290.0
        while not stop_ev.is_set() and time.time() < deadline:
            time.sleep(2.5)
            if stop_ev.is_set():
                return
            try:
                status = self.api.poll_quick_login_status(session)
            except RobloxAPIError:
                continue

            if status == "UserLinked":
                self.after(
                    0,
                    lambda: self.status_label.configure(
                        text="✓ Đã nhập mã! Hãy bấm 'Xác nhận đăng nhập' trên điện thoại/trình duyệt...",
                        text_color=COLORS["warning"],
                    ),
                )
            elif status == "Validated":
                self.after(
                    0,
                    lambda: self.status_label.configure(
                        text="✓ Đã xác nhận! Đang lấy thông tin tài khoản...",
                        text_color=COLORS["success"],
                    ),
                )
                try:
                    cookie = self.api.redeem_quick_login(session)
                    user = self.api.validate_cookie(cookie)
                    acc = Account(
                        user_id=user.user_id,
                        username=user.username,
                        display_name=user.display_name,
                        cookie=cookie,
                        group=self.group_combo.get().strip() or "Mặc định",
                        note=self.note_entry.get().strip(),
                        valid=True,
                        last_checked=time.time(),
                    )
                    self.after(0, lambda a=acc: self._complete_success(a))
                except RobloxAPIError as exc:
                    self.after(0, lambda e=str(exc): self._show_error(e))
                return
            elif status in ("Cancelled", "Expired"):
                msg = "Mã đã bị hủy." if status == "Cancelled" else "Mã đã hết hạn. Hãy bấm Tạo mã mới."
                self.after(0, lambda m=msg: self._show_error(m))
                return

        if not stop_ev.is_set():
            self.after(0, lambda: self._show_error("Mã đã hết hạn. Vui lòng bấm 'Tạo mã mới'."))

    def _show_code(self, raw_code: str, formatted_code: str) -> None:
        if not self.winfo_exists():
            return
        self._raw_code = raw_code
        self.code_label.configure(text=formatted_code)
        self.copy_btn.configure(state="normal", text="📋 Copy mã")
        self.refresh_btn.configure(state="normal")
        self._copy_code(auto=True)

    def _show_error(self, message: str) -> None:
        if not self.winfo_exists():
            return
        self._raw_code = ""
        self.code_label.configure(text="---")
        self.copy_btn.configure(state="disabled", text="📋 Copy mã")
        self.status_label.configure(text=f"⚠ {message}", text_color=COLORS["danger"])
        self.refresh_btn.configure(state="normal")

    def _complete_success(self, account: Account) -> None:
        if not self.winfo_exists():
            return
        self._stop_event.set()
        self.on_account_added(account)
        self.destroy()


class EditAccountDialog(ctk.CTkToplevel):
    """Dialog to edit an account's group, note, or update its cookie."""

    def __init__(
        self,
        parent: ctk.CTk,
        account: Account,
        groups: list[str],
        api: RobloxAPI,
        on_saved: Callable[[Account], None],
    ) -> None:
        super().__init__(parent)
        self.account = account
        self.api = api
        self.on_saved = on_saved

        self.title(f"Chỉnh sửa @{account.username}")
        self.geometry("480x350")
        self.resizable(False, False)
        self.configure(fg_color=COLORS["bg_surface"])
        self.transient(parent)
        self.grab_set()

        self._build_ui(groups)
        self._center_on_parent(parent)

    def _center_on_parent(self, parent: ctk.CTk) -> None:
        self.update_idletasks()
        px = parent.winfo_x() + (parent.winfo_width() - self.winfo_width()) // 2
        py = parent.winfo_y() + (parent.winfo_height() - self.winfo_height()) // 2
        self.geometry(f"+{max(40, px)}+{max(40, py)}")

    def _build_ui(self, groups: list[str]) -> None:
        container = ctk.CTkFrame(self, fg_color="transparent")
        container.pack(fill="both", expand=True, padx=20, pady=18)

        ctk.CTkLabel(
            container,
            text=f"{self.account.display_name} (@{self.account.username})",
            font=(FONT_FAMILY, 16, "bold"),
            text_color=COLORS["text_primary"],
        ).pack(anchor="w")

        ctk.CTkLabel(
            container,
            text=f"User ID: {self.account.user_id}",
            font=(FONT_FAMILY, 12),
            text_color=COLORS["text_secondary"],
        ).pack(anchor="w", pady=(0, 12))

        ctk.CTkLabel(container, text="Nhóm:", font=(FONT_FAMILY, 12, "bold")).pack(anchor="w")
        self.group_combo = ctk.CTkComboBox(
            container,
            values=groups or ["Mặc định"],
            fg_color=COLORS["bg_input"],
            border_color=COLORS["border"],
        )
        self.group_combo.set(self.account.group or "Mặc định")
        self.group_combo.pack(fill="x", pady=(4, 10))

        ctk.CTkLabel(container, text="Ghi chú:", font=(FONT_FAMILY, 12, "bold")).pack(anchor="w")
        self.note_entry = ctk.CTkEntry(
            container,
            fg_color=COLORS["bg_input"],
            border_color=COLORS["border"],
        )
        self.note_entry.insert(0, self.account.note)
        self.note_entry.pack(fill="x", pady=(4, 10))

        ctk.CTkLabel(
            container,
            text="Cập nhật Cookie mới (để trống nếu giữ nguyên):",
            font=(FONT_FAMILY, 12, "bold"),
        ).pack(anchor="w")
        self.cookie_entry = ctk.CTkEntry(
            container,
            placeholder_text="Dán .ROBLOSECURITY mới nếu cookie cũ hết hạn...",
            show="*",
            fg_color=COLORS["bg_input"],
            border_color=COLORS["border"],
        )
        self.cookie_entry.pack(fill="x", pady=(4, 8))

        self.status_label = ctk.CTkLabel(
            container,
            text="",
            font=(FONT_FAMILY, 12),
            text_color=COLORS["warning"],
        )
        self.status_label.pack(anchor="w", pady=(0, 8))

        btn_row = ctk.CTkFrame(container, fg_color="transparent")
        btn_row.pack(fill="x", side="bottom")

        ctk.CTkButton(
            btn_row,
            text="Hủy",
            width=90,
            fg_color=COLORS["neutral_btn"],
            hover_color=COLORS["neutral_btn_hover"],
            command=self.destroy,
        ).pack(side="right", padx=(8, 0))

        self.save_btn = ctk.CTkButton(
            btn_row,
            text="Lưu thay đổi",
            width=140,
            fg_color=COLORS["primary"],
            hover_color=COLORS["primary_hover"],
            font=(FONT_FAMILY, 13, "bold"),
            command=self._save,
        )
        self.save_btn.pack(side="right")

    def _save(self) -> None:
        new_group = self.group_combo.get().strip() or "Mặc định"
        new_note = self.note_entry.get().strip()
        new_cookie_raw = self.cookie_entry.get().strip()

        if not new_cookie_raw:
            self.account.group = new_group
            self.account.note = new_note
            self.on_saved(self.account)
            self.destroy()
            return

        self.save_btn.configure(state="disabled", text="Đang kiểm tra...")
        self.status_label.configure(text="Đang xác thực cookie mới...", text_color=COLORS["primary"])
        threading.Thread(
            target=self._validate_and_save,
            args=(new_group, new_note, new_cookie_raw),
            daemon=True,
        ).start()

    def _validate_and_save(self, group: str, note: str, raw_cookie: str) -> None:
        cookie = normalize_cookie(raw_cookie)
        try:
            info = self.api.validate_cookie(cookie)
        except RobloxAPIError as exc:
            self.after(0, lambda: self._save_failed(str(exc)))
            return

        self.account.user_id = info.user_id
        self.account.username = info.username
        self.account.display_name = info.display_name
        self.account.cookie = cookie
        self.account.group = group
        self.account.note = note
        self.account.valid = True
        self.account.last_checked = time.time()
        self.after(0, self._save_ok)

    def _save_failed(self, msg: str) -> None:
        self.save_btn.configure(state="normal", text="Lưu thay đổi")
        self.status_label.configure(text=f"✕ {msg}", text_color=COLORS["danger"])

    def _save_ok(self) -> None:
        self.on_saved(self.account)
        self.destroy()


class AccountInspectorDialog(ctk.CTkToplevel):
    """Inspects an account's Robux, Inventory, and per-game GamePasses & Badges."""

    def __init__(
        self,
        parent: ctk.CTk,
        account: Account,
        api: RobloxAPI,
        initial_place_input: str,
        on_note_saved: Callable[[Account], None],
    ) -> None:
        super().__init__(parent)
        self.account = account
        self.api = api
        self.on_note_saved = on_note_saved
        self._loading = False

        self.title(f"📦 Kiểm tra đồ & Tiến độ — @{account.username}")
        self.geometry("760x620")
        self.minsize(680, 540)
        self.configure(fg_color=COLORS["bg_surface"])
        self.transient(parent)
        self.grab_set()

        self._build_ui(initial_place_input)
        self._center_on_parent(parent)
        self._start_inspect()

    def _center_on_parent(self, parent: ctk.CTk) -> None:
        self.update_idletasks()
        px = parent.winfo_x() + (parent.winfo_width() - self.winfo_width()) // 2
        py = parent.winfo_y() + (parent.winfo_height() - self.winfo_height()) // 2
        self.geometry(f"+{max(30, px)}+{max(30, py)}")

    def _build_ui(self, initial_place_input: str) -> None:
        root = ctk.CTkFrame(self, fg_color="transparent")
        root.pack(fill="both", expand=True, padx=18, pady=16)

        # Header
        head = ctk.CTkFrame(root, fg_color="transparent")
        head.pack(fill="x", pady=(0, 10))

        ctk.CTkLabel(
            head,
            text=f"📦 {self.account.display_name} (@{self.account.username})",
            font=(FONT_FAMILY, 17, "bold"),
            text_color=COLORS["text_primary"],
        ).pack(side="left")

        self.meta_label = ctk.CTkLabel(
            head,
            text=f"ID: {self.account.user_id}",
            font=(FONT_FAMILY, 12),
            text_color=COLORS["text_secondary"],
        )
        self.meta_label.pack(side="right")

        # Game ID input bar
        game_bar = ctk.CTkFrame(root, fg_color=COLORS["bg_card"], corner_radius=10)
        game_bar.pack(fill="x", pady=(0, 10))

        gb_inner = ctk.CTkFrame(game_bar, fg_color="transparent")
        gb_inner.pack(fill="x", padx=12, pady=10)

        ctk.CTkLabel(
            gb_inner,
            text="ID Game / Link:",
            font=(FONT_FAMILY, 12, "bold"),
            text_color=COLORS["text_primary"],
        ).pack(side="left", padx=(0, 8))

        self.place_entry = ctk.CTkEntry(
            gb_inner,
            placeholder_text="Nhập Place ID (VD: 2753915549) hoặc link game Roblox...",
            height=32,
            fg_color=COLORS["bg_input"],
            border_color=COLORS["border"],
        )
        if initial_place_input:
            self.place_entry.insert(0, initial_place_input)
        self.place_entry.pack(side="left", fill="x", expand=True, padx=(0, 8))

        self.scan_btn = ctk.CTkButton(
            gb_inner,
            text="🔍 Kiểm tra đồ",
            width=130,
            height=32,
            fg_color=COLORS["primary"],
            hover_color=COLORS["primary_hover"],
            font=(FONT_FAMILY, 12, "bold"),
            command=self._start_inspect,
        )
        self.scan_btn.pack(side="left")

        self.status_label = ctk.CTkLabel(
            root,
            text="Đang tải dữ liệu từ Roblox...",
            font=(FONT_FAMILY, 12),
            text_color=COLORS["primary"],
            anchor="w",
        )
        self.status_label.pack(fill="x", pady=(0, 8))

        # 4 Summary KPI cards
        kpi_row = ctk.CTkFrame(root, fg_color="transparent")
        kpi_row.pack(fill="x", pady=(0, 10))
        kpi_row.grid_columnconfigure((0, 1, 2, 3), weight=1, uniform="kpi")

        self.kpi_robux = self._make_kpi_card(kpi_row, 0, "💰 Robux", "...")
        self.kpi_passes = self._make_kpi_card(kpi_row, 1, "🎟 GamePass (Game)", "...")
        self.kpi_badges = self._make_kpi_card(kpi_row, 2, "🏅 Huy hiệu (Game)", "...")
        self.kpi_items = self._make_kpi_card(kpi_row, 3, "💎 Limited / Avatar", "...")

        # Tabs inside inspector
        self.tabs = ctk.CTkTabview(
            root,
            fg_color=COLORS["bg_root"],
            segmented_button_fg_color=COLORS["bg_card"],
            segmented_button_selected_color=COLORS["primary"],
            corner_radius=10,
        )
        self.tabs.pack(fill="both", expand=True, pady=(0, 10))

        self.tab_passes = self.tabs.add("🎟 GamePass trong game")
        self.tab_badges = self.tabs.add("🏅 Huy hiệu / Tiến độ")
        self.tab_inv = self.tabs.add("💎 Limited & Kho Avatar")
        self.tab_note = self.tabs.add("📝 Ghi chú Level / Đồ nội bộ")

        self.passes_scroll = ctk.CTkScrollableFrame(self.tab_passes, fg_color="transparent")
        self.passes_scroll.pack(fill="both", expand=True, padx=4, pady=4)

        self.badges_scroll = ctk.CTkScrollableFrame(self.tab_badges, fg_color="transparent")
        self.badges_scroll.pack(fill="both", expand=True, padx=4, pady=4)

        self.inv_scroll = ctk.CTkScrollableFrame(self.tab_inv, fg_color="transparent")
        self.inv_scroll.pack(fill="both", expand=True, padx=4, pady=4)

        self._build_note_tab()

        # Bottom close button
        footer = ctk.CTkFrame(root, fg_color="transparent")
        footer.pack(fill="x")

        ctk.CTkLabel(
            footer,
            text="Lưu ý: GamePass, Huy hiệu, Robux và Kho Avatar lấy trực tiếp từ API chính thức của Roblox.",
            font=(FONT_FAMILY, 11),
            text_color=COLORS["text_muted"],
        ).pack(side="left")

        ctk.CTkButton(
            footer,
            text="Đóng",
            width=95,
            fg_color=COLORS["neutral_btn"],
            hover_color=COLORS["neutral_btn_hover"],
            command=self.destroy,
        ).pack(side="right")

    def _make_kpi_card(self, parent: ctk.CTkFrame, col: int, title: str, value: str) -> ctk.CTkLabel:
        card = ctk.CTkFrame(
            parent,
            fg_color=COLORS["bg_card"],
            border_color=COLORS["border"],
            border_width=1,
            corner_radius=10,
        )
        card.grid(row=0, column=col, sticky="nsew", padx=(0 if col == 0 else 6, 0))
        ctk.CTkLabel(
            card,
            text=title,
            font=(FONT_FAMILY, 11),
            text_color=COLORS["text_secondary"],
        ).pack(anchor="w", padx=10, pady=(8, 2))
        val_lbl = ctk.CTkLabel(
            card,
            text=value,
            font=(FONT_FAMILY, 14, "bold"),
            text_color=COLORS["text_primary"],
        )
        val_lbl.pack(anchor="w", padx=10, pady=(0, 8))
        return val_lbl

    def _build_note_tab(self) -> None:
        box = ctk.CTkFrame(self.tab_note, fg_color="transparent")
        box.pack(fill="both", expand=True, padx=10, pady=10)

        ctk.CTkLabel(
            box,
            text=(
                "Lưu ý về Level / Trái / Pet / Tiền trong game:\n"
                "Các chỉ số lưu trong DataStore nội bộ của từng game (ví dụ: Level Blox Fruits, Beli, Trái ác quỷ, Pet...)\n"
                "không được Roblox công khai qua Web API. Bạn có thể xem tiến độ qua tab Huy hiệu & GamePass,\n"
                "hoặc ghi chú nhanh chỉ số của tài khoản vào ô bên dưới để hiển thị ngay trên danh sách tài khoản:"
            ),
            font=(FONT_FAMILY, 12),
            text_color=COLORS["text_secondary"],
            justify="left",
            anchor="w",
        ).pack(fill="x", pady=(0, 10))

        self.note_text = ctk.CTkTextbox(
            box,
            height=110,
            fg_color=COLORS["bg_input"],
            border_color=COLORS["border"],
            border_width=1,
            font=(FONT_FAMILY, 12),
        )
        if self.account.note:
            self.note_text.insert("1.0", self.account.note)
        self.note_text.pack(fill="x", pady=(0, 10))

        ctk.CTkButton(
            box,
            text="💾 Lưu ghi chú lên tài khoản",
            width=210,
            fg_color=COLORS["success"],
            hover_color=COLORS["success_hover"],
            font=(FONT_FAMILY, 12, "bold"),
            command=self._save_note,
        ).pack(anchor="e")

    def _save_note(self) -> None:
        self.account.note = self.note_text.get("1.0", "end").strip().replace("\n", " | ")
        self.on_note_saved(self.account)
        self.status_label.configure(
            text="✓ Đã lưu ghi chú Level / Đồ nội bộ lên thẻ tài khoản!",
            text_color=COLORS["success"],
        )

    def _start_inspect(self) -> None:
        if self._loading:
            return
        raw_input = self.place_entry.get().strip()
        parsed = parse_game_input(raw_input)
        place_id = parsed.place_id

        self._loading = True
        self.scan_btn.configure(state="disabled", text="Đang quét...")
        target_msg = f" theo Place ID {place_id}" if place_id else " (chưa nhập ID Game — chỉ quét kho chung)"
        self.status_label.configure(
            text=f"⏳ Đang lấy dữ liệu @{self.account.username}{target_msg}...",
            text_color=COLORS["primary"],
        )

        threading.Thread(
            target=self._worker_inspect,
            args=(place_id,),
            daemon=True,
        ).start()

    def _worker_inspect(self, place_id: str) -> None:
        report = self.api.inspect_account(
            cookie=self.account.cookie,
            user_id=self.account.user_id,
            place_id=place_id,
        )
        self.after(0, lambda: self._render_report(report))

    def _render_report(self, report: AccountInspectReport) -> None:
        if not self.winfo_exists():
            return
        self._loading = False
        self.scan_btn.configure(state="normal", text="🔍 Kiểm tra đồ")

        # Update header meta
        meta_parts = [f"ID: {self.account.user_id}"]
        if report.created:
            meta_parts.append(f"Tạo: {report.created}")
        meta_parts.append(report.presence_text)
        self.meta_label.configure(text="  •  ".join(meta_parts))

        # KPI 1: Robux
        if report.robux is not None:
            prem = " (Premium)" if report.has_premium else ""
            self.kpi_robux.configure(text=f"{report.robux:,} R${prem}", text_color=COLORS["success"])
        else:
            self.kpi_robux.configure(text="Không đọc được", text_color=COLORS["text_muted"])

        # KPI 2: GamePasses
        owned_passes = [p for p in report.game_passes if p.is_owned]
        if report.place_id:
            total_pass_val = sum((p.price or 0) for p in owned_passes)
            self.kpi_passes.configure(
                text=f"{len(owned_passes)} / {len(report.game_passes)} ({total_pass_val:,} R$)",
                text_color=COLORS["success"] if owned_passes else COLORS["text_primary"],
            )
        else:
            self.kpi_passes.configure(text="Chưa nhập ID", text_color=COLORS["text_muted"])

        # KPI 3: Badges
        owned_badges = [b for b in report.badges if b.is_owned]
        if report.place_id:
            self.kpi_badges.configure(
                text=f"{len(owned_badges)} / {len(report.badges)} đạt",
                text_color=COLORS["success"] if owned_badges else COLORS["text_primary"],
            )
        else:
            self.kpi_badges.configure(text="Chưa nhập ID", text_color=COLORS["text_muted"])

        # KPI 4: Limiteds & Avatar
        total_rap = sum(c.rap for c in report.collectibles)
        self.kpi_items.configure(
            text=f"{len(report.collectibles)} Lim ({total_rap:,}) • {len(report.avatar_items)} đồ",
            text_color=COLORS["primary"],
        )

        # Status banner
        if report.game_name:
            self.status_label.configure(
                text=(
                    f"✓ Hoàn tất kiểm tra game: {report.game_name} (Place {report.place_id}) — "
                    f"Có {len(owned_passes)} GamePass, {len(owned_badges)} Huy hiệu."
                ),
                text_color=COLORS["success"],
            )
        elif report.place_id:
            self.status_label.configure(
                text=f"✓ Đã kiểm tra Place ID {report.place_id} (Có {len(owned_passes)} GamePass, {len(owned_badges)} Huy hiệu).",
                text_color=COLORS["success"],
            )
        else:
            self.status_label.configure(
                text="✓ Đã tải Robux & Kho đồ chung. Nhập ID Game ở ô trên rồi bấm 'Kiểm tra đồ' để xem GamePass & Huy hiệu theo game!",
                text_color=COLORS["warning"],
            )

        # Render GamePasses tab
        for w in self.passes_scroll.winfo_children():
            w.destroy()
        if not report.place_id:
            self._empty_msg(self.passes_scroll, "Hãy nhập Place ID của game ở ô phía trên rồi bấm '🔍 Kiểm tra đồ'.")
        elif not report.game_passes:
            self._empty_msg(self.passes_scroll, "Game này không có GamePass nào (hoặc không tải được danh sách).")
        else:
            for gp in report.game_passes:
                row = ctk.CTkFrame(
                    self.passes_scroll,
                    fg_color=COLORS["success_bg"] if gp.is_owned else COLORS["bg_card"],
                    border_color=COLORS["success"] if gp.is_owned else COLORS["border"],
                    border_width=1,
                    corner_radius=8,
                )
                row.pack(fill="x", padx=4, pady=3)
                badge = "✓ ĐÃ SỞ HỮU" if gp.is_owned else "○ Chưa có"
                color = COLORS["success"] if gp.is_owned else COLORS["text_muted"]
                ctk.CTkLabel(
                    row,
                    text=badge,
                    width=105,
                    font=(FONT_FAMILY, 11, "bold"),
                    text_color=color,
                    anchor="w",
                ).pack(side="left", padx=(10, 6), pady=7)
                ctk.CTkLabel(
                    row,
                    text=gp.name,
                    font=(FONT_FAMILY, 12, "bold" if gp.is_owned else "normal"),
                    text_color=COLORS["text_primary"],
                    anchor="w",
                ).pack(side="left", fill="x", expand=True, pady=7)
                price_txt = f"{gp.price:,} R$" if gp.price is not None else "Off-sale"
                ctk.CTkLabel(
                    row,
                    text=price_txt,
                    font=(FONT_FAMILY, 11, "bold"),
                    text_color=COLORS["warning"] if gp.price else COLORS["text_muted"],
                ).pack(side="right", padx=12, pady=7)

        # Render Badges tab
        for w in self.badges_scroll.winfo_children():
            w.destroy()
        if not report.place_id:
            self._empty_msg(self.badges_scroll, "Hãy nhập Place ID của game ở ô phía trên để xem các Huy hiệu / Mốc tiến độ đã đạt.")
        elif not report.badges:
            self._empty_msg(self.badges_scroll, "Game này chưa có Huy hiệu (Badges) nào hoặc không tải được.")
        else:
            for b in report.badges:
                row = ctk.CTkFrame(
                    self.badges_scroll,
                    fg_color=COLORS["success_bg"] if b.is_owned else COLORS["bg_card"],
                    border_color=COLORS["success"] if b.is_owned else COLORS["border"],
                    border_width=1,
                    corner_radius=8,
                )
                row.pack(fill="x", padx=4, pady=3)
                left = ctk.CTkFrame(row, fg_color="transparent")
                left.pack(side="left", fill="x", expand=True, padx=10, pady=6)
                prefix = "🏅 ĐÃ ĐẠT" if b.is_owned else "○ Chưa đạt"
                pcolor = COLORS["success"] if b.is_owned else COLORS["text_muted"]
                ctk.CTkLabel(
                    left,
                    text=f"{prefix}  •  {b.name}",
                    font=(FONT_FAMILY, 12, "bold" if b.is_owned else "normal"),
                    text_color=pcolor if b.is_owned else COLORS["text_primary"],
                    anchor="w",
                ).pack(fill="x")
                if b.description:
                    ctk.CTkLabel(
                        left,
                        text=b.description[:120],
                        font=(FONT_FAMILY, 11),
                        text_color=COLORS["text_secondary"],
                        anchor="w",
                    ).pack(fill="x")
                if b.awarded_date:
                    ctk.CTkLabel(
                        row,
                        text=b.awarded_date,
                        font=(FONT_FAMILY, 11),
                        text_color=COLORS["text_secondary"],
                    ).pack(side="right", padx=12)

        # Render Inventory tab (Limiteds + Avatar items)
        for w in self.inv_scroll.winfo_children():
            w.destroy()
        if not report.collectibles and not report.avatar_items:
            self._empty_msg(
                self.inv_scroll,
                "Không tìm thấy đồ Limited hoặc kho Avatar đang để chế độ riêng tư / trống.",
            )
        else:
            if report.collectibles:
                ctk.CTkLabel(
                    self.inv_scroll,
                    text=f"💎 Đồ Limited / Collectibles ({len(report.collectibles)} món — Tổng RAP: {total_rap:,} R$)",
                    font=(FONT_FAMILY, 13, "bold"),
                    text_color=COLORS["warning"],
                ).pack(anchor="w", padx=6, pady=(4, 4))
                for item in report.collectibles:
                    row = ctk.CTkFrame(self.inv_scroll, fg_color=COLORS["bg_card"], corner_radius=8)
                    row.pack(fill="x", padx=4, pady=2)
                    ctk.CTkLabel(
                        row,
                        text=item.name,
                        font=(FONT_FAMILY, 12, "bold"),
                        text_color=COLORS["text_primary"],
                    ).pack(side="left", padx=10, pady=6)
                    ctk.CTkLabel(
                        row,
                        text=f"RAP: {item.rap:,} R$",
                        font=(FONT_FAMILY, 11, "bold"),
                        text_color=COLORS["warning"],
                    ).pack(side="right", padx=10, pady=6)

            if report.avatar_items:
                ctk.CTkLabel(
                    self.inv_scroll,
                    text=f"🎒 Vật phẩm Avatar ({len(report.avatar_items)} món gần nhất)",
                    font=(FONT_FAMILY, 13, "bold"),
                    text_color=COLORS["primary"],
                ).pack(anchor="w", padx=6, pady=(10, 4))
                for item in report.avatar_items:
                    row = ctk.CTkFrame(self.inv_scroll, fg_color=COLORS["bg_card"], corner_radius=8)
                    row.pack(fill="x", padx=4, pady=2)
                    ctk.CTkLabel(
                        row,
                        text=item.name,
                        font=(FONT_FAMILY, 12),
                        text_color=COLORS["text_primary"],
                    ).pack(side="left", padx=10, pady=5)
                    ctk.CTkLabel(
                        row,
                        text=item.asset_type,
                        font=(FONT_FAMILY, 11),
                        text_color=COLORS["text_muted"],
                    ).pack(side="right", padx=10, pady=5)

    @staticmethod
    def _empty_msg(parent: ctk.CTkScrollableFrame, text: str) -> None:
        ctk.CTkLabel(
            parent,
            text=text,
            font=(FONT_FAMILY, 12),
            text_color=COLORS["text_muted"],
            wraplength=600,
        ).pack(pady=36)

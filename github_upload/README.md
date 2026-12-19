# 🎮 Roblox Multi-Account Manager

Phần mềm desktop nhẹ cho Windows giúp bạn **mở và quản lý nhiều tài khoản Roblox cùng lúc trên cùng một máy tính**, hỗ trợ đăng nhập nhanh không cần mật khẩu, bảo mật mã hóa cục bộ và chia lưới cửa sổ tự động.

## ✨ Tính năng nổi bật

- **Mở nhiều tài khoản cùng lúc (Multi-Instance)**: Tự động giữ khóa phiên bản đơn (`ROBLOX_singletonEvent` & `ROBLOX_singletonMutex`) của Windows để bạn mở 2, 3, 5... cửa sổ Roblox song song mà không bị tự đóng.
- **Hai cách thêm tài khoản siêu tiện lợi**:
  1. **⚡ Đăng nhập nhanh (Quick Login - mã 6 ký tự)**: Tạo mã 6 ký tự chính thức từ Roblox, bạn chỉ cần nhập mã trên điện thoại hoặc trình duyệt đang đăng nhập → tự thêm tài khoản mà không cần mở F12 hay gõ mật khẩu.
  2. **🍪 Thêm bằng Cookie `.ROBLOSECURITY`**: Hỗ trợ dán 1 cookie hoặc dán nhiều dòng cùng lúc (kể cả định dạng `user:pass:cookie`).
- **Bảo mật bằng Windows DPAPI**: Cookie được mã hóa theo tài khoản Windows hiện tại trước khi lưu vào `data/accounts.json` — không lưu dạng văn bản thuần.
- **Vào game linh hoạt**:
  - Hỗ trợ **Place ID**, **Link game Roblox**, **Link VIP/Private Server**, và **Job ID** (server cụ thể).
  - Hỗ trợ **Mở Home** (mở sẵn giao diện Roblox đã đăng nhập tài khoản).
  - **Mở hàng loạt (Batch Launch)** nhiều tài khoản đã tick chọn với độ trễ tùy chỉnh để máy không bị lag.
- **Quản lý cửa sổ đang chạy**:
  - Xem danh sách cửa sổ Roblox đang mở, mức RAM tiêu thụ, thời gian chạy.
  - Tự động đổi tiêu đề cửa sổ thành `Roblox - @username` để dễ nhận biết.
  - Nút **⊞ Chia lưới cửa sổ** tự động sắp xếp tất cả cửa sổ Roblox gọn gàng khắp màn hình.

## 🚀 Cách sử dụng

1. **Đóng hết các cửa sổ Roblox cũ** trước khi mở phần mềm (để Multi-Instance hoạt động ngay từ đầu).
2. Nhấp đúp vào **`Chay_Phan_Mem.vbs`** (mở trực tiếp không hiện cửa sổ đen) hoặc **`Chay_Phan_Mem_Debug.bat`** (nếu cần xem log console).
3. Kiểm tra góc trên bên phải hiển thị **`● Multi-Instance: BẬT`** màu xanh lá.
4. Bấm **⚡ Đăng nhập nhanh** hoặc **+ Thêm bằng Cookie** để thêm các tài khoản của bạn.
5. Nhập **Place ID / Link game** ở thanh phía trên (hoặc để trống nếu muốn mở Home), tick chọn các tài khoản muốn mở rồi bấm **`▶ MỞ GAME (CÁC ACC ĐÃ CHỌN)`**.
6. Bấm **`⊞ Chia lưới cửa sổ`** để tự động chia đều các cửa sổ Roblox trên màn hình.

## ⚠️ Lưu ý quan trọng

- **Giữ phần mềm mở** trong suốt quá trình bạn muốn mở thêm tài khoản Roblox mới.
- Nếu lỡ mở Roblox trước khi bật phần mềm, thanh cảnh báo màu vàng sẽ tự hiện lên — bạn chỉ cần bấm nút **"Đóng Roblox cũ & Bật lại Multi-Instance"** là xong.
- Chạy nhiều cửa sổ Roblox tiêu tốn nhiều RAM/CPU/GPU; hãy chỉnh độ trễ khởi chạy trong tab **⚙ Cài đặt** (mặc định 4 giây) cho phù hợp cấu hình máy.

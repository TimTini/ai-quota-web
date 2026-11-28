# AI Quota Web

Local Field Console webapp: xem quota Cursor + ChatGPT theo **email** (ChatGPT thêm **workspace**), click để chuyển account. Auth đổi / nick mới → tự thêm hoặc cập nhật.

- URL: `http://127.0.0.1:8767` (port-registry)
- Tokens: `data/` (gitignored)

## Run

```powershell
git clone https://github.com/TimTini/ai-quota-web.git
cd ai-quota-web
.\scripts\run.ps1
```

Hoặc:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python -m src
```

## Cách dùng

1. Mở `http://127.0.0.1:8767`
2. Khi dashboard chạy, nó tự lưu file auth của phiên hiện tại theo email và workspace. Nội dung phiên thay đổi sẽ cập nhật hồ sơ tương ứng ở lần đồng bộ kế tiếp.
3. Bấm **Đăng nhập tài khoản mới**, chọn email mới trong trình duyệt. Khi đăng nhập xong, dashboard lưu hồ sơ mới, kiểm tra phiên rồi tự đổi tài khoản và mở lại ChatGPT. Hồ sơ cũ được giữ để chuyển lại. Bấm thẻ tài khoản để dashboard kiểm tra phiên, đóng app, đổi hồ sơ và mở lại ChatGPT. Nếu phiên lỗi, chọn đăng nhập lại trong hộp thoại rồi chọn đúng email và workspace. Bản sao lưu nằm trong `data/backup/`.
4. Các thẻ Codex hiển thị quota từ file phiên mặc định và các hồ sơ sẵn có trong `data/codex-profiles/`. Khi lấy quota thất bại, dashboard hiển thị số liệu lần cuối nếu có.

## Lưu và đổi file auth

Chạy từ thư mục dự án bằng Python trong venv.

```powershell
& '.\.venv\Scripts\python.exe' -m src.auth.profiles save
& '.\.venv\Scripts\python.exe' -m src.auth.profiles login
& '.\.venv\Scripts\python.exe' -m src.auth.profiles list
```

`save` lưu phiên mặc định. `login` dùng lệnh đăng nhập Codex để tạo file auth trong thư mục riêng; chọn email mới trong trình duyệt.

Thoát ChatGPT Desktop và Codex (đóng ứng dụng, giữ phiên đã đăng nhập). Sau đó chạy:

```powershell
$quotaProfile = Read-Host 'Mã hồ sơ từ lệnh list'
& '.\.venv\Scripts\python.exe' -m src.auth.profiles use $quotaProfile
```

`use` sao lưu auth cũ trong `data/backup/` trước khi thay file. Mở lại app để kiểm tra. Một phiên đã hết hiệu lực trên máy chủ cần đăng nhập lại. Các file auth chứa thông tin đăng nhập và được giữ trong thư mục `data/` đã gitignore.

## API

| Method | Path | Mô tả |
| --- | --- | --- |
| GET | `/api/health` | Health |
| GET | `/api/quota` | Snapshot + active emails |
| POST | `/api/refresh` | Sync auth + poll quota |
| POST | `/api/chatgpt/login` | Đăng nhập vào hồ sơ riêng qua trình duyệt |
| POST | `/api/chatgpt/open` | Mở app ChatGPT trên Windows |
| POST | `/api/switch` | Body `{ "id": "cursor:you@example.com" }` |

## UI

Field Console UI (`web/vendor/field-console`).

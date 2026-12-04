# Sửa PDF

App Streamlit để sửa nhanh file PDF có chữ (chứng từ xuất từ SAP, COA, invoice, packing list...).

- **Sửa / xóa:** app tự đọc mọi dòng chữ trong PDF ra bảng. Sửa nội dung trong ô, hoặc tick cột "Xóa".
- **Thêm:** click lên trang để chọn vị trí, hoặc neo bên dưới / bên phải một dòng có sẵn.
- Xem trước ngay sau mỗi thay đổi, rồi tải PDF đã sửa về.
- **Tự đối chiếu với bản gốc:** trước khi tải, app so từng chữ, số trang, hình ảnh và đường kẻ của bản sửa với bản gốc. Mọi khác biệt phải khớp với những thay đổi bạn đã làm; nếu có chữ bị mất hoặc thừa ngoài ý muốn, app báo đỏ và chỉ cho tải sau khi bạn xác nhận đã xem. Danh sách "Trước / Sau" của từng thay đổi luôn hiện kèm.

## Chạy trên máy

```bash
pip install -r requirements.txt
streamlit run app.py
```

## Triển khai lên Streamlit Community Cloud

1. Vào https://share.streamlit.io, đăng nhập bằng GitHub.
2. **Create app** → chọn repo này, branch `main`, file `app.py` → **Deploy**.
3. (Nên làm) Trong **Settings → Secrets** của app, thêm mật khẩu:

   ```toml
   APP_PASSWORD = "mat-khau-cua-ban"
   ```

   Khi có dòng này, app sẽ bắt nhập mật khẩu trước khi dùng.

## Giới hạn

- File scan (ảnh) không có chữ để sửa; vẫn thêm chữ mới được.
- Chữ sửa/thêm dùng Helvetica, Courier hoặc Noto Sans (khi có dấu tiếng Việt), nên có thể hơi khác font gốc nhúng trong PDF. App tự co ngang chữ cho khớp độ rộng cũ và giữ căn phải với các con số.
- Chữ mới dài hơn nhiều so với chữ cũ có thể đè lên nội dung bên cạnh; app sẽ cảnh báo.
- App không lưu file: mọi thứ chỉ nằm trong phiên làm việc, tải lại trang là mất.

## Cấu trúc

- `app.py`: giao diện Streamlit.
- `pdf_engine.py`: đọc chữ, xem trước, áp dụng thay đổi (không phụ thuộc Streamlit).

## Giấy phép

Dùng [PyMuPDF](https://pymupdf.readthedocs.io), giấy phép AGPL-3.0. Nếu chia sẻ app công khai cho người ngoài dùng qua web, cần công khai mã nguồn theo AGPL hoặc mua license thương mại của Artifex.

"""App sửa PDF trên Streamlit: sửa/xóa chữ có sẵn trong bảng, thêm chữ bằng cách click lên trang."""
from __future__ import annotations

import hashlib
import io
from pathlib import Path

import pandas as pd
import streamlit as st
from PIL import Image, ImageDraw
from streamlit_image_coordinates import streamlit_image_coordinates

import pdf_engine as E

st.set_page_config(page_title="Sửa PDF", page_icon="📝", layout="wide")

PREVIEW_ZOOM = 2.0
DISPLAY_WIDTH = 620


# ---------------------------------------------------------------- mật khẩu
def check_password() -> bool:
    """Nếu đặt APP_PASSWORD trong Secrets thì bắt nhập mật khẩu."""
    try:
        expected = st.secrets.get("APP_PASSWORD")
    except Exception:
        expected = None
    if not expected or st.session_state.get("authed"):
        return True
    pw = st.text_input("Mật khẩu", type="password")
    if pw:
        if pw == expected:
            st.session_state.authed = True
            st.rerun()
        st.error("Sai mật khẩu.")
    return False


# ---------------------------------------------------------------- trạng thái
def reset_state(pdf: bytes, name: str, key: str) -> None:
    ss = st.session_state
    ss.file_key = key
    ss.pdf = pdf
    ss.name = name
    ss.text_items = E.extract_items(pdf)
    ss.edits = {}          # id -> nội dung mới
    ss.deletions = set()   # id bị xóa
    ss.additions = []      # list[E.Addition]
    ss.click = None        # vị trí click đang chọn (page, x, y theo tọa độ PDF)
    ss.seen_clicks = {}    # trang -> lần click cuối đã xử lý (tránh click cũ quay lại khi đổi trang)
    ss.snap_page = None
    ss.snap_ver = 0
    ss.page_idx = 0
    ss.all_pages = False   # sửa/xóa một dòng thì áp dụng cho dòng giống hệt ở các trang khác


def page_df(page: int) -> pd.DataFrame:
    ss = st.session_state
    rows = [
        {"id": it.id,
         "Nội dung": ss.edits.get(it.id, it.text),
         "Xóa": it.id in ss.deletions}
        for it in ss.text_items if it.page == page
    ]
    return pd.DataFrame(rows, columns=["id", "Nội dung", "Xóa"])


def _set_state(rid: str, original: str, text: str, deleted: bool) -> None:
    ss = st.session_state
    if deleted:
        ss.deletions.add(rid)
    else:
        ss.deletions.discard(rid)
    if text != original:
        ss.edits[rid] = text
    else:
        ss.edits.pop(rid, None)


def sync_editor(page: int, edited: pd.DataFrame) -> int:
    """Ghi lại thay đổi trong bảng vào session_state (để không mất khi đổi trang).

    Nếu bật "áp dụng cho mọi trang", dòng nào vừa đổi thì các dòng có nội dung gốc
    giống hệt ở trang khác cũng đổi theo. Trả về số dòng ở trang khác được đổi theo.
    """
    ss = st.session_state
    by_id = {it.id: it for it in ss.text_items}
    propagated = 0
    for row in edited.itertuples(index=False):
        rid, text, deleted = row[0], row[1], bool(row[2])
        text = "" if pd.isna(text) else str(text)
        it = by_id[rid]
        changed = (text, deleted) != (ss.edits.get(rid, it.text), rid in ss.deletions)
        _set_state(rid, it.text, text, deleted)
        if changed and ss.all_pages:
            for other in ss.text_items:
                if other.page != page and other.text == it.text:
                    _set_state(other.id, other.text, text, deleted)
                    propagated += 1
    return propagated


def page_changes(page: int) -> int:
    ss = st.session_state
    ids = {it.id for it in ss.text_items if it.page == page}
    return (len(ids & set(ss.edits)) + len(ids & ss.deletions)
            + sum(1 for a in ss.additions if a.page == page))


def draw_marker(png: bytes, click, page: int, page_w: float) -> Image.Image:
    img = Image.open(io.BytesIO(png)).convert("RGB")
    if click and click["page"] == page:
        k = img.width / page_w
        x, y = click["x"] * k, click["y"] * k
        d = ImageDraw.Draw(img)
        r = 9
        d.ellipse([x - r, y - r, x + r, y + r], outline=(220, 30, 30), width=3)
        d.line([x - 2 * r, y, x + 2 * r, y], fill=(220, 30, 30), width=2)
        d.line([x, y - 2 * r, x, y + 2 * r], fill=(220, 30, 30), width=2)
    return img


def show_verification(v: E.Verification) -> None:
    """Hiện kết quả đối chiếu bản sửa với bản gốc."""
    def fmt(d: dict[int, list[str]]) -> str:
        return "\n".join(f"- Trang {p}: {' '.join(ws)}" for p, ws in sorted(d.items()))

    n = len(v.changes)
    if v.ok:
        st.success(f"✅ Đã đối chiếu với bản gốc: chỉ có {n} thay đổi bạn đã làm, "
                   "không có chữ, hình hay đường kẻ nào khác bị mất hoặc thêm.")
    else:
        msg = ["⚠️ **Đối chiếu với bản gốc phát hiện khác biệt ngoài các thay đổi bạn đã làm:**"]
        if v.unexpected_missing:
            msg.append("**Chữ bị mất ngoài ý muốn**\n" + fmt(v.unexpected_missing))
        if v.unexpected_extra:
            msg.append("**Chữ thừa ngoài ý muốn**\n" + fmt(v.unexpected_extra))
        if v.not_applied:
            msg.append("**Thay đổi chưa được áp dụng đúng**\n" + fmt(v.not_applied))
        if v.structure:
            msg.append("**Bố cục**\n" + "\n".join(f"- {s}" for s in v.structure))
        msg.append("Hãy kiểm tra lại bản xem trước. Thường do chữ sửa nằm quá sát dòng bên cạnh.")
        st.error("\n\n".join(msg))

    with st.expander(f"Danh sách {n} thay đổi so với bản gốc", expanded=not v.ok):
        st.dataframe(
            pd.DataFrame([{"Trang": c.page + 1, "Loại": c.kind,
                           "Trước": c.before, "Sau": c.after} for c in v.changes]),
            hide_index=True, width="stretch",
        )


def hex_to_rgb(h: str) -> tuple[float, float, float]:
    h = h.lstrip("#")
    return tuple(int(h[i:i + 2], 16) / 255 for i in (0, 2, 4))


# ---------------------------------------------------------------- giao diện
def main() -> None:
    st.title("📝 Sửa PDF")
    if not check_password():
        return

    up = st.file_uploader("Tải file PDF lên", type=["pdf"])
    if not up:
        st.info("Chọn một file PDF để bắt đầu. Sửa hoặc xóa chữ trong bảng, "
                "thêm chữ mới bằng cách click lên trang.")
        return

    data = up.getvalue()
    key = hashlib.md5(data).hexdigest()
    ss = st.session_state
    if ss.get("file_key") != key:
        try:
            reset_state(data, up.name, key)
        except Exception as e:  # PDF hỏng hoặc có mật khẩu
            st.error(f"Không mở được file PDF: {e}")
            return

    n_pages = E.page_count(ss.pdf)
    if not ss.text_items:
        st.warning("File này không có chữ để sửa (có thể là bản scan). "
                   "Bạn vẫn thêm chữ mới được.")

    ss.page_idx = min(ss.page_idx, n_pages - 1)
    top = st.columns([1, 1, 2])
    top[0].markdown(f"**{ss.name}** · {n_pages} trang")
    if top[1].button("↺ Hoàn tác tất cả", width="stretch"):
        reset_state(ss.pdf, ss.name, key)
        st.rerun()

    # Áp dụng thay đổi để có bản xem trước và file tải về.
    result = E.apply_changes(ss.pdf, ss.text_items, ss.edits, ss.deletions, ss.additions)
    n_changes = len(ss.edits) + len(ss.deletions) + len(ss.additions)

    # Đối chiếu bản sửa với bản gốc trước khi cho tải về.
    verification = None
    confirmed = True
    if n_changes:
        verification = E.verify(ss.pdf, result.pdf, ss.text_items,
                                ss.edits, ss.deletions, ss.additions)
        if not verification.ok:
            confirmed = False

    report = st.container()
    if verification and not verification.ok:
        confirmed = report.checkbox("Tôi đã xem cảnh báo đối chiếu bên dưới và vẫn muốn tải file")

    top[2].download_button(
        f"⬇ Tải PDF đã sửa ({n_changes} thay đổi)",
        data=result.pdf,
        file_name=f"{Path(ss.name).stem}_edited.pdf",
        mime="application/pdf",
        type="primary",
        width="stretch",
        disabled=n_changes == 0 or not confirmed,
    )
    if verification:
        with report:
            show_verification(verification)
    for w in result.warnings:
        st.warning(w)

    # ---- Chuyển trang: luôn hiện rõ đang ở trang mấy / tổng số trang
    if n_pages > 1:
        def label(i: int) -> str:
            n = page_changes(i)
            return f"Trang {i + 1} / {n_pages}" + (f"  ·  {n} thay đổi" if n else "")

        nav = st.columns([1, 4, 1])
        if nav[0].button("◀ Trang trước", width="stretch", disabled=ss.page_idx == 0):
            ss.page_idx -= 1
            st.rerun()
        choice = nav[1].selectbox("Trang", range(n_pages), index=ss.page_idx,
                                  format_func=label, label_visibility="collapsed",
                                  key=f"pagesel_{key}_{ss.page_idx}")
        if choice != ss.page_idx:
            ss.page_idx = choice
            st.rerun()
        if nav[2].button("Trang sau ▶", width="stretch", disabled=ss.page_idx == n_pages - 1):
            ss.page_idx += 1
            st.rerun()
        others = [i + 1 for i in range(n_pages) if i != ss.page_idx and page_changes(i)]
        if others:
            st.caption("Các trang khác cũng có thay đổi: trang "
                       + ", ".join(map(str, others)) + ". Mọi thay đổi đều có trong file tải về.")
    page = ss.page_idx

    left, right = st.columns([1.05, 1], gap="large")

    # ---- Bên trái: trang PDF, click để chọn vị trí thêm chữ
    with left:
        page_w, _ = E.page_size(ss.pdf, page)
        png = E.render_page(result.pdf, page, PREVIEW_ZOOM)
        img = draw_marker(png, ss.click, page, page_w)
        st.caption("Click lên trang để chọn chỗ thêm chữ mới (dấu ⊕ đỏ).")
        raw = streamlit_image_coordinates(img, width=DISPLAY_WIDTH, key=f"img_{key}_{page}")
        if raw and raw != ss.seen_clicks.get(page):
            ss.seen_clicks[page] = raw
            k = page_w / raw["width"]
            ss.click = {"page": page, "x": raw["x"] * k, "y": raw["y"] * k}
            st.rerun()

    # ---- Bên phải: bảng sửa/xóa và khung thêm chữ
    with right:
        st.subheader(f"Sửa / xóa chữ có sẵn — trang {page + 1}")
        if n_pages > 1:
            st.toggle(
                "Áp dụng cho mọi trang có dòng giống hệt",
                key="all_pages",
                help="Bật khi file nhiều trang lặp lại cùng nội dung (tiêu đề, số hóa đơn...): "
                     "sửa hoặc xóa một dòng ở đây thì các dòng giống hệt ở trang khác cũng đổi theo.",
            )
        if ss.snap_page != page:
            ss.snap_page = page
            ss.snap_ver += 1
            ss.snap_df = page_df(page)
        edited = st.data_editor(
            ss.snap_df,
            key=f"ed_{key}_{page}_{ss.snap_ver}",
            column_config={
                "id": None,
                "Nội dung": st.column_config.TextColumn("Nội dung", width="large"),
                "Xóa": st.column_config.CheckboxColumn("Xóa", width="small"),
            },
            hide_index=True,
            width="stretch",
            height=420,
            num_rows="fixed",
        )
        before = (dict(ss.edits), set(ss.deletions))
        propagated = sync_editor(page, edited)
        if propagated:
            st.toast(f"Đã áp dụng thêm cho {propagated} dòng giống hệt ở các trang khác.")
        if before != (ss.edits, ss.deletions):
            st.rerun()  # cập nhật bản xem trước ngay

        st.subheader("Thêm chữ mới")
        mode = st.radio("Vị trí", ["Click trên trang", "Neo theo dòng có sẵn"], horizontal=True)
        anchor = None  # (item, where)
        if mode == "Click trên trang":
            if ss.click and ss.click["page"] == page:
                st.caption(f"Đã chọn vị trí trên trang {page + 1}.")
            else:
                st.caption("Chưa chọn vị trí: hãy click lên trang bên trái.")
        else:
            page_items = [it for it in ss.text_items if it.page == page]
            if page_items:
                labels = [f"{ss.edits.get(it.id, it.text)[:60]}" for it in page_items]
                idx = st.selectbox("Dòng làm mốc", range(len(page_items)),
                                   format_func=lambda i: labels[i])
                where = st.radio("Đặt chữ", ["Bên dưới", "Bên phải"], horizontal=True)
                anchor = (page_items[idx], "below" if where == "Bên dưới" else "right")
            else:
                st.caption("Trang này không có dòng chữ nào để neo.")

        # Dùng form để gõ xong bấm Thêm (hoặc Enter) là ăn ngay, không cần click ra ngoài.
        with st.form("add_form", clear_on_submit=True, border=False):
            text = st.text_input("Nội dung")
            c1, c2, c3, c4 = st.columns(4)
            size = c1.number_input("Cỡ chữ", 4.0, 72.0, 9.0, 0.5)
            bold = c2.checkbox("Đậm")
            mono = c3.checkbox("Font mono")
            color = c4.color_picker("Màu", "#000000")
            submitted = st.form_submit_button("➕ Thêm")
        if submitted:
            pos = None
            if mode == "Click trên trang" and ss.click and ss.click["page"] == page:
                # Điểm click là giữa chiều cao chữ, đổi sang baseline.
                pos = (ss.click["x"], ss.click["y"] + size * 0.35)
            elif anchor:
                pos = E.anchor_position(anchor[0], anchor[1], size)
            if not text.strip():
                st.error("Chưa nhập nội dung.")
            elif not pos:
                st.error("Chưa chọn vị trí.")
            else:
                ss.additions.append(E.Addition(page, pos[0], pos[1], text, size, bold, mono,
                                               hex_to_rgb(color)))
                ss.click = None
                st.rerun()

        mine = [(i, a) for i, a in enumerate(ss.additions) if a.page == page]
        if mine:
            st.markdown("**Chữ đã thêm trên trang này**")
            for i, a in mine:
                a_col, b_col = st.columns([5, 1])
                a_col.write(a.text)
                if b_col.button("Xóa", key=f"rm_{i}"):
                    ss.additions.pop(i)
                    st.rerun()

    st.caption("Chữ sửa hoặc thêm dùng Helvetica/Courier (hoặc Noto Sans nếu có dấu tiếng Việt), "
               "nên có thể hơi khác font gốc nhúng trong PDF.")


main()

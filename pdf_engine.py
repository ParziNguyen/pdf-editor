"""Phần xử lý PDF: đọc các dòng chữ, xem trước trang, và áp dụng thay đổi.

Không phụ thuộc Streamlit, nên có thể dùng lại trong script khác hoặc viết test.
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field

import pymupdf

# Font dùng khi chữ mới có ký tự ngoài bảng mã Latin-1 (ví dụ tiếng Việt có dấu).
# Font base-14 của PDF (Helvetica, Courier) không có các ký tự này.
UNICODE_FONTS = {
    ("sans", False): "notos",
    ("sans", True): "notosbo",
    ("mono", False): "ubuntm",
    ("mono", True): "ubuntmbo",
}
BASE14_FONTS = {
    ("sans", False): "helv",
    ("sans", True): "hebo",
    ("mono", False): "cour",
    ("mono", True): "cobo",
}


@dataclass
class TextItem:
    """Một đoạn chữ trong PDF, kèm vị trí để app tự xử lý ngầm."""

    id: str
    page: int  # bắt đầu từ 0
    text: str
    bbox: tuple[float, float, float, float]
    origin: tuple[float, float]  # điểm baseline bên trái
    size: float
    font: str
    color: tuple[float, float, float]
    bold: bool
    mono: bool
    right_aligned: bool = False  # số căn phải (có khoảng trắng đứng trước trong PDF gốc)


@dataclass
class Addition:
    """Chữ mới do người dùng thêm vào."""

    page: int
    x: float
    y: float  # baseline
    text: str
    size: float = 9.0
    bold: bool = False
    mono: bool = False
    color: tuple[float, float, float] = (0.0, 0.0, 0.0)


@dataclass
class Result:
    pdf: bytes
    warnings: list[str] = field(default_factory=list)


def _int_to_rgb(c: int) -> tuple[float, float, float]:
    return (((c >> 16) & 255) / 255, ((c >> 8) & 255) / 255, (c & 255) / 255)


def _is_mono(fontname: str) -> bool:
    n = fontname.lower()
    return any(k in n for k in ("mono", "courier", "consol", "cour"))


def _is_bold(fontname: str, flags: int) -> bool:
    return bool(flags & 16) or any(k in fontname.lower() for k in ("bold", "black", "heavy"))


def extract_items(pdf_bytes: bytes) -> list[TextItem]:
    """Đọc mọi đoạn chữ (span) có nội dung trong PDF."""
    items: list[TextItem] = []
    with pymupdf.open(stream=pdf_bytes, filetype="pdf") as doc:
        for pno, page in enumerate(doc):
            data = page.get_text("rawdict", flags=pymupdf.TEXTFLAGS_TEXT)
            n = 0
            for block in data["blocks"]:
                for line in block.get("lines", []):
                    for span in line["spans"]:
                        chars = span["chars"]
                        raw = "".join(c["c"] for c in chars)
                        solid = [c for c in chars if not c["c"].isspace()]
                        if not solid:
                            continue
                        # Bỏ khoảng trắng đầu/cuối: vị trí tính từ ký tự thật đầu tiên.
                        i0 = chars.index(solid[0])
                        i1 = len(chars) - chars[::-1].index(solid[-1])
                        bbox = (solid[0]["bbox"][0], span["bbox"][1],
                                solid[-1]["bbox"][2], span["bbox"][3])
                        lead = len(raw) - len(raw.lstrip())
                        items.append(
                            TextItem(
                                id=f"p{pno}-{n}",
                                page=pno,
                                text="".join(c["c"] for c in chars[i0:i1]),
                                bbox=bbox,
                                origin=tuple(solid[0]["origin"]),
                                right_aligned=lead >= 2,
                                size=span["size"],
                                font=span["font"],
                                color=_int_to_rgb(span["color"]),
                                bold=_is_bold(span["font"], span["flags"]),
                                mono=_is_mono(span["font"]),
                            )
                        )
                        n += 1
    return items


def page_count(pdf_bytes: bytes) -> int:
    with pymupdf.open(stream=pdf_bytes, filetype="pdf") as doc:
        return doc.page_count


def page_size(pdf_bytes: bytes, pno: int) -> tuple[float, float]:
    with pymupdf.open(stream=pdf_bytes, filetype="pdf") as doc:
        r = doc[pno].rect
        return r.width, r.height


def render_page(pdf_bytes: bytes, pno: int, zoom: float = 2.0) -> bytes:
    """Xuất một trang thành ảnh PNG để xem trước."""
    with pymupdf.open(stream=pdf_bytes, filetype="pdf") as doc:
        pix = doc[pno].get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), alpha=False)
        return pix.tobytes("png")


def _font_for(text: str, mono: bool, bold: bool) -> tuple[str, pymupdf.Font]:
    """Chọn font: Helvetica/Courier nếu đủ ký tự, nếu không thì font Unicode."""
    family = "mono" if mono else "sans"
    try:
        if mono:
            # Courier quá mảnh so với font mono nhúng trong chứng từ SAP; Ubuntu Mono đậm nét hơn.
            raise UnicodeEncodeError("latin-1", "", 0, 1, "mono")
        text.encode("latin-1")
        name = BASE14_FONTS[(family, bold)]
        return name, pymupdf.Font(name)
    except UnicodeEncodeError:
        pass
    # Font mono Unicode không đủ dấu tiếng Việt (ạ, ẩ, ấ...) thì lùi về Noto Sans.
    for name in (UNICODE_FONTS[(family, bold)], UNICODE_FONTS[("sans", bold)]):
        font = pymupdf.Font(name)
        if all(font.has_glyph(ord(c)) or c.isspace() for c in text):
            return name, font
    return name, font


def _insert(page: pymupdf.Page, x: float, y: float, text: str, size: float,
            mono: bool, bold: bool, color, scale_x: float = 1.0) -> float:
    """Chèn chữ; scale_x co/giãn ngang để khớp độ rộng font gốc. Trả về độ rộng thực."""
    name, font = _font_for(text, mono, bold)
    if name in UNICODE_FONTS.values():
        page.insert_font(fontname=name, fontbuffer=font.buffer)
    kw = {}
    if abs(scale_x - 1) > 0.01:
        kw["morph"] = (pymupdf.Point(x, y), pymupdf.Matrix(scale_x, 1))
    page.insert_text((x, y), text, fontname=name, fontsize=size, color=color, **kw)
    return font.text_length(text, fontsize=size) * scale_x


def _fit(item: TextItem, new: str) -> tuple[float, float]:
    """Tính tỉ lệ co ngang và điểm bắt đầu cho dòng sửa.

    Font thay thế thường rộng/hẹp hơn font gốc nhúng sẵn, nên đo chữ cũ bằng
    font thay thế rồi co lại cho bằng độ rộng thật trên trang.
    """
    _, font = _font_for(new, item.mono, item.bold)
    old_w = item.bbox[2] - item.bbox[0]
    measured = font.text_length(item.text, fontsize=item.size)
    scale = min(max(old_w / measured, 0.7), 1.2) if measured > 0 else 1.0
    new_w = font.text_length(new, fontsize=item.size) * scale
    x = item.bbox[2] - new_w if item.right_aligned else item.origin[0]
    return scale, x


def _redact_rect(item: TextItem) -> pymupdf.Rect:
    """Vùng xóa: thu hẹp chiều cao để không ăn vào dòng sát trên/dưới."""
    x0, y0, x1, y1 = item.bbox
    pad = (y1 - y0) * 0.15
    return pymupdf.Rect(x0, y0 + pad, x1, y1 - pad)


def apply_changes(pdf_bytes: bytes, items: list[TextItem],
                  edits: dict[str, str], deletions: set[str],
                  additions: list[Addition]) -> Result:
    """Tạo PDF mới.

    edits: id -> nội dung mới (chỉ những dòng đã đổi)
    deletions: các id cần xóa
    additions: chữ mới thêm vào
    """
    warnings: list[str] = []
    by_id = {it.id: it for it in items}
    touched = [by_id[i] for i in (set(edits) | deletions) if i in by_id]

    doc = pymupdf.open(stream=pdf_bytes, filetype="pdf")
    try:
        # 1. Xóa chữ cũ (cả dòng bị sửa lẫn dòng bị xóa), giữ nguyên hình và đường kẻ.
        pages_touched = set()
        for it in touched:
            doc[it.page].add_redact_annot(_redact_rect(it), fill=False)
            pages_touched.add(it.page)
        for pno in pages_touched:
            doc[pno].apply_redactions(
                images=pymupdf.PDF_REDACT_IMAGE_NONE,
                graphics=pymupdf.PDF_REDACT_LINE_ART_NONE,
            )

        # 2. Viết lại các dòng đã sửa đúng vị trí cũ.
        for it in touched:
            if it.id in deletions or it.id not in edits:
                continue
            new = edits[it.id]
            if not new.strip():
                continue
            scale, x = _fit(it, new)
            width = _insert(doc[it.page], x, it.origin[1], new,
                            it.size, it.mono, it.bold, it.color, scale)
            old_width = it.bbox[2] - it.bbox[0]
            if width > old_width * 1.15 + 3:
                warnings.append(
                    f"Trang {it.page + 1}: “{new[:40]}” dài hơn chữ cũ, có thể đè lên nội dung bên cạnh."
                )

        # 3. Thêm chữ mới.
        for a in additions:
            if a.text.strip():
                _insert(doc[a.page], a.x, a.y, a.text, a.size, a.mono, a.bold, a.color)

        out = doc.tobytes(garbage=3, deflate=True)
    finally:
        doc.close()
    return Result(pdf=out, warnings=warnings)


def anchor_position(item: TextItem, where: str, size: float) -> tuple[float, float]:
    """Vị trí cho chữ mới neo theo một dòng có sẵn ('below' hoặc 'right')."""
    if where == "right":
        return item.bbox[2] + size * 0.6, item.origin[1]
    return item.bbox[0], item.origin[1] + max(item.size, size) * 1.3


# ------------------------------------------------------------------ đối chiếu
@dataclass
class Change:
    page: int
    kind: str      # "Sửa", "Xóa", "Thêm"
    before: str
    after: str


@dataclass
class Verification:
    changes: list[Change]
    unexpected_missing: dict[int, list[str]]   # trang -> chữ bị mất ngoài ý muốn
    unexpected_extra: dict[int, list[str]]     # trang -> chữ thừa ngoài ý muốn
    not_applied: dict[int, list[str]]          # trang -> chữ lẽ ra phải đổi mà chưa đổi
    structure: list[str]                       # cảnh báo về số trang, hình, đường kẻ

    @property
    def ok(self) -> bool:
        return not (self.unexpected_missing or self.unexpected_extra
                    or self.not_applied or self.structure)


def _page_words(doc: pymupdf.Document) -> list[Counter]:
    return [Counter(w[4] for w in page.get_text("words")) for page in doc]


def _words(text: str) -> Counter:
    return Counter(text.split())


def verify(original: bytes, edited: bytes, items: list[TextItem],
           edits: dict[str, str], deletions: set[str],
           additions: list[Addition]) -> Verification:
    """So PDF đã sửa với bản gốc.

    Mọi chữ khác biệt phải giải thích được bằng các thay đổi người dùng đã làm;
    chữ nào mất hoặc thừa ngoài những thay đổi đó sẽ bị báo.
    """
    by_id = {it.id: it for it in items}
    changes: list[Change] = []
    expected_removed: dict[int, Counter] = {}
    expected_added: dict[int, Counter] = {}

    def bump(d, page, c):
        d.setdefault(page, Counter()).update(c)

    for rid in sorted(set(edits) | deletions, key=lambda i: (by_id[i].page, by_id[i].origin[1], by_id[i].origin[0])):
        it = by_id[rid]
        bump(expected_removed, it.page, _words(it.text))
        if rid in deletions:
            changes.append(Change(it.page, "Xóa", it.text, ""))
        else:
            bump(expected_added, it.page, _words(edits[rid]))
            changes.append(Change(it.page, "Sửa", it.text, edits[rid]))
    for a in additions:
        if a.text.strip():
            bump(expected_added, a.page, _words(a.text))
            changes.append(Change(a.page, "Thêm", "", a.text))

    missing, extra, not_applied, structure = {}, {}, {}, []
    with pymupdf.open(stream=original, filetype="pdf") as d0, \
         pymupdf.open(stream=edited, filetype="pdf") as d1:
        if d0.page_count != d1.page_count:
            structure.append(f"Số trang thay đổi: {d0.page_count} → {d1.page_count}.")
        w0, w1 = _page_words(d0), _page_words(d1)
        for pno in range(min(d0.page_count, d1.page_count)):
            p0, p1 = d0[pno], d1[pno]
            if len(p0.get_images()) != len(p1.get_images()):
                structure.append(f"Trang {pno + 1}: số hình ảnh thay đổi "
                                 f"({len(p0.get_images())} → {len(p1.get_images())}).")
            if len(p0.get_drawings()) != len(p1.get_drawings()):
                structure.append(f"Trang {pno + 1}: số đường kẻ/khung thay đổi "
                                 f"({len(p0.get_drawings())} → {len(p1.get_drawings())}).")
            er = expected_removed.get(pno, Counter())
            ea = expected_added.get(pno, Counter())
            exp_gone, exp_new = er - ea, ea - er          # thay đổi ròng dự kiến
            gone, new = w0[pno] - w1[pno], w1[pno] - w0[pno]  # thay đổi ròng thực tế
            if m := gone - exp_gone:
                missing[pno + 1] = sorted(m.elements())
            if x := new - exp_new:
                extra[pno + 1] = sorted(x.elements())
            if n := (exp_gone - gone) + (exp_new - new):
                not_applied[pno + 1] = sorted(n.elements())
    return Verification(changes, missing, extra, not_applied, structure)

"""Pure-Python PDF 1.4 report exporter (zero native/GTK/Cairo dependencies)."""

from collections.abc import Sequence


def _escape_pdf_text(text: str) -> str:
    ascii_safe = text.encode("latin-1", errors="replace").decode("latin-1")
    return ascii_safe.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def _wrap_line(line: str, width: int = 88) -> list[str]:
    if len(line) <= width:
        return [line]
    words = line.split(" ")
    wrapped: list[str] = []
    current = ""
    for word in words:
        candidate = f"{current} {word}".strip() if current else word
        if len(candidate) <= width:
            current = candidate
        else:
            if current:
                wrapped.append(current)
            while len(word) > width:
                wrapped.append(word[:width])
                word = word[width:]
            current = word
    if current:
        wrapped.append(current)
    return wrapped or [""]


def build_pdf_report(
    title: str,
    metadata: dict[str, str] | None = None,
    sections: Sequence[tuple[str, Sequence[str]]] = (),
    tables: Sequence[tuple[str, Sequence[str], Sequence[Sequence[str]]]] = (),
) -> bytes:
    """Render title, metadata, text sections, and ASCII tables into valid %PDF-1.4 bytes."""
    lines: list[tuple[str, int]] = []  # (text, font_size)
    lines.append((title, 14))
    lines.append(("=" * min(88, max(24, len(title))), 10))
    if metadata:
        for k, v in metadata.items():
            for part in _wrap_line(f"{k}: {v}"):
                lines.append((part, 10))
        lines.append(("", 10))

    for heading, body_lines in sections:
        lines.append((heading, 12))
        for raw in body_lines:
            for part in _wrap_line(str(raw)):
                lines.append((part, 10))
        lines.append(("", 10))

    for table_title, headers, rows in tables:
        lines.append((table_title, 12))
        str_headers = [str(h) for h in headers]
        str_rows = [[str(cell) for cell in r] for r in rows]
        widths = [len(h) for h in str_headers]
        for row in str_rows:
            for idx, cell in enumerate(row):
                if idx < len(widths):
                    widths[idx] = max(widths[idx], len(cell))
        def fmt_row(cells: Sequence[str], col_widths: Sequence[int] = widths) -> str:
            return " | ".join(
                (cells[i] if i < len(cells) else "").ljust(col_widths[i])
                for i in range(len(col_widths))
            )
        if str_headers:
            header_line = fmt_row(str_headers)
            lines.append((header_line[:88], 9))
            lines.append(("-" * min(88, len(header_line)), 9))
        for row in str_rows:
            lines.append((fmt_row(row)[:88], 9))
        lines.append(("", 10))

    # Paginate onto US Letter (612 x 792 pt), 46 lines per page
    lines_per_page = 46
    pages: list[list[tuple[str, int]]] = [
        lines[i : i + lines_per_page] for i in range(0, max(1, len(lines)), lines_per_page)
    ]

    objects: list[bytes] = []

    def add_obj(content: bytes) -> int:
        objects.append(content)
        return len(objects)

    # 1: Catalog, 2: Pages, 3: Font (Helvetica) + FontMono (Courier)
    catalog_id = add_obj(b"<< /Type /Catalog /Pages 2 0 R >>")
    pages_placeholder_idx = add_obj(b"")  # id 2
    font_id = add_obj(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
    mono_id = add_obj(b"<< /Type /Font /Subtype /Type1 /BaseFont /Courier >>")

    page_ids: list[int] = []
    for page_lines in pages:
        cmds: list[str] = ["BT"]
        y = 752
        for idx, (txt, size) in enumerate(page_lines):
            font_ref = "/F2" if size == 9 else "/F1"
            cmds.append(f"{font_ref} {size} Tf")
            if idx == 0:
                cmds.append(f"48 {y} Td")
            else:
                cmds.append("0 -15 Td")
            cmds.append(f"({_escape_pdf_text(txt)}) Tj")
        cmds.append("ET")
        stream_bytes = "\n".join(cmds).encode("latin-1")
        stream_obj = (
            f"<< /Length {len(stream_bytes)} >>\nstream\n".encode("latin-1")
            + stream_bytes
            + b"\nendstream"
        )
        content_id = add_obj(stream_obj)
        page_obj = (
            f"<< /Type /Page /Parent {pages_placeholder_idx} 0 R "
            f"/MediaBox [0 0 612 792] "
            f"/Resources << /Font << /F1 {font_id} 0 R /F2 {mono_id} 0 R >> >> "
            f"/Contents {content_id} 0 R >>"
        ).encode("latin-1")
        page_ids.append(add_obj(page_obj))

    kids_str = " ".join(f"{pid} 0 R" for pid in page_ids)
    objects[pages_placeholder_idx - 1] = (
        f"<< /Type /Pages /Kids [{kids_str}] /Count {len(page_ids)} >>".encode("latin-1")
    )

    out = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets: list[int] = [0]
    for obj_id, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out.extend(f"{obj_id} 0 obj\n".encode("latin-1"))
        out.extend(body)
        out.extend(b"\nendobj\n")

    xref_pos = len(out)
    out.extend(f"xref\n0 {len(objects) + 1}\n".encode("latin-1"))
    out.extend(b"0000000000 65535 f \n")
    for off in offsets[1:]:
        out.extend(f"{off:010d} 00000 n \n".encode("latin-1"))

    out.extend(
        (
            f"trailer\n<< /Size {len(objects) + 1} /Root {catalog_id} 0 R >>\n"
            f"startxref\n{xref_pos}\n%%EOF\n"
        ).encode("latin-1")
    )
    return bytes(out)

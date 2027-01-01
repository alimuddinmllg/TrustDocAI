"""Make small fictional PDF files for the tests, byte by byte and without a library."""

import zlib

# One line of a page: the distance from the left, that from the bottom, and the text.
Line = tuple[int, int, str]


def lines(*texts: str, left: int = 72, top: int = 720) -> list[Line]:
    """Return lines below each other."""
    return [(left, top - 16 * index, text) for index, text in enumerate(texts)]


def draw(page: list[Line]) -> bytes:
    parts = []
    for left, bottom, text in page:
        data = text.encode("cp1252")
        for sign in (b"\\", b"(", b")"):
            data = data.replace(sign, b"\\" + sign)
        parts.append(b"BT /F1 12 Tf %d %d Td (%s) Tj ET" % (left, bottom, data))
    return b"\n".join(parts)


def make_pdf(pages: list[list[Line]], packed: bool = False) -> bytes:
    return build([draw(page) for page in pages], packed)


def build(contents: list[bytes], packed: bool = False) -> bytes:
    """Return a PDF with one page for each content."""
    kids = b" ".join(b"%d 0 R" % (4 + 2 * i) for i in range(len(contents)))
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [%s] /Count %d >>" % (kids, len(contents)),
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica "
        b"/Encoding /WinAnsiEncoding >>",
    ]
    for index, content in enumerate(contents):
        objects.append(
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Resources "
            b"<< /Font << /F1 3 0 R >> >> /Contents %d 0 R >>" % (5 + 2 * index)
        )
        more = b""
        if packed:
            content, more = zlib.compress(content, 9), b" /Filter /FlateDecode"
        objects.append(
            b"<< /Length %d%s >>\nstream\n%s\nendstream" % (len(content), more, content)
        )
    data = b"%PDF-1.4\n"
    places = []
    for number, item in enumerate(objects, 1):
        places.append(len(data))
        data += b"%d 0 obj\n%s\nendobj\n" % (number, item)
    start = len(data)
    data += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
    data += b"".join(b"%010d 00000 n \n" % place for place in places)
    data += b"trailer\n<< /Size %d /Root 1 0 R >>\n" % (len(objects) + 1)
    return data + b"startxref\n%d\n%%%%EOF\n" % start

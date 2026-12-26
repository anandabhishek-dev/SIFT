"""Structured data extraction. Chart values must be present in the document."""

from html import escape
from io import BytesIO

from .fetch import Refused


def table_data(el, clean):
    pending = {}
    grid = []
    heads = 0
    for tr in el.xpath("./tr|./thead/tr|./tbody/tr|./tfoot/tr"):
        cells = tr.xpath("./th|./td")
        if not cells:
            continue
        if len(grid) == heads and (
            tr.getparent().tag == "thead" or all(c.tag == "th" for c in cells)
        ):
            heads += 1
        row = {k: t for k, (t, n) in pending.items()}
        pending = {k: (t, n - 1) for k, (t, n) in pending.items() if n > 1}
        col = 0
        for cell in cells:

            def span(key, cell=cell):
                val = cell.get(key, "1")
                return (
                    min(50, max(1, int(val)))
                    if val.isascii() and val.isdigit() and len(val) < 4
                    else 1
                )

            w, h = span("colspan"), span("rowspan")
            v = clean(cell.text_content())
            for _ in range(w):
                while col in row:
                    col += 1
                if col >= 128 or len(grid) > 2000:
                    raise Refused("table_too_large")
                row[col] = v
                if h > 1:
                    pending[col] = (v, h - 1)
                col += 1
        grid.append([row.get(i, "") for i in range(max(row) + 1)])
    return {"headers": grid[:heads], "rows": grid[heads:]}


def pdf_html(data):
    import pdfplumber

    chunks = []
    try:
        with pdfplumber.open(BytesIO(data)) as pdf:
            if len(pdf.pages) > 300:
                raise Refused("pdf_too_long")
            for num, page in enumerate(pdf.pages, 1):
                if len(page.chars) > 80000 or len(page.edges) > 5000:
                    raise Refused("pdf_too_complex")
                tables = page.find_tables()

                def outside(obj, tables=tables):
                    x = (obj["x0"] + obj["x1"]) / 2
                    y = (obj["top"] + obj["bottom"]) / 2
                    return not any(
                        a <= x <= c and b <= y <= d
                        for a, b, c, d in (t.bbox for t in tables)
                    )

                words = page.filter(outside).extract_words()
                # A persistent gutter near the middle separates left/right reading order.
                mid = page.width / 2
                left = [w for w in words if w["x1"] < mid - 5]
                right = [w for w in words if w["x0"] > mid + 5]
                spanning = [
                    w for w in words if w["x0"] <= mid + 5 and w["x1"] >= mid - 5
                ]
                if min(len(left), len(right)) >= 4 and not spanning:
                    columns = [left, right]
                else:
                    columns = [words]
                for i, col in enumerate(columns, 1):
                    if not col:
                        continue
                    label = f"Page {num}" + (
                        f" · Column {i}" if len(columns) > 1 else ""
                    )
                    chunks.append(f"<h2>{label}</h2>")
                    lines = []
                    for word in sorted(
                        col, key=lambda w: (round(w["top"] / 3), w["x0"])
                    ):
                        if not lines or abs(lines[-1][0] - word["top"]) > 3:
                            lines.append((word["top"], []))
                        lines[-1][1].append(word["text"])
                    chunks.append(
                        "<p>" + escape("\n".join(" ".join(a) for _, a in lines)) + "</p>"
                    )
                for i, table in enumerate(tables, 1):
                    chunks.append(f"<table><caption>Page {num} · Table {i}</caption>")
                    for j, row in enumerate(table.extract()):
                        tag = "th" if j == 0 else "td"
                        chunks.append(
                            "<tr>"
                            + "".join(f"<{tag}>{escape(x or '')}</{tag}>" for x in row)
                            + "</tr>"
                        )
                    chunks.append("</table>")
                page.close()
    except Refused:
        raise
    except Exception as e:
        raise Refused("pdf_unreadable") from e
    if not chunks:
        raise Refused("pdf_needs_ocr")
    return "<main>" + "".join(chunks) + "</main>"

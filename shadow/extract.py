"""Reads documents the owner sends. Runs as its own process, so a damaged or hostile file cannot take SHADOW down.

Usage: python -m shadow.extract FILE OUTPUT_FOLDER. Writes result.json and, for scanned pages, page-N.jpg.
"""
from __future__ import annotations

import csv
import io
import json
import re
import sys
import zipfile
from pathlib import Path

MAX_TEXT = 400_000
MAX_ROWS = 50_000
TEXT = {".txt", ".md", ".csv", ".tsv", ".json", ".xml", ".html", ".htm", ".log", ".ini", ".yaml", ".yml", ".toml", ".srt", ".vtt", ".tex", ".sql",
        ".py", ".js", ".ts", ".tsx", ".jsx", ".java", ".c", ".h", ".cpp", ".hpp", ".cs", ".go", ".rs", ".rb", ".php", ".kt", ".swift", ".sh", ".ps1", ".bat", ".css", ".ipynb", ".r"}
KINDS = {".pdf", ".docx", ".xlsx", ".xlsm", ".pptx"} | TEXT


def _zip_ok(path: Path) -> None:
    with zipfile.ZipFile(path) as z:
        if sum(i.file_size for i in z.infolist()) > 300_000_000 or len(z.infolist()) > 20_000:
            raise ValueError("this file unpacks to an unreasonable size")


def pdf(path: Path, out: Path) -> dict:
    import pypdfium2
    doc = pypdfium2.PdfDocument(path)
    parts, scanned = [], []
    for number in range(min(len(doc), 400)):
        page = doc[number]
        text = page.get_textpage().get_text_bounded().strip()
        if len(text) < 25 and len(scanned) < 6:
            scale = min(2.2, 1700 / max(page.get_size()))
            page.render(scale=scale).to_pil().convert("RGB").save(out / f"page-{number + 1}.jpg", quality=85)
            scanned.append(number + 1)
        parts.append(f"[page {number + 1}]\n{text}")
        if sum(map(len, parts)) > MAX_TEXT:
            break
    return {"text": "\n\n".join(parts), "about": f"PDF, {len(doc)} pages", "scanned": scanned}


def docx(path: Path, out: Path) -> dict:
    import docx as library
    from docx.table import Table
    doc, parts = library.Document(str(path)), []
    for item in doc.iter_inner_content():
        if isinstance(item, Table):
            parts += [" | ".join(c.text.strip() for c in row.cells) for row in item.rows]
        elif item.text.strip():
            level = re.match(r"Heading (\d)", item.style.name or "")
            parts.append(f"{'#' * int(level[1])} {item.text}" if level else item.text)
    return {"text": "\n".join(parts), "about": f"Word document, about {sum(len(p.split()) for p in parts)} words"}


def pptx(path: Path, out: Path) -> dict:
    from pptx import Presentation
    deck, parts = Presentation(str(path)), []
    for number, slide in enumerate(deck.slides, 1):
        lines = []
        for shape in slide.shapes:
            if shape.has_text_frame and shape.text_frame.text.strip():
                lines.append(shape.text_frame.text.strip())
            if getattr(shape, "has_table", False) and shape.has_table:
                lines += [" | ".join(c.text for c in row.cells) for row in shape.table.rows]
        if slide.has_notes_slide and slide.notes_slide.notes_text_frame and slide.notes_slide.notes_text_frame.text.strip():
            lines.append("Notes: " + slide.notes_slide.notes_text_frame.text.strip())
        parts.append(f"[slide {number}]\n" + "\n".join(lines))
    return {"text": "\n\n".join(parts), "about": f"presentation, {len(parts)} slides"}


def tables(path: Path) -> dict[str, list[list]]:
    """Every sheet as rows. Formulas give the value that was saved last."""
    if path.suffix.lower() in (".xlsx", ".xlsm"):
        import openpyxl
        _zip_ok(path)
        book, out = openpyxl.load_workbook(path, read_only=True, data_only=True), {}
        for sheet in book.worksheets:
            rows = []
            for row in sheet.iter_rows(values_only=True):
                if any(v is not None for v in row):
                    rows.append(list(row))
                if len(rows) > MAX_ROWS:
                    break
            out[sheet.title] = rows
        book.close()
        return out
    raw = path.read_bytes().decode("utf-8-sig", "replace")
    try:
        dialect = csv.Sniffer().sniff(raw[:5000], ",;\t|")
    except csv.Error:
        dialect = csv.excel
    rows = []
    for row in csv.reader(io.StringIO(raw), dialect):
        if any(c.strip() for c in row):
            rows.append(row)
        if len(rows) > MAX_ROWS:
            break
    return {"data": rows}


def number(value) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value)
    text = re.sub(r"[₹$€£,%\s]", "", str(value))
    try:
        return float(text) if text else None
    except ValueError:
        return None


def describe(name: str, rows: list[list]) -> str:
    """Exact figures worked out here, so that no model has to add up columns."""
    if not rows:
        return f"## {name}\nempty"
    head, body = [str(c if c is not None else f"column {i + 1}") for i, c in enumerate(rows[0])], rows[1:]
    lines = [f"## {name}: {len(body)} rows, {len(head)} columns" + (" (only the first 50,000 were read)" if len(rows) > MAX_ROWS else "")]
    for i, title in enumerate(head[:40]):
        values = [r[i] for r in body if i < len(r) and r[i] not in (None, "")]
        figures = [n for v in values if (n := number(v)) is not None]
        if values and len(figures) >= 0.8 * len(values):
            lines.append(f"- {title}: number, {len(figures)} values, sum {sum(figures):,.2f}, average {sum(figures) / len(figures):,.2f}, lowest {min(figures):,.2f}, highest {max(figures):,.2f}")
        else:
            seen: dict[str, int] = {}
            for v in values:
                seen[str(v)[:40]] = seen.get(str(v)[:40], 0) + 1
            common = ", ".join(f"{k} ({n})" for k, n in sorted(seen.items(), key=lambda x: -x[1])[:5])
            lines.append(f"- {title}: text, {len(values)} filled, {len(seen)} different; most common: {common}")
    show = [head] + body[:400]
    return "\n".join(lines) + "\n\nRows:\n" + "\n".join(" | ".join("" if c is None else str(c)[:80] for c in r) for r in show)


def sheet(path: Path, out: Path) -> dict:
    found = tables(path)
    return {"text": "\n\n".join(describe(n, r) for n, r in found.items()), "about": f"table, {len(found)} sheet(s), {sum(max(0, len(r) - 1) for r in found.values())} rows"}


def plain(path: Path, out: Path) -> dict:
    raw = path.read_bytes()[:2_000_000]
    if b"\0" in raw[:4000] and not raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        raise ValueError("this is not a text file")
    text = raw.decode("utf-16" if raw.startswith((b"\xff\xfe", b"\xfe\xff")) else "utf-8-sig", "replace")
    if path.suffix.lower() in (".html", ".htm"):
        from bs4 import BeautifulSoup
        text = BeautifulSoup(text, "lxml").get_text("\n", strip=True)
    if path.suffix.lower() == ".ipynb":
        text = "\n\n".join(f"[{c['cell_type']}]\n{''.join(c['source'])}" for c in json.loads(text).get("cells", []))
    return {"text": text, "about": f"text file, {len(text.splitlines())} lines"}


def read(path: Path, out: Path) -> dict:
    kind = path.suffix.lower()
    if kind in (".docx", ".pptx"):
        _zip_ok(path)
    result = {".pdf": pdf, ".docx": docx, ".pptx": pptx, ".xlsx": sheet, ".xlsm": sheet, ".csv": sheet, ".tsv": sheet}.get(kind, plain)(path, out)
    result["cut"] = len(result["text"]) > MAX_TEXT
    result["text"] = result["text"][:MAX_TEXT]
    return result


if __name__ == "__main__":
    target = Path(sys.argv[2])
    try:
        answer = read(Path(sys.argv[1]), target)
    except Exception as exc:  # the caller shows this
        password = "password" in str(exc).lower() or "encrypt" in str(exc).lower()
        answer = {"error": "it is protected with a password" if password else f"it could not be read ({type(exc).__name__}: {str(exc)[:150]})"}
    (target / "result.json").write_text(json.dumps(answer, ensure_ascii=False), "utf-8")

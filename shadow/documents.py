"""Makes Word, Excel, PowerPoint, PDF and text files from simple Markdown. New files only, in one folder of the owner's."""
from __future__ import annotations

import csv
import html
import io
import re
import tempfile
import time
import winreg
from pathlib import Path

FORMATS = ("docx", "pdf", "xlsx", "pptx", "csv", "md", "txt")


LINK = re.compile(r"\[([^\]]+)\]\((https?://[^\s)]+)\)")


def output_folder(settings) -> Path:
    if chosen := settings.get("output_folder", ""):
        folder = Path(chosen)
    else:
        import os
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders") as key:
            folder = Path(os.path.expandvars(winreg.QueryValueEx(key, "Personal")[0])) / "SHADOW"
        if "onedrive" in str(folder).lower():  # that would copy every document to the cloud without being asked
            folder = Path.home() / "SHADOW files"
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def blocks(text: str) -> list[tuple]:
    """(kind, value): h (level, text), p, li (numbered?, text), table rows, code."""
    out, lines, i = [], text.replace("\r\n", "\n").split("\n"), 0
    while i < len(lines):
        line = lines[i]
        if line.strip().startswith("```"):
            code = []
            i += 1
            while i < len(lines) and not lines[i].strip().startswith("```"):
                code.append(lines[i])
                i += 1
            out.append(("code", "\n".join(code)))
        elif m := re.match(r"(#{1,6})\s+(.*)", line):
            out.append(("h", (len(m[1]), m[2].strip())))
        elif line.count("|") >= 2 and line.strip().startswith("|"):
            rows = []
            while i < len(lines) and lines[i].strip().startswith("|"):
                cells = [c.strip() for c in lines[i].strip().strip("|").split("|")]
                if not all(re.fullmatch(r":?-+:?", c) for c in cells):
                    rows.append(cells)
                i += 1
            out.append(("table", rows))
            continue
        elif not re.fullmatch(r"\s*([-*_])(\s*\1){2,}\s*", line) and (m := re.match(r"\s*(?:([-*•])|(\d+)[.)])\s+(.*)", line)):
            out.append(("li", (bool(m[2]), m[3].strip())))
        elif re.fullmatch(r"\s*([-*_])(\s*\1){2,}\s*", line):
            pass  # a dividing line
        elif line.strip():
            out.append(("p", line.strip()))
        i += 1
    return out


def bare(text: str) -> str:
    text = LINK.sub(lambda m: m[2] if m[1] == m[2] else f"{m[1]} ({m[2]})", text)
    return re.sub(r"\*\*(.+?)\*\*|`(.+?)`|(?<![\w*])\*(\S(?:[^*]*\S)?)\*(?![\w*])", lambda m: next(g for g in m.groups() if g), text)


def _value(cell: str):
    """Figures become real numbers. Text that Excel would run as a formula stays text."""
    text = bare(cell)
    if re.fullmatch(r"-?\d{1,15}", text) and not re.match(r"-?0\d", text):
        return int(text)
    return float(text) if re.fullmatch(r"-?\d{1,15}\.\d+", text) else text


def _rows(content: str) -> list[tuple[str, list[list[str]]]]:
    """Every Markdown table with the heading above it, or else the whole text as CSV."""
    sheets, title = [], ""
    for kind, value in blocks(content):
        if kind == "h":
            title = bare(value[1])
        elif kind == "table":
            sheets.append((title or f"Sheet{len(sheets) + 1}", value))
            title = ""
    return sheets or [("Sheet1", [r for r in csv.reader(io.StringIO(content.strip())) if r])]


def _docx(content: str, path: Path) -> None:
    import docx
    doc = docx.Document()
    for kind, value in blocks(content):
        if kind == "h":
            doc.add_heading(bare(value[1]), min(value[0] - 1, 4))
        elif kind == "table":
            width = max(map(len, value))
            table = doc.add_table(rows=0, cols=width, style="Light Grid Accent 1")
            for row in value:
                for cell, text in zip(table.add_row().cells, row):
                    cell.text = bare(text)
        elif kind == "code":
            doc.add_paragraph().add_run(value).font.name = "Consolas"
        else:
            para = doc.add_paragraph(style="List Number" if kind == "li" and value[0] else "List Bullet" if kind == "li" else None)
            for part in re.split(r"(\*\*.+?\*\*)", value[1] if kind == "li" else value):
                para.add_run(bare(part)).bold = part.startswith("**") and len(part) > 4
    doc.save(str(path))


def _xlsx(content: str, path: Path) -> None:
    import openpyxl
    from openpyxl.styles import Font
    from openpyxl.utils import get_column_letter
    book = openpyxl.Workbook()
    book.remove(book.active)
    for title, rows in _rows(content):
        sheet = book.create_sheet(re.sub(r"[\[\]:*?/\\]", " ", title)[:31] or "Sheet")
        for r, row in enumerate(rows, 1):
            for c, text in enumerate(row, 1):
                cell = sheet.cell(r, c)
                cell.value = _value(text)
                if isinstance(cell.value, str) and cell.value.startswith("="):
                    cell.data_type = "s"
                if r == 1:
                    cell.font = Font(bold=True)
        for c in range(1, max(map(len, rows), default=0) + 1):
            sheet.column_dimensions[get_column_letter(c)].width = min(60, max(10, 2 + max(len(str(row[c - 1])) for row in rows if len(row) >= c)))
        sheet.freeze_panes = "A2"
    book.save(str(path))


def _pptx(content: str, path: Path) -> None:
    """Every heading starts a slide; what follows becomes its points."""
    from pptx import Presentation
    from pptx.dml.color import RGBColor
    from pptx.enum.shapes import MSO_SHAPE
    from pptx.enum.text import PP_ALIGN
    from pptx.util import Inches, Pt
    deck, slides = Presentation(), []
    deck.slide_width, deck.slide_height = Inches(13.333), Inches(7.5)
    for kind, value in blocks(content):
        if kind == "h" or not slides:
            slides.append((bare(value[1]) if kind == "h" else "", []))
            if kind == "h":
                continue
        slides[-1][1].append((kind, value))
    for number, (title, items) in enumerate(slides):
        points = [bare(v[1] if k == "li" else v) for k, v in items if k in ("li", "p", "code")]
        tables = [v for k, v in items if k == "table"]
        first = number == 0 and len(points) <= 2 and not tables
        slide = deck.slides.add_slide(deck.slide_layouts[0 if first else 5 if tables else 1])
        slide.shapes.title.text = title
        # The built-in template is made for 4:3, and a placeholder needs all four values or it collapses.
        for n, shape in enumerate(slide.placeholders):
            top, height = ((2.3, 1.6), (4.1, 1.4))[min(n, 1)] if first else ((0.45, 1.0), (1.75, 5.1))[min(n, 1)]
            shape.left, shape.top, shape.width, shape.height = Inches(0.8), Inches(top), Inches(11.7), Inches(height)
        head = slide.shapes.title.text_frame
        head.word_wrap = True
        for para in head.paragraphs:
            para.alignment = PP_ALIGN.LEFT
            para.font.size, para.font.bold, para.font.color.rgb = Pt(44 if first else 32 if len(title) < 45 else 26), True, RGBColor(0x3B, 0x1F, 0x6B)
        line = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(0.8), Inches(4.0 if first else 1.5), Inches(1.6), Inches(0.06))
        line.fill.solid()
        line.fill.fore_color.rgb = RGBColor(0x8B, 0x5C, 0xF6)
        line.line.fill.background()
        if tables:
            rows = tables[0][:14]
            width = max(map(len, rows))
            above = 0.45 * len(points[:4])
            if points:
                box = slide.shapes.add_textbox(Inches(0.8), Inches(1.7), Inches(11.7), Inches(above)).text_frame
                box.word_wrap = True
                for n, point in enumerate(points[:4]):
                    para = box.paragraphs[0] if n == 0 else box.add_paragraph()
                    para.text, para.font.size = point, Pt(18)
            grid = slide.shapes.add_table(len(rows), width, Inches(0.8), Inches(1.9 + above), Inches(11.7), Inches(0.4 * len(rows))).table
            for r, row in enumerate(rows):
                for c, text in enumerate(row):
                    grid.cell(r, c).text = bare(text)
                    grid.cell(r, c).text_frame.paragraphs[0].font.size = Pt(14)
        elif points and len(slide.placeholders) > 1:
            frame = slide.placeholders[1].text_frame
            for n, point in enumerate(points):
                para = frame.paragraphs[0] if n == 0 else frame.add_paragraph()
                para.text = point
                para.alignment = PP_ALIGN.LEFT
                if not first:
                    para.font.size = Pt(24 if len(points) <= 5 else 18 if len(points) <= 9 else 14)
    deck.save(str(path))


def to_html(content: str) -> str:
    def inline(text: str) -> str:
        text = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", html.escape(text))
        text = re.sub(r"(?<![\w*])\*(\S(?:[^*]*\S)?)\*(?![\w*])", r"<i>\1</i>", LINK.sub(r'<a href="\2">\1</a>', text))
        return re.sub(r"`(.+?)`", r"<code>\1</code>", text)
    out, inside = [], ""
    for kind, value in blocks(content):
        want = ("ol" if value[0] else "ul") if kind == "li" else ""
        if want != inside:
            out.append((f"</{inside}>" if inside else "") + (f"<{want}>" if want else ""))
            inside = want
        if kind == "h":
            out.append(f"<h{value[0]}>{inline(value[1])}</h{value[0]}>")
        elif kind == "li":
            out.append(f"<li>{inline(value[1])}</li>")
        elif kind == "table":
            out.append("<table>" + "".join("<tr>" + "".join(f"<{t}>{inline(c)}</{t}>" for c in row) + "</tr>" for n, row in enumerate(value) for t in ("th" if n == 0 else "td",)) + "</table>")
        elif kind == "code":
            out.append(f"<pre>{html.escape(value)}</pre>")
        else:
            out.append(f"<p>{inline(value)}</p>")
    out.append(f"</{inside}>" if inside else "")
    return ("<!doctype html><meta charset=utf-8><meta http-equiv=Content-Security-Policy content=\"default-src 'none'; style-src 'unsafe-inline'\"><style>@page{margin:20mm}"
            "body{font:11pt/1.5 'Segoe UI','Nirmala UI',sans-serif;color:#1b1b22}h1{font-size:20pt}h2{font-size:15pt;margin-top:1.4em}h3{font-size:12pt}table{border-collapse:collapse;width:100%}"
            "td,th{border:1px solid #bbb;padding:4px 8px;text-align:left}th{background:#eee9f7}tr{break-inside:avoid}pre{background:#f4f4f6;padding:8px;white-space:pre-wrap}</style>" + "".join(out))


async def _pdf(content: str, path: Path, settings) -> None:
    from .browser import program
    from .tools_pc import run_process
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        page = Path(folder) / "page.html"
        page.write_text(to_html(content), "utf-8")
        await run_process([program(settings)[1], "--headless=new", "--disable-gpu", "--no-first-run", "--disable-extensions", "--no-pdf-header-footer", f"--user-data-dir={folder}\\profile",
                           f"--print-to-pdf={path}", page.as_uri()], timeout=60)
    if not path.exists():
        raise RuntimeError("the PDF could not be made")


async def create(settings, name: str, kind: str, content: str) -> Path:
    import asyncio
    if kind not in FORMATS:
        raise ValueError(f"I can make {', '.join(FORMATS)}")
    if not content.strip():
        raise ValueError("there is nothing to put in the file")
    stem = re.sub(r"[^\w .()-]", "", re.sub(rf"(?i)\.{kind}$", "", name)).strip(" .")[:80] or "document"
    if re.fullmatch(r"(?i)con|prn|aux|nul|com\d|lpt\d", stem):
        stem += " file"
    folder = output_folder(settings)
    path = folder / f"{stem}.{kind}"
    if path.exists():  # never replaces anything
        path = folder / f"{stem} {time.strftime('%Y-%m-%d %H%M%S')}.{kind}"
    if kind == "pdf":
        await _pdf(content, path, settings)
    elif kind in ("docx", "xlsx", "pptx"):
        await asyncio.to_thread({"docx": _docx, "xlsx": _xlsx, "pptx": _pptx}[kind], content, path)
    elif kind == "csv":
        with path.open("w", encoding="utf-8-sig", newline="") as handle:
            csv.writer(handle).writerows([bare(c) for c in row] for row in _rows(content)[0][1])
    else:
        path.write_text(content if kind == "md" else "\n".join(bare(re.sub(r"^#+\s*", "", line)) for line in content.split("\n")), "utf-8")
    return path

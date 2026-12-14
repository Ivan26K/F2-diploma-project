"""Мінімальний конвертер Markdown -> DOCX для збирання розділів пояснювальної записки.

Підтримує: заголовки #..####, абзаци, марковані та нумеровані списки, таблиці,
блоки коду, зображення ![alt](path), **жирний** та `код` у тексті.

Використання:
    python tools/md2docx.py OUT.docx "Заголовок розділу" file1.md [file2.md ...]
"""
import re
import sys
from pathlib import Path

from docx import Document
from docx.shared import Pt, Cm

INLINE = re.compile(r"(\*\*[^*]+\*\*|`[^`]+`|\[[^\]]+\]\([^)]+\))")


def add_inline(par, text):
    for part in INLINE.split(text):
        if not part:
            continue
        if part.startswith("**"):
            par.add_run(part[2:-2]).bold = True
        elif part.startswith("`"):
            r = par.add_run(part[1:-1])
            r.font.name = "Consolas"
        elif part.startswith("["):
            m = re.match(r"\[([^\]]+)\]\(([^)]+)\)", part)
            par.add_run(m.group(1))
        else:
            par.add_run(part)


def convert(doc, md_path, skip_h1=True):
    base = Path(md_path).parent
    lines = Path(md_path).read_text(encoding="utf-8").splitlines()
    i = 0
    while i < len(lines):
        line = lines[i]
        if line.startswith("```"):
            code = []
            i += 1
            while i < len(lines) and not lines[i].startswith("```"):
                code.append(lines[i])
                i += 1
            p = doc.add_paragraph()
            r = p.add_run("\n".join(code))
            r.font.name = "Consolas"
            r.font.size = Pt(8)
        elif m := re.match(r"^(#{1,4}) (.*)", line):
            level = len(m.group(1))
            if not (skip_h1 and level == 1):
                doc.add_heading(m.group(2), level=level)
        elif m := re.match(r"^!\[([^\]]*)\]\(([^)]+)\)", line):
            img = base / m.group(2)
            if img.exists():
                doc.add_picture(str(img), width=Cm(16))
                doc.add_paragraph(m.group(1)).alignment = 1
        elif line.startswith("|"):
            rows = []
            while i < len(lines) and lines[i].startswith("|"):
                cells = [c.strip() for c in lines[i].strip().strip("|").split("|")]
                if not all(re.fullmatch(r":?-+:?", c) for c in cells):
                    rows.append(cells)
                i += 1
            i -= 1
            t = doc.add_table(rows=len(rows), cols=len(rows[0]))
            t.style = "Table Grid"
            for r, row in enumerate(rows):
                for c, val in enumerate(row[: len(rows[0])]):
                    cell = t.cell(r, c)
                    cell.text = ""
                    add_inline(cell.paragraphs[0], val)
                    if r == 0:
                        for run in cell.paragraphs[0].runs:
                            run.bold = True
        elif m := re.match(r"^\s*[-*] (.*)", line):
            add_inline(doc.add_paragraph(style="List Bullet"), m.group(1))
        elif m := re.match(r"^\s*\d+\. (.*)", line):
            add_inline(doc.add_paragraph(style="List Number"), m.group(1))
        elif line.startswith("> "):
            p = doc.add_paragraph()
            add_inline(p, line[2:])
            p.runs and setattr(p.runs[0], "italic", True)
        elif line.strip():
            add_inline(doc.add_paragraph(), line)
        i += 1


def main():
    out, title, *files = sys.argv[1:]
    doc = Document()
    st = doc.styles["Normal"]
    st.font.name = "Times New Roman"
    st.font.size = Pt(14)
    doc.add_heading(title, level=0)
    for f in files:
        convert(doc, f, skip_h1=len(files) == 1)
    doc.save(out)


if __name__ == "__main__":
    main()

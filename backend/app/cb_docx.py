"""Read the chatbot's Word knowledge base into entries.

The document is a run of blocks, each opened by a line like
    If asked questions about <title>, answer with
Everything up to the next such line is that entry's text, kept in the app's line format: '## ' headings (bold one-line
paragraphs), '- ' bullets, '1. ' steps, 'a | b' table rows and [text](url) links."""
from __future__ import annotations

import re
from io import BytesIO

from docx import Document
from docx.oxml.ns import qn
from docx.table import Table
from docx.text.paragraph import Paragraph

OPENER = re.compile(r"^\s*If asked (?:questions )?about\s+(.+?)(?:,\s*answer with\b\s*:?\s*(.*))?$", re.I | re.S)
HEADING_MAX = 140


class DocError(Exception):
    pass


def _blocks(doc):
    for child in doc.element.body.iterchildren():
        if child.tag == qn("w:p"):
            yield Paragraph(child, doc)
        elif child.tag == qn("w:tbl"):
            yield Table(child, doc)


def _text(p: Paragraph) -> str:
    """Paragraph text with hyperlinks written as [text](url)."""
    out = []
    for el in p._p.iterchildren():
        if el.tag == qn("w:r"):
            out.append("".join(t.text or "" for t in el.iter(qn("w:t"))) + ("\n" if el.find(qn("w:br")) is not None else ""))
        elif el.tag == qn("w:hyperlink"):
            label = "".join(t.text or "" for t in el.iter(qn("w:t")))
            rid = el.get(qn("r:id"))
            url = p.part.rels[rid].target_ref if rid and rid in p.part.rels else ""
            if url.startswith(("http://", "https://")) and label.strip() and label.strip() != url:
                out.append(f"[{label.strip()}]({url})")
            else:
                out.append(label or url)
    return "".join(out).strip()


def _bold(p: Paragraph) -> bool:
    runs = [r for r in p.runs if r.text.strip()]
    return bool(runs) and all(r.bold or (r.bold is None and p.style is not None and p.style.font.bold) for r in runs)


def _list_kind(p: Paragraph, doc) -> str | None:
    """'bullet' or 'number' for a list paragraph, else None."""
    style = p.style.name if p.style is not None else ""
    ppr = p._p.pPr
    numpr = ppr.numPr if ppr is not None else None
    if numpr is None or numpr.numId is None or numpr.numId.val in (None, 0):
        return "number" if "List Number" in style else "bullet" if "List" in style else None   # the list comes from the style
    try:
        root = doc.part.numbering_part.element
        num = next(n for n in root.iter(qn("w:num")) if n.get(qn("w:numId")) == str(numpr.numId.val))
        abstract_id = num.find(qn("w:abstractNumId")).get(qn("w:val"))
        abstract = next(a for a in root.iter(qn("w:abstractNum")) if a.get(qn("w:abstractNumId")) == abstract_id)
        level = str(numpr.ilvl.val if numpr.ilvl is not None else 0)
        lvl = next(l for l in abstract.iter(qn("w:lvl")) if l.get(qn("w:ilvl")) == level)
        return "bullet" if lvl.find(qn("w:numFmt")).get(qn("w:val")) == "bullet" else "number"
    except (StopIteration, AttributeError, KeyError, NotImplementedError):
        return "number"


def _table_lines(t: Table) -> list[str]:
    rows = []
    for row in t.rows:
        seen, cells = set(), []
        for c in row.cells:                               # merged cells repeat: keep each once
            if id(c._tc) in seen:
                continue
            seen.add(id(c._tc))
            cells.append(" / ".join(x for x in (_text(p).replace("\n", " ") for p in c.paragraphs) if x).replace(" | ", " / "))
        if any(cells):
            rows.append(cells)
    if not rows:
        return []
    if max(len(r) for r in rows) == 1:
        return [r[0] for r in rows if r[0]]
    return [" | ".join(c or "—" for c in r) for r in rows]


def clean_title(raw: str) -> str:
    t = re.sub(r"\s+", " ", raw.split("\n")[0]).strip().rstrip(".:,")
    return re.sub(r"^the\s+", "", t, flags=re.I)


def parse(data: bytes) -> list[dict]:
    """[{title, content, position}] for every entry in the document, in document order."""
    try:
        doc = Document(BytesIO(data))
    except Exception as e:  # noqa: BLE001 - any failure here means "not a readable .docx"
        raise DocError("That file could not be read as a Word document (.docx).") from e
    entries: list[dict] = []
    lines: list[str] | None = None
    step = 0
    for b in _blocks(doc):
        if isinstance(b, Table):
            step = 0
            if lines is not None:
                lines.extend(_table_lines(b))
            continue
        text = _text(b)
        if not text:
            continue
        m = OPENER.match(text)
        if m and (_bold(b) or m.group(2) is not None):
            lines = []
            entries.append({"title": clean_title(m.group(1)), "lines": lines})
            if (m.group(2) or "").strip():
                lines.extend(x.strip() for x in m.group(2).split("\n") if x.strip())
            step = 0
            continue
        if lines is None:
            continue                                      # text before the first entry (a cover note, say)
        kind = _list_kind(b, doc)
        text = re.sub(r"\s*\n\s*", " ", text)
        if kind == "number":
            step += 1
            lines.append(f"{step}. {text}")
        elif kind == "bullet":
            step = 0
            lines.append(f"- {text}")
        else:
            step = 0
            lines.append(f"## {text}" if _bold(b) and len(text) <= HEADING_MAX else text)
    out = [{"title": e["title"] or "Untitled", "content": "\n".join(e["lines"]).strip(), "position": i}
           for i, e in enumerate(entries) if e["lines"] or e["title"]]
    if not out:
        raise DocError('No entries found. Each entry must start with a line like "If asked questions about <topic>, answer with".')
    return out

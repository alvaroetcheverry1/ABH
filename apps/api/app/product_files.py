"""Archivos entregables: guías en PDF (desde el texto del agente) y plantillas en Excel (desde una
especificación). Se guardan en sites/<landing>/d/<token>/ con una página de descarga.

Entrega: tras pagar, Stripe redirige a esa página. El token tiene 192 bits y no aparece en la
landing, pero quien tenga el enlace puede descargar: razonable para productos digitales baratos.
Con servidor propio se sustituirá por enlaces firmados y caducables.
"""

import html
import re
import secrets
from pathlib import Path
from typing import Any

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import (
    KeepTogether,
    ListFlowable,
    ListItem,
    PageBreak,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

from .landing import SITES_DIR, slugify

MAX_CHARS = 200_000
MAX_SHEETS, MAX_COLS, MAX_ROWS = 8, 30, 500


class FileError(ValueError):
    pass


def _inline(text: str) -> str:
    """Escapa y convierte **negrita** y *cursiva* del markdown a las marcas de ReportLab."""
    t = html.escape(text)
    t = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", t)
    return re.sub(r"(?<!\*)\*(?!\s)(.+?)(?<!\s)\*(?!\*)", r"<i>\1</i>", t)


def markdown_to_pdf(title: str, body: str, path: Path, ai_note: bool = True) -> None:
    if not body.strip() or len(body) < 300:
        raise FileError("El contenido es demasiado corto para un producto (mínimo 300 caracteres)")
    if len(body) > MAX_CHARS:
        raise FileError("Contenido demasiado largo")
    ss = getSampleStyleSheet()
    base = ParagraphStyle("b", parent=ss["BodyText"], fontSize=10.5, leading=15, alignment=TA_LEFT)
    h1 = ParagraphStyle("h1", parent=ss["Heading1"], fontSize=20, leading=24, spaceAfter=10)
    h2 = ParagraphStyle("h2", parent=ss["Heading2"], fontSize=14, leading=18, spaceBefore=10)
    h3 = ParagraphStyle("h3", parent=ss["Heading3"], fontSize=12, leading=15, spaceBefore=6)
    story: list[Any] = [Paragraph(_inline(title), h1), Spacer(1, 6 * mm)]
    bullets: list[Any] = []

    def flush() -> None:
        if bullets:
            story.append(ListFlowable(list(bullets), bulletType="bullet", leftIndent=12))
            bullets.clear()

    for raw in body.splitlines():
        line = raw.rstrip()
        if not line.strip():
            flush()
            story.append(Spacer(1, 2 * mm))
            continue
        if line.strip() in ("---", "***"):
            flush()
            story.append(PageBreak())
        elif m := re.match(r"^(#{1,3})\s+(.*)", line):
            flush()
            story.append(Paragraph(_inline(m.group(2)), {1: h2, 2: h2, 3: h3}[len(m.group(1))]))
        elif m := re.match(r"^\s*(?:[-*•]|\d+[.)])\s+(.*)", line):
            bullets.append(ListItem(Paragraph(_inline(m.group(1)), base), leftIndent=12))
        else:
            flush()
            story.append(Paragraph(_inline(line), base))
    flush()
    if ai_note:
        story += [Spacer(1, 8 * mm), Paragraph(
            "<i>Parte de este contenido se ha elaborado con ayuda de IA.</i>", base)]
    doc = SimpleDocTemplate(str(path), pagesize=A4, title=title, author="",
                            leftMargin=20 * mm, rightMargin=20 * mm, topMargin=18 * mm,
                            bottomMargin=18 * mm)
    doc.build(story)


ACCENT = colors.HexColor("#0F766E")
INK = colors.HexColor("#111827")
MUTED = colors.HexColor("#6B7280")


def _styles() -> dict[str, ParagraphStyle]:
    ss = getSampleStyleSheet()
    base = ParagraphStyle("body", parent=ss["BodyText"], fontName="Helvetica", fontSize=10.5,
                          leading=15.5, textColor=INK, spaceAfter=4)
    return {
        "body": base,
        "cover_title": ParagraphStyle("ct", parent=base, fontName="Helvetica-Bold", fontSize=30,
                                      leading=36, textColor=INK, spaceAfter=14),
        "cover_sub": ParagraphStyle("cs", parent=base, fontSize=14, leading=20, textColor=MUTED),
        "h1": ParagraphStyle("h1", parent=base, fontName="Helvetica-Bold", fontSize=22, leading=27,
                             textColor=ACCENT, spaceBefore=4, spaceAfter=12),
        "h2": ParagraphStyle("h2", parent=base, fontName="Helvetica-Bold", fontSize=14, leading=18,
                             textColor=INK, spaceBefore=12, spaceAfter=6),
        "h3": ParagraphStyle("h3", parent=base, fontName="Helvetica-Bold", fontSize=11.5,
                             leading=15, textColor=INK, spaceBefore=8, spaceAfter=4),
        "toc": ParagraphStyle("toc", parent=base, fontSize=11.5, leading=20),
        "callout": ParagraphStyle("co", parent=base, textColor=INK, leading=15),
        "cell": ParagraphStyle("cell", parent=base, fontSize=9, leading=12, spaceAfter=0),
        "cell_h": ParagraphStyle("cellh", parent=base, fontName="Helvetica-Bold", fontSize=9,
                                 leading=12, textColor=colors.white, spaceAfter=0),
    }


def _table(rows: list[list[str]], st: dict[str, ParagraphStyle], width: float) -> Table:
    ncols = max(len(r) for r in rows)
    data = [[Paragraph(_inline(c), st["cell_h"] if i == 0 else st["cell"])
             for c in r + [""] * (ncols - len(r))] for i, r in enumerate(rows)]
    t = Table(data, colWidths=[width / ncols] * ncols, repeatRows=1)
    t.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), ACCENT),
        ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#D1D5DB")),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F3F4F6")]),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("TOPPADDING", (0, 0), (-1, -1), 4), ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
    ]))
    return t


def _callout(text: str, st: dict[str, ParagraphStyle], width: float) -> Table:
    t = Table([[Paragraph(_inline(text), st["callout"])]], colWidths=[width])
    t.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#ECFDF5")),
        ("LINEBEFORE", (0, 0), (0, -1), 3, ACCENT),
        ("LEFTPADDING", (0, 0), (-1, -1), 10), ("TOPPADDING", (0, 0), (-1, -1), 8),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 8),
    ]))
    return t


def _checklist(items: list[tuple[bool, str]], st: dict[str, ParagraphStyle], width: float) -> Table:
    data = [[Paragraph("<b>x</b>" if done else "", st["cell"]), Paragraph(_inline(t), st["body"])]
            for done, t in items]
    t = Table(data, colWidths=[5 * mm, width - 8 * mm])
    style = [("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (1, 0), (1, -1), 6),
             ("TOPPADDING", (0, 0), (-1, -1), 2), ("BOTTOMPADDING", (0, 0), (-1, -1), 2)]
    for i in range(len(items)):  # una casilla dibujada por fila
        style += [("BOX", (0, i), (0, i), 0.8, ACCENT), ("ALIGN", (0, i), (0, i), "CENTER")]
    t.setStyle(TableStyle(style))
    return t


def _body_flowables(md: str, st: dict[str, ParagraphStyle], width: float) -> list[Any]:
    out: list[Any] = []
    items: list[Any] = []
    kind: str | None = None  # bullet | number | check
    checks: list[tuple[bool, str]] = []
    table: list[list[str]] = []

    def flush() -> None:
        nonlocal kind
        if items:
            extra = {"bulletFontName": "Helvetica-Bold"} if kind == "number" else {}
            out.append(ListFlowable(list(items), bulletType="1" if kind == "number" else "bullet",
                                    leftIndent=16, bulletColor=ACCENT, **extra))
            items.clear()
        if checks:
            out.extend([_checklist(list(checks), st, width), Spacer(1, 2 * mm)])
            checks.clear()
        if table:
            out.extend([Spacer(1, 2 * mm), _table(list(table), st, width), Spacer(1, 3 * mm)])
            table.clear()
        kind = None

    def add(k: str, item: Any) -> None:
        nonlocal kind
        if kind and kind != k:
            flush()
        kind = k
        if k == "check":
            checks.append(item)
        else:
            items.append(item)

    for raw in md.splitlines():
        line = raw.rstrip()
        if re.match(r"^\s*\|", line) and line.count("|") >= 2:  # filas con o sin | final
            if kind:
                flush()
            cells = [c.strip() for c in line.strip().strip("|").split("|")]
            if table and len(cells) != len(table[0]) and not all(
                    re.fullmatch(r":?-{2,}:?", c) for c in cells if c):
                cells = (cells + [""] * len(table[0]))[:len(table[0])]
            if not all(re.fullmatch(r":?-{2,}:?", c) for c in cells if c):
                table.append(cells)
            continue
        if table:
            flush()
        if not line.strip():
            flush()
            continue
        if m := re.match(r"^#{1,3}\s+(.*)", line):
            flush()
            level = len(line) - len(line.lstrip("#"))
            out.append(Paragraph(_inline(m.group(1)), st["h2" if level <= 2 else "h3"]))
        elif m := re.match(r"^\s*>\s?(.*)", line):
            flush()
            out += [_callout(m.group(1), st, width), Spacer(1, 3 * mm)]
        elif m := re.match(r"^\s*[-*]\s+\[( |x|X)\]\s+(.*)", line):
            add("check", (m.group(1).lower() == "x", m.group(2)))
        elif m := re.match(r"^\s*\d+[.)]\s+(.*)", line):
            add("number", ListItem(Paragraph(_inline(m.group(1)), st["body"]), leftIndent=16))
        elif m := re.match(r"^\s*[-*•]\s+(.*)", line):
            add("bullet", ListItem(Paragraph(_inline(m.group(1)), st["body"]), leftIndent=16))
        else:
            flush()
            out.append(Paragraph(_inline(line), st["body"]))
    flush()
    return out


def build_book(title: str, subtitle: str, audience: str, chapters: list[tuple[str, str]],
               path: Path, ai_note: bool = True, disclaimer: str = "") -> None:
    """Libro maquetado: portada, índice, un capítulo por página nueva y números de página."""
    if not chapters:
        raise FileError("Sin capítulos")
    # El número lo pone el maquetador: se quita si el título ya lo trae ("3. Título").
    chapters = [(re.sub(r"^\s*\d+\s*[.)-]\s*", "", t), b) for t, b in chapters]
    st = _styles()
    width = A4[0] - 40 * mm
    story: list[Any] = [Spacer(1, 55 * mm), Paragraph(_inline(title), st["cover_title"])]
    if subtitle:
        story.append(Paragraph(_inline(subtitle), st["cover_sub"]))
    story += [Spacer(1, 10 * mm), Paragraph(f"<b>Para:</b> {_inline(audience)}", st["body"]),
              PageBreak()]
    if disclaimer:
        story += [Paragraph("Aviso importante", st["h2"]), _callout(disclaimer, st, A4[0] - 40 * mm),
                  Spacer(1, 8 * mm)]
    story += [Paragraph("Contenido", st["h1"])]
    story += [Paragraph(f"{i}.&nbsp;&nbsp;{_inline(t)}", st["toc"]) for i, (t, _) in
              enumerate(chapters, 1)]
    for i, (t, body) in enumerate(chapters, 1):
        story.append(PageBreak())
        story.append(KeepTogether([Paragraph(f"{i}. {_inline(t)}", st["h1"])]))
        story += _body_flowables(body, st, width)
    if ai_note:
        story += [Spacer(1, 8 * mm), Paragraph(
            "<i>Parte de este contenido se ha elaborado con ayuda de IA y ha pasado una revisión "
            "de calidad antes de publicarse.</i>", st["body"])]

    def footer(canvas: Any, doc: Any) -> None:
        if doc.page == 1:
            return
        canvas.saveState()
        canvas.setFont("Helvetica", 8)
        canvas.setFillColor(MUTED)
        canvas.drawString(20 * mm, 12 * mm, title[:90])
        canvas.drawRightString(A4[0] - 20 * mm, 12 * mm, str(doc.page))
        canvas.restoreState()

    doc = SimpleDocTemplate(str(path), pagesize=A4, title=title, author="",
                            leftMargin=20 * mm, rightMargin=20 * mm, topMargin=20 * mm,
                            bottomMargin=20 * mm)
    doc.build(story, onFirstPage=footer, onLaterPages=footer)


def spec_to_xlsx(spec: dict[str, Any], path: Path) -> None:
    """spec = {"sheets": [{"name", "columns": [..], "rows": [[..]], "widths": [..]}]}.
    Las fórmulas se permiten como texto que empieza por '=' (se validan contra caracteres raros)."""
    sheets = spec.get("sheets") if isinstance(spec, dict) else None
    if not isinstance(sheets, list) or not 1 <= len(sheets) <= MAX_SHEETS:
        raise FileError(f"La plantilla necesita entre 1 y {MAX_SHEETS} hojas")
    wb = Workbook()
    wb.remove(wb.active)
    head_fill = PatternFill("solid", fgColor="1F2937")
    for sh in sheets:
        cols = [str(c)[:60] for c in sh.get("columns", [])]
        rows = sh.get("rows", [])
        if not 1 <= len(cols) <= MAX_COLS or not isinstance(rows, list) or len(rows) > MAX_ROWS:
            raise FileError("Hoja con columnas o filas fuera de rango")
        name = re.sub(r"[\[\]:*?/\\]", "", str(sh.get("name", "Hoja")))[:31] or "Hoja"
        ws = wb.create_sheet(name)
        ws.append(cols)
        for cell in ws[1]:
            cell.font = Font(bold=True, color="FFFFFF")
            cell.fill = head_fill
            cell.alignment = Alignment(vertical="center")
        for r in rows:
            vals = []
            for v in list(r)[:MAX_COLS]:
                if isinstance(v, str) and v.startswith("=") and not re.fullmatch(
                        r"=[A-Z0-9:+\-*/()., ;<>\"%$!&A-Za-z]{1,200}", v):
                    raise FileError(f"Fórmula no permitida: {v[:40]}")
                vals.append(v)
            ws.append(vals)
        for i, w in enumerate(sh.get("widths") or [max(12, len(c) + 4) for c in cols], 1):
            ws.column_dimensions[get_column_letter(i)].width = min(float(w), 60)
        ws.freeze_panes = "A2"
    wb.save(str(path))


def delivery_dir(product_title: str, token: str, base: Path | None = None) -> Path:
    d = (base or SITES_DIR) / slugify(product_title) / "d" / token
    d.mkdir(parents=True, exist_ok=True)
    return d


def write_delivery_page(folder: Path, title: str, files: list[str], locale: str = "en") -> None:
    es = locale.lower().startswith("es")
    links = "".join(f'<li><a href="{html.escape(f, quote=True)}" download>{html.escape(f)}</a></li>'
                    for f in files)
    heading = "Gracias por tu compra" if es else "Thank you for your purchase"
    note = ("Descarga tus archivos. Guarda esta página: el enlace es personal."
            if es else "Download your files. Keep this page: the link is personal.")
    (folder / "index.html").write_text(f"""<!doctype html><html lang="{html.escape(locale)}"><head>
<meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="robots" content="noindex,nofollow"><meta name="referrer" content="no-referrer">
<title>{html.escape(title)}</title><style>body{{font:16px/1.6 system-ui,sans-serif;max-width:620px;
margin:48px auto;padding:0 20px;color:#111}}a{{color:#111;font-weight:600}}li{{margin:10px 0}}</style>
</head><body><h1>{heading}</h1><p>{html.escape(title)}</p><p>{note}</p><ul>{links}</ul></body></html>""",
                                      encoding="utf-8")


def new_token() -> str:
    return secrets.token_urlsafe(24)

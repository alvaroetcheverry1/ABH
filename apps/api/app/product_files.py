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
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import (
    ListFlowable,
    ListItem,
    PageBreak,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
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

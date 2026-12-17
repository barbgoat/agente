"""Exportação de resultados/referências para Excel, CSV e PDF."""
from __future__ import annotations

import csv
from pathlib import Path

from ..dominio.modelos import nivel

COLUMNS = [
    ("referencia", "Referência"), ("marca", "Marca"), ("fornecedor", "Fornecedor"),
    ("descricao", "Descrição"), ("preco", "Preço"), ("data", "Data consulta"),
    ("datasheet", "Datasheet"), ("link", "Página de origem"), ("confianca", "Resultado"),
    ("quantidade", "Qtd."), ("pedido", "Material pedido"), ("motor", "Motor"), ("duvida", "Dúvida"),
]


def _row(r: dict) -> list:
    out = []
    for key, _ in COLUMNS:
        v = r.get(key)
        if key == "pedido" and v is None:
            v = r.get("pedido_original")
        if key == "confianca":
            v = nivel(v)  # os registos antigos com o nome de hoje (4.12)
        if key == "quantidade" and isinstance(v, float) and v.is_integer():
            v = int(v)
        out.append("" if v is None else v)
    return out


def to_csv(rows: list[dict], path: Path) -> None:
    # ";" e utf-8 com BOM: abre diretamente no Excel em português
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f, delimiter=";")
        w.writerow([h for _, h in COLUMNS])
        for r in rows:
            w.writerow(_row(r))


def to_xlsx(rows: list[dict], path: Path, titulo: str = "Referências") -> None:
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill
    from openpyxl.utils import get_column_letter

    wb = Workbook()
    ws = wb.active
    ws.title = titulo[:31] or "Referências"
    ws.append([h for _, h in COLUMNS])
    for c in ws[1]:
        c.font = Font(bold=True, color="FFFFFF")
        c.fill = PatternFill("solid", fgColor="305496")
    for r in rows:
        ws.append(_row(r))
    link_cols = {i + 1 for i, (k, _) in enumerate(COLUMNS) if k in ("link", "datasheet")}
    for row in ws.iter_rows(min_row=2):
        for c in row:
            if c.column in link_cols and isinstance(c.value, str) and c.value.startswith("http"):
                c.hyperlink = c.value
                c.font = Font(color="0563C1", underline="single")
    widths = {"referencia": 22, "marca": 14, "fornecedor": 18, "descricao": 45, "preco": 14, "data": 12,
              "datasheet": 30, "link": 40, "confianca": 12, "quantidade": 7, "pedido": 30, "motor": 10, "duvida": 40}
    for i, (k, _) in enumerate(COLUMNS, 1):
        ws.column_dimensions[get_column_letter(i)].width = widths.get(k, 15)
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = ws.dimensions
    wb.save(path)


def to_pdf(rows: list[dict], path: Path, titulo: str = "Referências") -> None:
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
    from xml.sax.saxutils import escape

    from ..dominio.modelos import today

    styles = getSampleStyleSheet()
    small = styles["BodyText"].clone("small", fontSize=7, leading=8.5)
    cols = [c for c in COLUMNS if c[0] not in ("motor", "duvida", "pedido")]
    head = [Paragraph(f"<b>{h}</b>", small) for _, h in cols]
    data = [head]
    for r in rows:
        line = []
        for k, _ in cols:
            v = r.get(k)
            v = "" if v is None else (f"{v:g}" if isinstance(v, float) else str(v))
            if k in ("link", "datasheet") and v.startswith("http"):
                v = f'<link href="{escape(v)}" color="blue">{escape(v[:60])}</link>'
            else:
                v = escape(v)
            line.append(Paragraph(v, small))
        data.append(line)
    widths = [28, 18, 24, 62, 18, 16, 30, 46, 16, 10]
    t = Table(data, colWidths=[w * mm for w in widths], repeatRows=1)
    t.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#305496")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("GRID", (0, 0), (-1, -1), 0.25, colors.grey),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F2F2F2")]),
    ]))
    doc = SimpleDocTemplate(str(path), pagesize=landscape(A4), leftMargin=10 * mm, rightMargin=10 * mm,
                            topMargin=10 * mm, bottomMargin=10 * mm, title=titulo)
    doc.build([Paragraph(f"<b>{escape(titulo)}</b> · {today()}", styles["Title"]), Spacer(1, 4 * mm), t])


def export(rows: list[dict], path: Path, titulo: str = "Referências") -> None:
    ext = Path(path).suffix.lower()
    if ext == ".csv":
        to_csv(rows, path)
    elif ext == ".xlsx":
        to_xlsx(rows, path, titulo)
    elif ext == ".pdf":
        to_pdf(rows, path, titulo)
    else:
        raise ValueError(f"Formato não suportado: {ext}")

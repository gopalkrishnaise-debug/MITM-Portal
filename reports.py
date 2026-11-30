"""PDF report generation (college letter format) for the MITM portal. Requires: pip install reportlab pillow"""
import datetime, html, io, os

try:
    from reportlab.lib import colors
    from reportlab.lib.enums import TA_CENTER, TA_JUSTIFY, TA_LEFT
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import cm
    from reportlab.platypus import (Image, KeepTogether, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle)
    HAVE_PDF = True
except Exception:  # reportlab missing
    HAVE_PDF = False

INST = "MAHARAJA INSTITUTE OF TECHNOLOGY MYSORE"
SUB = "An Autonomous Institution Affiliated to VTU, Belagavi"
ADDR = "Belawadi, Srirangapatna Tq, Mandya, Karnataka - 571477"
NAVY, GOLD, GREY = "#1f3a68", "#c8962e", "#555555"
LOGO = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static", "logo.jpg")


def need_pdf():
    if not HAVE_PDF:
        raise RuntimeError("PDF reports need the 'reportlab' package. Run:  pip install reportlab pillow")


def tx(s):
    """Escape for Paragraph and drop characters the built-in PDF fonts cannot draw (e.g. Kannada script)."""
    s = "" if s is None else str(s)
    s = s.encode("cp1252", "replace").decode("cp1252")
    return html.escape(s).replace("\n", "<br/>")


def fdate(d):
    try:
        return datetime.date.fromisoformat(str(d)[:10]).strftime("%d %B %Y")
    except Exception:
        return str(d or "")


def _styles():
    ss = getSampleStyleSheet()
    base = ParagraphStyle("b", parent=ss["Normal"], fontName="Helvetica", fontSize=10, leading=14, alignment=TA_JUSTIFY)
    return {
        "b": base,
        "l": ParagraphStyle("l", parent=base, alignment=TA_LEFT),
        "small": ParagraphStyle("s", parent=base, fontSize=8.5, leading=11, alignment=TA_LEFT),
        "cell": ParagraphStyle("c", parent=base, fontSize=8.8, leading=11.5, alignment=TA_LEFT),
        "cellb": ParagraphStyle("cb", parent=base, fontSize=8.8, leading=11.5, alignment=TA_LEFT, fontName="Helvetica-Bold", textColor=colors.white),
        "h": ParagraphStyle("h", parent=base, fontName="Helvetica-Bold", fontSize=11, textColor=colors.HexColor(NAVY), spaceBefore=10, spaceAfter=4, alignment=TA_LEFT),
        "title": ParagraphStyle("t", parent=base, fontName="Helvetica-Bold", fontSize=13, alignment=TA_CENTER, spaceAfter=6, textColor=colors.HexColor(NAVY)),
        "subj": ParagraphStyle("sj", parent=base, fontName="Helvetica-Bold", alignment=TA_LEFT),
    }


def _page(generated_for):
    def draw(canvas, doc):
        w, h = A4
        canvas.saveState()
        cx = w / 2
        if os.path.isfile(LOGO):                                   # college logo at the left of the letterhead
            try:
                canvas.drawImage(LOGO, 1.7 * cm, h - 2.6 * cm, width=2.0 * cm, height=2.0 * cm)
                cx = (1.7 * cm + 2.0 * cm + 0.4 * cm + (w - 1.7 * cm)) / 2
            except Exception:
                pass
        from reportlab.pdfbase.pdfmetrics import stringWidth
        size = 15
        while size > 10 and stringWidth(INST, "Helvetica-Bold", size) > 2 * min(cx - 1.7 * cm, w - 1.7 * cm - cx):
            size -= 0.5
        canvas.setFillColor(colors.HexColor(NAVY))
        canvas.setFont("Helvetica-Bold", size)
        canvas.drawCentredString(cx, h - 1.35 * cm, INST)
        canvas.setFont("Helvetica", 9.5)
        canvas.setFillColor(colors.HexColor(GREY))
        canvas.drawCentredString(cx, h - 1.9 * cm, SUB)
        canvas.drawCentredString(cx, h - 2.35 * cm, ADDR)
        canvas.setStrokeColor(colors.HexColor(NAVY)); canvas.setLineWidth(1.6)
        canvas.line(1.7 * cm, h - 2.7 * cm, w - 1.7 * cm, h - 2.7 * cm)
        canvas.setStrokeColor(colors.HexColor(GOLD)); canvas.setLineWidth(0.8)
        canvas.line(1.7 * cm, h - 2.82 * cm, w - 1.7 * cm, h - 2.82 * cm)
        canvas.setStrokeColor(colors.HexColor("#bbbbbb")); canvas.setLineWidth(0.5)
        canvas.line(1.7 * cm, 1.5 * cm, w - 1.7 * cm, 1.5 * cm)
        canvas.setFont("Helvetica", 7.5); canvas.setFillColor(colors.HexColor(GREY))
        canvas.drawString(1.7 * cm, 1.05 * cm, f"{generated_for} | Generated {datetime.date.today():%d %b %Y} by MITM Faculty Portal")
        canvas.drawRightString(w - 1.7 * cm, 1.05 * cm, f"Page {doc.page}")
        canvas.restoreState()
    return draw


def _doc(buf, label):
    return SimpleDocTemplate(buf, pagesize=A4, leftMargin=1.9 * cm, rightMargin=1.9 * cm, topMargin=3.4 * cm, bottomMargin=2.0 * cm,
                             title=label, author="MITM Faculty Portal"), _page(label)


def _grid(data, widths, st, header=True, zebra=True):
    rows = []
    for i, r in enumerate(data):
        rows.append([Paragraph(tx(c), st["cellb"] if (header and i == 0) else st["cell"]) for c in r])
    t = Table(rows, colWidths=widths, repeatRows=1 if header else 0)
    style = [("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#b8c0d0")), ("VALIGN", (0, 0), (-1, -1), "TOP"),
             ("LEFTPADDING", (0, 0), (-1, -1), 4), ("RIGHTPADDING", (0, 0), (-1, -1), 4), ("TOPPADDING", (0, 0), (-1, -1), 3), ("BOTTOMPADDING", (0, 0), (-1, -1), 3)]
    if header:
        style.append(("BACKGROUND", (0, 0), (-1, 0), colors.HexColor(NAVY)))
    if zebra:
        for i in range(1 if header else 0, len(rows)):
            if i % 2 == 0:
                style.append(("BACKGROUND", (0, i), (-1, i), colors.HexColor("#f3f5fa")))
    t.setStyle(TableStyle(style))
    return t


def _photos(photos, st, width):
    cells, out = [], []
    for ph in photos:
        try:
            from PIL import Image as PI
            with PI.open(ph["path"]) as im:
                iw, ih = im.size
            box_w, box_h = 8.0 * cm, 6.0 * cm
            sc = min(box_w / iw, box_h / ih)
            img = Image(ph["path"], width=iw * sc, height=ih * sc)
        except Exception:
            img = Paragraph("(photo could not be embedded)", st["small"])
        cap = Paragraph(tx(ph.get("caption") or ""), st["small"])
        cells.append([img, cap])
    for i in range(0, len(cells), 2):
        row = cells[i:i + 2]
        if len(row) == 1:
            row.append(["", ""])
        out.append(row)
    flow = []
    for row in out:
        t = Table([[row[0][0], row[1][0]], [row[0][1], row[1][1]]], colWidths=[width / 2] * 2)
        t.setStyle(TableStyle([("ALIGN", (0, 0), (-1, -1), "CENTER"), ("VALIGN", (0, 0), (-1, -1), "TOP"), ("BOTTOMPADDING", (0, 1), (-1, 1), 8)]))
        flow.append(KeepTogether(t))
    return flow


def visit_pdf(v, fac, photos, discussions):
    """Individual visit report as a formal college letter."""
    need_pdf()
    st, buf = _styles(), io.BytesIO()
    ref = f"MITM/FVR/{(v.get('entry_date') or '')[:4] or datetime.date.today().year}/{int(v['id']):04d}"
    doc, page = _doc(buf, f"Visit Report {ref}")
    W = A4[0] - 3.8 * cm
    venue = ", ".join(x for x in [v.get("college"), v.get("place")] if x) or "the place of visit"
    loc = ", ".join(x for x in [v.get("place"), v.get("taluk"), v.get("district")] if x)
    f = [Spacer(1, 2)]
    top = Table([[Paragraph(f"<b>Ref. No.:</b> {tx(ref)}", st["l"]), Paragraph(f"<b>Date:</b> {datetime.date.today():%d %B %Y}", ParagraphStyle("r", parent=st["l"], alignment=2))]], colWidths=[W * .6, W * .4])
    top.setStyle(TableStyle([("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0)]))
    f += [top, Spacer(1, 8)]
    f.append(Paragraph("<b>To,</b><br/>The Principal,<br/>Maharaja Institute of Technology Mysore,<br/>Belawadi, Srirangapatna Tq, Mandya - 571477", st["l"]))
    f.append(Spacer(1, 4))
    dept = fac.get("department") or ""
    f.append(Paragraph(f"<b>Through:</b> The Head of the Department{', ' + tx(dept) if dept else ''}", st["l"]))
    f.append(Spacer(1, 8))
    f.append(Paragraph(f"<b>Subject:</b> Report on visit to {tx(venue)} on {tx(fdate(v.get('entry_date')))} - reg.", st["subj"]))
    f.append(Spacer(1, 8))
    f.append(Paragraph("Respected Sir/Madam,", st["l"]))
    f.append(Spacer(1, 4))
    intro = (f"With reference to the subject cited above, I, <b>{tx(fac.get('name'))}</b>"
             f"{', ' + tx(fac.get('designation')) if fac.get('designation') else ''}"
             f"{', Department of ' + tx(dept) if dept else ''} (Emp. ID: {tx(fac.get('emp_id'))}), "
             f"hereby submit the report of my visit to <b>{tx(venue)}</b>"
             f"{' (' + tx(loc) + ')' if loc else ''} on <b>{tx(fdate(v.get('entry_date')))}</b>"
             f", titled <i>\"{tx(v.get('title'))}\"</i>. The details are given below.")
    f.append(Paragraph(intro, st["b"]))

    f.append(Paragraph("1. Visit details", st["h"]))
    rows = [["Faculty", f"{fac.get('name') or ''} ({fac.get('emp_id') or ''})"], ["Date of visit", fdate(v.get("entry_date"))],
            ["Place", loc or "-"], ["College / School", v.get("college") or "-"], ["Students interacted", str(v.get("students_met") or 0)]]
    t = _grid(rows, [W * .28, W * .72], st, header=False, zebra=False)
    t.setStyle(TableStyle([("BACKGROUND", (0, 0), (0, -1), colors.HexColor("#eef1f8"))]))
    f.append(t)

    if (v.get("details") or "").strip():
        f.append(Paragraph("2. Description of the visit", st["h"]))
        f.append(Paragraph(tx(v["details"]), st["b"]))
    n = 3
    if discussions:
        f.append(Paragraph(f"{n}. Discussions with students - inputs and responses", st["h"]))
        data = [["#", "Student (class / school)", "Student's input / feedback", "Faculty response"]]
        for i, d in enumerate(discussions, 1):
            who = d.get("student_name") or "Student"
            if d.get("student_info"):
                who += f"\n{d['student_info']}"
            data.append([str(i), who, d.get("student_input") or "", d.get("faculty_response") or ""])
        f.append(_grid(data, [W * .06, W * .22, W * .38, W * .34], st))
        n += 1
    if (v.get("outcome") or "").strip():
        f.append(Paragraph(f"{n}. Outcome / overall feedback", st["h"]))
        f.append(Paragraph(tx(v["outcome"]), st["b"]))
        n += 1
    if photos:
        pf = _photos(photos, st, W)
        f.append(KeepTogether([Paragraph(f"{n}. Photographs", st["h"]), pf[0]]))   # heading never left alone at page end
        f += pf[1:]
    sign = [Spacer(1, 10), Paragraph("Kindly take the above report on record.", st["b"]), Spacer(1, 6),
            Paragraph("Thanking you,<br/>Yours faithfully,", st["l"]), Spacer(1, 30),
            Paragraph(f"<b>{tx(fac.get('name'))}</b><br/>{tx(fac.get('designation') or '')}{', ' if fac.get('designation') and dept else ''}{tx(dept)}<br/>Maharaja Institute of Technology Mysore", st["l"]),
            Spacer(1, 26)]
    box = Table([["Head of the Department", "", "Principal"]], colWidths=[W * .34, W * .32, W * .34])
    box.setStyle(TableStyle([("FONT", (0, 0), (-1, -1), "Helvetica-Bold", 9), ("TOPPADDING", (0, 0), (-1, -1), 4),
                             ("LINEABOVE", (0, 0), (0, 0), 0.6, colors.black), ("LINEABOVE", (2, 0), (2, 0), 0.6, colors.black),
                             ("ALIGN", (0, 0), (0, 0), "CENTER"), ("ALIGN", (2, 0), (2, 0), "CENTER"),
                             ("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0)]))
    sign.append(box)
    f.append(KeepTogether(sign))
    doc.build(f, onFirstPage=page, onLaterPages=page)
    return buf.getvalue()


def _totals_line(tot, st):
    cells = [("Visits", tot.get("visits", 0)), ("Places", tot.get("places", 0)), ("Students met", tot.get("students_met", 0)),
             ("Discussions", tot.get("discussions", 0)), ("Photos", tot.get("photos", 0))]
    return cells


def _stat_row(pairs, W, st):
    head = [Paragraph(f"<font size=8 color='{GREY}'>{tx(k)}</font>", ParagraphStyle("x", parent=st["l"], alignment=TA_CENTER)) for k, _ in pairs]
    vals = [Paragraph(f"<font size=15 color='{NAVY}'><b>{tx(v)}</b></font>", ParagraphStyle("y", parent=st["l"], alignment=TA_CENTER, leading=20)) for _, v in pairs]
    t = Table([vals, head], colWidths=[W / len(pairs)] * len(pairs))
    t.setStyle(TableStyle([("BOX", (0, 0), (-1, -1), 0.5, colors.HexColor("#b8c0d0")), ("INNERGRID", (0, 0), (-1, -1), 0.3, colors.HexColor("#dde3ee")),
                           ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#f7f9fd"))]))
    return t


def _period(dfrom, dto):
    if dfrom and dto:
        return f"{fdate(dfrom)} to {fdate(dto)}"
    if dfrom:
        return f"from {fdate(dfrom)}"
    if dto:
        return f"up to {fdate(dto)}"
    return "all dates"


def faculty_pdf(fac, tot, visits, dfrom=None, dto=None):
    """Individual faculty summary report."""
    need_pdf()
    st, buf = _styles(), io.BytesIO()
    doc, page = _doc(buf, f"Faculty Summary - {fac.get('name')}")
    W = A4[0] - 3.8 * cm
    f = [Paragraph("FACULTY VISIT SUMMARY REPORT", st["title"])]
    info = [["Faculty", f"{fac.get('name')} ({fac.get('emp_id')})"], ["Department", fac.get("department") or "-"],
            ["Designation", fac.get("designation") or "-"], ["Period", _period(dfrom, dto)], ["Places assigned", str(tot.get("assigned", 0))]]
    t = _grid(info, [W * .25, W * .75], st, header=False, zebra=False)
    t.setStyle(TableStyle([("BACKGROUND", (0, 0), (0, -1), colors.HexColor("#eef1f8"))]))
    f += [t, Spacer(1, 10), _stat_row(_totals_line(tot, st), W, st)]
    f.append(Paragraph("Visits", st["h"]))
    if visits:
        data = [["Date", "Title", "Place / College", "District", "Students", "Disc.", "Photos"]]
        for v in visits:
            data.append([fdate(v.get("entry_date")), v.get("title"), ", ".join(x for x in [v.get("college"), v.get("place")] if x), v.get("district") or "",
                         str(v.get("students_met") or 0), str(v.get("discussions") or 0), str(v.get("photos") or 0)])
        f.append(_grid(data, [W * .13, W * .24, W * .26, W * .13, W * .08, W * .07, W * .09], st))
        quotes = [(v, d) for v in visits for d in v.get("_disc", [])][:12]
        if quotes:
            f.append(Paragraph("Selected student inputs and responses", st["h"]))
            data = [["Visit", "Student input", "Faculty response"]]
            for v, d in quotes:
                data.append([f"{fdate(v.get('entry_date'))}\n{v.get('place') or ''}", d.get("student_input") or "", d.get("faculty_response") or ""])
            f.append(_grid(data, [W * .2, W * .4, W * .4], st))
    else:
        f.append(Paragraph("No visit reports submitted in this period.", st["l"]))
    f += [Spacer(1, 30), Paragraph(f"<b>{tx(fac.get('name'))}</b><br/>{tx(fac.get('department') or '')}", st["l"])]
    doc.build(f, onFirstPage=page, onLaterPages=page)
    return buf.getvalue()


def summary_pdf(rows, tot, by_district, dfrom=None, dto=None):
    """Overall summary of all faculty reports (admin)."""
    need_pdf()
    st, buf = _styles(), io.BytesIO()
    doc, page = _doc(buf, "Faculty Reports Summary")
    W = A4[0] - 3.8 * cm
    f = [Paragraph("CONSOLIDATED SUMMARY OF FACULTY VISIT REPORTS", st["title"]), Paragraph(f"Period: {tx(_period(dfrom, dto))}", ParagraphStyle("p", parent=st["l"], alignment=TA_CENTER)), Spacer(1, 8)]
    f.append(_stat_row([("Faculty", tot.get("faculty", 0)), ("Visits", tot.get("visits", 0)), ("Students met", tot.get("students_met", 0)),
                        ("Discussions", tot.get("discussions", 0)), ("Photos", tot.get("photos", 0))], W, st))
    f.append(Paragraph("Faculty-wise summary", st["h"]))
    data = [["Faculty", "Dept", "Assigned", "Visits", "Places", "Students", "Disc.", "Photos"]]
    for r in rows:
        data.append([f"{r['name']} ({r['emp_id']})", r.get("department") or "", str(r["assigned"]), str(r["visits"]), str(r["places"]), str(r["students_met"]), str(r["discussions"]), str(r["photos"])])
    f.append(_grid(data, [W * .30, W * .12, W * .10, W * .08, W * .09, W * .10, W * .09, W * .09], st))
    if by_district:
        f.append(Paragraph("District-wise visits", st["h"]))
        data = [["District", "Visits", "Students met"]] + [[d["district"] or "(no district)", str(d["visits"]), str(d["students_met"])] for d in by_district]
        f.append(_grid(data, [W * .5, W * .25, W * .25], st))
    doc.build(f, onFirstPage=page, onLaterPages=page)
    return buf.getvalue()

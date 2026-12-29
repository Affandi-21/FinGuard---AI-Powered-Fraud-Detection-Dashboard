"""
Generates the FinGuard Data Flow Diagrams (Level 0 and Level 1, Gane & Sarson notation) with Graphviz.
Run:  python make_dfd.py      (needs Graphviz: https://graphviz.org/download/ - 'dot' on the PATH)
Edit the flows below and re-run to change the diagrams.
"""
import subprocess
from pathlib import Path

OUT = Path(__file__).parent
BLUE, GREEN, PURPLE, SLATE, RED = "#2563EB", "#15803D", "#7C3AED", "#475569", "#B91C1C"

HEAD = '''digraph G {{
  rankdir=LR; splines=true; nodesep={nodesep}; ranksep={ranksep}; pad=0.4; bgcolor="white";
  labelloc=t; fontname="Helvetica-Bold"; fontsize=22; label="{title}";
  node [fontname="Helvetica", fontsize=13];
  edge [fontname="Helvetica", fontsize=10.5, arrowsize=0.9, penwidth=1.5];
'''


def entity(name, fill):
    return f'  {name} [shape=box, style="filled", fillcolor="{fill}", penwidth=2.5, width=1.7, height=0.8, fontsize=16, label=<<B>{name}</B>>];\n'


def process(pid, title, fill="#DCFCE7", idfill="#86EFAC", w=2.1):
    return (f'  P{pid} [shape=none, margin=0, label=<<TABLE BORDER="2" CELLBORDER="1" CELLSPACING="0" CELLPADDING="6" '
            f'STYLE="rounded" BGCOLOR="{fill}"><TR><TD BGCOLOR="{idfill}" ALIGN="LEFT"><B>{pid}.0</B></TD></TR>'
            f'<TR><TD WIDTH="{int(w*70)}"><B>{title}</B></TD></TR></TABLE>>];\n')


def store(sid, name, dashed=False):
    border = '' if not dashed else ' STYLE="dashed"'
    return (f'  D{sid} [shape=none, margin=0, label=<<TABLE BORDER="0" CELLBORDER="0" CELLSPACING="0" CELLPADDING="7">'
            f'<TR><TD BORDER="2" BGCOLOR="#FDE68A"{border}><B>D{sid}</B></TD>'
            f'<TD SIDES="TB" BORDER="2" BGCOLOR="#FEF3C7" ALIGN="LEFT"{border}> {name} </TD></TR></TABLE>>];\n')


def edge(a, b, label, color, both=False, dashed=False, constraint=True, extra=""):
    attrs = f'color="{color}", fontcolor="{color}", label="{label}"'
    if both:
        attrs += ", dir=both"
    if dashed:
        attrs += ", style=dashed"
    if not constraint:
        attrs += ", constraint=false"
    return f'  {a} -> {b} [{attrs}{extra}];\n'


def level0_pdf(path):
    """Context diagram drawn directly (full control of labels). Gane & Sarson notation."""
    from reportlab.lib import colors as C
    from reportlab.pdfgen import canvas
    W, H = 1191, 842
    c = canvas.Canvas(str(path), pagesize=(W, H))
    HEX = lambda h: C.HexColor(h)                                    # noqa: E731
    blue, green, purple = HEX(BLUE), HEX(GREEN), HEX(PURPLE)
    c.setFont("Helvetica-Bold", 24); c.setFillColor(C.black)
    c.drawCentredString(W / 2, H - 55, "FinGuard - Data Flow Diagram, Level 0 (Context Diagram)")

    def entity(x, y, w, h, name, fill):                              # external entity: square box
        c.setFillColor(HEX(fill)); c.setStrokeColor(C.black); c.setLineWidth(3); c.rect(x, y, w, h, fill=1, stroke=1)
        c.setFillColor(C.black); c.setFont("Helvetica-Bold", 18); c.drawCentredString(x + w / 2, y + h / 2 - 6, name)

    def arrow(x1, y1, x2, y2, color):
        import math
        c.setStrokeColor(color); c.setFillColor(color); c.setLineWidth(2); c.line(x1, y1, x2, y2)
        a = math.atan2(y2 - y1, x2 - x1); L = 11
        pth = c.beginPath(); pth.moveTo(x2, y2)
        pth.lineTo(x2 - L * math.cos(a - 0.35), y2 - L * math.sin(a - 0.35))
        pth.lineTo(x2 - L * math.cos(a + 0.35), y2 - L * math.sin(a + 0.35)); pth.close(); c.drawPath(pth, fill=1, stroke=0)

    def text(x, y, lines, color, align="c", size=10.5):
        c.setFillColor(color); c.setFont("Helvetica", size)
        for k, ln in enumerate(lines):
            yy = y - k * (size + 3)
            {"c": c.drawCentredString, "l": c.drawString, "r": c.drawRightString}[align](x, yy, ln)

    # the system (process 0)
    px, py, pw, ph = 445, 360, 300, 170
    c.setFillColor(HEX("#DCFCE7")); c.setStrokeColor(C.black); c.setLineWidth(3.5); c.roundRect(px, py, pw, ph, 18, fill=1, stroke=1)
    c.setFillColor(HEX("#86EFAC")); c.roundRect(px, py + ph - 34, pw, 34, 14, fill=1, stroke=1)
    c.setFillColor(C.black); c.setFont("Helvetica-Bold", 16); c.drawString(px + 14, py + ph - 24, "0")
    c.setFont("Helvetica-Bold", 20); c.drawCentredString(px + pw / 2, py + ph / 2 - 6, "FinGuard")
    c.drawCentredString(px + pw / 2, py + ph / 2 - 32, "Fraud Detection System")
    cy = py + ph / 2

    entity(40, cy - 35, 150, 70, "Customer", "#DBEAFE")
    entity(1001, cy - 35, 150, 70, "Analyst", "#DCFCE7")
    entity(520, 90, 150, 70, "Admin", "#EDE9FE")

    # Customer <-> system
    arrow(190, cy + 18, px, cy + 18, blue)
    text(318, cy + 100, ["login credentials", "transfer request", "account / transaction queries"], blue, size=10.5)
    arrow(px, cy - 18, 190, cy - 18, blue)
    text(318, cy - 40, ["access token + role", "transfer result (confirmed / rejected)", "balances and transaction history"], blue)
    # Analyst <-> system
    arrow(1001, cy + 18, px + pw, cy + 18, green)
    text(873, cy + 100, ["login credentials", "alert review decisions", "search filters / export requests"], green)
    arrow(px + pw, cy - 18, 1001, cy - 18, green)
    text(873, cy - 40, ["access token + role", "alerts and case details", "statistics, transactions, CSV"], green)
    # Admin <-> system
    arrow(555, 160, 555, py, purple)
    text(545, 290, ["login credentials", "new-customer details", "rule changes (threshold, on/off)", "audit-log requests"], purple, align="r")
    arrow(635, py, 635, 160, purple)
    text(645, 290, ["access token + role", "new-customer confirmation", "fraud rules", "audit log and statistics"], purple, align="l")

    c.setFont("Helvetica-Oblique", 10); c.setFillColor(HEX("#475569"))
    c.drawString(40, 40, "Notation: Gane & Sarson. Square = external entity, rounded box = process, arrow = data flow.")
    c.showPage(); c.save()


def level1():
    d = HEAD.format(nodesep=0.45, ranksep=1.5, title="FinGuard - Data Flow Diagram, Level 1").replace("rankdir=LR", "rankdir=TB")
    d += entity("Customer", "#DBEAFE") + entity("Analyst", "#DCFCE7") + entity("Admin", "#EDE9FE")
    d += process(1, "Authenticate<BR/>User") + process(2, "Manage Customers<BR/>(admin only)") + process(3, "Process<BR/>Transfer")
    d += process(4, "Detect Fraud<BR/>(apply rules)") + process(5, "Review<BR/>Alerts") + process(6, "Provide Dashboard<BR/>and Reports")
    d += process(7, "Manage<BR/>Fraud Rules") + process(8, "Score and Log<BR/>(ML worker)")
    d += store(1, "Users") + store(2, "Accounts") + store(3, "Transactions") + store(4, "Fraud Rules")
    d += store(5, "Fraud Alerts") + store(6, "Audit Log") + store(7, "Detection Logs (MongoDB)")

    # external entities <-> processes (one line = request / response)
    d += edge("Customer", "P1", "credentials / token", BLUE, both=True)
    d += edge("Analyst", "P1", "credentials / token", GREEN, both=True)
    d += edge("Admin", "P1", "credentials / token", PURPLE, both=True)
    d += edge("Admin", "P2", "new-customer details / confirmation", PURPLE, both=True)
    d += edge("Customer", "P3", "transfer request / result", BLUE, both=True)
    d += edge("Analyst", "P5", "review decision / alerts + history", GREEN, both=True)
    d += edge("Customer", "P6", "queries / own accounts + transactions", BLUE, both=True)
    d += edge("Analyst", "P6", "filters, export / statistics, CSV", GREEN, both=True)
    d += edge("Admin", "P6", "report request / audit log, statistics", PURPLE, both=True)
    d += edge("Admin", "P7", "rule changes / rules", PURPLE, both=True)

    # processes <-> data stores
    d += edge("D1", "P1", "user record, password hash", SLATE)
    d += edge("P1", "D6", "login events", SLATE)
    d += edge("P2", "D1", "e-mail check / new user (hashed password)", SLATE, both=True)
    d += edge("P2", "D2", "new account, account status", SLATE)
    d += edge("P2", "D3", "opening deposit", SLATE)
    d += edge("P2", "D6", "customer audit entry", SLATE)
    d += edge("P3", "D2", "balances / new balances", SLATE, both=True)
    d += edge("P3", "D3", "new transaction records", SLATE)
    d += edge("P3", "D6", "transfer audit entry", SLATE)
    d += edge("P3", "P4", "new-transaction event (trigger)", RED, extra=", penwidth=2.2")
    d += edge("D3", "P4", "earlier transactions", SLATE)
    d += edge("D4", "P4", "thresholds, active flags", SLATE)
    d += edge("P4", "D5", "new alerts", SLATE)
    d += edge("P4", "P8", "transaction + alert signal (NOTIFY)", RED, dashed=True)
    d += edge("D5", "P5", "alerts / status update", SLATE, both=True)
    d += edge("D3", "P5", "transaction + account history", SLATE)
    d += edge("D7", "P5", "detection log, model scores", SLATE)
    d += edge("P5", "D6", "review audit entry", SLATE)
    d += edge("D5", "P8", "new alerts, status changes", SLATE)
    d += edge("D3", "P8", "transactions (features)", SLATE)
    d += edge("P8", "D5", "model alerts, scores", SLATE)
    d += edge("P8", "D7", "alert logs, model scores, e-mails", SLATE)
    d += edge("D2", "P6", "accounts", SLATE)
    d += edge("D3", "P6", "transactions", SLATE)
    d += edge("D5", "P6", "alert counts", SLATE)
    d += edge("D6", "P6", "audit entries", SLATE)
    d += edge("D7", "P6", "analytics, model results", SLATE)
    d += edge("D4", "P7", "rules / updated thresholds", SLATE, both=True)
    d += edge("P7", "D6", "rule-change audit entry", SLATE)
    return d + "}\n"


def render(name, dot_text, dpi=170):
    (OUT / f"{name}.dot").write_text(dot_text, encoding="utf-8")
    for fmt, extra in (("png", [f"-Gdpi={dpi}"]), ("svg", [])):
        subprocess.run([("neato" if "layout=neato" in dot_text else "dot"), f"-T{fmt}", *extra, str(OUT / f"{name}.dot"), "-o", str(OUT / f"{name}.{fmt}")], check=True)
    print("created", name + ".png /.svg /.dot")


if __name__ == "__main__":
    level0_pdf(OUT / "dfd_level0.pdf")
    subprocess.run(["pdftoppm", "-r", "130", "-png", "-singlefile", str(OUT / "dfd_level0.pdf"), str(OUT / "dfd_level0")], check=True)
    print("created dfd_level0.pdf / .png")
    (OUT / "dfd_level1.dot").write_text(level1(), encoding="utf-8")
    for fmt, extra in (("png", ["-Gdpi=150"]), ("svg", []), ("pdf", [])):
        subprocess.run(["dot", f"-T{fmt}", *extra, str(OUT / "dfd_level1.dot"), "-o", str(OUT / f"dfd_level1.{fmt}")], check=True)
    print("created dfd_level1 .png / .svg / .pdf / .dot")

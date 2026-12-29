"""Builds FinGuard_DFD_Level0_Level1.pdf = Level 0 + Level 1 (vector) + explanation pages.
Run after make_dfd.py:  python build_dfd_pdf.py   (needs reportlab and pypdf)"""
from pathlib import Path

from pypdf import PdfReader, PdfWriter
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.platypus import PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

HERE = Path(__file__).parent
NAVY, TEAL, LIGHT = colors.HexColor("#14284B"), colors.HexColor("#0F766E"), colors.HexColor("#EEF3F8")
ss = getSampleStyleSheet()
body = ParagraphStyle("b", parent=ss["Normal"], fontName="Helvetica", fontSize=9.5, leading=13, spaceAfter=5)
h1 = ParagraphStyle("h1", parent=body, fontName="Helvetica-Bold", fontSize=15, textColor=NAVY, spaceBefore=4, spaceAfter=8)
h2 = ParagraphStyle("h2", parent=body, fontName="Helvetica-Bold", fontSize=11.5, textColor=TEAL, spaceBefore=10, spaceAfter=4)
cell = ParagraphStyle("c", parent=body, fontSize=8.2, leading=10.4, spaceAfter=0)
head = ParagraphStyle("hd", parent=cell, fontName="Helvetica-Bold", textColor=colors.white)


def table(rows, widths):
    data = [[Paragraph(str(c), head if i == 0 else cell) for c in r] for i, r in enumerate(rows)]
    t = Table(data, colWidths=widths, repeatRows=1)
    st = [("BACKGROUND", (0, 0), (-1, 0), NAVY), ("VALIGN", (0, 0), (-1, -1), "TOP"),
          ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#CBD5E1")),
          ("TOPPADDING", (0, 0), (-1, -1), 3), ("BOTTOMPADDING", (0, 0), (-1, -1), 3)]
    st += [("BACKGROUND", (0, i), (-1, i), LIGHT) for i in range(2, len(data), 2)]
    t.setStyle(TableStyle(st))
    return [t, Spacer(1, 8)]


def footer(c, d):
    c.saveState(); c.setFont("Helvetica", 8); c.setFillColor(colors.grey)
    c.drawString(40, 22, "FinGuard - Data Flow Diagrams"); c.drawRightString(A4[0] - 40, 22, f"Explanation page {d.page}")
    c.restoreState()


S = [Paragraph("Data Flow Diagram - explanation", h1),
     Paragraph("The diagrams use the <b>Gane &amp; Sarson</b> notation: a <b>square</b> is an external entity (a person outside the "
               "system), a <b>rounded box with a number</b> is a process, an <b>open-ended box with a D-number</b> is a data store, "
               "and an <b>arrow</b> is a data flow. A line with an arrowhead at both ends means a request and its response. "
               "Level 0 shows the whole system as one process; Level 1 breaks it into its eight main processes.", body),
     Paragraph("External entities", h2)]
S += table([["Entity", "Who", "Main interaction"],
            ["Customer", "A bank customer registered by the admin", "Logs in, transfers money, views own accounts and transactions"],
            ["Analyst", "A fraud analyst", "Logs in, investigates alerts, confirms fraud or dismisses false positives, views statistics"],
            ["Admin", "The system administrator", "Logs in, registers new customers, manages their accounts, edits fraud rules, reads the audit log"]], [70, 150, 280])
S += [Paragraph("Level 1 processes", h2)]
S += table([["ID", "Process", "What it does", "Implemented by"],
            ["1.0", "Authenticate User", "Checks e-mail and password (bcrypt), issues a signed token (JWT) with the role, records every login and failed login.", "app/routers/auth.py, security.py, deps.py"],
            ["2.0", "Manage Customers (admin only)", "The admin enters a new customer's details. The system checks the e-mail is unused, stores only a password hash, creates the first account and records the opening deposit. The admin can also freeze accounts and reset passwords.", "app/routers/customers.py; fn_register_customer"],
            ["3.0", "Process Transfer", "Validates a transfer, locks both accounts, moves the money atomically (all or nothing), writes the two transaction rows and an audit entry.", "sql/functions.sql: fn_transfer; app/routers/transactions.py"],
            ["4.0", "Detect Fraud (apply rules)", "A database trigger checks every new transaction against rules R1-R4 using the thresholds in D4 and writes alerts to D5.", "fn_evaluate_rules, trigger trg_check_rules"],
            ["5.0", "Review Alerts", "The analyst opens an alert with the account history and the MongoDB detection log, then marks it reviewing, confirmed fraud or dismissed. Every change is audited.", "app/routers/alerts.py, logs.py; audit trigger"],
            ["6.0", "Provide Dashboard and Reports", "Statistics and charts, searchable transactions, CSV export, own accounts for customers, audit log for admins.", "routers stats, transactions, audit, models, logs; frontend/"],
            ["7.0", "Manage Fraud Rules", "The admin changes a rule's threshold or switches it on or off; new transactions use it immediately and the change is audited.", "app/routers/rules.py"],
            ["8.0", "Score and Log (ML worker)", "Listens for PostgreSQL NOTIFY. Scores each new transaction with the three models, raises an Isolation Forest alert when needed, copies alerts and scores to MongoDB and writes a simulated e-mail for each high-severity alert.", "app/worker.py, app/ml/, app/mongo_sync.py, app/emails.py"]],
           [30, 100, 245, 125])
S += [Paragraph("Data stores", h2)]
S += table([["ID", "Data store", "Physical storage", "Contents"],
            ["D1", "Users", "PostgreSQL table users", "Name, e-mail, password hash, role"],
            ["D2", "Accounts", "PostgreSQL table accounts", "Owner, balance, currency, status"],
            ["D3", "Transactions", "PostgreSQL table transactions", "Every deposit, withdrawal and transfer leg with city and device"],
            ["D4", "Fraud Rules", "PostgreSQL table fraud_rules", "Rule name, threshold, active flag"],
            ["D5", "Fraud Alerts", "PostgreSQL table fraud_alerts", "Alert, rule, severity, status, time"],
            ["D6", "Audit Log", "PostgreSQL table audit_log", "Who did what and when"],
            ["D7", "Detection Logs", "MongoDB collections alert_logs, model_scores, model_runs, email_outbox", "Features, rules fired, status history, model scores and results, simulated e-mails"]],
           [30, 90, 150, 230])
S += [PageBreak(), Paragraph("Balancing: Level 0 against Level 1", h1),
      Paragraph("A Level 1 diagram must show exactly the same data entering and leaving the system as Level 0. "
                "Every Level 0 flow below appears at Level 1 on the process named in the last column.", body)]
S += table([["Level 0 flow", "Direction", "Level 1 process"],
            ["login credentials (Customer, Analyst, Admin)", "entity to system", "1.0 Authenticate User"],
            ["access token + role (to all three)", "system to entity", "1.0 Authenticate User"],
            ["transfer request / transfer result", "Customer both ways", "3.0 Process Transfer"],
            ["account and transaction queries / balances and history", "Customer both ways", "6.0 Provide Dashboard and Reports"],
            ["alert review decisions / alerts and case details", "Analyst both ways", "5.0 Review Alerts"],
            ["search filters, export requests / statistics, transactions, CSV", "Analyst both ways", "6.0 Provide Dashboard and Reports"],
            ["new-customer details / new-customer confirmation", "Admin both ways", "2.0 Manage Customers"],
            ["rule changes / fraud rules", "Admin both ways", "7.0 Manage Fraud Rules"],
            ["audit-log requests / audit log and statistics", "Admin both ways", "6.0 Provide Dashboard and Reports"]],
           [250, 110, 140])
S += [Paragraph("Internal flows that only appear at Level 1", h2),
      Paragraph("Process 3.0 sends a <b>new-transaction event</b> (the database trigger) to process 4.0. Process 4.0 sends a "
                "<b>signal</b> (PostgreSQL NOTIFY) to process 8.0, which scores the transaction, adds model alerts to D5 and "
                "writes the details to MongoDB (D7). "
                "These flows stay inside the system, so they do not appear in the context diagram.", body)]
SimpleDocTemplate(str(HERE / "_explain.pdf"), pagesize=A4, leftMargin=40, rightMargin=40, topMargin=40, bottomMargin=40).build(
    S, onFirstPage=footer, onLaterPages=footer)

w = PdfWriter()
for f in ("dfd_level0.pdf", "dfd_level1.pdf", "_explain.pdf"):
    for page in PdfReader(str(HERE / f)).pages:
        w.add_page(page)
out = HERE.parent / "FinGuard_DFD_Level0_Level1.pdf"
w.write(str(out))
(HERE / "_explain.pdf").unlink()
print("created", out.name, "-", len(PdfReader(str(out)).pages), "pages")

"""Draws the ER diagram of sql/schema.sql.  Run:  python docs/make_er_diagram.py   (needs Graphviz: 'dot' on the PATH)"""
import subprocess
from pathlib import Path

OUT = Path(__file__).parent
TABLES = {
    "users": ["PK user_id SERIAL", "full_name VARCHAR(100)", "email VARCHAR(120) unique, any capitals", "password_hash VARCHAR(255)", "role: admin, analyst, customer", "created_at TIMESTAMP"],
    "accounts": ["PK account_id SERIAL", "FK user_id INT", "balance NUMERIC(14,2) >= 0", "currency CHAR(3)", "status: active, frozen, closed"],
    "transactions": ["PK txn_id BIGSERIAL", "FK account_id INT", "txn_type: deposit, withdrawal,", "   transfer_out, transfer_in", "amount NUMERIC(14,2) > 0", "city VARCHAR(50)", "device_id VARCHAR(30)", "txn_time TIMESTAMP"],
    "fraud_alerts": ["PK alert_id SERIAL", "FK txn_id BIGINT", "FK rule_id INT, NULL = ML model", "anomaly_score NUMERIC(6,4)", "severity: low, medium, high", "status: open, reviewing,", "   confirmed, dismissed", "created_at TIMESTAMP"],
    "fraud_rules": ["PK rule_id SERIAL", "rule_name VARCHAR(40) unique", "threshold NUMERIC, range per rule", "is_active BOOLEAN"],
    "audit_log": ["PK log_id BIGSERIAL", "FK user_id INT, NULL = nobody", "action VARCHAR(200)", "log_time TIMESTAMP"],
}
LINKS = [("users", "accounts", "has"), ("accounts", "transactions", "records"), ("transactions", "fraud_alerts", "raises"),
         ("fraud_rules", "fraud_alerts", "triggers"), ("users", "audit_log", "appears in")]


def table(name, columns):
    cells = "".join(f'<TR><TD ALIGN="LEFT">{"<B>" + c.replace(">", "&gt;") + "</B>" if c[:3] in ("PK ", "FK ") else c.replace(">", "&gt;")}</TD></TR>' for c in columns)
    return (f'{name} [label=<<TABLE BORDER="1" COLOR="#0b5b50" CELLBORDER="0" CELLSPACING="0" CELLPADDING="5" BGCOLOR="white">'
            f'<TR><TD BGCOLOR="#0b5b50"><FONT COLOR="white"><B>{name}</B></FONT></TD></TR>{cells}</TABLE>>];')


dot = ('digraph er { rankdir=LR; nodesep=0.6; ranksep=1.1; pad=0.3; labelloc=t; fontname="Helvetica"; fontsize=18; label="FinGuard ER diagram (PostgreSQL, 3NF)";'
       'node [shape=none, margin=0, fontname="Helvetica", fontsize=12]; edge [fontname="Helvetica", fontsize=11, dir=both, arrowtail=tee, arrowhead=crow, color="#17242b"];'
       + "".join(table(n, c) for n, c in TABLES.items())
       + "".join(f'{a} -> {b} [label="{t}", taillabel="1", headlabel="N", labeldistance=1.8];' for a, b, t in LINKS) + "}")
for fmt, extra in (("png", ["-Gdpi=140"]), ("svg", [])):
    subprocess.run(["dot", f"-T{fmt}", *extra, "-o", str(OUT / f"er_diagram.{fmt}")], input=dot, text=True, check=True)
print("created docs/er_diagram.png and .svg")

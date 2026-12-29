"""
Browser test of the React app: every role, sign-up, transfers, alert review, load time.
Optional extra: needs   python -m pip install playwright   and Google Chrome (or: python -m playwright install chromium).
Run:  python -m pytest tests/test_ui.py -v -s         (needs seeded data; starts its own API and worker on port 8099)
Everything it creates is deleted again. Set UI_SCREENSHOTS=folder to save a picture of every page.
"""
import os
import re
import subprocess
import sys
import time
import urllib.request
import uuid
from pathlib import Path

import pytest

playwright = pytest.importorskip("playwright.sync_api", reason="playwright is not installed", exc_type=ImportError)
from app import mongo  # noqa: E402
from app.db import get_conn  # noqa: E402
from playwright.sync_api import expect  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
URL = "http://127.0.0.1:8099"
SHOTS = os.getenv("UI_SCREENSHOTS")
TEST_DB = f"finguard_ui_{uuid.uuid4().hex[:6]}"
EMAIL = f"test_{uuid.uuid4().hex[:8]}@test.com"

if not (ROOT / "frontend" / "dist" / "index.html").exists():
    pytest.skip("The web app is not built", allow_module_level=True)


@pytest.fixture(scope="module")
def server():
    conn = get_conn()
    cur = conn.cursor()
    cur.execute("SELECT (SELECT COALESCE(MAX(log_id), 0) FROM audit_log), (SELECT MAX(user_id) FROM users)")
    log_mark, user_mark = cur.fetchone()
    conn.commit()
    env = {**os.environ, "MONGO_DB": TEST_DB, "JWT_SECRET": uuid.uuid4().hex * 2}
    p = subprocess.Popen([sys.executable, "run.py", "--port", "8099"], cwd=ROOT, env=env)
    for _ in range(100):
        try:
            urllib.request.urlopen(URL + "/health", timeout=5)
            break
        except OSError:
            time.sleep(0.2)
    yield
    p.terminate()
    p.wait()
    mine = "SELECT txn_id FROM transactions JOIN accounts USING (account_id) WHERE user_id > %s"
    cur.execute(f"DELETE FROM fraud_alerts WHERE txn_id IN ({mine})", (user_mark,))
    cur.execute("DELETE FROM audit_log WHERE log_id > %s", (log_mark,))
    cur.execute(f"DELETE FROM transactions WHERE txn_id IN ({mine})", (user_mark,))
    cur.execute("DELETE FROM accounts WHERE user_id > %s", (user_mark,))
    cur.execute("DELETE FROM users WHERE user_id > %s", (user_mark,))
    conn.commit()
    conn.close()
    if mongo.is_available():
        mongo.get_client().drop_database(TEST_DB)


@pytest.fixture(scope="module")
def browser(server):
    with playwright.sync_playwright() as p:
        try:
            b = p.chromium.launch(channel="chrome")
        except playwright.Error:
            b = p.chromium.launch()
        yield b
        b.close()


@pytest.fixture
def open_as(browser):
    """Logs in with a fresh browser profile. Fails the test on any script error or console error."""
    contexts, problems = [], []

    def login(email, password, **options):
        context = browser.new_context(viewport={"width": 1360, "height": 900}, **options)
        contexts.append(context)
        page = context.new_page()
        page.on("pageerror", lambda e: problems.append(str(e)))
        page.on("console", lambda m: problems.append(m.text) if m.type == "error" and "status of 4" not in m.text else None)
        page.goto(URL)
        page.get_by_label("Email", exact=True).fill(email)
        page.get_by_label("Password", exact=True).fill(password)
        page.get_by_role("button", name="Log in").click()
        return page

    yield login
    for c in contexts:
        c.close()
    assert not problems, problems


def shot(page, name):
    if SHOTS:
        page.wait_for_timeout(400)
        page.screenshot(path=f"{SHOTS}/{name}.png", full_page=True)


def visit(page, link, heading=None):
    page.get_by_role("navigation", name="Main").get_by_role("link", name=link, exact=True).click()
    expect(page.get_by_role("heading", level=1)).to_have_text(heading or link)
    expect(page.get_by_text("Loading…")).to_have_count(0)


def test_wrong_password_shows_a_message(open_as):
    page = open_as("priya@finguard.com", "wrong")
    expect(page.get_by_role("alert")).to_have_text("Invalid email or password")
    shot(page, "login")


def test_admin_signs_up_a_customer(open_as):
    page = open_as("admin@finguard.com", "Admin@123")
    visit(page, "Customers")
    shot(page, "customers")
    page.get_by_role("button", name="Sign up a customer").click()
    page.get_by_label("Full name").fill("Browser Test")
    page.get_by_label("Email", exact=True).fill("customer@finguard.com")
    page.get_by_label("Temporary password").fill("Browser123")
    page.get_by_label("Opening balance").fill("5000")
    shot(page, "signup")
    page.get_by_role("button", name="Sign up customer").click()
    expect(page.get_by_role("alert")).to_have_text("A user with this e-mail already exists")
    page.get_by_label("Email", exact=True).fill(EMAIL)
    page.get_by_role("button", name="Sign up customer").click()
    expect(page.get_by_text("Browser Test is signed up")).to_be_visible()
    row = page.get_by_role("row").filter(has_text=EMAIL)
    expect(row).to_contain_text("5,000.00")
    row.get_by_role("button", name=re.compile("Freeze")).click()
    page.get_by_role("button", name="Freeze account", exact=True).click()
    expect(row).to_contain_text("Frozen")
    row.get_by_role("button", name=re.compile("Reactivate")).click()
    page.get_by_role("button", name="Reactivate account", exact=True).click()
    expect(row).to_contain_text("Active")
    visit(page, "Audit log")
    expect(page.get_by_text(re.compile(rf"registered customer \d+ \({EMAIL}\)"))).to_be_visible()
    shot(page, "audit")
    visit(page, "Fraud rules")
    expect(page.get_by_role("button", name="Save rule")).to_have_count(4)
    shot(page, "rules")


def test_customer_transfers_and_the_analyst_reviews_the_alert(open_as):
    me = open_as(EMAIL, "Browser123")
    expect(me.get_by_text("INR 5,000.00")).to_be_visible()
    assert me.get_by_role("navigation", name="Main").get_by_role("link").all_inner_texts() == ["My accounts", "Make a transfer", "Transactions"]
    me.goto(URL + "/#/customers")                                         # a page of the admin
    expect(me.get_by_role("heading", level=1)).to_have_text("My accounts")
    shot(me, "accounts")
    visit(me, "Make a transfer")
    me.get_by_label("To account number").fill("999999")
    me.get_by_label("Amount").fill("250")
    me.get_by_role("button", name="Continue").click()
    me.get_by_role("button", name="Send money").click()
    expect(me.get_by_role("alert")).to_have_text("Account not found")
    me.get_by_role("button", name="Cancel").click()
    conn = get_conn()                                                     # another new account as the receiver, so no seeded balance changes
    cur = conn.cursor()
    cur.execute("INSERT INTO accounts (user_id) SELECT user_id FROM users WHERE email = %s RETURNING account_id", (EMAIL,))
    receiver = cur.fetchone()[0]
    conn.commit()
    conn.close()
    me.get_by_label("To account number").fill(str(receiver))
    me.get_by_role("button", name="Continue").click()
    me.get_by_role("button", name="Send money").click()
    expect(me.get_by_text("Your new balance is INR 4,750.00")).to_be_visible()
    me.get_by_text("Demo tools").click()

    analyst = open_as("priya@finguard.com", "Analyst@123")                # logged in at the same time in another window
    visit(analyst, "Alerts")
    analyst.get_by_label("Rule").select_option("RAPID_TRANSFERS")
    me.get_by_role("button", name="7 rapid transfers").click()
    expect(me.get_by_text("Seven transfers sent")).to_be_visible()
    shot(me, "transfer")
    row = analyst.get_by_role("row").filter(has_text="Browser Test").first
    expect(row).to_be_visible(timeout=8000)                               # appears without a reload
    shot(analyst, "alerts")
    row.get_by_role("link", name=re.compile("Review")).click()
    expect(analyst.get_by_text("Transfers out in 10 minutes")).to_be_visible(timeout=10000)
    expect(analyst.get_by_role("cell", name="XGBoost")).to_be_visible(timeout=10000)
    shot(analyst, "alert")
    analyst.get_by_role("button", name="Start review").click()
    analyst.get_by_role("button", name="Confirm fraud").click()
    expect(analyst.get_by_text("This alert is closed")).to_be_visible()
    expect(analyst.get_by_text(re.compile("Confirmed fraud, 20"))).to_be_visible(timeout=10000)    # mirrored to MongoDB
    visit(analyst, "Email alerts")
    expect(analyst.get_by_text(re.compile("Rapid transfers")).first).to_be_visible(timeout=8000)
    shot(analyst, "emails")
    visit(analyst, "Transactions")
    with analyst.expect_download() as d:
        analyst.get_by_role("button", name="Export newest 5,000 as CSV").click()
    assert len(Path(d.value.path()).read_text(encoding="utf-8-sig").splitlines()) == 5001
    shot(analyst, "transactions")


def test_customer_changes_the_password(open_as):
    page = open_as(EMAIL, "Browser123")
    page.get_by_role("button", name="Change password").click()
    page.get_by_label("Current password").fill("Browser123")
    page.get_by_label("New password", exact=True).fill("Browser456")
    page.get_by_label("Repeat new password").fill("Browser456")
    page.get_by_role("dialog").get_by_role("button", name="Change password").click()
    expect(page.get_by_text("Your password is changed.")).to_be_visible()
    page.get_by_role("button", name="Log out").click()
    expect(page.get_by_role("button", name="Log in")).to_be_visible()


def test_dashboard_loads_in_under_three_seconds(open_as):
    page = open_as("priya@finguard.com", "Analyst@123")
    expect(page.get_by_role("img", name=re.compile("Alerts per day"))).to_be_visible()
    start = time.time()
    page.reload()
    expect(page.get_by_role("img", name=re.compile("Alerts per day"))).to_be_visible()
    expect(page.get_by_role("link", name=re.compile("Review alert")).first).to_be_visible()
    took = time.time() - start
    print(f"\n   -> dashboard loaded in {took:.2f} s")
    assert took < 3
    shot(page, "overview")
    visit(page, "ML models")
    shot(page, "models")
    page.set_viewport_size({"width": 390, "height": 800})
    for link in ("Overview", "Alerts", "ML models"):
        visit(page, link)
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), f"{link} is wider than a phone"
    visit(page, "Overview")
    shot(page, "phone")

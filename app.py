import csv
import io
import os
import sqlite3
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Optional

from fastapi import FastAPI, Form, HTTPException, Request, Response
from fastapi.responses import HTMLResponse, RedirectResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from itsdangerous import BadSignature, URLSafeSerializer

BASE_DIR = Path(__file__).resolve().parent
DB_PATH = BASE_DIR / "fickle_crm.db"
ADMIN_USERNAME = os.getenv("CRM_ADMIN_USERNAME", "admin")
ADMIN_PASSWORD = os.getenv("CRM_ADMIN_PASSWORD", "fickle2026")
SECRET_KEY = os.getenv("CRM_SECRET_KEY", "change-this-secret-key")

app = FastAPI(title="Fickle Memory Lab CRM")
app.mount("/static", StaticFiles(directory=BASE_DIR / "static"), name="static")
templates = Jinja2Templates(directory=BASE_DIR / "templates")
signer = URLSafeSerializer(SECRET_KEY, salt="fickle-memory-crm")

EXPERIENCE_TYPES = ["Future Letter", "Memory Capsule", "Breakup Museum", "Chapter One", "Couple / Bestie Set", "Other"]
STATUSES = ["Created", "Stored", "Reminder Sent", "Ready To Open", "Opened", "Collected", "Expired", "Cancelled"]
STORAGE_TYPES = ["Take Home", "Display Pigeonhole", "Drawer Archive", "Backroom Archive", "Premium Vault"]
PAYMENT_STATUSES = ["Paid", "Pending", "Overdue", "Cancelled"]


def get_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    conn = get_db()
    conn.executescript(
        """
        PRAGMA foreign_keys = ON;
        CREATE TABLE IF NOT EXISTS customers (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            full_name TEXT NOT NULL,
            phone TEXT,
            line_id TEXT,
            instagram TEXT,
            email TEXT,
            nationality TEXT,
            notes TEXT,
            created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS capsules (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            capsule_code TEXT UNIQUE NOT NULL,
            customer_id INTEGER NOT NULL,
            experience_type TEXT NOT NULL,
            theme TEXT,
            title TEXT,
            created_date TEXT NOT NULL,
            open_date TEXT,
            reminder_date TEXT,
            storage_type TEXT NOT NULL,
            storage_location TEXT,
            monthly_fee REAL DEFAULT 0,
            payment_status TEXT DEFAULT 'Pending',
            status TEXT DEFAULT 'Created',
            amount_paid REAL DEFAULT 0,
            staff_name TEXT,
            content_notes TEXT,
            internal_notes TEXT,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            FOREIGN KEY(customer_id) REFERENCES customers(id) ON DELETE CASCADE
        );
        CREATE TABLE IF NOT EXISTS payments (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            capsule_id INTEGER NOT NULL,
            payment_date TEXT NOT NULL,
            amount REAL NOT NULL,
            method TEXT,
            note TEXT,
            created_at TEXT NOT NULL,
            FOREIGN KEY(capsule_id) REFERENCES capsules(id) ON DELETE CASCADE
        );
        CREATE TABLE IF NOT EXISTS activity_log (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            capsule_id INTEGER,
            customer_id INTEGER,
            action TEXT NOT NULL,
            note TEXT,
            created_at TEXT NOT NULL,
            FOREIGN KEY(capsule_id) REFERENCES capsules(id) ON DELETE SET NULL,
            FOREIGN KEY(customer_id) REFERENCES customers(id) ON DELETE SET NULL
        );
        """
    )
    conn.commit()
    conn.close()


@app.on_event("startup")
def startup():
    init_db()


def now_iso():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def is_logged_in(request: Request) -> bool:
    cookie = request.cookies.get("crm_session")
    if not cookie:
        return False
    try:
        data = signer.loads(cookie)
        return data.get("user") == ADMIN_USERNAME
    except BadSignature:
        return False


def require_login(request: Request):
    if not is_logged_in(request):
        raise HTTPException(status_code=303, headers={"Location": "/login"})


def render(request: Request, template: str, context: dict):
    context.update({
        "request": request,
        "experience_types": EXPERIENCE_TYPES,
        "statuses": STATUSES,
        "storage_types": STORAGE_TYPES,
        "payment_statuses": PAYMENT_STATUSES,
        "today": date.today().isoformat(),
    })
    return templates.TemplateResponse(template, context)


def log_action(action: str, capsule_id: Optional[int] = None, customer_id: Optional[int] = None, note: str = ""):
    conn = get_db()
    conn.execute(
        "INSERT INTO activity_log (capsule_id, customer_id, action, note, created_at) VALUES (?, ?, ?, ?, ?)",
        (capsule_id, customer_id, action, note, now_iso()),
    )
    conn.commit()
    conn.close()


def next_capsule_code(conn, storage_type: str):
    prefix = {
        "Display Pigeonhole": "A",
        "Drawer Archive": "B",
        "Backroom Archive": "C",
        "Premium Vault": "V",
        "Take Home": "T",
    }.get(storage_type, "M")
    row = conn.execute("SELECT capsule_code FROM capsules WHERE capsule_code LIKE ? ORDER BY id DESC LIMIT 1", (f"{prefix}%",)).fetchone()
    if not row:
        return f"{prefix}001"
    try:
        num = int(row["capsule_code"][1:]) + 1
    except ValueError:
        num = 1
    return f"{prefix}{num:03d}"


@app.get("/login", response_class=HTMLResponse)
def login_page(request: Request):
    return render(request, "login.html", {"error": None})


@app.post("/login")
def login(response: Response, username: str = Form(...), password: str = Form(...)):
    if username == ADMIN_USERNAME and password == ADMIN_PASSWORD:
        resp = RedirectResponse("/", status_code=303)
        resp.set_cookie("crm_session", signer.dumps({"user": username}), httponly=True, samesite="lax")
        return resp
    return templates.TemplateResponse("login.html", {"request": {}, "error": "Invalid username or password"})


@app.get("/logout")
def logout():
    resp = RedirectResponse("/login", status_code=303)
    resp.delete_cookie("crm_session")
    return resp


@app.get("/", response_class=HTMLResponse)
def dashboard(request: Request):
    require_login(request)
    conn = get_db()
    total_customers = conn.execute("SELECT COUNT(*) c FROM customers").fetchone()["c"]
    total_capsules = conn.execute("SELECT COUNT(*) c FROM capsules").fetchone()["c"]
    stored_capsules = conn.execute("SELECT COUNT(*) c FROM capsules WHERE storage_type != 'Take Home' AND status NOT IN ('Collected','Cancelled')").fetchone()["c"]
    monthly_revenue = conn.execute("SELECT COALESCE(SUM(monthly_fee),0) s FROM capsules WHERE storage_type != 'Take Home' AND payment_status='Paid' AND status NOT IN ('Collected','Cancelled')").fetchone()["s"]
    today_s = date.today().isoformat()
    next_14 = (date.today() + timedelta(days=14)).isoformat()
    due_open = conn.execute("""
        SELECT c.*, cu.full_name, cu.phone, cu.line_id
        FROM capsules c JOIN customers cu ON c.customer_id=cu.id
        WHERE c.open_date IS NOT NULL AND c.open_date BETWEEN ? AND ? AND c.status NOT IN ('Opened','Collected','Cancelled')
        ORDER BY c.open_date ASC LIMIT 12
    """, (today_s, next_14)).fetchall()
    overdue = conn.execute("""
        SELECT c.*, cu.full_name, cu.phone, cu.line_id
        FROM capsules c JOIN customers cu ON c.customer_id=cu.id
        WHERE c.open_date IS NOT NULL AND c.open_date < ? AND c.status NOT IN ('Opened','Collected','Cancelled')
        ORDER BY c.open_date ASC LIMIT 12
    """, (today_s,)).fetchall()
    latest = conn.execute("""
        SELECT c.*, cu.full_name FROM capsules c JOIN customers cu ON c.customer_id=cu.id
        ORDER BY c.id DESC LIMIT 8
    """).fetchall()
    by_type = conn.execute("SELECT experience_type, COUNT(*) c FROM capsules GROUP BY experience_type ORDER BY c DESC").fetchall()
    conn.close()
    return render(request, "dashboard.html", locals())


@app.get("/customers", response_class=HTMLResponse)
def customers(request: Request, q: str = ""):
    require_login(request)
    conn = get_db()
    query = f"%{q.strip()}%"
    rows = conn.execute(
        """
        SELECT cu.*, COUNT(c.id) capsule_count
        FROM customers cu LEFT JOIN capsules c ON c.customer_id=cu.id
        WHERE cu.full_name LIKE ? OR cu.phone LIKE ? OR cu.line_id LIKE ? OR cu.instagram LIKE ? OR cu.email LIKE ?
        GROUP BY cu.id ORDER BY cu.id DESC LIMIT 200
        """, (query, query, query, query, query)
    ).fetchall()
    conn.close()
    return render(request, "customers.html", {"customers": rows, "q": q})


@app.get("/customers/new", response_class=HTMLResponse)
def new_customer_page(request: Request):
    require_login(request)
    return render(request, "customer_form.html", {"customer": None})


@app.post("/customers/new")
def create_customer(request: Request, full_name: str = Form(...), phone: str = Form(""), line_id: str = Form(""), instagram: str = Form(""), email: str = Form(""), nationality: str = Form(""), notes: str = Form("")):
    require_login(request)
    conn = get_db()
    cur = conn.execute(
        "INSERT INTO customers (full_name, phone, line_id, instagram, email, nationality, notes, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (full_name, phone, line_id, instagram, email, nationality, notes, now_iso())
    )
    conn.commit()
    customer_id = cur.lastrowid
    conn.close()
    log_action("Customer Created", customer_id=customer_id, note=full_name)
    return RedirectResponse(f"/customers/{customer_id}", status_code=303)


@app.get("/customers/{customer_id}", response_class=HTMLResponse)
def customer_detail(request: Request, customer_id: int):
    require_login(request)
    conn = get_db()
    customer = conn.execute("SELECT * FROM customers WHERE id=?", (customer_id,)).fetchone()
    if not customer:
        raise HTTPException(404, "Customer not found")
    capsules = conn.execute("SELECT * FROM capsules WHERE customer_id=? ORDER BY id DESC", (customer_id,)).fetchall()
    logs = conn.execute("SELECT * FROM activity_log WHERE customer_id=? ORDER BY id DESC LIMIT 20", (customer_id,)).fetchall()
    conn.close()
    return render(request, "customer_detail.html", {"customer": customer, "capsules": capsules, "logs": logs})


@app.get("/customers/{customer_id}/edit", response_class=HTMLResponse)
def edit_customer_page(request: Request, customer_id: int):
    require_login(request)
    conn = get_db()
    customer = conn.execute("SELECT * FROM customers WHERE id=?", (customer_id,)).fetchone()
    conn.close()
    if not customer:
        raise HTTPException(404, "Customer not found")
    return render(request, "customer_form.html", {"customer": customer})


@app.post("/customers/{customer_id}/edit")
def edit_customer(request: Request, customer_id: int, full_name: str = Form(...), phone: str = Form(""), line_id: str = Form(""), instagram: str = Form(""), email: str = Form(""), nationality: str = Form(""), notes: str = Form("")):
    require_login(request)
    conn = get_db()
    conn.execute("UPDATE customers SET full_name=?, phone=?, line_id=?, instagram=?, email=?, nationality=?, notes=? WHERE id=?", (full_name, phone, line_id, instagram, email, nationality, notes, customer_id))
    conn.commit()
    conn.close()
    log_action("Customer Updated", customer_id=customer_id, note=full_name)
    return RedirectResponse(f"/customers/{customer_id}", status_code=303)


@app.get("/capsules", response_class=HTMLResponse)
def capsules(request: Request, q: str = "", status: str = "", storage_type: str = ""):
    require_login(request)
    conn = get_db()
    where = []
    params = []
    if q.strip():
        where.append("(c.capsule_code LIKE ? OR c.title LIKE ? OR c.theme LIKE ? OR cu.full_name LIKE ? OR c.storage_location LIKE ?)")
        like = f"%{q.strip()}%"
        params.extend([like, like, like, like, like])
    if status:
        where.append("c.status=?")
        params.append(status)
    if storage_type:
        where.append("c.storage_type=?")
        params.append(storage_type)
    sql_where = "WHERE " + " AND ".join(where) if where else ""
    rows = conn.execute(f"""
        SELECT c.*, cu.full_name, cu.phone, cu.line_id
        FROM capsules c JOIN customers cu ON c.customer_id=cu.id
        {sql_where}
        ORDER BY c.id DESC LIMIT 300
    """, params).fetchall()
    conn.close()
    return render(request, "capsules.html", {"capsules": rows, "q": q, "status_filter": status, "storage_filter": storage_type})


@app.get("/capsules/new", response_class=HTMLResponse)
def new_capsule_page(request: Request, customer_id: Optional[int] = None):
    require_login(request)
    conn = get_db()
    customers = conn.execute("SELECT id, full_name, phone, line_id FROM customers ORDER BY id DESC LIMIT 500").fetchall()
    selected_customer = customer_id
    conn.close()
    default_open = (date.today() + timedelta(days=365)).isoformat()
    default_reminder = (date.today() + timedelta(days=350)).isoformat()
    return render(request, "capsule_form.html", {"capsule": None, "customers": customers, "selected_customer": selected_customer, "default_open": default_open, "default_reminder": default_reminder})


@app.post("/capsules/new")
def create_capsule(
    request: Request,
    customer_id: int = Form(...),
    experience_type: str = Form(...),
    theme: str = Form(""),
    title: str = Form(""),
    created_date: str = Form(...),
    open_date: str = Form(""),
    reminder_date: str = Form(""),
    storage_type: str = Form(...),
    storage_location: str = Form(""),
    monthly_fee: float = Form(0),
    payment_status: str = Form("Pending"),
    status: str = Form("Created"),
    amount_paid: float = Form(0),
    staff_name: str = Form(""),
    content_notes: str = Form(""),
    internal_notes: str = Form(""),
):
    require_login(request)
    conn = get_db()
    code = next_capsule_code(conn, storage_type)
    cur = conn.execute(
        """
        INSERT INTO capsules (capsule_code, customer_id, experience_type, theme, title, created_date, open_date, reminder_date, storage_type, storage_location, monthly_fee, payment_status, status, amount_paid, staff_name, content_notes, internal_notes, created_at, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (code, customer_id, experience_type, theme, title, created_date, open_date or None, reminder_date or None, storage_type, storage_location, monthly_fee, payment_status, status, amount_paid, staff_name, content_notes, internal_notes, now_iso(), now_iso())
    )
    capsule_id = cur.lastrowid
    if amount_paid > 0:
        conn.execute("INSERT INTO payments (capsule_id, payment_date, amount, method, note, created_at) VALUES (?, ?, ?, ?, ?, ?)", (capsule_id, date.today().isoformat(), amount_paid, "Initial", "Initial payment entered at capsule creation", now_iso()))
    conn.commit()
    conn.close()
    log_action("Capsule Created", capsule_id=capsule_id, customer_id=customer_id, note=code)
    return RedirectResponse(f"/capsules/{capsule_id}", status_code=303)


@app.get("/capsules/{capsule_id}", response_class=HTMLResponse)
def capsule_detail(request: Request, capsule_id: int):
    require_login(request)
    conn = get_db()
    capsule = conn.execute("SELECT c.*, cu.full_name, cu.phone, cu.line_id, cu.instagram, cu.email FROM capsules c JOIN customers cu ON c.customer_id=cu.id WHERE c.id=?", (capsule_id,)).fetchone()
    if not capsule:
        raise HTTPException(404, "Capsule not found")
    payments = conn.execute("SELECT * FROM payments WHERE capsule_id=? ORDER BY payment_date DESC, id DESC", (capsule_id,)).fetchall()
    logs = conn.execute("SELECT * FROM activity_log WHERE capsule_id=? ORDER BY id DESC LIMIT 30", (capsule_id,)).fetchall()
    conn.close()
    return render(request, "capsule_detail.html", {"capsule": capsule, "payments": payments, "logs": logs})


@app.get("/capsules/{capsule_id}/edit", response_class=HTMLResponse)
def edit_capsule_page(request: Request, capsule_id: int):
    require_login(request)
    conn = get_db()
    capsule = conn.execute("SELECT * FROM capsules WHERE id=?", (capsule_id,)).fetchone()
    customers = conn.execute("SELECT id, full_name, phone, line_id FROM customers ORDER BY id DESC LIMIT 500").fetchall()
    conn.close()
    if not capsule:
        raise HTTPException(404, "Capsule not found")
    return render(request, "capsule_form.html", {"capsule": capsule, "customers": customers, "selected_customer": capsule["customer_id"], "default_open": "", "default_reminder": ""})


@app.post("/capsules/{capsule_id}/edit")
def edit_capsule(
    request: Request,
    capsule_id: int,
    customer_id: int = Form(...),
    capsule_code: str = Form(...),
    experience_type: str = Form(...),
    theme: str = Form(""),
    title: str = Form(""),
    created_date: str = Form(...),
    open_date: str = Form(""),
    reminder_date: str = Form(""),
    storage_type: str = Form(...),
    storage_location: str = Form(""),
    monthly_fee: float = Form(0),
    payment_status: str = Form("Pending"),
    status: str = Form("Created"),
    amount_paid: float = Form(0),
    staff_name: str = Form(""),
    content_notes: str = Form(""),
    internal_notes: str = Form(""),
):
    require_login(request)
    conn = get_db()
    conn.execute(
        """
        UPDATE capsules SET customer_id=?, capsule_code=?, experience_type=?, theme=?, title=?, created_date=?, open_date=?, reminder_date=?, storage_type=?, storage_location=?, monthly_fee=?, payment_status=?, status=?, amount_paid=?, staff_name=?, content_notes=?, internal_notes=?, updated_at=? WHERE id=?
        """,
        (customer_id, capsule_code, experience_type, theme, title, created_date, open_date or None, reminder_date or None, storage_type, storage_location, monthly_fee, payment_status, status, amount_paid, staff_name, content_notes, internal_notes, now_iso(), capsule_id)
    )
    conn.commit()
    conn.close()
    log_action("Capsule Updated", capsule_id=capsule_id, customer_id=customer_id, note=capsule_code)
    return RedirectResponse(f"/capsules/{capsule_id}", status_code=303)


@app.post("/capsules/{capsule_id}/status")
def quick_status(request: Request, capsule_id: int, status: str = Form(...), note: str = Form("")):
    require_login(request)
    conn = get_db()
    cap = conn.execute("SELECT customer_id, capsule_code FROM capsules WHERE id=?", (capsule_id,)).fetchone()
    if not cap:
        raise HTTPException(404, "Capsule not found")
    conn.execute("UPDATE capsules SET status=?, updated_at=? WHERE id=?", (status, now_iso(), capsule_id))
    conn.commit()
    conn.close()
    log_action(f"Status changed to {status}", capsule_id=capsule_id, customer_id=cap["customer_id"], note=note)
    return RedirectResponse(f"/capsules/{capsule_id}", status_code=303)


@app.post("/capsules/{capsule_id}/payments")
def add_payment(request: Request, capsule_id: int, payment_date: str = Form(...), amount: float = Form(...), method: str = Form(""), note: str = Form("")):
    require_login(request)
    conn = get_db()
    cap = conn.execute("SELECT customer_id FROM capsules WHERE id=?", (capsule_id,)).fetchone()
    if not cap:
        raise HTTPException(404, "Capsule not found")
    conn.execute("INSERT INTO payments (capsule_id, payment_date, amount, method, note, created_at) VALUES (?, ?, ?, ?, ?, ?)", (capsule_id, payment_date, amount, method, note, now_iso()))
    total = conn.execute("SELECT COALESCE(SUM(amount),0) s FROM payments WHERE capsule_id=?", (capsule_id,)).fetchone()["s"]
    conn.execute("UPDATE capsules SET amount_paid=?, payment_status='Paid', updated_at=? WHERE id=?", (total, now_iso(), capsule_id))
    conn.commit()
    conn.close()
    log_action("Payment Added", capsule_id=capsule_id, customer_id=cap["customer_id"], note=f"{amount} {method}")
    return RedirectResponse(f"/capsules/{capsule_id}", status_code=303)


@app.get("/reminders", response_class=HTMLResponse)
def reminders(request: Request, days: int = 14):
    require_login(request)
    conn = get_db()
    start = date.today().isoformat()
    end = (date.today() + timedelta(days=days)).isoformat()
    rows = conn.execute("""
        SELECT c.*, cu.full_name, cu.phone, cu.line_id, cu.instagram
        FROM capsules c JOIN customers cu ON c.customer_id=cu.id
        WHERE c.reminder_date IS NOT NULL AND c.reminder_date BETWEEN ? AND ? AND c.status NOT IN ('Opened','Collected','Cancelled')
        ORDER BY c.reminder_date ASC
    """, (start, end)).fetchall()
    overdue = conn.execute("""
        SELECT c.*, cu.full_name, cu.phone, cu.line_id, cu.instagram
        FROM capsules c JOIN customers cu ON c.customer_id=cu.id
        WHERE c.reminder_date IS NOT NULL AND c.reminder_date < ? AND c.status NOT IN ('Reminder Sent','Opened','Collected','Cancelled')
        ORDER BY c.reminder_date ASC
    """, (start,)).fetchall()
    conn.close()
    return render(request, "reminders.html", {"rows": rows, "overdue": overdue, "days": days})


@app.get("/storage", response_class=HTMLResponse)
def storage(request: Request):
    require_login(request)
    conn = get_db()
    summary = conn.execute("""
        SELECT storage_type, COUNT(*) count, COALESCE(SUM(monthly_fee),0) monthly
        FROM capsules WHERE status NOT IN ('Collected','Cancelled')
        GROUP BY storage_type ORDER BY count DESC
    """).fetchall()
    locations = conn.execute("""
        SELECT storage_location, COUNT(*) count
        FROM capsules
        WHERE storage_location IS NOT NULL AND storage_location != '' AND status NOT IN ('Collected','Cancelled')
        GROUP BY storage_location ORDER BY storage_location ASC LIMIT 250
    """).fetchall()
    conn.close()
    return render(request, "storage.html", {"summary": summary, "locations": locations})


@app.get("/export/capsules.csv")
def export_capsules(request: Request):
    require_login(request)
    conn = get_db()
    rows = conn.execute("""
        SELECT c.capsule_code, cu.full_name, cu.phone, cu.line_id, cu.instagram, cu.email, c.experience_type, c.theme, c.title, c.created_date, c.open_date, c.reminder_date, c.storage_type, c.storage_location, c.monthly_fee, c.payment_status, c.status, c.amount_paid, c.staff_name, c.content_notes, c.internal_notes, c.created_at, c.updated_at
        FROM capsules c JOIN customers cu ON c.customer_id=cu.id ORDER BY c.id DESC
    """).fetchall()
    conn.close()
    output = io.StringIO()
    writer = csv.writer(output)
    if rows:
        writer.writerow(rows[0].keys())
        for r in rows:
            writer.writerow([r[k] for k in r.keys()])
    else:
        writer.writerow(["no_data"])
    response = StreamingResponse(iter([output.getvalue()]), media_type="text/csv")
    response.headers["Content-Disposition"] = "attachment; filename=fickle_capsules_export.csv"
    return response

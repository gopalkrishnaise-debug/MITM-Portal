#!/usr/bin/env python3
"""
MITM Faculty Place-Assignment Portal
Maharaja Institute of Technology Mysore (An Autonomous Institution Affiliated to VTU, Belagavi)

Fully offline: Python standard library + SQLite (openpyxl only for Excel import/export).
Run:  python3 app.py            -> http://localhost:8000  (and http://<LAN-IP>:8000 for other PCs/phones)
"""
import hashlib, hmac, io, json, mimetypes, os, secrets, socket, sqlite3, ssl, sys, threading, time, datetime
try:
    import reports
except Exception:
    reports = None
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs

BASE = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.environ.get("DATA_DIR", os.path.join(BASE, "data"))   # put on a persistent disk when hosting
DB_PATH = os.path.join(DATA_DIR, "portal.db")
UPLOAD_DIR = os.path.join(DATA_DIR, "uploads")
MAX_PHOTO = 10 * 1024 * 1024
MAX_PHOTOS_PER_VISIT = 12
SEED_XLSX = os.path.join(BASE, "data", "Karnataka_District_Taluk_List.xlsx")
STATIC = os.path.join(BASE, "static")
PORT = int(os.environ.get("PORT", 8000))
HOST = os.environ.get("HOST", "0.0.0.0")                       # 0.0.0.0 = reachable from other devices
CERT_FILE, KEY_FILE = os.environ.get("CERT_FILE"), os.environ.get("KEY_FILE")   # optional built-in HTTPS
TRUST_PROXY = os.environ.get("TRUST_PROXY") == "1"             # set 1 behind Cloudflare/ngrok/nginx
SESSION_HOURS = float(os.environ.get("SESSION_HOURS", 12))
ADMIN_PASSWORD = os.environ.get("ADMIN_PASSWORD", "admin123")  # initial admin password (first run only)
MAX_BODY = 20 * 1024 * 1024
FAIL_LIMIT, FAIL_WINDOW = 8, 300                               # 8 wrong logins / 5 min / IP
fails = {}                                                     # ip -> [timestamps]

db_lock = threading.Lock()
sessions = {}  # token -> {"role","id","name","t"}

SCHEMA = """
PRAGMA foreign_keys=ON;
CREATE TABLE IF NOT EXISTS admins(id INTEGER PRIMARY KEY, username TEXT UNIQUE, pw TEXT);
CREATE TABLE IF NOT EXISTS districts(id INTEGER PRIMARY KEY, name TEXT UNIQUE NOT NULL);
CREATE TABLE IF NOT EXISTS taluks(id INTEGER PRIMARY KEY, district_id INTEGER NOT NULL REFERENCES districts(id) ON DELETE CASCADE,
  name TEXT NOT NULL, UNIQUE(district_id,name));
CREATE TABLE IF NOT EXISTS places(id INTEGER PRIMARY KEY, name TEXT NOT NULL,
  district_id INTEGER REFERENCES districts(id) ON DELETE SET NULL,
  taluk_id INTEGER REFERENCES taluks(id) ON DELETE SET NULL, address TEXT DEFAULT '', added_by TEXT DEFAULT 'admin',
  UNIQUE(name,district_id,taluk_id));
CREATE TABLE IF NOT EXISTS colleges(id INTEGER PRIMARY KEY, name TEXT NOT NULL, code TEXT DEFAULT '',
  district_id INTEGER REFERENCES districts(id) ON DELETE SET NULL,
  taluk_id INTEGER REFERENCES taluks(id) ON DELETE SET NULL, added_by TEXT DEFAULT 'admin',
  UNIQUE(name,district_id,taluk_id));
CREATE TABLE IF NOT EXISTS faculty(id INTEGER PRIMARY KEY, emp_id TEXT UNIQUE NOT NULL, name TEXT NOT NULL,
  department TEXT DEFAULT '', designation TEXT DEFAULT '', email TEXT DEFAULT '', phone TEXT DEFAULT '', pw TEXT);
CREATE TABLE IF NOT EXISTS assignments(id INTEGER PRIMARY KEY,
  faculty_id INTEGER NOT NULL REFERENCES faculty(id) ON DELETE CASCADE,
  place_id INTEGER NOT NULL REFERENCES places(id) ON DELETE CASCADE,
  college_id INTEGER REFERENCES colleges(id) ON DELETE SET NULL,
  purpose TEXT DEFAULT '', assigned_on TEXT DEFAULT (date('now')), status TEXT DEFAULT 'Assigned',
  UNIQUE(faculty_id,place_id,college_id));
CREATE TABLE IF NOT EXISTS entries(id INTEGER PRIMARY KEY,
  faculty_id INTEGER NOT NULL REFERENCES faculty(id) ON DELETE CASCADE,
  place_id INTEGER REFERENCES places(id) ON DELETE SET NULL,
  college_id INTEGER REFERENCES colleges(id) ON DELETE SET NULL,
  title TEXT NOT NULL, details TEXT DEFAULT '', entry_date TEXT DEFAULT (date('now')),
  students_met INTEGER DEFAULT 0, outcome TEXT DEFAULT '',
  created_at TEXT DEFAULT (datetime('now','localtime')));
CREATE TABLE IF NOT EXISTS photos(id INTEGER PRIMARY KEY,
  entry_id INTEGER NOT NULL REFERENCES entries(id) ON DELETE CASCADE,
  filename TEXT NOT NULL, orig_name TEXT DEFAULT '', caption TEXT DEFAULT '',
  uploaded_at TEXT DEFAULT (datetime('now','localtime')));
CREATE TABLE IF NOT EXISTS discussions(id INTEGER PRIMARY KEY,
  entry_id INTEGER NOT NULL REFERENCES entries(id) ON DELETE CASCADE,
  student_name TEXT DEFAULT '', student_info TEXT DEFAULT '',
  student_input TEXT NOT NULL, faculty_response TEXT DEFAULT '',
  created_at TEXT DEFAULT (datetime('now','localtime')));
"""

# ---------- password hashing ----------
def hash_pw(pw):
    salt = secrets.token_hex(8)
    h = hashlib.pbkdf2_hmac("sha256", pw.encode(), salt.encode(), 100_000).hex()
    return f"{salt}${h}"

def check_pw(pw, stored):
    try:
        salt, h = stored.split("$")
        return hmac.compare_digest(hashlib.pbkdf2_hmac("sha256", pw.encode(), salt.encode(), 100_000).hex(), h)
    except Exception:
        return False

# ---------- database ----------
def conn():
    c = sqlite3.connect(DB_PATH, timeout=30)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA foreign_keys=ON")
    return c

def rows(c, sql, args=()):
    return [dict(r) for r in c.execute(sql, args).fetchall()]

def get_or_create_district(c, name):
    name = name.strip()
    r = c.execute("SELECT id FROM districts WHERE name=? COLLATE NOCASE", (name,)).fetchone()
    return r["id"] if r else c.execute("INSERT INTO districts(name) VALUES(?)", (name,)).lastrowid

def get_or_create_taluk(c, did, name):
    name = name.strip()
    r = c.execute("SELECT id FROM taluks WHERE district_id=? AND name=? COLLATE NOCASE", (did, name)).fetchone()
    return r["id"] if r else c.execute("INSERT INTO taluks(district_id,name) VALUES(?,?)", (did, name)).lastrowid

def init_db():
    os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
    with db_lock, conn() as c:
        c.executescript(SCHEMA)
        have = {r["name"] for r in c.execute("PRAGMA table_info(entries)")}     # upgrade databases from older versions
        for col, ddl in (("students_met", "INTEGER DEFAULT 0"), ("outcome", "TEXT DEFAULT ''")):
            if col not in have:
                c.execute(f"ALTER TABLE entries ADD COLUMN {col} {ddl}")
        if not c.execute("SELECT 1 FROM admins").fetchone():
            c.execute("INSERT INTO admins(username,pw) VALUES('admin',?)", (hash_pw(ADMIN_PASSWORD),))
    with db_lock, conn() as c:
        if not c.execute("SELECT 1 FROM districts").fetchone() and os.path.exists(SEED_XLSX):
            try:
                with open(SEED_XLSX, "rb") as f:
                    import_workbook(c, f.read())
            except Exception as e:
                print(" WARNING: could not load Excel seed data:", e, "\n          (install openpyxl: pip install openpyxl)")

def reset_admin(pw=None):
    pw = pw or ADMIN_PASSWORD
    with db_lock, conn() as c:
        c.execute("DELETE FROM admins")
        c.execute("INSERT INTO admins(username,pw) VALUES('admin',?)", (hash_pw(pw),))
    print(" Admin reset -> username: admin  password:", pw)

# ---------- Excel import / export ----------
def _norm(h):
    return str(h or "").strip().lower().replace(".", "").replace("_", " ")

def import_workbook(c, data):
    """Accepts sheets: 'District-wise Taluks' (District,Taluk) | 'Places' | 'Colleges' | 'Faculty'. Missing sheets are skipped."""
    import openpyxl
    wb = openpyxl.load_workbook(io.BytesIO(data), data_only=True)
    stats = {"districts/taluks": 0, "places": 0, "colleges": 0, "faculty": 0, "visits": 0, "discussions": 0}
    for ws in wb.worksheets:
        it = ws.iter_rows(values_only=True)
        try:
            head = [_norm(h) for h in next(it)]
        except StopIteration:
            continue
        if "student input" in head:                                        # Student Discussions sheet
            stats["discussions"] += import_discussions(c, it, head)
            continue
        if "title" in head and "emp id" in head and "date" in head:        # Visit Reports sheet
            stats["visits"] += import_visits(c, it, head)
            continue
        def col(*names):
            for n in names:
                if n in head:
                    return head.index(n)
            return None
        ci = {k: col(*v) for k, v in {
            "district": ("district",), "taluk": ("taluk",), "place": ("place", "place name"),
            "college": ("college", "college name"), "code": ("code", "college code"),
            "emp": ("emp id", "empid", "employee id", "faculty id"), "name": ("name", "faculty name"),
            "dept": ("department", "dept"), "desig": ("designation",), "email": ("email",), "phone": ("phone", "mobile")}.items()}
        g = lambda r, k: (str(r[ci[k]]).strip() if ci[k] is not None and ci[k] < len(r) and r[ci[k]] is not None else "")
        for r in it:
            if not any(r):
                continue
            d, t = g(r, "district"), g(r, "taluk")
            did = get_or_create_district(c, d) if d else None
            tid = get_or_create_taluk(c, did, t) if (d and t) else None
            if ci["emp"] is not None and ci["name"] is not None:      # Faculty sheet
                emp, nm = g(r, "emp"), g(r, "name")
                if emp and nm and not c.execute("SELECT 1 FROM faculty WHERE emp_id=?", (emp,)).fetchone():
                    c.execute("INSERT INTO faculty(emp_id,name,department,designation,email,phone,pw) VALUES(?,?,?,?,?,?,?)",
                              (emp, nm, g(r, "dept"), g(r, "desig"), g(r, "email"), g(r, "phone"), hash_pw("faculty123")))
                    stats["faculty"] += 1
            elif ci["college"] is not None:                              # Colleges sheet
                nm = g(r, "college")
                if nm and not c.execute("SELECT 1 FROM colleges WHERE name=? AND district_id IS ? AND taluk_id IS ?", (nm, did, tid)).fetchone():
                    c.execute("INSERT INTO colleges(name,code,district_id,taluk_id) VALUES(?,?,?,?)", (nm, g(r, "code"), did, tid))
                    stats["colleges"] += 1
            elif ci["place"] is not None:                                # Places sheet
                nm = g(r, "place")
                if nm and not c.execute("SELECT 1 FROM places WHERE name=? AND district_id IS ? AND taluk_id IS ?", (nm, did, tid)).fetchone():
                    c.execute("INSERT INTO places(name,district_id,taluk_id) VALUES(?,?,?)", (nm, did, tid))
                    stats["places"] += 1
            elif d:                                                      # District/Taluk sheet
                stats["districts/taluks"] += 1
    return stats

def _cell(r, head, name):
    i = head.index(name) if name in head else None
    v = r[i] if i is not None and i < len(r) else None
    return "" if v is None else (v.date().isoformat() if hasattr(v, "date") else str(v).strip())

def _find_or_create_place(c, name, dist, taluk):
    did = get_or_create_district(c, dist) if dist else None
    tid = get_or_create_taluk(c, did, taluk) if (did and taluk) else None
    r = c.execute("SELECT id FROM places WHERE name=? COLLATE NOCASE AND (? IS NULL OR district_id=?)", (name, did, did)).fetchone()
    return r["id"] if r else c.execute("INSERT INTO places(name,district_id,taluk_id,added_by) VALUES(?,?,?,'import')", (name, did, tid)).lastrowid

def _find_or_create_college(c, name, dist, taluk):
    did = get_or_create_district(c, dist) if dist else None
    tid = get_or_create_taluk(c, did, taluk) if (did and taluk) else None
    r = c.execute("SELECT id FROM colleges WHERE name=? COLLATE NOCASE AND (? IS NULL OR district_id=?)", (name, did, did)).fetchone()
    return r["id"] if r else c.execute("INSERT INTO colleges(name,district_id,taluk_id,added_by) VALUES(?,?,?,'import')", (name, did, tid)).lastrowid

def import_visits(c, it, head):
    n = 0
    for r in it:
        if not any(r):
            continue
        g = lambda k: _cell(r, head, k)
        emp, title, date = g("emp id"), g("title"), g("date")[:10]
        f = c.execute("SELECT id FROM faculty WHERE emp_id=?", (emp,)).fetchone()
        if not (f and title and date):
            continue                                                   # unknown faculty / incomplete row
        if c.execute("SELECT 1 FROM entries WHERE faculty_id=? AND entry_date=? AND title=?", (f["id"], date, title)).fetchone():
            continue
        pid = _find_or_create_place(c, g("place"), g("district"), g("taluk")) if g("place") else None
        cid = _find_or_create_college(c, g("college"), g("district"), g("taluk")) if g("college") else None
        try:
            sm = int(float(g("students met") or 0))
        except ValueError:
            sm = 0
        c.execute("INSERT INTO entries(faculty_id,place_id,college_id,title,details,entry_date,students_met,outcome) VALUES(?,?,?,?,?,?,?,?)",
                  (f["id"], pid, cid, title, g("details"), date, sm, g("outcome")))
        n += 1
    return n

def import_discussions(c, it, head):
    n = 0
    for r in it:
        if not any(r):
            continue
        g = lambda k: _cell(r, head, k)
        e = c.execute("SELECT e.id FROM entries e JOIN faculty f ON f.id=e.faculty_id WHERE f.emp_id=? AND e.entry_date=? AND e.title=?",
                      (g("emp id"), g("date")[:10], g("title"))).fetchone()
        inp = g("student input")
        if not (e and inp):
            continue
        if c.execute("SELECT 1 FROM discussions WHERE entry_id=? AND student_name=? AND student_input=?", (e["id"], g("student name"), inp)).fetchone():
            continue
        c.execute("INSERT INTO discussions(entry_id,student_name,student_info,student_input,faculty_response) VALUES(?,?,?,?,?)",
                  (e["id"], g("student name"), g("student info"), inp, g("faculty response")))
        n += 1
    return n

def faculty_summary(c, d1=None, d2=None, fid=None):
    p = {"d1": d1 or "0000-01-01", "d2": d2 or "9999-12-31", "fid": fid}
    D = "e.entry_date BETWEEN :d1 AND :d2"
    return rows(c, f"""SELECT f.id,f.emp_id,f.name,f.department,f.designation,
        (SELECT COUNT(*) FROM assignments a WHERE a.faculty_id=f.id) assigned,
        (SELECT COUNT(*) FROM entries e WHERE e.faculty_id=f.id AND {D}) visits,
        (SELECT COUNT(DISTINCT e.place_id) FROM entries e WHERE e.faculty_id=f.id AND {D}) places,
        (SELECT COALESCE(SUM(e.students_met),0) FROM entries e WHERE e.faculty_id=f.id AND {D}) students_met,
        (SELECT COUNT(*) FROM discussions x JOIN entries e ON e.id=x.entry_id WHERE e.faculty_id=f.id AND {D}) discussions,
        (SELECT COUNT(*) FROM photos ph JOIN entries e ON e.id=ph.entry_id WHERE e.faculty_id=f.id AND {D}) photos
        FROM faculty f WHERE (:fid IS NULL OR f.id=:fid) ORDER BY f.name""", p)

def summary_bundle(c, d1=None, d2=None):
    rws = faculty_summary(c, d1, d2)
    p = {"d1": d1 or "0000-01-01", "d2": d2 or "9999-12-31"}
    tot = {k: sum(r[k] for r in rws) for k in ("visits", "students_met", "discussions", "photos", "assigned")}
    tot["faculty"] = len(rws)
    tot["places"] = c.execute("SELECT COUNT(DISTINCT place_id) FROM entries WHERE entry_date BETWEEN :d1 AND :d2", p).fetchone()[0]
    by_d = rows(c, """SELECT d.name district,COUNT(e.id) visits,COALESCE(SUM(e.students_met),0) students_met FROM entries e
        LEFT JOIN places p ON p.id=e.place_id LEFT JOIN districts d ON d.id=p.district_id
        WHERE e.entry_date BETWEEN :d1 AND :d2 GROUP BY d.id ORDER BY visits DESC""", p)
    return rws, tot, by_d

REPORT_SHEETS = {
    "Visit Reports": ("""SELECT e.id "Visit ID",f.emp_id "Emp ID",f.name Faculty,f.department Department,e.entry_date Date,e.title Title,
            p.name Place,t.name Taluk,d.name District,c.name College,e.students_met "Students Met",e.details Details,e.outcome Outcome,
            (SELECT COUNT(*) FROM photos ph WHERE ph.entry_id=e.id) Photos,(SELECT COUNT(*) FROM discussions x WHERE x.entry_id=e.id) Discussions
        FROM entries e JOIN faculty f ON f.id=e.faculty_id LEFT JOIN places p ON p.id=e.place_id LEFT JOIN districts d ON d.id=p.district_id
        LEFT JOIN taluks t ON t.id=p.taluk_id LEFT JOIN colleges c ON c.id=e.college_id
        WHERE e.entry_date BETWEEN :d1 AND :d2 ORDER BY e.entry_date DESC,e.id DESC""",
        ["Visit ID", "Emp ID", "Faculty", "Department", "Date", "Title", "Place", "Taluk", "District", "College", "Students Met", "Details", "Outcome", "Photos", "Discussions"]),
    "Student Discussions": ("""SELECT e.id "Visit ID",f.emp_id "Emp ID",f.name Faculty,e.entry_date Date,e.title Title,p.name Place,c.name College,
            x.student_name "Student Name",x.student_info "Student Info",x.student_input "Student Input",x.faculty_response "Faculty Response"
        FROM discussions x JOIN entries e ON e.id=x.entry_id JOIN faculty f ON f.id=e.faculty_id LEFT JOIN places p ON p.id=e.place_id LEFT JOIN colleges c ON c.id=e.college_id
        WHERE e.entry_date BETWEEN :d1 AND :d2 ORDER BY e.entry_date DESC,e.id DESC,x.id""",
        ["Visit ID", "Emp ID", "Faculty", "Date", "Title", "Place", "College", "Student Name", "Student Info", "Student Input", "Faculty Response"]),
}

def export_workbook(kind="all", d1=None, d2=None):
    import openpyxl
    from openpyxl.styles import Font, PatternFill, Alignment
    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    P = {"d1": d1 or "0000-01-01", "d2": d2 or "9999-12-31"}
    sheets = {}
    if kind != "reports":
        sheets.update({
            "District-wise Taluks": ("SELECT d.name District,t.name Taluk FROM taluks t JOIN districts d ON d.id=t.district_id ORDER BY 1,2", ["District", "Taluk"]),
            "Places": ("SELECT p.name Place,d.name District,t.name Taluk,p.address Address FROM places p LEFT JOIN districts d ON d.id=p.district_id LEFT JOIN taluks t ON t.id=p.taluk_id ORDER BY 1", ["Place", "District", "Taluk", "Address"]),
            "Colleges": ("SELECT c.name College,c.code Code,d.name District,t.name Taluk FROM colleges c LEFT JOIN districts d ON d.id=c.district_id LEFT JOIN taluks t ON t.id=c.taluk_id ORDER BY 1", ["College", "Code", "District", "Taluk"]),
            "Faculty": ("SELECT emp_id \"Emp ID\",name Name,department Department,designation Designation,email Email,phone Phone FROM faculty ORDER BY 2", ["Emp ID", "Name", "Department", "Designation", "Email", "Phone"]),
            "Assignments": ("""SELECT f.emp_id "Emp ID",f.name Faculty,f.department Department,p.name Place,d.name District,t.name Taluk,c.name College,a.purpose Purpose,a.assigned_on "Assigned On",a.status Status
                FROM assignments a JOIN faculty f ON f.id=a.faculty_id JOIN places p ON p.id=a.place_id LEFT JOIN colleges c ON c.id=a.college_id
                LEFT JOIN districts d ON d.id=p.district_id LEFT JOIN taluks t ON t.id=p.taluk_id ORDER BY f.name""",
                ["Emp ID", "Faculty", "Department", "Place", "District", "Taluk", "College", "Purpose", "Assigned On", "Status"]),
        })
    sheets.update(REPORT_SHEETS)
    with db_lock, conn() as c:
        if kind == "reports":                                           # faculty-wise summary sheet first
            rws, tot, by_d = summary_bundle(c, d1, d2)
            ws = wb.create_sheet("Faculty Summary")
            heads = ["Emp ID", "Faculty", "Department", "Designation", "Places Assigned", "Visits", "Places Visited", "Students Met", "Discussions", "Photos"]
            ws.append(heads)
            for r in rws:
                ws.append([r["emp_id"], r["name"], r["department"], r["designation"], r["assigned"], r["visits"], r["places"], r["students_met"], r["discussions"], r["photos"]])
            ws.append(["", "TOTAL", "", "", tot["assigned"], tot["visits"], tot["places"], tot["students_met"], tot["discussions"], tot["photos"]])
            ws.cell(ws.max_row, 2).font = Font(bold=True)
            _style(ws, heads, openpyxl, Font, PatternFill)
        for title, (sql, heads) in sheets.items():
            ws = wb.create_sheet(title)
            ws.append(heads)
            for r in c.execute(sql, P if ":d1" in sql else ()).fetchall():
                ws.append(list(r))
            _style(ws, heads, openpyxl, Font, PatternFill)
            if title in ("Visit Reports", "Student Discussions"):
                for row in ws.iter_rows(min_row=2):
                    for cell in row:
                        cell.alignment = Alignment(wrap_text=True, vertical="top")
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()

def _style(ws, heads, openpyxl, Font, PatternFill):
    for cell in ws[1]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="1F3A68")
    for i, h in enumerate(heads, 1):
        w = 50 if h in ("Details", "Outcome", "Student Input", "Faculty Response") else max(14, min(40, len(h) + 12))
        ws.column_dimensions[openpyxl.utils.get_column_letter(i)].width = w
    ws.freeze_panes = "A2"

# ---------- photos, discussions, report helpers ----------
def sniff_image(d):
    if d[:3] == b"\xff\xd8\xff": return "jpg"
    if d[:8] == b"\x89PNG\r\n\x1a\n": return "png"
    if d[:6] in (b"GIF87a", b"GIF89a"): return "gif"
    if d[:4] == b"RIFF" and d[8:12] == b"WEBP": return "webp"
    return None

def save_photo(data):
    """Validate, strip metadata (incl. GPS), shrink to 1600px and store as JPEG. Returns stored filename."""
    if len(data) > MAX_PHOTO:
        raise ApiError(413, "Photo too large (max 10 MB)")
    kind = sniff_image(data)
    if not kind:
        raise ApiError(400, "Only JPG, PNG, GIF or WEBP images are allowed")
    os.makedirs(UPLOAD_DIR, exist_ok=True)
    name = secrets.token_hex(12)
    try:
        from PIL import Image, ImageOps
    except ImportError:
        fn = f"{name}.{kind}"
        with open(os.path.join(UPLOAD_DIR, fn), "wb") as f:
            f.write(data)
        return fn
    try:
        im = ImageOps.exif_transpose(Image.open(io.BytesIO(data)))
        im.thumbnail((1600, 1600))
        if im.mode in ("RGBA", "LA", "P"):
            im = im.convert("RGBA"); bg = Image.new("RGB", im.size, "white"); bg.paste(im, mask=im.split()[-1]); im = bg
        else:
            im = im.convert("RGB")
        fn = f"{name}.jpg"
        im.save(os.path.join(UPLOAD_DIR, fn), "JPEG", quality=85, optimize=True)
        return fn
    except Exception:
        raise ApiError(400, "Could not read that image file")

def purge_files(names):
    for n in names:
        try:
            os.remove(os.path.join(UPLOAD_DIR, os.path.basename(n)))
        except OSError:
            pass

def qget(qs, k):
    v = qs.get(k)
    return v[0] if v else None

def entry_row(c, eid):
    base = LIST_SQL["entries"].rsplit("ORDER BY", 1)[0]
    r = c.execute(f"SELECT * FROM ({base}) WHERE id=?", (eid,)).fetchone()
    return dict(r) if r else None

def check_entry(c, sess, eid):
    r = entry_row(c, eid)
    if not r:
        raise ApiError(404, "Visit report not found")
    if sess["role"] != "admin" and r["faculty_id"] != sess["id"]:
        raise ApiError(403, "Not your visit report")
    return r

def check_owner_or_admin(c, sess, eid):          # for changes made by faculty (or admin)
    return check_entry(c, sess, eid)

def entry_detail(c, sess, eid):
    e = check_entry(c, sess, eid)
    return {"entry": e,
            "photos": rows(c, "SELECT id,caption,orig_name,uploaded_at FROM photos WHERE entry_id=? ORDER BY id", (eid,)),
            "discussions": rows(c, "SELECT * FROM discussions WHERE entry_id=? ORDER BY id", (eid,))}

def handle_photos(c, sess, method, parts, qs, body):
    if method == "POST":
        eid = int(qget(qs, "entry_id") or 0)
        check_owner_or_admin(c, sess, eid)
        if c.execute("SELECT COUNT(*) FROM photos WHERE entry_id=?", (eid,)).fetchone()[0] >= MAX_PHOTOS_PER_VISIT:
            raise ApiError(400, f"Maximum {MAX_PHOTOS_PER_VISIT} photos per visit report")
        fn = save_photo(body.get("__raw__") or b"")
        cur = c.execute("INSERT INTO photos(entry_id,filename,orig_name,caption) VALUES(?,?,?,?)",
                        (eid, fn, (qget(qs, "name") or "")[:120], (qget(qs, "caption") or "")[:300]))
        return {"id": cur.lastrowid}
    pid = int(parts[1])
    ph = c.execute("SELECT * FROM photos WHERE id=?", (pid,)).fetchone()
    if not ph:
        raise ApiError(404, "Photo not found")
    check_owner_or_admin(c, sess, ph["entry_id"])
    if method == "PUT":
        c.execute("UPDATE photos SET caption=? WHERE id=?", ((body.get("caption") or "")[:300], pid))
        return {"ok": True}
    if method == "DELETE":
        c.execute("DELETE FROM photos WHERE id=?", (pid,))
        purge_files([ph["filename"]])
        return {"ok": True}
    raise ApiError(405, "Method not allowed")

def serve_photo(c, sess, pid):
    ph = c.execute("SELECT * FROM photos WHERE id=?", (pid,)).fetchone()
    if not ph:
        raise ApiError(404, "Photo not found")
    check_entry(c, sess, ph["entry_id"])
    path = os.path.join(UPLOAD_DIR, os.path.basename(ph["filename"]))
    if not os.path.isfile(path):
        raise ApiError(404, "Photo file missing")
    with open(path, "rb") as f:
        return {"__bin__": (f.read(), mimetypes.guess_type(path)[0] or "image/jpeg", None)}

DISC_COLS = ["student_name", "student_info", "student_input", "faculty_response"]

def handle_discussions(c, sess, method, parts, body):
    if method == "POST":
        eid = int(body.get("entry_id") or 0)
        check_owner_or_admin(c, sess, eid)
        if not (body.get("student_input") or "").strip():
            raise ApiError(400, "Enter the student's input / feedback")
        cur = c.execute("INSERT INTO discussions(entry_id,student_name,student_info,student_input,faculty_response) VALUES(?,?,?,?,?)",
                        (eid, *[(body.get(k) or "").strip() for k in DISC_COLS]))
        return {"id": cur.lastrowid}
    did = int(parts[1])
    d = c.execute("SELECT * FROM discussions WHERE id=?", (did,)).fetchone()
    if not d:
        raise ApiError(404, "Discussion not found")
    check_owner_or_admin(c, sess, d["entry_id"])
    if method == "PUT":
        data = {k: (body.get(k) or "").strip() for k in DISC_COLS if k in body}
        if "student_input" in data and not data["student_input"]:
            raise ApiError(400, "Student input cannot be empty")
        if data:
            c.execute(f"UPDATE discussions SET {','.join(k+'=?' for k in data)} WHERE id=?", list(data.values()) + [did])
        return {"ok": True}
    if method == "DELETE":
        c.execute("DELETE FROM discussions WHERE id=?", (did,))
        return {"ok": True}
    raise ApiError(405, "Method not allowed")

def handle_report(c, sess, parts, qs):
    if reports is None or not reports.HAVE_PDF:
        raise ApiError(501, "PDF reports need extra packages. Run:  pip install reportlab pillow   (then restart the portal)")
    admin = sess["role"] == "admin"
    kind = (parts[1] if len(parts) > 1 else "").replace(".pdf", "")
    arg = (parts[2] if len(parts) > 2 else "").replace(".pdf", "")
    d1, d2 = qget(qs, "from") or None, qget(qs, "to") or None
    try:
        if kind == "visit":
            v = check_entry(c, sess, int(arg))
            fac = dict(c.execute("SELECT * FROM faculty WHERE id=?", (v["faculty_id"],)).fetchone())
            photos = [{"path": os.path.join(UPLOAD_DIR, os.path.basename(r["filename"])), "caption": r["caption"]}
                      for r in c.execute("SELECT * FROM photos WHERE entry_id=? ORDER BY id", (v["id"],))]
            photos = [p for p in photos if os.path.isfile(p["path"])]
            disc = rows(c, "SELECT * FROM discussions WHERE entry_id=? ORDER BY id", (v["id"],))
            return {"__bin__": (reports.visit_pdf(v, fac, photos, disc), "application/pdf", f"Visit_Report_{v['id']}.pdf")}
        if kind == "faculty":
            fid = sess["id"] if (arg == "me" and not admin) else int(arg)
            if not admin and fid != sess["id"]:
                raise ApiError(403, "You can only download your own report")
            summ = faculty_summary(c, d1, d2, fid)
            if not summ:
                raise ApiError(404, "Faculty not found")
            fac = dict(c.execute("SELECT * FROM faculty WHERE id=?", (fid,)).fetchone())
            base = LIST_SQL["entries"].rsplit("ORDER BY", 1)[0]
            vs = rows(c, f"SELECT * FROM ({base}) WHERE faculty_id=:fid AND entry_date BETWEEN :d1 AND :d2 ORDER BY entry_date,id",
                      {"fid": fid, "d1": d1 or "0000-01-01", "d2": d2 or "9999-12-31"})
            for v in vs:
                v["_disc"] = rows(c, "SELECT * FROM discussions WHERE entry_id=? ORDER BY id", (v["id"],))
            nm = "".join(ch if ch.isalnum() else "_" for ch in fac["name"])[:40]
            return {"__bin__": (reports.faculty_pdf(fac, summ[0], vs, d1, d2), "application/pdf", f"Faculty_Report_{nm}.pdf")}
        if kind == "summary":
            if not admin:
                raise ApiError(403, "Admin only")
            rws, tot, by_d = summary_bundle(c, d1, d2)
            return {"__bin__": (reports.summary_pdf(rws, tot, by_d, d1, d2), "application/pdf", "Faculty_Reports_Summary.pdf")}
    except ValueError:
        raise ApiError(400, "Bad request")
    raise ApiError(404, "Unknown report")

# ---------- generic CRUD config ----------
LIST_SQL = {
    "districts": "SELECT d.*,(SELECT COUNT(*) FROM taluks t WHERE t.district_id=d.id) taluk_count FROM districts d ORDER BY d.name",
    "taluks": "SELECT t.*,d.name district FROM taluks t JOIN districts d ON d.id=t.district_id ORDER BY d.name,t.name",
    "places": "SELECT p.*,d.name district,t.name taluk FROM places p LEFT JOIN districts d ON d.id=p.district_id LEFT JOIN taluks t ON t.id=p.taluk_id ORDER BY p.name",
    "colleges": "SELECT c.*,d.name district,t.name taluk FROM colleges c LEFT JOIN districts d ON d.id=c.district_id LEFT JOIN taluks t ON t.id=c.taluk_id ORDER BY c.name",
    "faculty": "SELECT f.id,f.emp_id,f.name,f.department,f.designation,f.email,f.phone,(SELECT COUNT(*) FROM assignments a WHERE a.faculty_id=f.id) assignments,(SELECT COUNT(*) FROM entries e WHERE e.faculty_id=f.id) entries FROM faculty f ORDER BY f.name",
    "assignments": """SELECT a.*,f.name faculty,f.emp_id,f.department,p.name place,c.name college,d.name district,t.name taluk
        FROM assignments a JOIN faculty f ON f.id=a.faculty_id JOIN places p ON p.id=a.place_id LEFT JOIN colleges c ON c.id=a.college_id
        LEFT JOIN districts d ON d.id=p.district_id LEFT JOIN taluks t ON t.id=p.taluk_id ORDER BY a.id DESC""",
    "entries": """SELECT e.*,f.name faculty,f.emp_id,f.department,p.name place,d.name district,t.name taluk,c.name college,
        (SELECT COUNT(*) FROM photos ph WHERE ph.entry_id=e.id) photos,
        (SELECT COUNT(*) FROM discussions x WHERE x.entry_id=e.id) discussions
        FROM entries e JOIN faculty f ON f.id=e.faculty_id
        LEFT JOIN places p ON p.id=e.place_id LEFT JOIN districts d ON d.id=p.district_id LEFT JOIN taluks t ON t.id=p.taluk_id
        LEFT JOIN colleges c ON c.id=e.college_id ORDER BY e.id DESC""",
}
COLS = {
    "districts": ["name"], "taluks": ["district_id", "name"],
    "places": ["name", "district_id", "taluk_id", "address"], "colleges": ["name", "code", "district_id", "taluk_id"],
    "faculty": ["emp_id", "name", "department", "designation", "email", "phone"],
    "assignments": ["faculty_id", "place_id", "college_id", "purpose", "assigned_on", "status"],
    "entries": ["faculty_id", "place_id", "college_id", "title", "details", "entry_date", "students_met", "outcome"],
}
REQUIRED = {"districts": ["name"], "taluks": ["district_id", "name"], "places": ["name"], "colleges": ["name"],
            "faculty": ["emp_id", "name"], "assignments": ["faculty_id", "place_id"], "entries": ["title"]}
FACULTY_CAN_ADD = {"places", "colleges", "entries"}
FACULTY_CAN_READ = {"districts", "taluks", "places", "colleges", "assignments", "entries"}

def clean(v):
    if isinstance(v, str):
        v = v.strip()
    return None if v == "" else v

class ApiError(Exception):
    def __init__(self, code, msg):
        self.code, self.msg = code, msg

def handle_api(method, path, qs, body, sess):
    parts = [p for p in path.split("/") if p][1:]  # strip 'api'
    if not parts:
        raise ApiError(404, "Not found")
    res = parts[0]
    with db_lock, conn() as c:
        if res == "login" and method == "POST":
            role, user, pw = body.get("role"), (body.get("username") or "").strip(), body.get("password") or ""
            if role == "admin":
                r = c.execute("SELECT * FROM admins WHERE username=? COLLATE NOCASE", (user,)).fetchone()
                if r and check_pw(pw, r["pw"]):
                    return {"token": ("admin", r["id"], r["username"])}
            else:
                r = c.execute("SELECT * FROM faculty WHERE emp_id=?", (user,)).fetchone()
                if r and check_pw(pw, r["pw"] or ""):
                    return {"token": ("faculty", r["id"], r["name"])}
            raise ApiError(401, "Invalid username or password")
        if not sess:
            raise ApiError(401, "Please log in")
        admin = sess["role"] == "admin"

        if res == "me":
            out = {k: v for k, v in sess.items() if k != "t"}
            if admin:
                r = c.execute("SELECT pw FROM admins WHERE id=?", (sess["id"],)).fetchone()
                out["default_pw"] = bool(r) and check_pw("admin123", r["pw"])
            return out
        if res == "password" and method == "POST":
            new = body.get("new") or ""
            if len(new) < 4:
                raise ApiError(400, "Password must be at least 4 characters")
            tbl = "admins" if admin else "faculty"
            r = c.execute(f"SELECT pw FROM {tbl} WHERE id=?", (sess["id"],)).fetchone()
            if not check_pw(body.get("old") or "", r["pw"] or ""):
                raise ApiError(400, "Current password is wrong")
            c.execute(f"UPDATE {tbl} SET pw=? WHERE id=?", (hash_pw(new), sess["id"]))
            return {"ok": True}
        if res == "stats":
            if not admin:
                raise ApiError(403, "Admin only")
            q = lambda s: c.execute(s).fetchone()[0]
            return {
                "districts": q("SELECT COUNT(*) FROM districts"), "taluks": q("SELECT COUNT(*) FROM taluks"),
                "places": q("SELECT COUNT(*) FROM places"), "colleges": q("SELECT COUNT(*) FROM colleges"),
                "faculty": q("SELECT COUNT(*) FROM faculty"), "assignments": q("SELECT COUNT(*) FROM assignments"),
                "entries": q("SELECT COUNT(*) FROM entries"),
                "unassigned": q("SELECT COUNT(*) FROM faculty WHERE id NOT IN (SELECT faculty_id FROM assignments)"),
                "by_district": rows(c, """SELECT d.name district,COUNT(a.id) n FROM assignments a JOIN places p ON p.id=a.place_id
                    JOIN districts d ON d.id=p.district_id GROUP BY d.id ORDER BY n DESC LIMIT 10"""),
                "recent": rows(c, "SELECT e.title,e.entry_date,f.name faculty FROM entries e JOIN faculty f ON f.id=e.faculty_id ORDER BY e.id DESC LIMIT 8"),
            }
        if res == "export":
            if not admin:
                raise ApiError(403, "Admin only")
            return {"__xlsx__": True, "kind": qget(qs, "kind") or "all", "from": qget(qs, "from"), "to": qget(qs, "to")}
        if res == "import" and method == "POST":
            if not admin:
                raise ApiError(403, "Admin only")
            try:
                return {"imported": import_workbook(c, body["__raw__"])}
            except Exception as e:
                raise ApiError(400, f"Could not read Excel file: {e}")

        if res == "entry" and method == "GET" and len(parts) > 1:
            return entry_detail(c, sess, int(parts[1]))
        if res == "photos":
            return handle_photos(c, sess, method, parts, qs, body)
        if res == "photo" and method == "GET" and len(parts) > 1:
            return serve_photo(c, sess, int(parts[1]))
        if res == "discussions":
            return handle_discussions(c, sess, method, parts, body)
        if res == "report" and method == "GET":
            return handle_report(c, sess, parts, qs)
        if res == "summary" and method == "GET":
            if not admin:
                raise ApiError(403, "Admin only")
            rws, tot, by_d = summary_bundle(c, qget(qs, "from") or None, qget(qs, "to") or None)
            return {"rows": rws, "totals": tot, "by_district": by_d}

        if res not in LIST_SQL:
            raise ApiError(404, "Unknown resource")

        if method == "GET":
            if not admin and res not in FACULTY_CAN_READ:
                raise ApiError(403, "Admin only")
            sql = LIST_SQL[res]
            if not admin and res in ("assignments", "entries"):
                return rows(c, f"SELECT * FROM ({sql.rsplit('ORDER BY',1)[0]}) WHERE faculty_id=? ORDER BY id DESC", (sess["id"],))
            return rows(c, sql)

        if method == "POST":
            if not admin and res not in FACULTY_CAN_ADD:
                raise ApiError(403, "Admin only")
            if not admin and res == "entries":
                body["faculty_id"] = sess["id"]
            bulk = res == "assignments" and isinstance(body.get("place_ids"), list) and body["place_ids"]
            for k in REQUIRED[res]:
                if bulk and k == "place_id":
                    continue
                if not clean(body.get(k)):
                    raise ApiError(400, f"'{k}' is required")
            try:
                if res == "assignments" and isinstance(body.get("place_ids"), list):   # bulk: many places -> one faculty
                    n = 0
                    for pid in body["place_ids"]:
                        try:
                            c.execute("INSERT INTO assignments(faculty_id,place_id,college_id,purpose,status) VALUES(?,?,?,?,?)",
                                      (body["faculty_id"], pid, clean(body.get("college_id")), body.get("purpose", ""), "Assigned"))
                            n += 1
                        except sqlite3.IntegrityError:
                            pass
                    return {"added": n}
                data = {k: clean(body.get(k)) for k in COLS[res] if k in body}
                if res == "places" or res == "colleges":
                    data["added_by"] = "admin" if admin else f"faculty:{sess['name']}"
                if res == "faculty":
                    data["pw"] = hash_pw(body.get("password") or "faculty123")
                if res == "entries" and "students_met" in data:
                    data["students_met"] = int(data["students_met"] or 0)
                if res == "assignments" and "assigned_on" not in data:
                    data.pop("assigned_on", None)
                keys = list(data)
                cur = c.execute(f"INSERT INTO {res}({','.join(keys)}) VALUES({','.join('?'*len(keys))})", [data[k] for k in keys])
                return {"id": cur.lastrowid}
            except sqlite3.IntegrityError as e:
                raise ApiError(409, "Already exists (duplicate) or invalid reference")

        if method in ("PUT", "DELETE") and len(parts) >= 2:
            rid = int(parts[1])
            if method == "DELETE":
                if admin:
                    pass
                elif res == "entries":
                    if not c.execute("SELECT 1 FROM entries WHERE id=? AND faculty_id=?", (rid, sess["id"])).fetchone():
                        raise ApiError(403, "Not your entry")
                else:
                    raise ApiError(403, "Admin only")
                files = []
                if res == "entries":
                    files = [r[0] for r in c.execute("SELECT filename FROM photos WHERE entry_id=?", (rid,))]
                elif res == "faculty":
                    files = [r[0] for r in c.execute("SELECT filename FROM photos WHERE entry_id IN (SELECT id FROM entries WHERE faculty_id=?)", (rid,))]
                c.execute(f"DELETE FROM {res} WHERE id=?", (rid,))
                purge_files(files)
                return {"ok": True}
            if not admin and not (res == "entries" and c.execute("SELECT 1 FROM entries WHERE id=? AND faculty_id=?", (rid, sess["id"])).fetchone()):
                raise ApiError(403, "Admin only")
            data = {k: clean(body.get(k)) for k in COLS[res] if k in body}
            if not admin:
                data.pop("faculty_id", None)
            if res == "entries" and "students_met" in data:
                data["students_met"] = int(data["students_met"] or 0)
            if res == "entries" and data.get("title") is None and "title" in data:
                raise ApiError(400, "Title is required")
            if res == "faculty" and body.get("password"):
                data["pw"] = hash_pw(body["password"])
            if data:
                try:
                    c.execute(f"UPDATE {res} SET {','.join(k+'=?' for k in data)} WHERE id=?", list(data.values()) + [rid])
                except sqlite3.IntegrityError:
                    raise ApiError(409, "Duplicate value")
            return {"ok": True}
    raise ApiError(405, "Method not allowed")

# ---------- HTTP server ----------
class Handler(BaseHTTPRequestHandler):
    server_version = "MITMPortal/1.0"

    def log_message(self, fmt, *a):
        pass

    def _ip(self):
        if TRUST_PROXY:
            fwd = self.headers.get("CF-Connecting-IP") or (self.headers.get("X-Forwarded-For") or "").split(",")[0].strip()
            if fwd:
                return fwd
        return self.client_address[0]

    def _https(self):
        return bool(CERT_FILE) or (TRUST_PROXY and self.headers.get("X-Forwarded-Proto") == "https")

    def _session(self):
        ck = SimpleCookie(self.headers.get("Cookie", ""))
        if "sid" not in ck:
            return None
        s_ = sessions.get(ck["sid"].value)
        if s_ and time.time() - s_["t"] > SESSION_HOURS * 3600:
            sessions.pop(ck["sid"].value, None)
            return None
        return s_

    def _send(self, code, payload, ctype="application/json", headers=None):
        if ctype == "application/json":
            payload = json.dumps(payload).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(payload)

    def _api(self, method):
        u = urlparse(self.path)
        n = int(self.headers.get("Content-Length") or 0)
        if n > MAX_BODY:
            return self._send(413, {"error": "File too large (max 20 MB)"})
        raw = self.rfile.read(n) if n else b""
        is_login = u.path == "/api/login"
        ip = self._ip()
        if is_login:
            now = time.time()
            fails[ip] = [t for t in fails.get(ip, []) if now - t < FAIL_WINDOW]
            if len(fails[ip]) >= FAIL_LIMIT:
                return self._send(429, {"error": "Too many failed attempts. Wait 5 minutes and try again."})
        body = {}
        if raw and "json" in (self.headers.get("Content-Type") or ""):
            try:
                body = json.loads(raw)
            except Exception:
                return self._send(400, {"error": "Bad JSON"})
        elif raw:
            body = {"__raw__": raw}
        try:
            out = handle_api(method, u.path, parse_qs(u.query), body, self._session())
        except (ValueError, TypeError):
            return self._send(400, {"error": "Bad request"})
        except ApiError as e:
            if is_login and e.code == 401:
                fails.setdefault(ip, []).append(time.time())
            return self._send(e.code, {"error": e.msg})
        except Exception as e:
            return self._send(500, {"error": f"Server error: {e}"})
        if isinstance(out, dict) and "token" in out:
            role, uid, name = out["token"]
            tok = secrets.token_urlsafe(24)
            sessions[tok] = {"role": role, "id": uid, "name": name, "t": time.time()}
            fails.pop(ip, None)
            sec = "; Secure" if self._https() else ""
            return self._send(200, {"role": role, "name": name},
                              headers={"Set-Cookie": f"sid={tok}; Path=/; HttpOnly; SameSite=Lax; Max-Age={int(SESSION_HOURS*3600)}{sec}"})
        if isinstance(out, dict) and "__bin__" in out:
            data, ctype, fname = out["__bin__"]
            return self._send(200, data, ctype, {"Content-Disposition": f'inline; filename="{fname}"'} if fname else None)
        if isinstance(out, dict) and out.get("__xlsx__"):
            kind = out.get("kind")
            name = "MITM_Faculty_Reports.xlsx" if kind == "reports" else "MITM_Portal_Data.xlsx"
            return self._send(200, export_workbook(kind, out.get("from") or None, out.get("to") or None),
                              "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                              {"Content-Disposition": f'attachment; filename="{name}"'})
        self._send(200, out)

    def do_GET(self):
        p = urlparse(self.path).path
        if p == "/health":
            return self._send(200, {"status": "ok"})
        if p.startswith("/api/"):
            return self._api("GET")
        f = os.path.normpath(os.path.join(STATIC, "index.html" if p == "/" else p.lstrip("/")))
        if not f.startswith(STATIC) or not os.path.isfile(f):
            return self._send(404, b"Not found", "text/plain")
        with open(f, "rb") as fh:
            self._send(200, fh.read(), mimetypes.guess_type(f)[0] or "application/octet-stream")

    def do_POST(self):
        if self.path == "/logout":
            ck = SimpleCookie(self.headers.get("Cookie", ""))
            if "sid" in ck:
                sessions.pop(ck["sid"].value, None)
            return self._send(200, {"ok": True})
        self._api("POST")

    def do_PUT(self):
        self._api("PUT")

    def do_DELETE(self):
        self._api("DELETE")

def lan_ips():
    ips = set()
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("10.255.255.255", 1))
        ips.add(s.getsockname()[0])
        s.close()
    except Exception:
        pass
    try:
        ips.update(i[4][0] for i in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET))
    except Exception:
        pass
    return sorted(i for i in ips if not i.startswith("127."))

if __name__ == "__main__":
    init_db()
    if "--reset-admin" in sys.argv:
        reset_admin(); sys.exit(0)
    srv = ThreadingHTTPServer((HOST, PORT), Handler)
    scheme = "http"
    if CERT_FILE and KEY_FILE:
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.load_cert_chain(CERT_FILE, KEY_FILE)
        srv.socket = ctx.wrap_socket(srv.socket, server_side=True)
        scheme = "https"
    print("=" * 62)
    print(" MITM Mysore - Faculty Place Assignment Portal (offline)")
    print("=" * 62)
    print(f" This computer : {scheme}://localhost:{PORT}")
    if HOST == "0.0.0.0":
        for ip in lan_ips():
            print(f" Other devices : {scheme}://{ip}:{PORT}   (same Wi-Fi / LAN / Tailscale)")
    else:
        print(f" Listening only on {HOST} (not reachable from other devices)")
    print(f" Data folder   : {DATA_DIR}")
    print(" Admin login   : admin / " + ("admin123   (CHANGE IT after first login!)" if ADMIN_PASSWORD == "admin123" else "(your ADMIN_PASSWORD)"))
    print(" Faculty login : Emp ID / faculty123 (default password)")
    print(" Press Ctrl+C to stop.")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped.")

from fastapi import FastAPI, Request, Form, UploadFile, File, HTTPException
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from datetime import datetime, timedelta
from passlib.context import CryptContext
from jose import jwt
import shutil
from pathlib import Path
import os

import store

# ---------------- Config ----------------
SECRET_KEY = os.environ.get("SECRET_KEY", "nexus-panel-secret-change-later-2026")
ALGORITHM = "HS256"
ACCESS_TOKEN_EXPIRE_DAYS = 7

OWNER_USERNAME = "findingankush"
OWNER_PASSWORD = "nexushere"

BASE_DIR = Path(__file__).parent
DATABASES_DIR = BASE_DIR / "databases"
UPLOADS_DIR = BASE_DIR / "uploads"
DATABASES_DIR.mkdir(exist_ok=True)
UPLOADS_DIR.mkdir(exist_ok=True)

pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")

app = FastAPI(title="Nexus API Panel")
templates = Jinja2Templates(directory="templates")
if Path("static").exists():
    app.mount("/static", StaticFiles(directory="static"), name="static")


def verify_password(plain, hashed):
    return pwd_context.verify(plain, hashed)


def hash_password(password):
    return pwd_context.hash(password)


def create_access_token(data: dict):
    to_encode = data.copy()
    to_encode.update({"exp": datetime.utcnow() + timedelta(days=ACCESS_TOKEN_EXPIRE_DAYS)})
    return jwt.encode(to_encode, SECRET_KEY, algorithm=ALGORITHM)


class UserObj:
    def __init__(self, d):
        self.username = d.get("username")
        self.password_hash = d.get("password_hash")
        self.is_owner = bool(d.get("is_owner"))
        self.is_admin = bool(d.get("is_admin"))
        self.is_approved = bool(d.get("is_approved"))
        self.created_at = d.get("created_at")


class KeyObj:
    def __init__(self, d):
        self.key = d.get("key")
        self.name = d.get("name")
        self.section_short = d.get("section_short")
        self.days_valid = d.get("days_valid")
        self.expires_at = store.parse_iso(d.get("expires_at"))
        self.is_active = bool(d.get("is_active", True))
        self.created_at = d.get("created_at")
        self.total_calls = int(d.get("total_calls") or 0)


class SectionObj:
    def __init__(self, d):
        self.name = d.get("name")
        self.short_name = d.get("short_name")
        self.created_at = d.get("created_at")


class DbObj:
    def __init__(self, d):
        self.id = d.get("id")
        self.section_short = d.get("section_short")
        self.name = d.get("name")
        self.filename = d.get("filename")
        self.file_type = d.get("file_type")
        self.size_mb = d.get("size_mb")
        self.is_active = bool(d.get("is_active", True))
        self.uploaded_at = d.get("uploaded_at")


def get_current_user(request: Request):
    token = request.cookies.get("access_token")
    if not token:
        return None
    try:
        payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
        username = payload.get("sub")
        if not username:
            return None
        u = store.get_user(username)
        if not u:
            return None
        return UserObj(u)
    except Exception:
        return None


def seed_owner():
    try:
        store.init_firebase()
    except Exception as e:
        print("Firebase not ready:", e)
        return
    if not store.get_user(OWNER_USERNAME):
        store.save_user(
            OWNER_USERNAME,
            hash_password(OWNER_PASSWORD),
            is_owner=True,
            is_admin=True,
            is_approved=True,
        )
        print("Owner seeded in Firebase")


def seed_sections():
    defaults = [
        ("Instagram", "insta"),
        ("Number to Info", "num"),
        ("Aadhaar to Info", "aadhaar"),
        ("Email to Info", "email"),
        ("Vehicle / RC", "vehicle"),
        ("UPI / VPA", "upi"),
        ("PAN to Info", "pan"),
        ("IFSC / Bank", "ifsc"),
        ("Telegram", "telegram"),
        ("Facebook", "fb"),
        ("Truecaller / Name", "truecaller"),
        ("Passport", "passport"),
        ("GSTIN", "gst"),
        ("IP / Device", "ip"),
        ("Leak Combo", "combo"),
    ]
    try:
        for name, short in defaults:
            if not store.get_section(short):
                store.save_section(name, short)
                (DATABASES_DIR / short).mkdir(exist_ok=True)
    except Exception as e:
        print("seed_sections:", e)


@app.on_event("startup")
def on_startup():
    seed_owner()
    seed_sections()


# ---------------- Auth ----------------
@app.get("/", response_class=HTMLResponse)
async def home(request: Request):
    user = get_current_user(request)
    if user:
        return RedirectResponse("/dashboard", status_code=302)
    return RedirectResponse("/login", status_code=302)


@app.get("/login", response_class=HTMLResponse)
async def login_page(request: Request):
    return templates.TemplateResponse("login.html", {"request": request})


@app.post("/login")
async def login(request: Request, username: str = Form(...), password: str = Form(...)):
    try:
        u = store.get_user(username.strip())
    except Exception as e:
        return templates.TemplateResponse("login.html", {
            "request": request,
            "error": f"Database error: {e}",
        })
    if not u or not verify_password(password, u.get("password_hash", "")):
        return templates.TemplateResponse("login.html", {"request": request, "error": "Invalid credentials"})
    if not u.get("is_approved"):
        return templates.TemplateResponse("login.html", {"request": request, "error": "Account not approved yet"})
    token = create_access_token({"sub": username.strip()})
    response = RedirectResponse("/dashboard", status_code=302)
    response.set_cookie(key="access_token", value=token, httponly=True, max_age=60 * 60 * 24 * 7)
    return response


@app.get("/logout")
async def logout():
    response = RedirectResponse("/login", status_code=302)
    response.delete_cookie("access_token")
    return response


@app.get("/register", response_class=HTMLResponse)
async def register_page(request: Request):
    return templates.TemplateResponse("register.html", {"request": request})


@app.post("/register")
async def register(request: Request, username: str = Form(...), password: str = Form(...)):
    username = username.strip().lower()
    if store.get_user(username):
        return templates.TemplateResponse("register.html", {"request": request, "error": "Username taken"})
    store.save_user(username, hash_password(password), is_owner=False, is_admin=False, is_approved=False)
    return templates.TemplateResponse("register.html", {
        "request": request,
        "success": "Registered. Wait for owner approval.",
    })


# ---------------- Dashboard ----------------
@app.get("/dashboard", response_class=HTMLResponse)
async def dashboard(request: Request):
    user = get_current_user(request)
    if not user:
        return RedirectResponse("/login", status_code=302)

    now = datetime.utcnow()
    try:
        sections = [SectionObj(s) for s in store.list_sections()]
        keys_raw = store.list_keys()
    except Exception as e:
        return HTMLResponse(f"<h2>Dashboard error</h2><pre>{e}</pre><p>Check Firebase env / secret file.</p>", status_code=500)
    keys = [KeyObj(k) for k in keys_raw]
    total_keys = len(keys)
    active_keys = len([k for k in keys if k.is_active and k.expires_at > now])
    expired_keys = len([k for k in keys if k.expires_at <= now])
    suspended_keys = len([k for k in keys if not k.is_active])
    expiring_soon = [k for k in keys if k.is_active and now < k.expires_at <= now + timedelta(days=3)]
    dbs = store.list_databases()
    total_calls = sum(k.total_calls for k in keys)
    pending_users = len([u for u in store.list_users() if not u.get("is_approved")])
    today_calls = sum(k.total_calls for k in keys if k.is_active)

    return templates.TemplateResponse("dashboard.html", {
        "request": request,
        "user": user,
        "sections": sections,
        "total_keys": total_keys,
        "active_keys": active_keys,
        "expired_keys": expired_keys,
        "suspended_keys": suspended_keys,
        "expiring_soon": expiring_soon,
        "total_dbs": len(dbs),
        "total_calls": total_calls,
        "today_calls": today_calls,
        "pending_users": pending_users,
        "uptime": "99.9%",
    })


@app.get("/users", response_class=HTMLResponse)
async def users_page(request: Request):
    user = get_current_user(request)
    if not user:
        return RedirectResponse("/login", status_code=302)
    if not user.is_owner:
        raise HTTPException(403, "Owner only")
    all_users = [UserObj(u) for u in store.list_users()]
    pending = [u for u in all_users if not u.is_approved]
    approved = [u for u in all_users if u.is_approved]
    return templates.TemplateResponse("users.html", {
        "request": request,
        "user": user,
        "pending": pending,
        "approved": approved,
    })


@app.post("/users/{username}/approve")
async def approve_user(username: str, request: Request):
    user = get_current_user(request)
    if not user or not user.is_owner:
        raise HTTPException(403, "Owner only")
    store.update_user(username, is_approved=True, is_admin=True)
    return RedirectResponse("/users", status_code=302)


@app.post("/users/{username}/reject")
async def reject_user(username: str, request: Request):
    user = get_current_user(request)
    if not user or not user.is_owner:
        raise HTTPException(403, "Owner only")
    if username != OWNER_USERNAME:
        store.delete_user(username)
    return RedirectResponse("/users", status_code=302)


@app.get("/analytics", response_class=HTMLResponse)
async def analytics_page(request: Request):
    user = get_current_user(request)
    if not user:
        return RedirectResponse("/login", status_code=302)
    keys = sorted([KeyObj(k) for k in store.list_keys()], key=lambda k: k.total_calls, reverse=True)
    sections = [SectionObj(s) for s in store.list_sections()]
    total_calls = sum(k.total_calls for k in keys)
    return templates.TemplateResponse("analytics.html", {
        "request": request,
        "user": user,
        "keys": keys[:10],
        "sections": sections,
        "total_calls": total_calls,
        "active_keys": len([k for k in keys if k.is_active and k.expires_at > datetime.utcnow()]),
    })


# ---------------- Sections ----------------
@app.post("/sections/create")
async def create_section(request: Request, name: str = Form(...), short_name: str = Form(...)):
    user = get_current_user(request)
    if not user or not user.is_approved:
        return RedirectResponse("/login", status_code=302)
    short_name = short_name.lower().strip().replace(" ", "")
    if store.get_section(short_name):
        return RedirectResponse("/dashboard?error=exists", status_code=302)
    store.save_section(name.strip(), short_name)
    (DATABASES_DIR / short_name).mkdir(exist_ok=True)
    return RedirectResponse("/dashboard", status_code=302)


@app.get("/section/{short_name}", response_class=HTMLResponse)
async def section_page(short_name: str, request: Request):
    user = get_current_user(request)
    if not user:
        return RedirectResponse("/login", status_code=302)
    section = store.get_section(short_name)
    if not section:
        raise HTTPException(404, "Section not found")
    databases = [DbObj(d) for d in store.list_databases(short_name)]
    return templates.TemplateResponse("section.html", {
        "request": request,
        "user": user,
        "section": SectionObj(section),
        "databases": databases,
    })


@app.post("/section/{short_name}/upload")
async def upload_database(short_name: str, request: Request, file: UploadFile = File(...)):
    user = get_current_user(request)
    if not user or not user.is_approved:
        return RedirectResponse("/login", status_code=302)
    section = store.get_section(short_name)
    if not section:
        raise HTTPException(404, "Section not found")

    filename = file.filename
    ext = filename.split(".")[-1].lower()
    if ext not in ["db", "sqlite", "sqlite3", "csv", "json", "xlsx"]:
        raise HTTPException(400, "Unsupported file type. Use: db, sqlite, csv, json, xlsx")

    file_type_map = {
        "db": "sqlite", "sqlite": "sqlite", "sqlite3": "sqlite",
        "csv": "csv", "json": "json", "xlsx": "xlsx",
    }
    file_type = file_type_map.get(ext, "unknown")
    save_dir = DATABASES_DIR / short_name
    save_dir.mkdir(exist_ok=True)
    save_path = save_dir / filename
    with open(save_path, "wb") as buffer:
        shutil.copyfileobj(file.file, buffer)
    size_mb = round(save_path.stat().st_size / (1024 * 1024), 2)
    store.save_database(short_name, filename.rsplit(".", 1)[0], filename, file_type, str(size_mb))
    return RedirectResponse(f"/section/{short_name}", status_code=302)


# ---------------- API Keys ----------------
@app.get("/keys", response_class=HTMLResponse)
async def keys_page(request: Request):
    user = get_current_user(request)
    if not user:
        return RedirectResponse("/login", status_code=302)
    try:
        keys = [KeyObj(k) for k in store.list_keys()]
        sections = [SectionObj(s) for s in store.list_sections()]
    except Exception as e:
        return HTMLResponse(f"<h2>Keys error</h2><pre>{e}</pre><a href='/dashboard'>Back</a>", status_code=500)
    return templates.TemplateResponse("keys.html", {
        "request": request,
        "user": user,
        "keys": keys,
        "sections": sections,
        "now": datetime.utcnow(),
    })


@app.post("/keys/create")
async def create_key(
    request: Request,
    name: str = Form(...),
    custom_key: str = Form(...),
    days: int = Form(...),
    section_short: str = Form("all"),
):
    user = get_current_user(request)
    if not user or not user.is_approved:
        return RedirectResponse("/login", status_code=302)
    key_value = custom_key.strip()
    if not key_value:
        return RedirectResponse("/keys?error=empty", status_code=302)
    if store.get_key(key_value):
        return RedirectResponse("/keys?error=exists", status_code=302)
    sec = section_short.strip().lower()
    if sec in ("all", ""):
        sec = None
    elif not store.get_section(sec):
        return RedirectResponse("/keys?error=section", status_code=302)
    expires = (datetime.utcnow() + timedelta(days=days)).isoformat() + "Z"
    store.save_key(key_value, name.strip(), sec, days, expires)
    return RedirectResponse("/keys", status_code=302)


@app.post("/keys/{key}/toggle")
async def toggle_key(key: str, request: Request):
    user = get_current_user(request)
    if not user or not user.is_approved:
        return RedirectResponse("/login", status_code=302)
    k = store.get_key(key)
    if k:
        store.update_key(key, is_active=not bool(k.get("is_active", True)))
    return RedirectResponse("/keys", status_code=302)


# ---------------- Search helpers ----------------
import sqlite3
import json


def search_username_in_sqlite(db_path: str, username: str):
    try:
        conn = sqlite3.connect(db_path)
        conn.row_factory = sqlite3.Row
        cur = conn.cursor()
        cur.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%';")
        tables = [r[0] for r in cur.fetchall()]
        preferred = [
            "username", "user", "user_name", "handle", "ig_username", "insta",
            "name", "fullname", "full_name", "phone", "mobile", "email",
            "uid", "userid", "user_id", "id",
        ]
        all_results = []
        seen = set()
        for table in tables:
            try:
                cur.execute(f"PRAGMA table_info([{table}])")
                cols = [r[1] for r in cur.fetchall()]
            except Exception:
                continue
            try_cols = [c for c in cols if c.lower() in preferred] or cols
            for col in try_cols:
                try:
                    cur.execute(
                        f"SELECT * FROM [{table}] WHERE LOWER(CAST([{col}] AS TEXT)) = LOWER(?) LIMIT 50",
                        (username,),
                    )
                    for row in cur.fetchall():
                        d = dict(row)
                        key = tuple(sorted((k, str(v)) for k, v in d.items()))
                        if key not in seen:
                            seen.add(key)
                            d["_table"] = table
                            d["_matched_on"] = col
                            all_results.append(d)
                except Exception:
                    continue
        conn.close()
        return all_results or None
    except Exception:
        return None


def search_username_in_csv(file_path: str, username: str):
    try:
        import csv
        results = []
        with open(file_path, "r", encoding="utf-8", errors="ignore") as f:
            for row in csv.DictReader(f):
                for v in row.values():
                    if v and str(v).strip().lower() == username.lower():
                        results.append(dict(row))
                        break
                if len(results) >= 50:
                    break
        return results or None
    except Exception:
        return None


def search_username_in_json(file_path: str, username: str):
    try:
        with open(file_path, "r", encoding="utf-8", errors="ignore") as f:
            data = json.load(f)
        results = []
        items = data if isinstance(data, list) else [data]
        for item in items:
            if not isinstance(item, dict):
                continue
            for v in item.values():
                if v is not None and str(v).strip().lower() == username.lower():
                    results.append(item)
                    break
            if len(results) >= 50:
                break
        return results or None
    except Exception:
        return None


# ---------------- Public API ----------------
@app.get("/api/{short_name}")
async def public_api(
    short_name: str,
    key: str = None,
    username: str = None,
    q: str = None,
    num: str = None,
    query: str = None,
):
    username = username or q or num or query
    if not key:
        raise HTTPException(401, detail="key parameter required")
    if not username:
        raise HTTPException(400, detail="username (or q/num/query) parameter required")

    key_obj = store.get_key(key)
    if not key_obj or not key_obj.get("is_active", True):
        raise HTTPException(401, detail="Invalid key")
    if store.parse_iso(key_obj.get("expires_at")) < datetime.utcnow():
        raise HTTPException(401, detail="Key expired")

    section = store.get_section(short_name.lower())
    if not section:
        raise HTTPException(404, detail="Section not found")

    sec_bind = key_obj.get("section_short")
    if sec_bind and sec_bind != short_name.lower():
        raise HTTPException(403, detail="This key is not allowed for this section")

    databases = [d for d in store.list_databases(short_name.lower()) if d.get("is_active", True)]
    if not databases:
        raise HTTPException(404, detail="No databases in this section")

    results = []
    for dbase in databases:
        file_path = DATABASES_DIR / short_name.lower() / dbase["filename"]
        if not file_path.exists():
            continue
        ft = dbase.get("file_type")
        if ft == "sqlite":
            found = search_username_in_sqlite(str(file_path), username)
            if found:
                results.extend(found)
        elif ft == "csv":
            found = search_username_in_csv(str(file_path), username)
            if found:
                results.extend(found)
        elif ft == "json":
            found = search_username_in_json(str(file_path), username)
            if found:
                results.extend(found)

    store.bump_key_calls(key)

    if not results:
        return {
            "status": False,
            "message": "No data found",
            "section": short_name,
            "owner": "@findingankush",
            "provider": "nexus-panel",
            "count": 0,
            "results": [],
            "username": username,
        }
    return {
        "status": True,
        "section": short_name,
        "owner": "@findingankush",
        "provider": "nexus-panel",
        "count": len(results),
        "results": results,
        "username": username,
    }


@app.get("/api/{short_name}/list")
async def api_list_databases(short_name: str, key: str = None):
    if not key:
        raise HTTPException(401, detail="key parameter required")
    key_obj = store.get_key(key)
    if not key_obj or not key_obj.get("is_active", True):
        raise HTTPException(401, detail="Invalid or expired key")
    if store.parse_iso(key_obj.get("expires_at")) < datetime.utcnow():
        raise HTTPException(401, detail="Invalid or expired key")
    if not store.get_section(short_name.lower()):
        raise HTTPException(404, detail="Section not found")
    sec_bind = key_obj.get("section_short")
    if sec_bind and sec_bind != short_name.lower():
        raise HTTPException(403, detail="This key is not allowed for this section")
    databases = store.list_databases(short_name.lower())
    return {
        "section": short_name,
        "owner": "@findingankush",
        "provider": "nexus-panel",
        "databases": [
            {"name": d.get("name"), "filename": d.get("filename"), "file_type": d.get("file_type"), "size_mb": d.get("size_mb")}
            for d in databases if d.get("is_active", True)
        ],
    }

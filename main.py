from fastapi import FastAPI, Request, Form, UploadFile, File, Depends, HTTPException
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from sqlalchemy import create_engine, Column, Integer, String, Boolean, DateTime, ForeignKey
from sqlalchemy.orm import declarative_base, sessionmaker, relationship
from datetime import datetime, timedelta
from passlib.context import CryptContext
from jose import jwt
import shutil
import uuid
from pathlib import Path

# ---------------- Config ----------------
SECRET_KEY = "nexus-panel-secret-change-later-2026"
ALGORITHM = "HS256"
ACCESS_TOKEN_EXPIRE_DAYS = 7

OWNER_USERNAME = "findingankush"
OWNER_PASSWORD = "nexushere"

BASE_DIR = Path(__file__).parent
DATABASES_DIR = BASE_DIR / "databases"
UPLOADS_DIR = BASE_DIR / "uploads"
DATABASES_DIR.mkdir(exist_ok=True)
UPLOADS_DIR.mkdir(exist_ok=True)

# ---------------- DB Setup ----------------
engine = create_engine("sqlite:///panel.db", connect_args={"check_same_thread": False})
SessionLocal = sessionmaker(bind=engine)
Base = declarative_base()

pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")

# ---------------- Models ----------------
class User(Base):
    __tablename__ = "users"
    id = Column(Integer, primary_key=True)
    username = Column(String, unique=True, index=True)
    password_hash = Column(String)
    is_owner = Column(Boolean, default=False)
    is_admin = Column(Boolean, default=False)
    is_approved = Column(Boolean, default=False)
    created_at = Column(DateTime, default=datetime.utcnow)

class Section(Base):
    __tablename__ = "sections"
    id = Column(Integer, primary_key=True)
    name = Column(String)
    short_name = Column(String, unique=True)
    created_at = Column(DateTime, default=datetime.utcnow)
    databases = relationship("Database", back_populates="section")

class Database(Base):
    __tablename__ = "databases"
    id = Column(Integer, primary_key=True)
    section_id = Column(Integer, ForeignKey("sections.id"))
    name = Column(String)
    filename = Column(String)
    file_type = Column(String)
    size_mb = Column(String)
    is_active = Column(Boolean, default=True)
    uploaded_at = Column(DateTime, default=datetime.utcnow)
    section = relationship("Section", back_populates="databases")

class APIKey(Base):
    __tablename__ = "api_keys"
    id = Column(Integer, primary_key=True)
    key = Column(String, unique=True, index=True)
    name = Column(String)
    section_short = Column(String, nullable=True)  # None = all sections, else specific short_name
    days_valid = Column(Integer)
    expires_at = Column(DateTime)
    is_active = Column(Boolean, default=True)
    created_at = Column(DateTime, default=datetime.utcnow)
    total_calls = Column(Integer, default=0)

Base.metadata.create_all(bind=engine)

# migrate: add section_short if missing
try:
    from sqlalchemy import text
    with engine.connect() as conn:
        cols = [r[1] for r in conn.execute(text("PRAGMA table_info(api_keys)")).fetchall()]
        if "section_short" not in cols:
            conn.execute(text("ALTER TABLE api_keys ADD COLUMN section_short VARCHAR"))
            conn.commit()
except Exception:
    pass

# ---------------- App ----------------
app = FastAPI(title="Nexus API Panel")
app.mount("/static", StaticFiles(directory="static"), name="static")

from jinja2 import Environment, FileSystemLoader
env = Environment(loader=FileSystemLoader("templates"), auto_reload=True)
templates = Jinja2Templates(directory="templates")
templates.env = env

# ---------------- Helpers ----------------
def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()

def verify_password(plain, hashed):
    return pwd_context.verify(plain, hashed)

def hash_password(password):
    return pwd_context.hash(password)

def create_access_token(data: dict):
    to_encode = data.copy()
    expire = datetime.utcnow() + timedelta(days=ACCESS_TOKEN_EXPIRE_DAYS)
    to_encode.update({"exp": expire})
    return jwt.encode(to_encode, SECRET_KEY, algorithm=ALGORITHM)

def get_current_user(request: Request, db=None):
    if db is None:
        db = next(get_db())
    token = request.cookies.get("access_token")
    if not token:
        return None
    try:
        payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
        username = payload.get("sub")
        if not username:
            return None
        user = db.query(User).filter(User.username == username).first()
        return user
    except Exception:
        return None

def require_admin(request: Request, db=Depends(get_db)):
    user = get_current_user(request, db)
    if not user or (not user.is_owner and not user.is_admin) or not user.is_approved:
        raise HTTPException(status_code=403, detail="Not authorized")
    return user

# ---------------- Seed Owner ----------------
def seed_owner():
    db = SessionLocal()
    owner = db.query(User).filter(User.username == OWNER_USERNAME).first()
    if not owner:
        owner = User(
            username=OWNER_USERNAME,
            password_hash=hash_password(OWNER_PASSWORD),
            is_owner=True,
            is_admin=True,
            is_approved=True
        )
        db.add(owner)
        db.commit()
    db.close()

seed_owner()

def seed_sections():
    """Default lookup services — upload DBs later per section"""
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
    db = SessionLocal()
    try:
        for name, short in defaults:
            exists = db.query(Section).filter(Section.short_name == short).first()
            if not exists:
                db.add(Section(name=name, short_name=short))
                (DATABASES_DIR / short).mkdir(exist_ok=True)
        db.commit()
    finally:
        db.close()

seed_sections()

# ---------------- Routes: Auth ----------------
@app.get("/", response_class=HTMLResponse)
async def home(request: Request):
    db = next(get_db())
    user = get_current_user(request, db)
    if user:
        return RedirectResponse("/dashboard", status_code=302)
    return RedirectResponse("/login", status_code=302)

@app.get("/login", response_class=HTMLResponse)
async def login_page(request: Request):
    return templates.TemplateResponse("login.html", {"request": request})

@app.post("/login")
async def login(request: Request, username: str = Form(...), password: str = Form(...), db=Depends(get_db)):
    user = db.query(User).filter(User.username == username).first()
    if not user or not verify_password(password, user.password_hash):
        return templates.TemplateResponse("login.html", {"request": request, "error": "Invalid credentials"})
    if not user.is_approved:
        return templates.TemplateResponse("login.html", {"request": request, "error": "Account not approved yet"})

    token = create_access_token({"sub": user.username})
    response = RedirectResponse("/dashboard", status_code=302)
    response.set_cookie(key="access_token", value=token, httponly=True, max_age=60*60*24*7)
    return response

@app.get("/logout")
async def logout():
    response = RedirectResponse("/login", status_code=302)
    response.delete_cookie("access_token")
    return response

# ---------------- Routes: Dashboard ----------------
@app.get("/dashboard", response_class=HTMLResponse)
async def dashboard(request: Request, db=Depends(get_db)):
    user = get_current_user(request, db)
    if not user:
        return RedirectResponse("/login", status_code=302)

    now = datetime.utcnow()
    sections = db.query(Section).all()
    keys = db.query(APIKey).all()
    total_keys = len(keys)
    active_keys = len([k for k in keys if k.is_active and k.expires_at > now])
    expired_keys = len([k for k in keys if k.expires_at <= now])
    suspended_keys = len([k for k in keys if not k.is_active])
    expiring_soon = [k for k in keys if k.is_active and now < k.expires_at <= now + timedelta(days=3)]
    total_dbs = db.query(Database).count()
    total_calls = sum(k.total_calls for k in keys)
    pending_users = db.query(User).filter(User.is_approved == False).count()
    # rough "today" = keys that have calls (we don't log per-day yet; show active traffic proxy)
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
        "total_dbs": total_dbs,
        "total_calls": total_calls,
        "today_calls": today_calls,
        "pending_users": pending_users,
        "uptime": "99.9%",
    })


@app.get("/users", response_class=HTMLResponse)
async def users_page(request: Request, db=Depends(get_db)):
    user = get_current_user(request, db)
    if not user:
        return RedirectResponse("/login", status_code=302)
    if not user.is_owner:
        raise HTTPException(403, "Owner only")
    all_users = db.query(User).order_by(User.created_at.desc()).all()
    pending = [u for u in all_users if not u.is_approved]
    approved = [u for u in all_users if u.is_approved]
    return templates.TemplateResponse("users.html", {
        "request": request,
        "user": user,
        "pending": pending,
        "approved": approved,
    })


@app.post("/users/{uid}/approve")
async def approve_user(uid: int, request: Request, db=Depends(get_db)):
    user = get_current_user(request, db)
    if not user or not user.is_owner:
        raise HTTPException(403, "Owner only")
    target = db.query(User).filter(User.id == uid).first()
    if target:
        target.is_approved = True
        target.is_admin = True
        db.commit()
    return RedirectResponse("/users", status_code=302)


@app.post("/users/{uid}/reject")
async def reject_user(uid: int, request: Request, db=Depends(get_db)):
    user = get_current_user(request, db)
    if not user or not user.is_owner:
        raise HTTPException(403, "Owner only")
    target = db.query(User).filter(User.id == uid).first()
    if target and not target.is_owner:
        db.delete(target)
        db.commit()
    return RedirectResponse("/users", status_code=302)


@app.get("/analytics", response_class=HTMLResponse)
async def analytics_page(request: Request, db=Depends(get_db)):
    user = get_current_user(request, db)
    if not user:
        return RedirectResponse("/login", status_code=302)
    keys = db.query(APIKey).order_by(APIKey.total_calls.desc()).all()
    sections = db.query(Section).all()
    total_calls = sum(k.total_calls for k in keys)
    top_keys = keys[:10]
    return templates.TemplateResponse("analytics.html", {
        "request": request,
        "user": user,
        "keys": top_keys,
        "sections": sections,
        "total_calls": total_calls,
        "active_keys": len([k for k in keys if k.is_active and k.expires_at > datetime.utcnow()]),
    })


@app.get("/register", response_class=HTMLResponse)
async def register_page(request: Request):
    return templates.TemplateResponse("register.html", {"request": request})


@app.post("/register")
async def register(request: Request, username: str = Form(...), password: str = Form(...), db=Depends(get_db)):
    username = username.strip().lower()
    if db.query(User).filter(User.username == username).first():
        return templates.TemplateResponse("register.html", {"request": request, "error": "Username taken"})
    u = User(
        username=username,
        password_hash=hash_password(password),
        is_owner=False,
        is_admin=False,
        is_approved=False,
    )
    db.add(u)
    db.commit()
    return templates.TemplateResponse("register.html", {
        "request": request,
        "success": "Registered. Wait for owner approval.",
    })

# ---------------- Routes: Sections ----------------
@app.post("/sections/create")
async def create_section(
    request: Request,
    name: str = Form(...),
    short_name: str = Form(...),
    db=Depends(get_db)
):
    user = get_current_user(request, db)
    if not user or not user.is_approved:
        return RedirectResponse("/login", status_code=302)

    short_name = short_name.lower().strip().replace(" ", "")
    exists = db.query(Section).filter(Section.short_name == short_name).first()
    if exists:
        return RedirectResponse("/dashboard?error=exists", status_code=302)

    section = Section(name=name.strip(), short_name=short_name)
    db.add(section)
    db.commit()

    (DATABASES_DIR / short_name).mkdir(exist_ok=True)
    return RedirectResponse("/dashboard", status_code=302)

@app.get("/section/{short_name}", response_class=HTMLResponse)
async def section_page(short_name: str, request: Request, db=Depends(get_db)):
    user = get_current_user(request, db)
    if not user:
        return RedirectResponse("/login", status_code=302)

    section = db.query(Section).filter(Section.short_name == short_name).first()
    if not section:
        raise HTTPException(404, "Section not found")

    databases = db.query(Database).filter(Database.section_id == section.id).all()

    return templates.TemplateResponse("section.html", {
        "request": request,
        "user": user,
        "section": section,
        "databases": databases,
    })

# ---------------- Routes: Upload Database ----------------
@app.post("/section/{short_name}/upload")
async def upload_database(
    short_name: str,
    request: Request,
    file: UploadFile = File(...),
    db=Depends(get_db)
):
    user = get_current_user(request, db)
    if not user or not user.is_approved:
        return RedirectResponse("/login", status_code=302)

    section = db.query(Section).filter(Section.short_name == short_name).first()
    if not section:
        raise HTTPException(404, "Section not found")

    filename = file.filename
    ext = filename.split(".")[-1].lower()
    if ext not in ["db", "sqlite", "sqlite3", "csv", "json", "xlsx"]:
        raise HTTPException(400, "Unsupported file type. Use: db, sqlite, csv, json, xlsx")

    file_type_map = {
        "db": "sqlite", "sqlite": "sqlite", "sqlite3": "sqlite",
        "csv": "csv", "json": "json", "xlsx": "xlsx"
    }
    file_type = file_type_map.get(ext, "unknown")

    save_dir = DATABASES_DIR / short_name
    save_dir.mkdir(exist_ok=True)
    save_path = save_dir / filename

    with open(save_path, "wb") as buffer:
        shutil.copyfileobj(file.file, buffer)

    size_mb = round(save_path.stat().st_size / (1024 * 1024), 2)

    db_entry = Database(
        section_id=section.id,
        name=filename.rsplit(".", 1)[0],
        filename=filename,
        file_type=file_type,
        size_mb=str(size_mb),
        is_active=True
    )
    db.add(db_entry)
    db.commit()

    return RedirectResponse(f"/section/{short_name}", status_code=302)

# ---------------- Routes: API Keys ----------------
@app.get("/keys", response_class=HTMLResponse)
async def keys_page(request: Request, db=Depends(get_db)):
    user = get_current_user(request, db)
    if not user:
        return RedirectResponse("/login", status_code=302)

    keys = db.query(APIKey).order_by(APIKey.created_at.desc()).all()
    sections = db.query(Section).all()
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
    db=Depends(get_db)
):
    user = get_current_user(request, db)
    if not user or not user.is_approved:
        return RedirectResponse("/login", status_code=302)

    key_value = custom_key.strip()
    if not key_value:
        return RedirectResponse("/keys?error=empty", status_code=302)

    exists = db.query(APIKey).filter(APIKey.key == key_value).first()
    if exists:
        return RedirectResponse("/keys?error=exists", status_code=302)

    sec = section_short.strip().lower()
    if sec == "all" or sec == "":
        sec = None
    else:
        # validate section exists
        section = db.query(Section).filter(Section.short_name == sec).first()
        if not section:
            return RedirectResponse("/keys?error=section", status_code=302)

    expires = datetime.utcnow() + timedelta(days=days)

    new_key = APIKey(
        key=key_value,
        name=name.strip(),
        section_short=sec,
        days_valid=days,
        expires_at=expires,
        is_active=True
    )
    db.add(new_key)
    db.commit()

    return RedirectResponse("/keys", status_code=302)

@app.post("/keys/{key_id}/toggle")
async def toggle_key(key_id: int, request: Request, db=Depends(get_db)):
    user = get_current_user(request, db)
    if not user or not user.is_approved:
        return RedirectResponse("/login", status_code=302)

    key = db.query(APIKey).filter(APIKey.id == key_id).first()
    if key:
        key.is_active = not key.is_active
        db.commit()
    return RedirectResponse("/keys", status_code=302)

# ---------------- Public API (ftosint style) ----------------
# Example: /api/insta?key=demo081&username=cristiano

import sqlite3
import json

def search_username_in_sqlite(db_path: str, username: str):
    """Find username — return FULL rows (all columns) from every matching table"""
    try:
        conn = sqlite3.connect(db_path)
        conn.row_factory = sqlite3.Row
        cur = conn.cursor()

        cur.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%';")
        tables = [r[0] for r in cur.fetchall()]

        # common identity columns first, then any column that looks useful
        preferred = [
            "username", "user", "user_name", "handle", "ig_username", "insta",
            "name", "fullname", "full_name", "phone", "mobile", "email",
            "uid", "userid", "user_id", "id"
        ]

        all_results = []
        seen = set()

        for table in tables:
            try:
                cur.execute(f"PRAGMA table_info([{table}])")
                col_info = cur.fetchall()
                cols = [r[1] for r in col_info]
                cols_lower = [c.lower() for c in cols]
            except Exception:
                continue

            # columns to try: preferred that exist, else all text-ish columns
            try_cols = [c for c in cols if c.lower() in preferred]
            if not try_cols:
                try_cols = cols  # fall back to every column

            for col in try_cols:
                try:
                    # exact match first
                    cur.execute(
                        f"SELECT * FROM [{table}] WHERE LOWER(CAST([{col}] AS TEXT)) = LOWER(?) LIMIT 50",
                        (username,)
                    )
                    rows = cur.fetchall()
                    for row in rows:
                        d = dict(row)
                        # dedupe by frozen items
                        key = tuple(sorted((k, str(v)) for k, v in d.items()))
                        if key not in seen:
                            seen.add(key)
                            d["_table"] = table
                            d["_matched_on"] = col
                            all_results.append(d)
                except Exception:
                    continue

        conn.close()
        return all_results if all_results else None
    except Exception:
        return None



def search_username_in_csv(file_path: str, username: str):
    """Full rows from CSV where any cell matches username"""
    try:
        import csv
        results = []
        with open(file_path, "r", encoding="utf-8", errors="ignore") as f:
            reader = csv.DictReader(f)
            for row in reader:
                for v in row.values():
                    if v and str(v).strip().lower() == username.lower():
                        results.append(dict(row))
                        break
                if len(results) >= 50:
                    break
        return results if results else None
    except Exception:
        return None


def search_username_in_json(file_path: str, username: str):
    """Full objects from JSON list/dict where any value matches username"""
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
        return results if results else None
    except Exception:
        return None


@app.get("/api/{short_name}")
async def public_api(
    short_name: str,
    key: str = None,
    username: str = None,
    q: str = None,
    num: str = None,
    query: str = None,
    db=Depends(get_db),
):
    """
    Public API
    /api/insta?key=KEY&username=cristiano
    /api/num?key=KEY&num=9876543210
    /api/aadhaar?key=KEY&q=XXXX
    """
    # accept username / q / num / query — first non-empty wins
    username = username or q or num or query
    if not key:
        raise HTTPException(401, detail="key parameter required")
    if not username:
        raise HTTPException(400, detail="username (or q/num/query) parameter required")

    # validate key
    key_obj = db.query(APIKey).filter(APIKey.key == key, APIKey.is_active == True).first()
    if not key_obj:
        raise HTTPException(401, detail="Invalid key")
    if key_obj.expires_at < datetime.utcnow():
        raise HTTPException(401, detail="Key expired")

    # find section
    section = db.query(Section).filter(Section.short_name == short_name.lower()).first()
    if not section:
        raise HTTPException(404, detail="Section not found")

    # key must be for this section (or all)
    if key_obj.section_short and key_obj.section_short != short_name.lower():
        raise HTTPException(403, detail="This key is not allowed for this section")

    # get active databases of this section
    databases = db.query(Database).filter(
        Database.section_id == section.id,
        Database.is_active == True
    ).all()

    if not databases:
        raise HTTPException(404, detail="No databases in this section")

    results = []
    for dbase in databases:
        file_path = DATABASES_DIR / short_name / dbase.filename

        if not file_path.exists():
            continue

        if dbase.file_type == "sqlite":
            found = search_username_in_sqlite(str(file_path), username)
            if found:
                results.extend(found)
        elif dbase.file_type == "csv":
            found = search_username_in_csv(str(file_path), username)
            if found:
                results.extend(found)
        elif dbase.file_type == "json":
            found = search_username_in_json(str(file_path), username)
            if found:
                results.extend(found)

    # update call count
    key_obj.total_calls += 1
    db.commit()

    if not results:
        return {
            "status": False,
            "message": "No data found",
            "section": short_name,
            "owner": "@findingankush",
            "provider": "nexus-panel",
            "count": 0,
            "results": [],
            "username": username
        }

    return {
        "status": True,
        "section": short_name,
        "owner": "@findingankush",
        "provider": "nexus-panel",
        "count": len(results),
        "results": results,
        "username": username
    }


@app.get("/api/{short_name}/list")
async def api_list_databases(short_name: str, key: str = None, db=Depends(get_db)):
    if not key:
        raise HTTPException(401, detail="key parameter required")

    key_obj = db.query(APIKey).filter(APIKey.key == key, APIKey.is_active == True).first()
    if not key_obj or key_obj.expires_at < datetime.utcnow():
        raise HTTPException(401, detail="Invalid or expired key")

    section = db.query(Section).filter(Section.short_name == short_name.lower()).first()
    if not section:
        raise HTTPException(404, detail="Section not found")

    if key_obj.section_short and key_obj.section_short != short_name.lower():
        raise HTTPException(403, detail="This key is not allowed for this section")

    databases = db.query(Database).filter(
        Database.section_id == section.id,
        Database.is_active == True
    ).all()

    key_obj.total_calls += 1
    db.commit()

    return {
        "section": short_name,
        "databases": [
            {
                "name": d.name,
                "file_type": d.file_type,
                "size_mb": d.size_mb
            } for d in databases
        ]
    }


# ---------------- Run ----------------
if __name__ == "__main__":
    import uvicorn
    uvicorn.run("main:app", host="0.0.0.0", port=8000, reload=True)

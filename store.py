"""
Firebase Realtime Database store for Nexus Panel metadata.
Large DB files still live under ./databases/ — only registry + users + keys here.
"""
import os
import json
import time
import uuid
from datetime import datetime, timedelta
from pathlib import Path

import firebase_admin
from firebase_admin import credentials, db as rtdb

_initialized = False


def init_firebase():
    global _initialized
    if _initialized:
        return
    database_url = os.environ.get("FIREBASE_DATABASE_URL", "").strip()
    if not database_url:
        raise RuntimeError("Set FIREBASE_DATABASE_URL (e.g. https://YOUR_PROJECT-default-rtdb.firebaseio.com)")

    cred_json = os.environ.get("FIREBASE_CREDENTIALS_JSON", "").strip()
    cred_path = os.environ.get("FIREBASE_CREDENTIALS_PATH", "").strip()

    if cred_json:
        # clean common paste issues from Render env
        raw = cred_json.strip()
        # strip accidental markdown fences
        if raw.startswith("```"):
            raw = raw.strip("`")
            if raw.lower().startswith("json"):
                raw = raw[4:].lstrip()
        # if user pasted twice / extra text after }, keep first object only
        try:
            info = json.loads(raw)
        except json.JSONDecodeError:
            end = raw.find("}")
            # find matching last brace of first object
            depth = 0
            end = -1
            for i, ch in enumerate(raw):
                if ch == "{":
                    depth += 1
                elif ch == "}":
                    depth -= 1
                    if depth == 0:
                        end = i
                        break
            if end == -1:
                raise
            info = json.loads(raw[: end + 1])
        cred = credentials.Certificate(info)
    elif cred_path and Path(cred_path).exists():
        cred = credentials.Certificate(cred_path)
    elif Path("firebase-service-account.json").exists():
        cred = credentials.Certificate("firebase-service-account.json")
    else:
        raise RuntimeError(
            "Set FIREBASE_CREDENTIALS_JSON or FIREBASE_CREDENTIALS_PATH "
            "or place firebase-service-account.json in app root"
        )

    if not firebase_admin._apps:
        firebase_admin.initialize_app(cred, {"databaseURL": database_url})
    _initialized = True


def _ref(path: str):
    init_firebase()
    return rtdb.reference(path)


def _now():
    return datetime.utcnow().isoformat() + "Z"


# ---------- Users ----------
def get_user(username: str):
    data = _ref(f"users/{username}").get()
    if not data:
        return None
    data["username"] = username
    return data


def list_users():
    data = _ref("users").get() or {}
    out = []
    for username, u in data.items():
        u = dict(u)
        u["username"] = username
        out.append(u)
    out.sort(key=lambda x: x.get("created_at") or "", reverse=True)
    return out


def save_user(username: str, password_hash: str, is_owner=False, is_admin=False, is_approved=False):
    payload = {
        "password_hash": password_hash,
        "is_owner": is_owner,
        "is_admin": is_admin,
        "is_approved": is_approved,
        "created_at": _now(),
    }
    _ref(f"users/{username}").set(payload)
    payload["username"] = username
    return payload


def update_user(username: str, **fields):
    if not fields:
        return
    _ref(f"users/{username}").update(fields)


def delete_user(username: str):
    _ref(f"users/{username}").delete()


# ---------- Sections ----------
def get_section(short_name: str):
    data = _ref(f"sections/{short_name}").get()
    if not data:
        return None
    data["short_name"] = short_name
    return data


def list_sections():
    data = _ref("sections").get() or {}
    out = []
    for short, s in data.items():
        s = dict(s)
        s["short_name"] = short
        out.append(s)
    out.sort(key=lambda x: x.get("name") or x.get("short_name") or "")
    return out


def save_section(name: str, short_name: str):
    payload = {"name": name, "created_at": _now()}
    _ref(f"sections/{short_name}").set(payload)
    payload["short_name"] = short_name
    return payload


# ---------- Databases (registry only) ----------
def list_databases(section_short: str = None):
    data = _ref("databases").get() or {}
    out = []
    for did, d in data.items():
        d = dict(d)
        d["id"] = did
        if section_short and d.get("section_short") != section_short:
            continue
        out.append(d)
    return out


def save_database(section_short: str, name: str, filename: str, file_type: str, size_mb: str):
    did = str(uuid.uuid4())[:12]
    payload = {
        "section_short": section_short,
        "name": name,
        "filename": filename,
        "file_type": file_type,
        "size_mb": size_mb,
        "is_active": True,
        "uploaded_at": _now(),
    }
    _ref(f"databases/{did}").set(payload)
    payload["id"] = did
    return payload


# ---------- API Keys ----------
def get_key(key: str):
    data = _ref(f"api_keys/{key}").get()
    if not data:
        return None
    data["key"] = key
    return data


def list_keys():
    data = _ref("api_keys").get() or {}
    out = []
    for key, k in data.items():
        k = dict(k)
        k["key"] = key
        out.append(k)
    out.sort(key=lambda x: x.get("created_at") or "", reverse=True)
    return out


def save_key(key: str, name: str, section_short, days_valid: int, expires_at: str):
    payload = {
        "name": name,
        "section_short": section_short,
        "days_valid": days_valid,
        "expires_at": expires_at,
        "is_active": True,
        "created_at": _now(),
        "total_calls": 0,
    }
    _ref(f"api_keys/{key}").set(payload)
    payload["key"] = key
    return payload


def update_key(key: str, **fields):
    if not fields:
        return
    _ref(f"api_keys/{key}").update(fields)


def bump_key_calls(key: str):
    ref = _ref(f"api_keys/{key}/total_calls")
    current = ref.get() or 0
    try:
        current = int(current)
    except Exception:
        current = 0
    ref.set(current + 1)


def parse_iso(s):
    if not s:
        return datetime.utcnow()
    s = s.replace("Z", "")
    try:
        return datetime.fromisoformat(s)
    except Exception:
        return datetime.utcnow()

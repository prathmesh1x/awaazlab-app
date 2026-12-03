"""
SolvyaOne Backend Routes (FastAPI + Supabase + Groq/Gemini/Cloudflare Auto-Fallback)
Mounted on main.py so solvyaone.awaazlabs.in shares the AwaazLab server & database.
"""
import hashlib
import hmac
import json
import os
import secrets
import time
from typing import Any, Dict, List, Optional

import httpx
from fastapi import APIRouter, Header, HTTPException, Request
from pydantic import BaseModel

solvya_router = APIRouter(prefix="/api/solvya", tags=["solvyaone"])

SUPABASE_URL = "".join(os.getenv("SUPABASE_URL", "").split()).rstrip("/")
SUPABASE_ANON_KEY = "".join(os.getenv("SUPABASE_ANON_KEY", "").split())
SUPABASE_SERVICE_ROLE_KEY = "".join(os.getenv("SUPABASE_SERVICE_ROLE_KEY", "").split())

GEMINI_API_KEY = "".join(os.getenv("GEMINI_API_KEY", "").split())
GROQ_API_KEY = "".join(os.getenv("GROQ_API_KEY", "").split())
CF_ACCOUNT_ID = "".join(os.getenv("CF_ACCOUNT_ID", "").split())
CF_API_TOKEN = "".join(os.getenv("CF_API_TOKEN", "").split())

SOLVYA_ADMIN_EMAIL = (os.getenv("SOLVYA_ADMIN_EMAIL") or os.getenv("ADMIN_EMAIL", "admin@solvyaone.demo")).split(",")[0].strip().lower()
SOLVYA_ADMIN_PASS = (os.getenv("SOLVYA_ADMIN_PASS") or "demo1234").strip()
SOLVYA_SECRET = (os.getenv("SUPABASE_SERVICE_ROLE_KEY") or "solvya-local-secret-key").encode("utf-8")


TEMP_MAIL_DOMAINS = {
    "mailinator.com", "tempmail.com", "temp-mail.org", "guerrillamail.com", "10minutemail.com",
    "yopmail.com", "trashmail.com", "sharklasers.com", "getnada.com", "dispostable.com",
    "maildrop.cc", "mintemail.com", "mohmal.com", "fakeinbox.com", "throwawaymail.com"
}

def _client_ip(request: Request) -> str:
    fwd = request.headers.get("x-forwarded-for") or ""
    if fwd:
        return fwd.split(",")[0].strip()
    return (request.client.host if request.client else "") or "unknown"

def _is_temp_email(email: str) -> bool:
    if "@" not in email:
        return False
    dom = email.split("@", 1)[1].strip().lower()
    return dom in TEMP_MAIL_DOMAINS or any(dom.endswith("." + d) for d in TEMP_MAIL_DOMAINS)

async def _verify_active_token(token: Optional[str]) -> Dict[str, Any]:
    if not _check_admin_token(token):
        raise HTTPException(401, "Admin authorization required.")
    ident = token.split(":", 1)[0]
    if ident.startswith("team_qr:"):
        qr_tok = ident.split(":", 1)[1]
        st = await _load_state()
        active = any((m.get("qr_tok") or "") == qr_tok for m in (st.get("team") or []))
        if not active:
            raise HTTPException(401, detail={"code": "TEAM_QR_REVOKED", "msg": "QR revoked. Logged out."})
    return {"ident": ident}

STU_BASE = 20000
LOCK_MS = 3 * 3600 * 1000

# In-memory fallback when Supabase tables aren't created yet
_MEM_STATE: Dict[str, Any] = {
    "island_pos": {"x": 0, "y": 0, "s": 1},
    "banner": {"on": True, "text": "Never share your OTP, PIN or password with anyone."},
    "chips": ["UPI payment failed", "Aadhaar mobile link", "IRCTC refund", "Fraud call"],
    "set": {
        "name": "SolvyaOne",
        "tag": "Har Digital Problem Ka Simple Solution",
        "email": "prathmeshchindhe2008@gmail.com",
        "maint": False,
        "maintMsg": "We are improving SolvyaOne. Please visit again soon.",
        "ads": True,
        "ai": True,
        "voice": True,
        "upload": True,
        "share": True,
        "payments": False,
        "langs": {"hi": True, "en": True, "mr": True},
    },
    "P": [],
    "plans": [
        {"id": 1, "name": "Free", "price": 0, "limit": 10, "on": True, "hl": False, "feat": ["10 questions per day", "Ads shown", "All languages"]},
        {"id": 2, "name": "Pro", "price": 99, "limit": 100, "on": False, "hl": True, "feat": ["100 questions per day", "No ads", "Priority answers"]},
        {"id": 3, "name": "Max", "price": 299, "limit": 0, "on": False, "hl": False, "feat": ["Unlimited questions", "No ads", "Priority support"]},
    ],
    "coupons": [{"code": "WELCOME20", "pct": 20, "on": True}],
    "team": [{"n": "Prathmesh Chindhe", "e": "prathmeshchindhe2008@gmail.com", "r": "Owner"}],
    "act": ["SolvyaOne live backend ready"],
}
_MEM_USERS: Dict[str, Dict[str, Any]] = {}


def _sb_headers() -> Dict[str, str]:
    return {
        "apikey": SUPABASE_SERVICE_ROLE_KEY,
        "Authorization": f"Bearer {SUPABASE_SERVICE_ROLE_KEY}",
        "Content-Type": "application/json",
        "Prefer": "return=representation",
    }


def _hash_pw(pw: str, salt: Optional[str] = None) -> str:
    s = salt or secrets.token_hex(8)
    dk = hashlib.pbkdf2_hmac("sha256", pw.encode("utf-8"), s.encode("utf-8"), 60000).hex()
    return f"{s}${dk}"


def _verify_pw(pw: str, stored: str) -> bool:
    if "$" not in stored:
        return False
    s, _ = stored.split("$", 1)
    return hmac.compare_digest(_hash_pw(pw, s), stored)


def _sign_admin(email: str) -> str:
    exp = int(time.time()) + 7 * 86400
    msg = f"{email}:{exp}".encode("utf-8")
    sig = hmac.new(SOLVYA_SECRET, msg, hashlib.sha256).hexdigest()
    return f"{email}:{exp}:{sig}"


def _check_admin_token(token: Optional[str]) -> bool:
    if not token:
        return False
    parts = token.split(":")
    if len(parts) != 3:
        return False
    email, exp_s, sig = parts
    try:
        if int(exp_s) < int(time.time()):
            return False
    except ValueError:
        return False
    expected = hmac.new(SOLVYA_SECRET, f"{email}:{exp_s}".encode("utf-8"), hashlib.sha256).hexdigest()
    return hmac.compare_digest(sig, expected)


async def _load_state() -> Dict[str, Any]:
    if not SUPABASE_URL or not SUPABASE_SERVICE_ROLE_KEY:
        return _MEM_STATE
    try:
        async with httpx.AsyncClient(timeout=8.0) as client:
            r = await client.get(
                f"{SUPABASE_URL}/rest/v1/site_settings?id=eq.2&select=data",
                headers=_sb_headers(),
            )
            if r.status_code == 200 and r.json():
                data = r.json()[0].get("data") or {}
                merged = dict(_MEM_STATE)
                merged.update(data)
                return merged
    except Exception:
        pass
    return _MEM_STATE


async def _save_state(new_state: Dict[str, Any]) -> Dict[str, Any]:
    _MEM_STATE.update(new_state)
    if not SUPABASE_URL or not SUPABASE_SERVICE_ROLE_KEY:
        return _MEM_STATE
    try:
        async with httpx.AsyncClient(timeout=8.0) as client:
            r = await client.get(
                f"{SUPABASE_URL}/rest/v1/site_settings?id=eq.2&select=id",
                headers=_sb_headers(),
            )
            if r.status_code == 200 and r.json():
                await client.patch(
                    f"{SUPABASE_URL}/rest/v1/site_settings?id=eq.2",
                    headers=_sb_headers(),
                    json={"data": _MEM_STATE},
                )
            else:
                await client.post(
                    f"{SUPABASE_URL}/rest/v1/site_settings",
                    headers=_sb_headers(),
                    json={"id": 2, "data": _MEM_STATE},
                )
    except Exception:
        pass
    return _MEM_STATE


async def _get_user(username: str) -> Optional[Dict[str, Any]]:
    un = username.strip().lower()
    if not un:
        return None
    if SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY:
        try:
            async with httpx.AsyncClient(timeout=8.0) as client:
                r = await client.get(
                    f"{SUPABASE_URL}/rest/v1/solvya_users?username=eq.{un}&select=*",
                    headers=_sb_headers(),
                )
                if r.status_code == 200 and r.json():
                    return r.json()[0]
        except Exception:
            pass
    return _MEM_USERS.get(un)


async def _upsert_user(user: Dict[str, Any]) -> Dict[str, Any]:
    un = user["username"].strip().lower()
    _MEM_USERS[un] = user
    if SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY:
        try:
            async with httpx.AsyncClient(timeout=8.0) as client:
                headers = _sb_headers()
                headers["Prefer"] = "resolution=merge-duplicates,return=representation"
                r = await client.post(
                    f"{SUPABASE_URL}/rest/v1/solvya_users",
                    headers=headers,
                    json=user,
                )
                if r.status_code in (200, 201) and r.json():
                    return r.json()[0]
        except Exception:
            pass
    return user


def _public_user(u: Dict[str, Any]) -> Dict[str, Any]:
    now_ms = int(time.time() * 1000)
    lock_until = int(u.get("lock_until") or 0)
    credits = int(u.get("credits") if u.get("credits") is not None else STU_BASE)
    max_credits = int(u.get("max_credits") or STU_BASE)
    if lock_until and now_ms >= lock_until:
        lock_until = 0
        credits = STU_BASE
        max_credits = STU_BASE
    return {
        "username": u["username"],
        "credits": credits,
        "max_credits": max_credits,
        "lock_until": lock_until,
        "refs": u.get("refs") or [],
    }


async def _call_ai(question: str, history: List[Dict[str, str]], mode: str, lang: str, tier: str) -> Dict[str, str]:
    lang_map = {
        "hi": "Hindi (Devanagari or natural Hinglish)",
        "en": "English",
        "mr": "Marathi",
    }
    lang_label = lang_map.get(lang, lang or "Hindi/English")
    if mode == "study":
        sys_prompt = (
            f"You are SolvyaOne Study Assistant for Engineering, Medical, and College students. "
            f"Reply in {lang_label}. Give a clear, direct, easy-to-understand answer to the user's exact question. "
            f"Use short paragraphs and simple bullet points or numbered steps. "
            f"NEVER use HTML tags like <br> and NEVER output wide Markdown tables with | pipes. "
            f"Keep it concise, accurate, and exam-friendly. Remember prior turns for follow-up questions."
        )
    else:
        sys_prompt = (
            f"You are SolvyaOne (Managed by AwaazLabs), an Indian digital & everyday helper. "
            f"Reply clearly in {lang_label} with short, easy-to-follow numbered steps. "
            f"Answer the exact question directly without clutter. NEVER use HTML tags like <br> or wide | pipe tables. "
            f"Never ask for OTP, PIN, passwords, or Aadhaar numbers. Remember prior turns for follow-up questions."
        )

    clean_hist: List[Dict[str, str]] = []
    for m in (history or [])[-10:]:
        role = "assistant" if m.get("role") == "assistant" else "user"
        content = str(m.get("content") or "").strip()
        if content:
            clean_hist.append({"role": role, "content": content[:2500]})

    max_tok = 950 if tier == "Pro" else (1200 if tier == "Max" else 650)
    errors: List[str] = []

    # 1. Groq (Fastest, tries multiple models)
    if GROQ_API_KEY:
        groq_models = (
            ("llama-3.1-8b-instant", "llama-3.3-70b-versatile", "openai/gpt-oss-120b", "qwen/qwen3-32b")
            if tier == "Lite"
            else ("llama-3.3-70b-versatile", "openai/gpt-oss-120b", "qwen/qwen3-32b", "llama-3.1-8b-instant")
        )
        msgs = [{"role": "system", "content": sys_prompt}] + clean_hist + [{"role": "user", "content": question}]
        async with httpx.AsyncClient(timeout=18.0) as client:
            for gm in groq_models:
                try:
                    r = await client.post(
                        "https://api.groq.com/openai/v1/chat/completions",
                        headers={"Authorization": f"Bearer {GROQ_API_KEY}", "Content-Type": "application/json"},
                        json={"model": gm, "messages": msgs, "temperature": 0.55, "max_tokens": max_tok},
                    )
                    if r.status_code < 400:
                        txt = ((r.json().get("choices") or [{}])[0].get("message") or {}).get("content", "").strip()
                        if txt:
                            return {"reply": txt, "model": "Groq Fast"}
                    else:
                        errors.append(f"groq:{gm}:{r.status_code}")
                except Exception as ex:
                    errors.append(f"groq:{gm}:{ex}")

    # 2. Gemini (Tries all active Flash models)
    if GEMINI_API_KEY:
        contents = [
            {"role": ("model" if m["role"] == "assistant" else "user"), "parts": [{"text": m["content"]}]}
            for m in clean_hist
        ]
        contents.append({"role": "user", "parts": [{"text": question}]})
        async with httpx.AsyncClient(timeout=20.0) as client:
            for model_id in ("gemini-2.5-flash", "gemini-3.5-flash-lite", "gemini-3.8-flash", "gemini-3.6-flash", "gemini-2.0-flash"):
                try:
                    r = await client.post(
                        f"https://generativelanguage.googleapis.com/v1beta/models/{model_id}:generateContent?key={GEMINI_API_KEY}",
                        headers={"Content-Type": "application/json"},
                        json={
                            "system_instruction": {"parts": [{"text": sys_prompt}]},
                            "contents": contents,
                            "generationConfig": {"maxOutputTokens": max_tok, "temperature": 0.55},
                        },
                    )
                    if r.status_code < 400:
                        cands = r.json().get("candidates") or []
                        if cands and cands[0].get("content", {}).get("parts"):
                            txt = cands[0]["content"]["parts"][0].get("text", "").strip()
                            if txt:
                                return {"reply": txt, "model": "Gemini Flash"}
                    else:
                        errors.append(f"gemini:{model_id}:{r.status_code}")
                except Exception as ex:
                    errors.append(f"gemini:{model_id}:{ex}")

    # 3. Cloudflare Workers AI (Backup)
    if CF_ACCOUNT_ID and CF_API_TOKEN:
        msgs = [{"role": "system", "content": sys_prompt}] + clean_hist + [{"role": "user", "content": question}]
        async with httpx.AsyncClient(timeout=20.0) as client:
            for cm in ("@cf/meta/llama-3.3-70b-instruct-fp8-fast", "@cf/meta/llama-3.1-8b-instruct"):
                try:
                    r = await client.post(
                        f"https://api.cloudflare.com/client/v4/accounts/{CF_ACCOUNT_ID}/ai/run/{cm}",
                        headers={"Authorization": f"Bearer {CF_API_TOKEN}", "Content-Type": "application/json"},
                        json={"messages": msgs, "max_tokens": max_tok},
                    )
                    if r.status_code < 400:
                        txt = ((r.json().get("result") or {}).get("response") or "").strip()
                        if txt:
                            return {"reply": txt, "model": "Cloudflare AI"}
                    else:
                        errors.append(f"cf:{cm}:{r.status_code}")
                except Exception as ex:
                    errors.append(f"cf:{cm}:{ex}")

    if not (GROQ_API_KEY or GEMINI_API_KEY or (CF_ACCOUNT_ID and CF_API_TOKEN)):
        raise HTTPException(503, "Server par GROQ_API_KEY ya GEMINI_API_KEY set nahi hai.")
    raise HTTPException(503, f"AI providers unavailable ({', '.join(errors[:3])})")


class ChatReq(BaseModel):
    question: str
    history: List[Dict[str, str]] = []
    mode: str = "setu"
    lang: str = "hi"
    tier: str = "Lite"
    username: Optional[str] = None


class AuthReq(BaseModel):
    username: str
    password: str
    ref_by: Optional[str] = None


class ForgotReq(BaseModel):
    username: str
    new_password: str


class AdminLoginReq(BaseModel):
    email: str
    password: str


@solvya_router.get("/public")
async def get_public():
    st = await _load_state()
    return {
        "island_pos": st.get("island_pos") or {"x": 0, "y": 0, "s": 1},
        "banner": st.get("banner") or {},
        "chips": st.get("chips") or [],
        "set": st.get("set") or {},
        "problems": [p for p in (st.get("P") or []) if p.get("on")],
        "plans": [p for p in (st.get("plans") or []) if p.get("on")],
        "supabaseUrl": SUPABASE_URL,
        "supabaseAnonKey": SUPABASE_ANON_KEY,
    }


@solvya_router.post("/chat")
async def chat_endpoint(req: ChatReq):
    q = (req.question or "").strip()
    if not q:
        raise HTTPException(400, "Question is required.")

    user_info = None
    now_ms = int(time.time() * 1000)

    if req.username:
        u = await _get_user(req.username)
        if u and req.mode == "study":
            pub = _public_user(u)
            if pub["lock_until"] and now_ms < pub["lock_until"]:
                raise HTTPException(429, detail={"code": "STUDY_LOCKED", "lock_until": pub["lock_until"]})
            user_info = pub

    res = await _call_ai(q, req.history, req.mode, req.lang, req.tier)

    if req.username and req.mode == "study":
        u = await _get_user(req.username)
        if u:
            pub = _public_user(u)
            used = len(q) + len(res["reply"])
            new_cred = max(0, pub["credits"] - used)
            lock_until = (now_ms + LOCK_MS) if new_cred <= 0 else 0
            u["credits"] = new_cred
            u["max_credits"] = pub["max_credits"]
            u["lock_until"] = lock_until
            await _upsert_user(u)
            user_info = _public_user(u)

    return {"reply": res["reply"], "model": res["model"], "user": user_info}


@solvya_router.post("/auth/register")
async def auth_register(req: AuthReq, request: Request):
    un = "".join(c for c in req.username.strip().lower() if c.isalnum() or c == "_")
    if len(un) < 3 or len(req.password.strip()) < 4:
        raise HTTPException(400, "Username min 3 chars aur password min 4 chars rakhein.")
    existing = await _get_user(un)
    if existing:
        raise HTTPException(409, "Yeh @username pehle se registered hai. Sign In karein.")

    ip = _client_ip(request)
    if _is_temp_email(req.username):
        raise HTTPException(403, "Temporary / disposable email allowed nahi hai.")
    new_u = {
        "username": un,
        "password_hash": _hash_pw(req.password.strip()),
        "credits": STU_BASE,
        "max_credits": STU_BASE,
        "lock_until": 0,
        "refs": [],
        "referred_by": (req.ref_by or "").strip().lower() or None,
        "signup_ip": ip,
    }
    await _upsert_user(new_u)

    # Credit referrer +20,000 chars and unlock 3-hr lock!
    ref_code = (req.ref_by or "").strip().lower().lstrip("@")
    if ref_code and ref_code != un:
        ref_u = await _get_user(ref_code)
        if ref_u and (ref_u.get("signup_ip") != ip or ip == "unknown"):
            pub = _public_user(ref_u)
            refs = list(pub["refs"])
            refs.insert(0, {"u": un, "t": int(time.time() * 1000)})
            ref_u["refs"] = refs
            ref_u["credits"] = pub["credits"] + STU_BASE
            ref_u["max_credits"] = max(pub["max_credits"], ref_u["credits"])
            ref_u["lock_until"] = 0
            await _upsert_user(ref_u)

    return {"user": _public_user(new_u)}


@solvya_router.post("/auth/login")
async def auth_login(req: AuthReq):
    un = "".join(c for c in req.username.strip().lower() if c.isalnum() or c == "_")
    u = await _get_user(un)
    if not u or not _verify_pw(req.password.strip(), u.get("password_hash") or ""):
        raise HTTPException(401, "Username ya password galat hai.")
    pub = _public_user(u)
    return {"user": pub}


@solvya_router.post("/auth/forgot")
async def auth_forgot(req: ForgotReq):
    un = "".join(c for c in req.username.strip().lower() if c.isalnum() or c == "_")
    if len(req.new_password.strip()) < 4:
        raise HTTPException(400, "Naya password kam se kam 4 characters ka rakhein.")
    u = await _get_user(un)
    if not u:
        raise HTTPException(404, "Yeh @username nahi mila.")
    u["password_hash"] = _hash_pw(req.new_password.strip())
    await _upsert_user(u)
    return {"status": "ok"}


@solvya_router.post("/auth/google")
async def auth_google(request: Request):
    body = await request.json()
    token = (body.get("access_token") or "").strip()
    if not token or not SUPABASE_URL or not SUPABASE_ANON_KEY:
        raise HTTPException(400, "Google auth token missing.")
    async with httpx.AsyncClient(timeout=10.0) as client:
        r = await client.get(
            f"{SUPABASE_URL}/auth/v1/user",
            headers={"apikey": SUPABASE_ANON_KEY, "Authorization": f"Bearer {token}"},
        )
        if r.status_code != 200:
            raise HTTPException(401, "Google session invalid.")
        g_user = r.json()
    raw_g_email = (g_user.get("email") or "").strip().lower()
    if _is_temp_email(raw_g_email):
        raise HTTPException(403, "Temporary / disposable email accounts blocked.")
    email = (raw_g_email or "student").split("@")[0]
    un = "".join(c for c in email.lower() if c.isalnum() or c == "_")[:18] or "student"
    u = await _get_user(un)
    if not u:
        u = {
            "username": un,
            "password_hash": _hash_pw(secrets.token_hex(12)),
            "credits": STU_BASE,
            "max_credits": STU_BASE,
            "lock_until": 0,
            "refs": [],
            "referred_by": (body.get("ref_by") or "").strip().lower() or None,
        }
        await _upsert_user(u)
    return {"user": _public_user(u)}


@solvya_router.get("/user/{username}")
async def get_user_info(username: str):
    u = await _get_user(username)
    if not u:
        raise HTTPException(404, "User not found.")
    return {"user": _public_user(u)}


@solvya_router.post("/admin/login")
async def admin_login(req: AdminLoginReq):
    em = req.email.strip().lower()
    if em != SOLVYA_ADMIN_EMAIL or not hmac.compare_digest(req.password, SOLVYA_ADMIN_PASS):
        raise HTTPException(401, "Admin email ya password galat hai.")
    return {"token": _sign_admin(em), "email": em}


async def _list_all_users() -> List[Dict[str, Any]]:
    users_map: Dict[str, Dict[str, Any]] = {}
    for un, u in _MEM_USERS.items():
        users_map[un] = _public_user(u) | {
            "referred_by": u.get("referred_by"),
            "created_at": u.get("created_at"),
            "blocked": bool(u.get("blocked")),
        }
    if SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY:
        try:
            async with httpx.AsyncClient(timeout=8.0) as client:
                r = await client.get(
                    f"{SUPABASE_URL}/rest/v1/solvya_users?select=username,credits,max_credits,lock_until,refs,referred_by,created_at&order=created_at.desc",
                    headers=_sb_headers(),
                )
                if r.status_code == 200:
                    for row in (r.json() or []):
                        pub = _public_user(row)
                        users_map[pub["username"]] = pub | {
                            "referred_by": row.get("referred_by"),
                            "created_at": row.get("created_at"),
                            "blocked": False,
                        }
        except Exception:
            pass
    return list(users_map.values())


@solvya_router.get("/admin/state")
async def admin_get_state(x_solvya_admin: Optional[str] = Header(None)):
    await _verify_active_token(x_solvya_admin)
    st = await _load_state()
    st_out = dict(st)
    st_out["real_users"] = await _list_all_users()
    return st_out


@solvya_router.post("/admin/user-action")
async def admin_user_action(request: Request, x_solvya_admin: Optional[str] = Header(None)):
    await _verify_active_token(x_solvya_admin)
    body = await request.json()
    un = (body.get("username") or "").strip().lower()
    action = body.get("action")
    u = await _get_user(un)
    if not u:
        raise HTTPException(404, "User not found.")
    if action == "add_20k":
        pub = _public_user(u)
        u["credits"] = pub["credits"] + STU_BASE
        u["max_credits"] = max(pub["max_credits"], u["credits"])
        u["lock_until"] = 0
        await _upsert_user(u)
    elif action == "unlock":
        u["credits"] = max(int(u.get("credits") or 0), STU_BASE)
        u["lock_until"] = 0
        await _upsert_user(u)
    return {"status": "ok", "user": _public_user(u)}


@solvya_router.post("/admin/state")
async def admin_save_state(request: Request, x_solvya_admin: Optional[str] = Header(None)):
    await _verify_active_token(x_solvya_admin)
    payload = await request.json()
    if not isinstance(payload, dict):
        raise HTTPException(400, "Invalid state payload.")
    saved = await _save_state(payload)
    return {"status": "ok", "state": saved}


@solvya_router.get("/health")
async def solvya_health():
    return {
        "ok": True,
        "groq": bool(GROQ_API_KEY),
        "gemini": bool(GEMINI_API_KEY),
        "cloudflare": bool(CF_ACCOUNT_ID and CF_API_TOKEN),
        "supabase": bool(SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY),
    }


@solvya_router.post("/admin/team-login")
async def admin_team_login(req: AdminLoginReq):
    em = req.email.strip().lower()
    pw = req.password.strip()
    st = await _load_state()
    for m in (st.get("team") or []):
        mid = (m.get("id") or m.get("e") or "").strip().lower()
        mpw = (m.get("pw") or "").strip()
        if mid and mpw and mid == em and hmac.compare_digest(mpw, pw):
            return {
                "token": _sign_admin(mid),
                "member": {"n": m.get("n", "Team"), "id": mid, "perms": m.get("perms") or ["dash"]},
            }
    raise HTTPException(401, "Team Login ID ya Password galat hai.")


@solvya_router.post("/admin/team-qr")
async def admin_team_qr_login(request: Request):
    body = await request.json()
    tok = (body.get("token") or "").strip()
    if not tok:
        raise HTTPException(400, "QR token missing.")
    st = await _load_state()
    team = list(st.get("team") or [])
    for m in team:
        if (m.get("qr_tok") or "") == tok:
            m["last_login"] = int(time.time() * 1000)
            m["active"] = True
            await _save_state({"team": team})
            return {
                "token": _sign_admin("team_qr:" + tok),
                "member": {"n": m.get("n", "Team"), "perms": m.get("perms") or ["dash"]},
            }
    raise HTTPException(401, "Yeh QR Code invalid ya revoke ho chuka hai.")


@solvya_router.post("/report-bug")
async def report_bug(request: Request):
    body = await request.json()
    msg = str(body.get("msg") or "").strip()[:300]
    page = str(body.get("page") or "/")[:80]
    if not msg:
        return {"ok": True}
    st = await _load_state()
    bugs = list(st.get("bugs") or [])
    bugs.insert(0, {"msg": msg, "page": page, "ts": int(time.time() * 1000)})
    await _save_state({"bugs": bugs[:20]})
    return {"ok": True}

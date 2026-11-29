import io
import os
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Literal

import edge_tts
import httpx
from dotenv import load_dotenv
from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

load_dotenv()

SUPABASE_URL = os.getenv("SUPABASE_URL", "").strip().rstrip("/")
SUPABASE_ANON_KEY = os.getenv("SUPABASE_ANON_KEY", "").strip()
SUPABASE_SERVICE_ROLE_KEY = os.getenv("SUPABASE_SERVICE_ROLE_KEY", "").strip()

ADMIN_EMAILS = {
    e.strip().lower()
    for e in os.getenv("ADMIN_EMAIL", "").split(",")
    if e.strip()
}

DEFAULT_SETTINGS: dict[str, Any] = {
    "brand": "AwaazLab",
    "banner": {"enabled": False, "text": "Welcome to AwaazLab! New Hindi voices are live."},
    "hero_title": "Type your text. Hear a natural voice.",
    "hero_subtitle": "Six voices in Hindi and English. Generate, listen, and download as MP3.",
    "footer": "© AwaazLab",
    "samples": {
        "hi": "नमस्ते! यह AwaazLab की आवाज़ है।",
        "en": "Hello! This is the AwaazLab voice.",
    },
    "voices": [
        {"name": "Arjun", "desc": "deep", "enabled": True},
        {"name": "Rohan", "desc": "neutral", "enabled": True},
        {"name": "Kabir", "desc": "energetic", "enabled": True},
        {"name": "Priya", "desc": "sweet", "enabled": True},
        {"name": "Ananya", "desc": "lively", "enabled": True},
        {"name": "Meera", "desc": "calm", "enabled": True},
    ],
    "plans": {
        "free": {"name": "Free", "price": "₹0", "period": "", "limit": 500, "cta": "Current default", "enabled": True},
        "pro": {"name": "Pro", "price": "₹99", "period": "/month", "limit": 10000, "cta": "Coming soon", "enabled": True},
        "yearly": {"name": "Yearly", "price": "₹999", "period": "/year", "limit": 10000, "cta": "Coming soon", "enabled": True},
    },
}

VOICE_MAP = {
    ("hi", "Arjun"): "hi-IN-MadhurNeural",
    ("hi", "Rohan"): "hi-IN-MadhurNeural",
    ("hi", "Kabir"): "hi-IN-MadhurNeural",
    ("hi", "Priya"): "hi-IN-SwaraNeural",
    ("hi", "Ananya"): "hi-IN-SwaraNeural",
    ("hi", "Meera"): "hi-IN-SwaraNeural",
    ("en", "Arjun"): "en-IN-PrabhatNeural",
    ("en", "Rohan"): "en-IN-PrabhatNeural",
    ("en", "Kabir"): "en-IN-PrabhatNeural",
    ("en", "Priya"): "en-IN-NeerjaNeural",
    ("en", "Ananya"): "en-IN-NeerjaNeural",
    ("en", "Meera"): "en-IN-NeerjaNeural",
}

VOICE_PITCH = {
    "Arjun": "-8Hz",
    "Rohan": "+0Hz",
    "Kabir": "+4Hz",
    "Priya": "+6Hz",
    "Ananya": "+10Hz",
    "Meera": "+2Hz",
}

from razorpay_routes import router as rzp_router

app = FastAPI(title="AwaazLab API & Admin CMS", version="2.0.0")
app.include_router(rzp_router)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

STATIC_DIR = Path(__file__).parent / "static"
if STATIC_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


def sb_headers() -> dict[str, str]:
    return {
        "apikey": SUPABASE_SERVICE_ROLE_KEY,
        "Authorization": f"Bearer {SUPABASE_SERVICE_ROLE_KEY}",
        "Content-Type": "application/json",
    }


class TTSRequest(BaseModel):
    text: str = Field(..., min_length=1, max_length=10000)
    lang: Literal["hi", "en"] = "hi"
    char: str = "Rohan"
    speed: int = Field(0, ge=-40, le=40)


class PlanUpdateRequest(BaseModel):
    plan: Literal["free", "pro", "yearly"]


async def get_current_user(authorization: str = Header(default="")) -> dict:
    if not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Missing or invalid Bearer token")
    token = authorization.removeprefix("Bearer ").strip()
    if not SUPABASE_URL or not SUPABASE_ANON_KEY:
        raise HTTPException(status_code=500, detail="Supabase is not configured on server")

    async with httpx.AsyncClient(timeout=10.0) as client:
        resp = await client.get(
            f"{SUPABASE_URL}/auth/v1/user",
            headers={"apikey": SUPABASE_ANON_KEY, "Authorization": f"Bearer {token}"},
        )
    if resp.status_code != 200:
        raise HTTPException(status_code=401, detail="Invalid or expired session")
    return resp.json()


async def require_admin(user: dict = Depends(get_current_user)) -> dict:
    email = (user.get("email") or "").lower()
    if email in ADMIN_EMAILS:
        return user
    # Fallback: check is_admin column in user_usage
    async with httpx.AsyncClient(timeout=10.0) as client:
        resp = await client.get(
            f"{SUPABASE_URL}/rest/v1/user_usage",
            params={"user_id": f"eq.{user['id']}", "select": "is_admin"},
            headers=sb_headers(),
        )
        if resp.status_code == 200 and resp.json() and resp.json()[0].get("is_admin"):
            return user
    raise HTTPException(status_code=403, detail="Admin access required")


async def fetch_live_settings() -> dict[str, Any]:
    if not SUPABASE_URL or not SUPABASE_SERVICE_ROLE_KEY:
        return DEFAULT_SETTINGS
    try:
        async with httpx.AsyncClient(timeout=8.0) as client:
            resp = await client.get(
                f"{SUPABASE_URL}/rest/v1/site_settings",
                params={"id": "eq.1", "select": "data"},
                headers=sb_headers(),
            )
            if resp.status_code == 200 and resp.json():
                return {**DEFAULT_SETTINGS, **resp.json()[0]["data"]}
    except Exception:
        pass
    return DEFAULT_SETTINGS


async def get_or_init_usage(user_id: str) -> dict:
    today = date.today().isoformat()
    async with httpx.AsyncClient(timeout=10.0) as client:
        resp = await client.get(
            f"{SUPABASE_URL}/rest/v1/user_usage",
            params={"user_id": f"eq.{user_id}", "select": "*"},
            headers=sb_headers(),
        )
        if resp.status_code != 200:
            raise HTTPException(status_code=500, detail="Failed to query usage")
        rows = resp.json()

        if not rows:
            new_row = {
                "user_id": user_id,
                "plan": "free",
                "chars_used": 0,
                "usage_date": today,
            }
            ins = await client.post(
                f"{SUPABASE_URL}/rest/v1/user_usage",
                headers={**sb_headers(), "Prefer": "return=representation"},
                json=new_row,
            )
            if ins.status_code not in (200, 201):
                raise HTTPException(status_code=500, detail="Failed to initialize usage")
            return ins.json()[0]

        row = rows[0]
        if row.get("usage_date") != today:
            upd = await client.patch(
                f"{SUPABASE_URL}/rest/v1/user_usage",
                params={"user_id": f"eq.{user_id}"},
                headers={**sb_headers(), "Prefer": "return=representation"},
                json={"chars_used": 0, "usage_date": today},
            )
            if upd.status_code == 200 and upd.json():
                return upd.json()[0]
            row["chars_used"] = 0
            row["usage_date"] = today
        return row


async def add_usage(user_id: str, new_total: int) -> None:
    async with httpx.AsyncClient(timeout=10.0) as client:
        await client.patch(
            f"{SUPABASE_URL}/rest/v1/user_usage",
            params={"user_id": f"eq.{user_id}"},
            headers=sb_headers(),
            json={"chars_used": new_total, "usage_date": date.today().isoformat()},
        )


@app.get("/")
async def serve_index():
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/admin")
async def serve_admin():
    return FileResponse(STATIC_DIR / "admin.html")


@app.get("/config")
async def get_config():
    return {"url": SUPABASE_URL, "key": SUPABASE_ANON_KEY}


@app.get("/api/settings")
async def get_public_settings():
    return await fetch_live_settings()


@app.put("/api/admin/settings")
async def update_live_settings(payload: dict[str, Any], _admin: dict = Depends(require_admin)):
    payload["updated_at"] = datetime.now(timezone.utc).isoformat()
    row = {"id": 1, "data": payload, "updated_at": payload["updated_at"]}
    async with httpx.AsyncClient(timeout=10.0) as client:
        resp = await client.post(
            f"{SUPABASE_URL}/rest/v1/site_settings",
            params={"on_conflict": "id"},
            headers={**sb_headers(), "Prefer": "resolution=merge-duplicates,return=representation"},
            json=row,
        )
    if resp.status_code not in (200, 201):
        raise HTTPException(status_code=500, detail=f"Failed to save settings: {resp.text}")
    return {"status": "published", "data": payload}


@app.get("/api/admin/users")
async def list_users(_admin: dict = Depends(require_admin)):
    async with httpx.AsyncClient(timeout=10.0) as client:
        resp = await client.get(
            f"{SUPABASE_URL}/rest/v1/user_usage",
            params={"select": "user_id,plan,chars_used,usage_date,is_admin", "order": "usage_date.desc"},
            headers=sb_headers(),
        )
    if resp.status_code != 200:
        raise HTTPException(status_code=500, detail="Failed to fetch users")
    return {"users": resp.json()}


@app.patch("/api/admin/users/{user_id}")
async def update_user_plan(user_id: str, body: PlanUpdateRequest, _admin: dict = Depends(require_admin)):
    async with httpx.AsyncClient(timeout=10.0) as client:
        resp = await client.patch(
            f"{SUPABASE_URL}/rest/v1/user_usage",
            params={"user_id": f"eq.{user_id}"},
            headers={**sb_headers(), "Prefer": "return=representation"},
            json={"plan": body.plan},
        )
    if resp.status_code != 200 or not resp.json():
        raise HTTPException(status_code=404, detail="User not found")
    return {"user": resp.json()[0]}


@app.get("/api/me")
async def get_me(user: dict = Depends(get_current_user)):
    row = await get_or_init_usage(user["id"])
    settings = await fetch_live_settings()
    plan = row.get("plan", "free")
    limit = settings["plans"].get(plan, {}).get("limit", 500)
    is_admin = (user.get("email") or "").lower() in ADMIN_EMAILS or bool(row.get("is_admin"))
    return {
        "email": user.get("email"),
        "plan": plan,
        "used": row.get("chars_used", 0),
        "limit": limit,
        "is_admin": is_admin,
    }


@app.post("/tts")
async def synthesize_tts(req: TTSRequest, user: dict = Depends(get_current_user)):
    text = req.text.strip()
    if not text:
        raise HTTPException(status_code=400, detail="Text cannot be empty")

    settings = await fetch_live_settings()
    row = await get_or_init_usage(user["id"])
    plan = row.get("plan", "free")
    limit = settings["plans"].get(plan, {}).get("limit", 500)
    used = row.get("chars_used", 0)

    if used + len(text) > limit:
        raise HTTPException(status_code=429, detail=f"Daily limit reached ({used}/{limit} chars).")

    voice_id = VOICE_MAP.get((req.lang, req.char), "hi-IN-MadhurNeural" if req.lang == "hi" else "en-IN-PrabhatNeural")
    rate_str = f"{req.speed:+d}%"
    pitch_str = VOICE_PITCH.get(req.char, "+0Hz")

    audio_buffer = io.BytesIO()
    try:
        communicate = edge_tts.Communicate(text=text, voice=voice_id, rate=rate_str, pitch=pitch_str)
        async for chunk in communicate.stream():
            if chunk["type"] == "audio":
                audio_buffer.write(chunk["data"])
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"TTS synthesis failed: {exc}") from exc

    audio_buffer.seek(0)
    await add_usage(user["id"], used + len(text))

    return StreamingResponse(
        audio_buffer,
        media_type="audio/mpeg",
        headers={"Content-Disposition": f'inline; filename="{req.char}.mp3"'},
    )

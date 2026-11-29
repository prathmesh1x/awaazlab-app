import base64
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

from razorpay_routes import router as rzp_router

load_dotenv()

SUPABASE_URL = "".join(os.getenv("SUPABASE_URL", "").split()).rstrip("/")
SUPABASE_ANON_KEY = "".join(os.getenv("SUPABASE_ANON_KEY", "").split())
SUPABASE_SERVICE_ROLE_KEY = "".join(os.getenv("SUPABASE_SERVICE_ROLE_KEY", "").split())
ELEVENLABS_API_KEY = "".join(os.getenv("ELEVENLABS_API_KEY", "").split())
SARVAM_API_KEY = "".join(os.getenv("SARVAM_API_KEY", "").split())
ADMIN_EMAILS = {
    e.strip().lower()
    for e in os.getenv("ADMIN_EMAIL", "").split(",")
    if e.strip()
}

DEFAULT_SETTINGS: dict[str, Any] = {
    "brand": "AwaazLab",
    "logoMark": "अ",
    "fontPair": "modern",
    "colors": {"plum": "#09090b", "sun": "#2563eb", "bg": "#ffffff"},
    "badge": "AI Voice Studio",
    "ctaLabel": "Generate voice",
    "banner": {"enabled": False, "text": "New Indian language voices are live!"},
    "maintenance": {"enabled": False, "message": "We are upgrading our voice servers. Back shortly."},
    "hero_title": "Text to natural speech. Instantly.",
    "hero_subtitle": "Natural AI voices across Hindi, English, Marathi, Gujarati, Tamil, and Bengali.",
    "footer": "© AwaazLab",
    "visibility": {"speed": True, "download": True, "plans": True, "history": True, "demo": True},
    "demoMaxChars": 20,
    "samples": {
        "hi": "नमस्ते! यह AwaazLab की आवाज़ है।",
        "en": "Hello! This is the AwaazLab voice.",
        "mr": "नमस्कार! ही AwaazLab ची नैसर्गिक मराठी आवाज आहे.",
        "gu": "નમસ્તે! આ AwaazLab નો કુદરતી ગુજરાતી અવાજ છે.",
        "ta": "வணக்கம்! இது AwaazLab இன் இயற்கையான தமிழ் குரல்.",
        "bn": "নমস্কার! এটি AwaazLab-এর প্রাকৃতিক বাংলা কণ্ঠস্বর।",
    },
    "voices": [
        {"name": "Arjun", "desc": "deep", "pitch": -8, "enabled": True, "pro_only": False},
        {"name": "Rohan", "desc": "neutral", "pitch": 0, "enabled": True, "pro_only": False},
        {"name": "Kabir", "desc": "energetic", "pitch": 4, "enabled": True, "pro_only": True},
        {"name": "Priya", "desc": "sweet", "pitch": 6, "enabled": True, "pro_only": False},
        {"name": "Ananya", "desc": "lively", "pitch": 10, "enabled": True, "pro_only": True},
        {"name": "Meera", "desc": "calm", "pitch": 2, "enabled": True, "pro_only": True},
    ],
    "plans": {
        "free": {"name": "Free", "price": "₹0", "period": "", "limit": 500, "enabled": True},
        "pro": {"name": "Pro", "price": "₹99", "period": "/month", "limit": 1000, "enabled": True},
        "yearly": {"name": "Yearly", "price": "₹999", "period": "/year", "limit": 1500, "enabled": True},
    },
}

LANG_VOICE_PAIRS = {
    "hi": ("hi-IN-MadhurNeural", "hi-IN-SwaraNeural"),
    "en": ("en-IN-PrabhatNeural", "en-IN-NeerjaNeural"),
    "mr": ("mr-IN-ManoharNeural", "mr-IN-AarohiNeural"),
    "gu": ("gu-IN-NiranjanNeural", "gu-IN-DhwaniNeural"),
    "ta": ("ta-IN-ValluvarNeural", "ta-IN-PallaviNeural"),
    "bn": ("bn-IN-BashkarNeural", "bn-IN-TanishaaNeural"),
}
FEMALE_VOICES = {"Priya", "Ananya", "Meera"}

ELEVEN_VOICE_IDS = {
    "Arjun": "pNInz6obpgDQGcFmaJgB",
    "Rohan": "TxGEqnHWrfWFTfGW9XjX",
    "Kabir": "VR6AewLTigWG4xSOukaG",
    "Priya": "21m00Tcm4TlvDq8ikWAM",
    "Ananya": "EXAVITQu4vr4xnSDxMaL",
    "Meera": "MF3mGyEYCl7XYWbV9V6O",
}
SARVAM_SPEAKERS = {
    "Arjun": "abhilash",
    "Rohan": "karun",
    "Kabir": "hitesh",
    "Priya": "anushka",
    "Ananya": "vidya",
    "Meera": "manisha",
}
SARVAM_LANG_CODES = {
    "hi": "hi-IN", "en": "en-IN", "mr": "mr-IN",
    "gu": "gu-IN", "ta": "ta-IN", "bn": "bn-IN",
}

app = FastAPI(title="AwaazLab Production API", version="3.2.0")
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
    lang: Literal["hi", "en", "mr", "gu", "ta", "bn"] = "hi"
    char: str = "Rohan"
    speed: int = Field(0, ge=-40, le=40)


class DemoTTSRequest(BaseModel):
    text: str = Field(..., min_length=1, max_length=25)
    lang: Literal["hi", "en", "mr", "gu", "ta", "bn"] = "hi"
    char: str = "Meera"


class AdminUserPatch(BaseModel):
    plan: str | None = None
    is_blocked: bool | None = None
    reset_quota: bool = False
    reset_demo: bool = False


async def get_current_user(authorization: str = Header(default="")) -> dict:
    if not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Missing or invalid Bearer token")
    token = authorization.removeprefix("Bearer ").strip()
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
            ins = await client.post(
                f"{SUPABASE_URL}/rest/v1/user_usage",
                headers={**sb_headers(), "Prefer": "return=representation"},
                json={"user_id": user_id, "plan": "free", "chars_used": 0, "usage_date": today},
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


async def synthesize_elevenlabs(text: str, char: str) -> bytes:
    voice_id = ELEVEN_VOICE_IDS.get(char, ELEVEN_VOICE_IDS["Rohan"])
    async with httpx.AsyncClient(timeout=30.0) as client:
        resp = await client.post(
            f"https://api.elevenlabs.io/v1/text-to-speech/{voice_id}",
            headers={"xi-api-key": ELEVENLABS_API_KEY, "Content-Type": "application/json"},
            json={"text": text, "model_id": "eleven_multilingual_v2"},
        )
    if resp.status_code != 200:
        raise RuntimeError(f"ElevenLabs error {resp.status_code}")
    return resp.content


async def synthesize_sarvam(text: str, lang: str, char: str, speed: int = 0) -> bytes:
    speaker = SARVAM_SPEAKERS.get(char, "karun")
    pace = max(0.5, min(2.0, 1.0 + speed / 100.0))
    async with httpx.AsyncClient(timeout=30.0) as client:
        resp = await client.post(
            "https://api.sarvam.ai/text-to-speech",
            headers={"api-subscription-key": SARVAM_API_KEY, "Content-Type": "application/json"},
            json={
                "inputs": [text[:500]],
                "target_language_code": SARVAM_LANG_CODES.get(lang, "hi-IN"),
                "speaker": speaker,
                "pace": pace,
                "model": "bulbul:v2",
                "enable_preprocessing": True,
            },
        )
    if resp.status_code != 200:
        raise RuntimeError(f"Sarvam error {resp.status_code}")
    audios = resp.json().get("audios") or []
    if not audios:
        raise RuntimeError("Empty audio from Sarvam")
    return base64.b64decode(audios[0])


async def synthesize_edge(text: str, lang: str, char: str, speed: int, settings: dict) -> bytes:
    male_v, female_v = LANG_VOICE_PAIRS.get(lang, LANG_VOICE_PAIRS["hi"])
    voice_id = female_v if char in FEMALE_VOICES else male_v
    v_obj = next((v for v in settings.get("voices", []) if v.get("name") == char), None)
    pitch_hz = int(v_obj.get("pitch", 0)) if v_obj else 0
    buf = io.BytesIO()
    communicate = edge_tts.Communicate(text=text, voice=voice_id, rate=f"{speed:+d}%", pitch=f"{pitch_hz:+d}Hz")
    async for chunk in communicate.stream():
        if chunk["type"] == "audio":
            buf.write(chunk["data"])
    return buf.getvalue()


@app.get("/health")
async def health():
    return {"status": "ok"}


@app.get("/")
async def serve_index():
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/admin")
async def serve_admin():
    return FileResponse(STATIC_DIR / "admin.html")


@app.get("/manifest.json")
async def serve_manifest():
    return FileResponse(STATIC_DIR / "manifest.json", media_type="application/manifest+json")


@app.get("/sw.js")
async def serve_sw():
    return FileResponse(STATIC_DIR / "sw.js", media_type="application/javascript")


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


@app.get("/api/admin/analytics")
async def get_admin_analytics(_admin: dict = Depends(require_admin)):
    async with httpx.AsyncClient(timeout=10.0) as client:
        u_res = await client.get(f"{SUPABASE_URL}/rest/v1/user_usage", params={"select": "*", "order": "usage_date.desc"}, headers=sb_headers())
        t_res = await client.get(f"{SUPABASE_URL}/rest/v1/subscriptions", params={"select": "*", "order": "created_at.desc"}, headers=sb_headers())
    users = u_res.json() if u_res.status_code == 200 else []
    txs = t_res.json() if t_res.status_code == 200 else []
    captured = [t for t in txs if t.get("status") == "captured"]
    return {
        "users": users,
        "transactions": txs,
        "total_users": len(users),
        "paid_users": sum(1 for u in users if u.get("plan") != "free"),
        "total_revenue": sum(int(t.get("amount_inr", 0)) for t in captured),
    }


@app.patch("/api/admin/users/{user_id}")
async def admin_patch_user(user_id: str, body: AdminUserPatch, _admin: dict = Depends(require_admin)):
    patch: dict[str, Any] = {}
    if body.plan is not None:
        patch["plan"] = body.plan
    if body.is_blocked is not None:
        patch["is_blocked"] = body.is_blocked
    if body.reset_quota:
        patch["chars_used"] = 0
    if body.reset_demo:
        patch["demo_used"] = False
    if not patch:
        raise HTTPException(status_code=400, detail="No fields to update")
    async with httpx.AsyncClient(timeout=10.0) as client:
        resp = await client.patch(
            f"{SUPABASE_URL}/rest/v1/user_usage",
            params={"user_id": f"eq.{user_id}"},
            headers={**sb_headers(), "Prefer": "return=representation"},
            json=patch,
        )
    if resp.status_code != 200 or not resp.json():
        raise HTTPException(status_code=404, detail="User not found")
    return {"user": resp.json()[0]}


@app.post("/api/admin/refund/{payment_id}")
async def admin_refund_tx(payment_id: str, _admin: dict = Depends(require_admin)):
    async with httpx.AsyncClient(timeout=10.0) as client:
        resp = await client.patch(
            f"{SUPABASE_URL}/rest/v1/subscriptions",
            params={"razorpay_payment_id": f"eq.{payment_id}"},
            headers={**sb_headers(), "Prefer": "return=representation"},
            json={"status": "refunded"},
        )
        if resp.status_code == 200 and resp.json():
            uid = resp.json()[0].get("user_id")
            if uid:
                await client.patch(
                    f"{SUPABASE_URL}/rest/v1/user_usage",
                    params={"user_id": f"eq.{uid}"},
                    headers=sb_headers(),
                    json={"plan": "free"},
                )
    return {"status": "refunded"}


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
        "is_blocked": bool(row.get("is_blocked")),
        "demo_used": bool(row.get("demo_used")),
    }


@app.get("/api/history")
async def get_history(user: dict = Depends(get_current_user)):
    async with httpx.AsyncClient(timeout=8.0) as client:
        resp = await client.get(
            f"{SUPABASE_URL}/rest/v1/generations",
            params={"user_id": f"eq.{user['id']}", "order": "created_at.desc", "limit": "10"},
            headers=sb_headers(),
        )
    return {"items": resp.json() if resp.status_code == 200 else []}


@app.post("/api/demo-tts")
async def generate_paid_voice_demo(req: DemoTTSRequest, user: dict = Depends(get_current_user)):
    text = req.text.strip()
    if not text:
        raise HTTPException(status_code=400, detail="Enter demo text first")
    settings = await fetch_live_settings()
    if settings.get("visibility", {}).get("demo") is False:
        raise HTTPException(status_code=403, detail="Paid voice demo is currently disabled")

    max_demo = int(settings.get("demoMaxChars", 20))
    if len(text) > max_demo:
        raise HTTPException(status_code=400, detail=f"Demo is limited to {max_demo} characters.")

    row = await get_or_init_usage(user["id"])
    if row.get("is_blocked"):
        raise HTTPException(status_code=403, detail="Account blocked by admin")
    if row.get("demo_used"):
        raise HTTPException(status_code=403, detail="You already used your 1 free Pro demo on this account. Upgrade to unlock unlimited Pro voices!")

    audio_bytes: bytes | None = None
    media_type = "audio/mpeg"
    if ELEVENLABS_API_KEY:
        try:
            audio_bytes = await synthesize_elevenlabs(text, req.char)
        except Exception:
            audio_bytes = None
    elif SARVAM_API_KEY:
        try:
            audio_bytes = await synthesize_sarvam(text, req.lang, req.char, 0)
            media_type = "audio/wav"
        except Exception:
            audio_bytes = None

    if audio_bytes is None:
        audio_bytes = await synthesize_edge(text, req.lang, req.char, 0, settings)

    # Mark demo_used = True for this account permanently (across all characters)
    async with httpx.AsyncClient(timeout=8.0) as client:
        await client.patch(
            f"{SUPABASE_URL}/rest/v1/user_usage",
            params={"user_id": f"eq.{user['id']}"},
            headers=sb_headers(),
            json={"demo_used": True},
        )

    return StreamingResponse(
        io.BytesIO(audio_bytes),
        media_type=media_type,
        headers={"Content-Disposition": "inline"},
    )


@app.post("/tts")
async def synthesize_tts(req: TTSRequest, user: dict = Depends(get_current_user)):
    text = req.text.strip()
    if not text:
        raise HTTPException(status_code=400, detail="Text cannot be empty")
    settings = await fetch_live_settings()
    row = await get_or_init_usage(user["id"])
    if row.get("is_blocked"):
        raise HTTPException(status_code=403, detail="Account blocked by admin")
    plan = row.get("plan", "free")

    # Enforce pro_only voice lock on backend
    v_obj = next((v for v in settings.get("voices", []) if v.get("name") == req.char), None)
    if plan == "free" and v_obj and v_obj.get("pro_only"):
        raise HTTPException(status_code=403, detail=f"{req.char} is a Pro voice. Please upgrade your plan to unlock it.")

    limit = settings["plans"].get(plan, {}).get("limit", 500)
    used = row.get("chars_used", 0)
    if used + len(text) > limit:
        raise HTTPException(status_code=429, detail=f"Daily limit reached ({used}/{limit} chars).")

    audio_bytes: bytes | None = None
    media_type = "audio/mpeg"
    if plan != "free":
        if ELEVENLABS_API_KEY:
            try:
                audio_bytes = await synthesize_elevenlabs(text, req.char)
            except Exception:
                audio_bytes = None
        elif SARVAM_API_KEY:
            try:
                audio_bytes = await synthesize_sarvam(text, req.lang, req.char, req.speed)
                media_type = "audio/wav"
            except Exception:
                audio_bytes = None

    if audio_bytes is None:
        try:
            audio_bytes = await synthesize_edge(text, req.lang, req.char, req.speed, settings)
        except Exception as exc:
            raise HTTPException(status_code=502, detail=f"TTS synthesis failed: {exc}") from exc

    async with httpx.AsyncClient(timeout=8.0) as client:
        await client.patch(
            f"{SUPABASE_URL}/rest/v1/user_usage",
            params={"user_id": f"eq.{user['id']}"},
            headers=sb_headers(),
            json={"chars_used": used + len(text), "usage_date": date.today().isoformat()},
        )
        await client.post(
            f"{SUPABASE_URL}/rest/v1/generations",
            headers=sb_headers(),
            json={"user_id": user["id"], "voice": req.char, "lang": req.lang, "chars": len(text), "preview": text[:80]},
        )

    ext = "wav" if media_type == "audio/wav" else "mp3"
    return StreamingResponse(
        io.BytesIO(audio_bytes),
        media_type=media_type,
        headers={"Content-Disposition": f'inline; filename="{req.char}.{ext}"'},
    )

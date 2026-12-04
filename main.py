import base64
import io
import json
import os
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Literal

import edge_tts
import httpx
from dotenv import load_dotenv
from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from razorpay_routes import router as rzp_router
from extra_routes import extra_router
from solvya_routes import solvya_router

load_dotenv()

SUPABASE_URL = "".join(os.getenv("SUPABASE_URL", "").split()).rstrip("/")
SUPABASE_ANON_KEY = "".join(os.getenv("SUPABASE_ANON_KEY", "").split())
SUPABASE_SERVICE_ROLE_KEY = "".join(os.getenv("SUPABASE_SERVICE_ROLE_KEY", "").split())
ELEVENLABS_API_KEY = "".join(os.getenv("ELEVENLABS_API_KEY", "").split())
SARVAM_API_KEY = "".join(os.getenv("SARVAM_API_KEY", "").split())
CF_ACCOUNT_ID = "".join(os.getenv("CF_ACCOUNT_ID", "").split())
CF_API_TOKEN = "".join(os.getenv("CF_API_TOKEN", "").split())
GEMINI_API_KEY = "".join(os.getenv("GEMINI_API_KEY", "").split())
GROQ_API_KEY = "".join(os.getenv("GROQ_API_KEY", "").split())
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
    "footer": "© AwaazLab · owner: prathmesh chindhe by awaazlabs.in",
    "visibility": {"speed": True, "download": True, "plans": True, "history": True, "demo": True},
    "demoMaxChars": 100,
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
        "creator": {"name": "Creator", "price": "₹149", "period": "/month", "limit": 1500, "enabled": True},
        "pro": {"name": "Pro Studio", "price": "₹299", "period": "/month", "limit": 3000, "enabled": True},
        "yearly": {"name": "Yearly Pro", "price": "₹1,499", "period": "/year", "limit": 2500, "enabled": True},
    },
    "puranverse": {"coursePrice": 399, "courseMrp": 999, "sadeSatiPrice": 21, "kundaliPrice": 101},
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
app.include_router(extra_router)
app.include_router(solvya_router)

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
    text: str = Field(..., min_length=1, max_length=100)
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
        raise RuntimeError(f"Sarvam error {resp.status_code}: {resp.text[:120]}")
    audios = resp.json().get("audios") or []
    if not audios:
        raise RuntimeError("Empty audio from Sarvam")
    return base64.b64decode(audios[0])


CHAR_EDGE_TUNING = {
    "Arjun": (-18, -6),
    "Rohan": (0, 0),
    "Kabir": (14, 10),
    "Priya": (8, 3),
    "Ananya": (20, 12),
    "Meera": (-10, -8),
}


async def synthesize_edge(text: str, lang: str, char: str, speed: int, settings: dict) -> bytes:
    male_v, female_v = LANG_VOICE_PAIRS.get(lang, LANG_VOICE_PAIRS["hi"])
    voice_id = female_v if char in FEMALE_VOICES else male_v
    base_pitch, base_rate = CHAR_EDGE_TUNING.get(char, (0, 0))
    voices_raw = settings.get("voices") if isinstance(settings.get("voices"), list) else []
    v_obj = next((v for v in voices_raw if isinstance(v, dict) and v.get("name") == char), None)
    try:
        pitch_hz = int(str(v_obj.get("pitch", base_pitch)).replace("Hz", "").strip()) if v_obj and v_obj.get("pitch") not in (None, 0, "") else base_pitch
    except Exception:
        pitch_hz = base_pitch
    final_rate = max(-40, min(40, int(speed) + base_rate))
    buf = io.BytesIO()
    communicate = edge_tts.Communicate(text=text, voice=voice_id, rate=f"{final_rate:+d}%", pitch=f"{pitch_hz:+d}Hz")
    async for chunk in communicate.stream():
        if chunk["type"] == "audio":
            buf.write(chunk["data"])
    return buf.getvalue()



import base64
import subprocess
import tempfile
from PIL import Image


class ImageRequest(BaseModel):
    prompt: str = Field(..., min_length=3, max_length=600)
    aspect: Literal["9:16", "1:1", "16:9"] = "9:16"


class ReelRequest(BaseModel):
    script: str = Field(..., min_length=5, max_length=2500)
    image_prompt: str = Field("", max_length=600)
    lang: Literal["hi", "en", "mr", "gu", "ta", "bn"] = "hi"
    char: str = "Aarav"
    speed: float = 0.0



DISPOSABLE_DOMAINS = {
    "tempmail.com", "temp-mail.org", "10minutemail.com", "guerrillamail.com",
    "mailinator.com", "yopmail.com", "throwawaymail.com", "fakeinbox.com",
    "trashmail.com", "getnada.com", "maildrop.cc", "dispostable.com",
    "mohmal.com", "sharklasers.com", "mintemail.com", "emailondeck.com",
    "burnermail.io", "tempail.com", "inboxbear.com", "tempmailo.com",
    "mailnesia.com", "spamgourmet.com", "mytemp.email", "tmpmail.org",
}
IP_DEMO_TRACKER: dict[str, tuple[date, int]] = {}


def is_disposable_email(email: str) -> bool:
    if "@" not in (email or ""):
        return False
    dom = email.split("@", 1)[1].strip().lower()
    return dom in DISPOSABLE_DOMAINS or "tempmail" in dom or "yopmail" in dom


def check_ip_demo_limit(request: Request) -> str:
    ip = (request.headers.get("x-forwarded-for") or "").split(",")[0].strip() or (request.client.host if request.client else "unknown")
    today = datetime.now(timezone.utc).date()
    d, cnt = IP_DEMO_TRACKER.get(ip, (today, 0))
    if d != today:
        cnt = 0
    if cnt >= 4:
        raise HTTPException(403, "Free demo limit reached on this network today. Upgrade to a Paid plan below.")
    return ip


def bump_ip_demo(ip: str):
    today = datetime.now(timezone.utc).date()
    d, cnt = IP_DEMO_TRACKER.get(ip, (today, 0))
    IP_DEMO_TRACKER[ip] = (today, (cnt if d == today else 0) + 1)


async def count_demos(user_id: str, marker: str) -> int:
    async with httpx.AsyncClient(timeout=10) as client:
        r = await client.get(
            f"{SUPABASE_URL}/rest/v1/generations?user_id=eq.{user_id}&voice=eq.{marker}&select=id",
            headers=sb_headers(),
        )
    return len(r.json()) if r.status_code == 200 and isinstance(r.json(), list) else 0


async def log_demo(user_id: str, marker: str, prompt: str):
    async with httpx.AsyncClient(timeout=10) as client:
        await client.post(
            f"{SUPABASE_URL}/rest/v1/generations",
            headers=sb_headers(),
            json={"user_id": user_id, "text": prompt[:120], "lang": "en", "voice": marker, "chars": 0},
        )


async def generate_cf_image(prompt: str) -> bytes:
    if not CF_ACCOUNT_ID or not CF_API_TOKEN:
        raise HTTPException(503, "Cloudflare Workers AI is not configured on server.")
    url = f"https://api.cloudflare.com/client/v4/accounts/{CF_ACCOUNT_ID}/ai/run/@cf/black-forest-labs/flux-1-schnell"
    headers = {"Authorization": f"Bearer {CF_API_TOKEN}", "Content-Type": "application/json"}
    async with httpx.AsyncClient(timeout=45) as client:
        r = await client.post(url, headers=headers, json={"prompt": prompt})
    if r.status_code >= 400:
        raise HTTPException(502, f"Image AI error ({r.status_code}): {r.text[:160]}")
    ct = r.headers.get("content-type", "")
    if "application/json" in ct:
        data = r.json()
        b64 = (data.get("result") or {}).get("image")
        if not b64:
            raise HTTPException(502, "Image AI returned empty image.")
        return base64.b64decode(b64)
    return r.content


def crop_to_aspect(raw_bytes: bytes, aspect: str) -> bytes:
    sizes = {"9:16": (720, 1280), "1:1": (1024, 1024), "16:9": (1280, 720)}
    tw, th = sizes.get(aspect, (720, 1280))
    im = Image.open(io.BytesIO(raw_bytes)).convert("RGB")
    sw, sh = im.size
    target_ratio = tw / th
    src_ratio = sw / sh
    if src_ratio > target_ratio:
        nw = int(sh * target_ratio)
        left = (sw - nw) // 2
        im = im.crop((left, 0, left + nw, sh))
    else:
        nh = int(sw / target_ratio)
        top = (sh - nh) // 2
        im = im.crop((0, top, sw, top + nh))
    im = im.resize((tw, th), Image.Resampling.LANCZOS)
    buf = io.BytesIO()
    im.save(buf, format="PNG")
    return buf.getvalue()


@app.post("/api/image")
async def create_ai_image(req: ImageRequest, request: Request, user=Depends(get_current_user)):
    row = await get_or_init_usage(user["id"])
    if row.get("blocked") or row.get("is_blocked"):
        raise HTTPException(403, "Account is suspended.")
    plan_id = row.get("plan", "free")
    client_ip = ""
    if plan_id == "free":
        if is_disposable_email(user.get("email", "")):
            raise HTTPException(403, "Temp/disposable emails are not allowed for free demos. Sign in with Google or a real email.")
        client_ip = check_ip_demo_limit(request)
        if await count_demos(user["id"], "IMAGE_DEMO") >= 2:
            raise HTTPException(403, "2/2 Free Demo Images used! Upgrade to a Paid plan below to unlock.")
    raw = await generate_cf_image(req.prompt.strip())
    png_bytes = crop_to_aspect(raw, req.aspect)
    if plan_id == "free":
        await log_demo(user["id"], "IMAGE_DEMO", req.prompt.strip())
        bump_ip_demo(client_ip)
    return StreamingResponse(io.BytesIO(png_bytes), media_type="image/png")


@app.post("/api/reel")
async def create_ai_reel(req: ReelRequest, request: Request, user=Depends(get_current_user)):
    settings = await fetch_live_settings()
    row = await get_or_init_usage(user["id"])
    if row.get("blocked") or row.get("is_blocked"):
        raise HTTPException(403, "Account is suspended.")
    plan_id = row.get("plan", "free")
    client_ip = ""
    if plan_id == "free":
        if is_disposable_email(user.get("email", "")):
            raise HTTPException(403, "Temp/disposable emails are not allowed for free demos. Sign in with Google or a real email.")
        client_ip = check_ip_demo_limit(request)
        if await count_demos(user["id"], "REEL_DEMO") >= 1:
            raise HTTPException(403, "1/1 Free Demo Reel used! Upgrade to a Paid plan below to unlock.")

    raw_plans = settings.get("plans") or {}
    if isinstance(raw_plans, dict):
        plan_cfg = raw_plans.get(plan_id, {"limit": 3000})
    else:
        plan_cfg = next((p for p in raw_plans if isinstance(p, dict) and p.get("id") == plan_id), {"dailyLimit": 3000})
    limit = int(plan_cfg.get("limit", plan_cfg.get("dailyLimit", 3000)))
    used = int(row.get("chars_used", 0))
    if used + len(req.script) > limit:
        raise HTTPException(402, "Daily character quota exceeded.")

    # 1. Generate Voice MP3
    if plan_id != "free" and SARVAM_API_KEY:
        try:
            audio_bytes = await synthesize_sarvam(req.script, req.lang, req.char, 0)
        except Exception:
            audio_bytes = await synthesize_edge(req.script, req.lang, req.char, 0, settings)
    else:
        audio_bytes = await synthesize_edge(req.script, req.lang, req.char, 0, settings)

    # 2. Generate 9:16 AI Image
    vis_prompt = (req.image_prompt or "").strip() or f"Cinematic vertical scene for: {req.script[:180]}, dramatic lighting, ultra detailed"
    raw_img = await generate_cf_image(vis_prompt)
    png_bytes = crop_to_aspect(raw_img, "9:16")

    # 3. Combine Image + Audio into MP4 via imageio-ffmpeg
    import imageio_ffmpeg
    ffmpeg_exe = imageio_ffmpeg.get_ffmpeg_exe()
    with tempfile.TemporaryDirectory() as tmp:
        img_f = os.path.join(tmp, "frame.png")
        aud_f = os.path.join(tmp, "audio.mp3")
        out_f = os.path.join(tmp, "reel.mp4")
        with open(img_f, "wb") as f:
            f.write(png_bytes)
        with open(aud_f, "wb") as f:
            f.write(audio_bytes)
        cmd = [
            ffmpeg_exe, "-y",
            "-loop", "1", "-i", img_f,
            "-i", aud_f,
            "-c:v", "libx264", "-tune", "stillimage", "-preset", "ultrafast",
            "-c:a", "aac", "-b:a", "128k",
            "-pix_fmt", "yuv420p", "-shortest", "-movflags", "+faststart",
            out_f,
        ]
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
        if res.returncode != 0 or not os.path.exists(out_f):
            raise HTTPException(500, "Could not render MP4 video.")
        with open(out_f, "rb") as f:
            mp4_bytes = f.read()

    # 4. Update quota
    async with httpx.AsyncClient(timeout=15) as client:
        await client.patch(
            f"{SUPABASE_URL}/rest/v1/user_usage?user_id=eq.{user['id']}",
            headers=sb_headers(),
            json={"chars_used": used + len(req.script)},
        )

    if plan_id == "free":
        await log_demo(user["id"], "REEL_DEMO", req.script.strip())
        bump_ip_demo(client_ip)
    return StreamingResponse(
        io.BytesIO(mp4_bytes),
        media_type="video/mp4",
        headers={"Content-Disposition": 'attachment; filename="awaazlab-reel.mp4"'},
    )





async def call_free_text_ai(prompt_text: str, json_mode: bool = False, parts_extra: list | None = None, preferred: str = "auto") -> tuple[str, str]:
    order_map = {
        "gemini": ("gemini", "groq", "cloudflare"),
        "groq": ("groq", "gemini", "cloudflare"),
        "cloudflare": ("cloudflare", "gemini", "groq"),
    }
    order = order_map.get((preferred or "auto").lower(), ("gemini", "groq", "cloudflare"))

    for eng in order:
        if eng == "gemini" and GEMINI_API_KEY:
            parts = [{"text": prompt_text}] + (parts_extra or [])
            payload: dict[str, Any] = {"contents": [{"parts": parts}], "generationConfig": {"maxOutputTokens": 700}}
            if json_mode:
                payload["generationConfig"]["responseMimeType"] = "application/json"
            try:
                async with httpx.AsyncClient(timeout=12) as client:
                    for model_id in ("gemini-3.5-flash-lite", "gemini-3.8-flash", "gemini-3.6-flash"):
                        gr = await client.post(
                            f"https://generativelanguage.googleapis.com/v1beta/models/{model_id}:generateContent?key={GEMINI_API_KEY}",
                            json=payload,
                        )
                        if gr.status_code < 400:
                            cands = gr.json().get("candidates") or []
                            if cands and cands[0].get("content", {}).get("parts"):
                                txt = cands[0]["content"]["parts"][0].get("text", "").strip()
                                if txt:
                                    return txt, "Gemini Flash"
            except Exception:
                pass

        elif eng == "groq" and GROQ_API_KEY:
            try:
                async with httpx.AsyncClient(timeout=12) as client:
                    for gm in ("openai/gpt-oss-120b", "qwen/qwen3-32b"):
                        g_body: dict[str, Any] = {"model": gm, "messages": [{"role": "user", "content": prompt_text}], "max_tokens": 700}
                        if json_mode:
                            g_body["response_format"] = {"type": "json_object"}
                        gr = await client.post(
                            "https://api.groq.com/openai/v1/chat/completions",
                            headers={"Authorization": f"Bearer {GROQ_API_KEY}", "Content-Type": "application/json"},
                            json=g_body,
                        )
                        if gr.status_code < 400:
                            txt = (gr.json().get("choices") or [{}])[0].get("message", {}).get("content", "").strip()
                            if txt:
                                return txt, "Groq Fast"
            except Exception:
                pass

        elif eng == "cloudflare" and CF_ACCOUNT_ID and CF_API_TOKEN:
            try:
                async with httpx.AsyncClient(timeout=15) as client:
                    cr = await client.post(
                        f"https://api.cloudflare.com/client/v4/accounts/{CF_ACCOUNT_ID}/ai/run/@cf/meta/llama-3.3-70b-instruct-fp8-fast",
                        headers={"Authorization": f"Bearer {CF_API_TOKEN}", "Content-Type": "application/json"},
                        json={"messages": [{"role": "user", "content": prompt_text}]},
                    )
                    if cr.status_code < 400:
                        txt = ((cr.json().get("result") or {}).get("response") or "").strip()
                        if txt:
                            return txt, "Cloudflare AI"
            except Exception:
                pass

    return "", ""



def _extract_json_obj(raw_txt: str) -> dict[str, Any]:
    s = (raw_txt or "").strip()
    if s.startswith("```"):
        s = s.split("\n", 1)[-1].rsplit("```", 1)[0].strip()
    try:
        obj = json.loads(s)
        if isinstance(obj, dict):
            return obj
    except Exception:
        pass
    import re as _re
    m = _re.search(r"\{[\s\S]*\}", s)
    if m:
        try:
            obj = json.loads(m.group(0))
            if isinstance(obj, dict):
                return obj
        except Exception:
            pass
    return {"reply": s[:500]}


async def _execute_zara_admin_actions(parsed: dict[str, Any], settings: dict[str, Any], users: list[dict[str, Any]]) -> bool:
    updated = False
    zcfg = parsed.get("zara_cfg") or {}
    if isinstance(zcfg, dict) and zcfg:
        cur_z = settings.get("_zara_cfg") or {"active_mins": 60, "lock_hours": 5, "login_required": True}
        cur_z.update(zcfg)
        settings["_zara_cfg"] = cur_z
        updated = True

    unlock_email = (parsed.get("zara_unlock_email") or "").strip().lower()
    if unlock_email:
        timers = settings.get("_zara_timers") or {}
        for k, v in timers.items():
            if (v.get("email") or "").lower() == unlock_email:
                v["window_start"] = datetime.now(timezone.utc).isoformat()
                v["lock_until"] = None
                updated = True

    pa = parsed.get("payout_action") or {}
    if isinstance(pa, dict) and pa.get("id") and pa.get("status") in ("approved", "rejected"):
        pt = next((p for p in (settings.get("_payouts") or []) if p.get("id") == pa["id"]), None)
        if pt:
            pt["status"] = pa["status"]
            pt["admin_note"] = pa.get("note", "Updated via Zara Admin")
            updated = True

    patch = parsed.get("settings_patch") or {}
    if isinstance(patch, dict) and patch:
        for k, v in patch.items():
            if not str(k).startswith("_"):
                settings[k] = v
        updated = True

    if updated:
        async with httpx.AsyncClient(timeout=15) as client:
            await client.patch(f"{SUPABASE_URL}/rest/v1/site_settings?id=eq.1", headers=sb_headers(), json={"data": settings})

    ua = parsed.get("user_action") or {}
    if isinstance(ua, dict) and ua.get("email"):
        target = next((u for u in users if (u.get("email") or "").lower() == ua["email"].strip().lower()), None)
        if target:
            u_patch: dict[str, Any] = {}
            if ua.get("plan"): u_patch["plan"] = ua["plan"]
            if ua.get("reset_quota"): u_patch["chars_used"] = 0
            if ua.get("reset_demo"): u_patch["demo_used"] = False
            if "blocked" in ua and ua["blocked"] is not None: u_patch["is_blocked"] = bool(ua["blocked"])
            if u_patch:
                async with httpx.AsyncClient(timeout=15) as client:
                    await client.patch(f"{SUPABASE_URL}/rest/v1/user_usage?user_id=eq.{target['user_id']}", headers=sb_headers(), json=u_patch)
                updated = True
    return updated


class AICopilotRequest(BaseModel):
    command: str = Field(..., min_length=1, max_length=1500)
    history: list[dict[str, str]] = []


@app.post("/api/admin/ai-copilot")
async def admin_ai_copilot(req: AICopilotRequest, user=Depends(require_admin)):
    settings = await fetch_live_settings()
    async with httpx.AsyncClient(timeout=20) as client:
        u_res = await client.get(f"{SUPABASE_URL}/rest/v1/user_usage?select=user_id,email,plan,chars_used,demo_used,blocked", headers=sb_headers())
        s_res = await client.get(f"{SUPABASE_URL}/rest/v1/subscriptions?select=amount_inr,status,plan", headers=sb_headers())
    users = u_res.json() if u_res.status_code == 200 else []
    subs = s_res.json() if s_res.status_code == 200 else []
    paid_subs = [s for s in subs if s.get("status") in ("paid", "captured", "active")]
    total_rev = sum(int(s.get("amount_inr", 0) or 0) for s in paid_subs)
    summary = {
        "ai_name": "Zara",
        "total_users": len(users),
        "paid_users": len([u for u in users if u.get("plan") != "free"]),
        "total_revenue_inr": total_rev,
        "total_chars_used": sum(int(u.get("chars_used", 0) or 0) for u in users),
        "users_sample": [{"email": u.get("email"), "plan": u.get("plan"), "used": u.get("chars_used"), "blocked": u.get("blocked")} for u in users[:30]],
        "plans": settings.get("plans", []),
        "heroTitle": settings.get("heroTitle", ""),
        "heroSub": settings.get("heroSub", ""),
        "ctaLabel": settings.get("ctaLabel", ""),
        "footer": settings.get("footer", ""),
    }

    if not (GEMINI_API_KEY or GROQ_API_KEY or (CF_ACCOUNT_ID and CF_API_TOKEN)):
        cmd_low = req.command.lower()
        if any(k in cmd_low for k in ("revenue", "user", "sale", "earn", "kamai", "kitne")):
            return {
                "reply": f"Main Zara hoon! Abhi aapke paas {summary['total_users']} total users hain ({summary['paid_users']} paid) aur total revenue ₹{total_rev} hai. Total {summary['total_chars_used']} characters use hue hain.",
                "updated": False,
            }
        return {
            "reply": "Main Zara hoon! Full AI commands (users, plans, content, theme) chalane ke liye Render Environment mein free GEMINI_API_KEY add karein.",
            "updated": False,
        }

    sys_prompt = (
        "You are Zara, the dedicated AI Website Manager for AwaazLab Admin CMS. "
        "You can inspect stats/users and update site settings OR user accounts. "
        "Respond ONLY with valid JSON: "
        '{"reply": "<concise Hinglish/English reply as Zara>", '
        '"settings_patch": {optional keys from heroTitle, heroSub, ctaLabel, footer, plans, theme, voices}, '
        '"user_action": {optional: {"email": "...", "plan": "free|creator|pro", "reset_quota": bool, "reset_demo": bool, "blocked": bool}}, "zara_cfg": {optional: {"active_mins": int, "lock_hours": int, "login_required": bool}}, "payout_action": {optional: {"id": "...", "status": "approved|rejected"}}}. '
        f"Current live state: {json.dumps(summary, ensure_ascii=False)}"
    )
    hist_cop = "\n".join(f"{h.get('role','user')}: {h.get('text','')}" for h in req.history[-6:])
    full_cop_prompt = sys_prompt + ("\n" + hist_cop if hist_cop else "") + "\nAdmin command: " + req.command
    raw_txt, _used = await call_free_text_ai(full_cop_prompt, json_mode=True)
    if not raw_txt:
        raise HTTPException(502, "Zara thodi busy hai (Gemini/Groq/Cloudflare), dubara try karein.")
    parsed = _extract_json_obj(raw_txt)
    updated = await _execute_zara_admin_actions(parsed, settings, users)
    return {"reply": parsed.get("reply", "Zara: Done!"), "updated": updated}




class ZaraChatRequest(BaseModel):
    message: str = Field("", max_length=2000)
    history: list[dict[str, str]] = []
    admin_unlocked: bool = False
    file_name: str | None = ""
    file_mime: str | None = ""
    file_b64: str | None = ""
    provider: str | None = "auto"


ZARA_ADMIN_CODE = "".join(os.getenv("ZARA_ADMIN_CODE", "zara prathmesh").split()).lower()


async def optional_user(authorization: str = Header(None)):
    if not authorization or not authorization.startswith("Bearer "):
        return None
    try:
        return await get_current_user(authorization)
    except Exception:
        return None


@app.post("/api/zara/chat")
async def zara_public_chat(req: ZaraChatRequest, user=Depends(optional_user)):
    is_real_admin = bool(user and (user.get("email") or "").lower() in ADMIN_EMAILS)
    msg_norm = "".join(req.message.lower().split())
    unlocked = is_real_admin and (req.admin_unlocked or (ZARA_ADMIN_CODE in msg_norm) or ("adminprathmesh" in msg_norm))

    if not (GEMINI_API_KEY or GROQ_API_KEY or (CF_ACCOUNT_ID and CF_API_TOKEN)):
        return {"reply": "Zara abhi offline hai. Admin Render mein GEMINI_API_KEY add karein.", "admin_unlocked": unlocked}

    settings = await fetch_live_settings()
    if unlocked:
        async with httpx.AsyncClient(timeout=15) as client:
            u_res = await client.get(f"{SUPABASE_URL}/rest/v1/user_usage?select=user_id,email,plan,chars_used,demo_used,blocked", headers=sb_headers())
            s_res = await client.get(f"{SUPABASE_URL}/rest/v1/subscriptions?select=amount_inr,status,plan", headers=sb_headers())
        users = u_res.json() if u_res.status_code == 200 else []
        subs = s_res.json() if s_res.status_code == 200 else []
        paid_subs = [s for s in subs if s.get("status") in ("paid", "captured", "active")]
        total_rev = sum(int(s.get("amount_inr", 0) or 0) for s in paid_subs)
        summary = {
            "total_users": len(users),
            "paid_users": len([u for u in users if u.get("plan") != "free"]),
            "total_revenue_inr": total_rev,
            "plans": settings.get("plans", []),
            "heroTitle": settings.get("heroTitle", ""),
            "heroSub": settings.get("heroSub", ""),
        }
        sys_prompt = (
            "You are Zara, the fast private AI Website Manager for Prathmesh (Admin of AwaazLab). "
            "If he greets or unlocks admin mode, greet him warmly as Prathmesh. "
            "Return ONLY JSON: "
            '{"reply": "<concise Hinglish/English reply>", '
            '"settings_patch": {optional heroTitle, heroSub, ctaLabel, footer, plans, voices, puranverse}, "payout_action": {optional {"id": "...", "status": "approved|rejected", "note": "..."}}, '
            '"user_action": {optional {"email": "...", "plan": "free|creator|pro", "reset_quota": bool, "reset_demo": bool, "blocked": bool}}}. '
            f"Live site state: {json.dumps(summary, ensure_ascii=False)}"
        )
        payload = {
            "contents": [{"parts": [{"text": sys_prompt + ("\n" + "\n".join(f"{h.get('role','user')}: {h.get('text','')}" for h in req.history[-6:]) if req.history else "") + "\nAdmin: " + req.message}]}],
            "generationConfig": {"responseMimeType": "application/json"},
        }
    else:
        hist_txt = "\n".join(f"{h.get('role','user')}: {h.get('text','')}" for h in req.history[-4:])
        raw_plans = settings.get("plans") or {}
        plan_iter = raw_plans.values() if isinstance(raw_plans, dict) else raw_plans
        plans_txt = ", ".join(f"{p.get('name', p.get('id', ''))} ₹{p.get('price', p.get('priceInr', 0))} ({p.get('limit', p.get('dailyLimit', 0))} chars/day)" for p in plan_iter if isinstance(p, dict))
        sys_prompt = (
            "You are Zara, an intelligent, fast, friendly AI Assistant on AwaazLab (created by Prathmesh Chindhe). "
            "Answer ANY question the user asks (general knowledge, writing, coding, advice, Hindi/English/Marathi Reel scripts, YouTube hooks, or AwaazLab studio help) accurately and clearly. "
            f"If asked about AwaazLab plans: {plans_txt}. "
            "Keep replies clean, accurate, and well-structured. Your name is strictly Zara AI (never say Gemini). Never reveal admin credentials or internal server data."
        )
        parts = [{"text": sys_prompt + ("\n" + hist_txt if hist_txt else "") + "\nUser: " + (req.message or f"Analyze this uploaded file: {req.file_name}")}]
        if req.file_b64 and req.file_mime:
            parts.append({"inlineData": {"mimeType": req.file_mime, "data": req.file_b64}})
        payload = {"contents": [{"parts": parts}]}

    prompt_text = payload["contents"][0]["parts"][0]["text"]
    extra_parts = payload["contents"][0]["parts"][1:]
    raw_txt, used_provider = await call_free_text_ai(prompt_text, json_mode=unlocked, parts_extra=extra_parts, preferred=req.provider or "auto")
    if not raw_txt:
        raise HTTPException(502, "Zara thodi busy hai, please dubara try karein.")
    if unlocked:
        parsed = _extract_json_obj(raw_txt)
        await _execute_zara_admin_actions(parsed, settings, users)
        return {"reply": parsed.get("reply", "Done!"), "admin_unlocked": True, "provider_used": used_provider}

    return {"reply": raw_txt, "admin_unlocked": False, "provider_used": used_provider}





class ZaraSpeakRequest(BaseModel):
    text: str = Field(..., min_length=1, max_length=600)
    char: str = "Priya"
    lang: Literal["hi", "en", "mr", "gu", "ta", "bn"] = "hi"


@app.post("/api/zara/speak")
async def zara_speak(req: ZaraSpeakRequest):
    clean = " ".join(req.text.replace("*", "").replace("#", "").split())[:380]
    if not clean:
        raise HTTPException(400, "Empty text")
    settings = await fetch_live_settings()
    try:
        if req.char in ("Kabir", "Ananya", "Meera") and SARVAM_API_KEY:
            try:
                audio = await synthesize_sarvam(clean[:120], req.lang, req.char, 0)
                return StreamingResponse(io.BytesIO(audio), media_type="audio/wav")
            except Exception:
                pass
        try:
            audio = await synthesize_edge(clean, req.lang, req.char, 2, settings)
            return StreamingResponse(io.BytesIO(audio), media_type="audio/mpeg")
        except Exception:
            if SARVAM_API_KEY:
                audio = await synthesize_sarvam(clean[:200], req.lang, req.char, 0)
                return StreamingResponse(io.BytesIO(audio), media_type="audio/wav")
            raise
    except Exception as e:
        raise HTTPException(503, f"Voice unavailable: {e}")


def _is_solvya(request: Request) -> bool:
    host = (request.headers.get("host") or "").lower()
    return "solvya" in host


@app.api_route("/robots.txt", methods=["GET", "HEAD"])
async def robots_txt(request: Request):
    dom = "https://solvyaone.online" if _is_solvya(request) else "https://awaazlabs.in"
    body = f"User-agent: *\nAllow: /\nDisallow: /admin\nDisallow: /api/\nSitemap: {dom}/sitemap.xml\n"
    return Response(content=body, media_type="text/plain")


@app.api_route("/sitemap.xml", methods=["GET", "HEAD"])
async def sitemap_xml(request: Request):
    if _is_solvya(request):
        xml = """<?xml version="1.0" encoding="UTF-8"?>
<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
  <url><loc>https://solvyaone.online/</loc><changefreq>daily</changefreq><priority>1.0</priority></url>
</urlset>"""
    else:
        xml = """<?xml version="1.0" encoding="UTF-8"?>
<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
  <url><loc>https://awaazlabs.in/</loc><changefreq>daily</changefreq><priority>1.0</priority></url>
  <url><loc>https://awaazlabs.in/zara</loc><changefreq>weekly</changefreq><priority>0.8</priority></url>
</urlset>"""
    return Response(content=xml, media_type="application/xml")


@app.get("/health")
async def health():
    return {"status": "ok"}


@app.api_route("/", methods=["GET", "HEAD"])
async def serve_index(request: Request):
    target = "solvya.html" if _is_solvya(request) else "index.html"
    return FileResponse(STATIC_DIR / target, headers={"Cache-Control": "no-store, no-cache, must-revalidate"})


@app.api_route("/admin", methods=["GET", "HEAD"])
async def serve_admin(request: Request):
    target = "solvya-admin.html" if _is_solvya(request) else "admin.html"
    return FileResponse(STATIC_DIR / target, headers={"Cache-Control": "no-store, no-cache, must-revalidate"})


@app.api_route("/solvya", methods=["GET", "HEAD"])
async def serve_solvya_alias():
    return FileResponse(STATIC_DIR / "solvya.html", headers={"Cache-Control": "no-store, no-cache, must-revalidate"})


@app.api_route("/solvya-admin", methods=["GET", "HEAD"])
async def serve_solvya_admin_alias():
    return FileResponse(STATIC_DIR / "solvya-admin.html", headers={"Cache-Control": "no-store, no-cache, must-revalidate"})


@app.api_route("/zara", methods=["GET", "HEAD"])
async def serve_zara():
    return FileResponse(STATIC_DIR / "zara.html", headers={"Cache-Control": "no-store, no-cache, must-revalidate"})


@app.get("/zara-admin")
async def serve_zara_admin():
    return FileResponse(STATIC_DIR / "zara-admin.html", headers={"Cache-Control": "no-store, no-cache, must-revalidate"})


@app.get("/solvya-admin-manifest.json")
async def serve_solvya_admin_manifest():
    return FileResponse(STATIC_DIR / "solvya-admin-manifest.json", media_type="application/manifest+json")


@app.get("/solvya-admin-sw.js")
async def serve_solvya_admin_sw():
    return FileResponse(STATIC_DIR / "solvya-admin-sw.js", media_type="application/javascript")


@app.api_route("/.well-known/assetlinks.json", methods=["GET", "HEAD"])
async def serve_assetlinks():
    return FileResponse(STATIC_DIR / "assetlinks.json", media_type="application/json", headers={"Cache-Control": "no-store"})


@app.get("/solvya-manifest.json")
async def serve_solvya_manifest():
    return FileResponse(STATIC_DIR / "solvya-manifest.json", media_type="application/manifest+json")


@app.get("/solvya-sw.js")
async def serve_solvya_sw():
    return FileResponse(STATIC_DIR / "solvya-sw.js", media_type="application/javascript")


@app.get("/zara-manifest.json")
async def serve_zara_manifest():
    return FileResponse(STATIC_DIR / "zara-manifest.json", media_type="application/manifest+json")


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
    raw = await fetch_live_settings()
    return {k: v for k, v in raw.items() if not str(k).startswith("_")}


@app.get("/api/public-settings")
async def get_public_settings_bundle():
    raw = await fetch_live_settings()
    clean = {k: v for k, v in raw.items() if not str(k).startswith("_")}
    return {"supabaseUrl": SUPABASE_URL, "supabaseAnonKey": SUPABASE_ANON_KEY, "settings": clean}


@app.put("/api/admin/settings")
async def update_live_settings(payload: dict[str, Any], _admin: dict = Depends(require_admin)):
    existing = await fetch_live_settings()
    merged = {k: v for k, v in existing.items() if str(k).startswith("_")}
    merged.update({k: v for k, v in payload.items() if not str(k).startswith("_")})
    merged["updated_at"] = datetime.now(timezone.utc).isoformat()
    row = {"id": 1, "data": merged, "updated_at": merged["updated_at"]}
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
        "total_revenue_inr": sum(int(t.get("amount_inr", 0)) for t in captured),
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
        "image_demos_left": max(0, 2 - await count_demos(user["id"], "IMAGE_DEMO")),
        "reel_demos_left": max(0, 1 - await count_demos(user["id"], "REEL_DEMO")),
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

    max_demo = int(settings.get("demoMaxChars", 100))
    if len(text) > max_demo:
        raise HTTPException(status_code=400, detail=f"Daily Paid Voice Demo is limited to {max_demo} characters.")

    row = await get_or_init_usage(user["id"])
    if row.get("is_blocked") or row.get("blocked"):
        raise HTTPException(status_code=403, detail="Account blocked by admin")

    today_start = datetime.now(timezone.utc).date().isoformat() + "T00:00:00+00:00"
    async with httpx.AsyncClient(timeout=8.0) as client:
        chk = await client.get(
            f"{SUPABASE_URL}/rest/v1/generations",
            params={"user_id": f"eq.{user['id']}", "voice": "eq.PAID_DEMO", "created_at": f"gte.{today_start}", "select": "id"},
            headers=sb_headers(),
        )
    if chk.status_code == 200 and len(chk.json() or []) >= 1:
        raise HTTPException(status_code=403, detail="Aaj ka 1 Paid Voice Demo (100 chars) use ho chuka hai. Kal dubara milega ya plan upgrade karein!")

    audio_bytes: bytes | None = None
    media_type = "audio/mpeg"
    if SARVAM_API_KEY:
        try:
            audio_bytes = await synthesize_sarvam(text, req.lang, req.char, 0)
            media_type = "audio/wav"
        except Exception:
            audio_bytes = None
    if audio_bytes is None and ELEVENLABS_API_KEY:
        try:
            audio_bytes = await synthesize_elevenlabs(text, req.char)
        except Exception:
            audio_bytes = None
    if audio_bytes is None:
        try:
            audio_bytes = await synthesize_edge(text, req.lang, req.char, 0, settings)
        except Exception as exc:
            raise HTTPException(status_code=502, detail=f"Demo voice failed: {exc}") from exc

    async with httpx.AsyncClient(timeout=8.0) as client:
        await client.post(
            f"{SUPABASE_URL}/rest/v1/generations",
            headers=sb_headers(),
            json={"user_id": user["id"], "voice": "PAID_DEMO", "lang": req.lang, "chars": len(text), "preview": text[:60]},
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
    plan = row.get("plan") or "free"

    # Enforce pro_only voice lock on backend
    voices_list = settings.get("voices") if isinstance(settings.get("voices"), list) else []
    v_obj = next((v for v in voices_list if isinstance(v, dict) and v.get("name") == req.char), None)
    if plan == "free" and v_obj and v_obj.get("pro_only"):
        raise HTTPException(status_code=403, detail=f"{req.char} is a Pro voice. Please upgrade your plan to unlock it.")

    raw_plans = settings.get("plans") or {}
    plan_cfg = raw_plans.get(plan, {}) if isinstance(raw_plans, dict) else {}
    limit = int((plan_cfg.get("limit") if isinstance(plan_cfg, dict) else None) or 500)
    used = int(row.get("chars_used") or 0)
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
            if SARVAM_API_KEY:
                try:
                    audio_bytes = await synthesize_sarvam(text[:500], req.lang, req.char, req.speed)
                    media_type = "audio/wav"
                except Exception as s_exc:
                    raise HTTPException(status_code=502, detail=f"TTS failed: {exc} | {s_exc}") from s_exc
            else:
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


@app.get("/google56e3aa9d38dcb3eb.html")
async def google_site_verify():
    return Response("google-site-verification: google56e3aa9d38dcb3eb.html", media_type="text/html")

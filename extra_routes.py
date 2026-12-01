import base64
import hashlib
import hmac
import io
import os
import re
import smtplib
import uuid
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
from typing import Any, Literal

import httpx
from fastapi import APIRouter, Depends, Header, HTTPException, Request
from pydantic import BaseModel, Field

extra_router = APIRouter(tags=["awaazlab-extra"])

SUPABASE_URL = "".join(os.getenv("SUPABASE_URL", "").split()).rstrip("/")
SUPABASE_ANON_KEY = "".join(os.getenv("SUPABASE_ANON_KEY", "").split())
SUPABASE_SERVICE_ROLE_KEY = "".join(os.getenv("SUPABASE_SERVICE_ROLE_KEY", "").split())
RAZORPAY_KEY_ID = "".join(os.getenv("RAZORPAY_KEY_ID", "").split())
RAZORPAY_KEY_SECRET = "".join(os.getenv("RAZORPAY_KEY_SECRET", "").split())
ADMIN_EMAILS = {
    e.strip().lower()
    for e in os.getenv("ADMIN_EMAIL", "").split(",")
    if e.strip()
}

SMTP_HOST = os.getenv("SMTP_HOST", "smtp.gmail.com").strip()
SMTP_PORT = int(os.getenv("SMTP_PORT", "465") or "465")
SMTP_USER = os.getenv("SMTP_USER", os.getenv("ADMIN_EMAIL", "prathmeshchindhe2008@gmail.com").split(",")[0]).strip()
SMTP_PASS = os.getenv("SMTP_PASS", "").strip()

TEMP_MAIL_DOMAINS = {
    "mailinator.com", "tempmail.com", "10minutemail.com", "guerrillamail.com",
    "yopmail.com", "trashmail.com", "throwawaymail.com", "getnada.com",
    "sharklasers.com", "dispostable.com", "fakeinbox.com", "maildrop.cc",
}

RASHIS = [
    ("Mesha (Aries)", "Mangala (Mars)", "Chara · Fire"),
    ("Vrishabha (Taurus)", "Shukra (Venus)", "Sthira · Earth"),
    ("Mithuna (Gemini)", "Budha (Mercury)", "Dwiswabhava · Air"),
    ("Karka (Cancer)", "Chandra (Moon)", "Chara · Water"),
    ("Simha (Leo)", "Surya (Sun)", "Sthira · Fire"),
    ("Kanya (Virgo)", "Budha (Mercury)", "Dwiswabhava · Earth"),
    ("Tula (Libra)", "Shukra (Venus)", "Chara · Air"),
    ("Vrishchika (Scorpio)", "Mangala (Mars)", "Sthira · Water"),
    ("Dhanu (Sagittarius)", "Guru (Jupiter)", "Dwiswabhava · Fire"),
    ("Makara (Capricorn)", "Shani (Saturn)", "Chara · Earth"),
    ("Kumbha (Aquarius)", "Shani (Saturn)", "Sthira · Air"),
    ("Meena (Pisces)", "Guru (Jupiter)", "Dwiswabhava · Water"),
]


def _sb_headers() -> dict[str, str]:
    return {
        "apikey": SUPABASE_SERVICE_ROLE_KEY,
        "Authorization": f"Bearer {SUPABASE_SERVICE_ROLE_KEY}",
        "Content-Type": "application/json",
    }


async def _get_settings_data() -> dict[str, Any]:
    try:
        async with httpx.AsyncClient(timeout=8.0) as client:
            r = await client.get(
                f"{SUPABASE_URL}/rest/v1/site_settings",
                params={"id": "eq.1", "select": "data"},
                headers=_sb_headers(),
            )
            if r.status_code == 200 and r.json():
                return r.json()[0].get("data") or {}
    except Exception:
        pass
    return {}


async def _save_settings_data(data: dict[str, Any]) -> None:
    async with httpx.AsyncClient(timeout=10.0) as client:
        r = await client.patch(
            f"{SUPABASE_URL}/rest/v1/site_settings",
            params={"id": "eq.1"},
            headers=_sb_headers(),
            json={"data": data},
        )
        if r.status_code >= 400:
            await client.post(
                f"{SUPABASE_URL}/rest/v1/site_settings",
                headers=_sb_headers(),
                json={"id": 1, "data": data},
            )


async def _auth_user(authorization: str = Header(default="")) -> dict:
    if not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Please sign in first")
    token = authorization.removeprefix("Bearer ").strip()
    async with httpx.AsyncClient(timeout=10.0) as client:
        r = await client.get(
            f"{SUPABASE_URL}/auth/v1/user",
            headers={"apikey": SUPABASE_ANON_KEY, "Authorization": f"Bearer {token}"},
        )
    if r.status_code != 200:
        raise HTTPException(status_code=401, detail="Session expired, please sign in again")
    return r.json()


async def _require_admin(user: dict = Depends(_auth_user)) -> dict:
    email = (user.get("email") or "").lower()
    if email in ADMIN_EMAILS:
        return user
    async with httpx.AsyncClient(timeout=8.0) as client:
        r = await client.get(
            f"{SUPABASE_URL}/rest/v1/user_usage",
            params={"user_id": f"eq.{user['id']}", "select": "is_admin"},
            headers=_sb_headers(),
        )
        if r.status_code == 200 and r.json() and r.json()[0].get("is_admin"):
            return user
    raise HTTPException(status_code=403, detail="Admin access required")


def _ref_code_for(user_id: str) -> str:
    h = hashlib.sha256(user_id.encode()).hexdigest()[:6].upper()
    return f"AL-{h}"


# ---------------- AFFILIATE & CREATOR PAYOUTS ----------------

class ClaimReferralReq(BaseModel):
    ref_code: str = Field(..., min_length=3, max_length=24)
    mode: Literal["user", "creator"] = "user"
    device_hash: str = Field(default="", max_length=120)


class PayoutMethodReq(BaseModel):
    payout_method: Literal["bank", "upi"]
    bank_holder: str = Field(default="", max_length=80)
    bank_account: str = Field(default="", max_length=32)
    bank_ifsc: str = Field(default="", max_length=20)
    upi_id: str = Field(default="", max_length=80)


class WithdrawReq(BaseModel):
    amount_inr: int = Field(..., ge=200, le=100000)
    method: Literal["bank", "upi"] = "upi"


class AdminPayoutDecisionReq(BaseModel):
    status: Literal["approved", "rejected"]
    note: str = Field(default="", max_length=200)


@extra_router.get("/api/affiliate/me")
async def affiliate_me(user: dict = Depends(_auth_user)):
    uid = user["id"]
    email = user.get("email", "")
    code = _ref_code_for(uid)
    data = await _get_settings_data()
    creators = data.get("_creators") or {}
    referrals = data.get("_referrals") or []
    payouts = data.get("_payouts") or []

    profile = creators.get(uid) or {
        "user_id": uid,
        "email": email,
        "bank_holder": "",
        "bank_account": "",
        "bank_ifsc": "",
        "upi_id": "",
        "payout_method": "upi",
        "last_method_edit_at": None,
    }
    my_refs = [r for r in referrals if r.get("referrer_code") == code]
    my_payouts = [p for p in payouts if p.get("user_id") == uid]

    total_comm = sum(int(r.get("commission_inr", 0) or 0) for r in my_refs)
    total_chars = sum(int(r.get("reward_chars", 0) or 0) for r in my_refs)
    paid_or_pending = sum(
        int(p.get("amount_inr", 0) or 0)
        for p in my_payouts
        if p.get("status") in ("pending", "approved")
    )
    available_inr = max(0, total_comm - paid_or_pending)

    can_edit = True
    next_edit_at = None
    last_edit = profile.get("last_method_edit_at")
    if last_edit:
        try:
            dt = datetime.fromisoformat(last_edit.replace("Z", "+00:00"))
            unlock_dt = dt + timedelta(days=30)
            if datetime.now(timezone.utc) < unlock_dt:
                can_edit = False
                next_edit_at = unlock_dt.isoformat()
        except Exception:
            pass

    return {
        "referral_code": code,
        "user_link": f"https://awaazlabs.in/?ref={code}&m=user",
        "creator_link": f"https://awaazlabs.in/?ref={code}&m=creator",
        "total_referrals": len(my_refs),
        "bonus_chars_earned": total_chars,
        "total_commission_inr": total_comm,
        "available_inr": available_inr,
        "profile": profile,
        "can_edit_method": can_edit,
        "next_edit_at": next_edit_at,
        "creator_status": profile.get("creator_status", "none"),
        "creator_info": profile.get("creator_info", {}),
        "payouts": list(reversed(my_payouts)),
        "recent_referrals": [
            {
                "email": (r.get("referred_email", "")[:3] + "***@" + r.get("referred_email", "").split("@")[-1]) if "@" in r.get("referred_email", "") else "User",
                "mode": r.get("mode", "user"),
                "reward_chars": r.get("reward_chars", 0),
                "commission_inr": r.get("commission_inr", 0),
                "status": r.get("status", "credited"),
                "created_at": str(r.get("created_at", ""))[:10],
            }
            for r in reversed(my_refs[-20:])
        ],
    }


@extra_router.post("/api/affiliate/claim")
async def claim_referral(body: ClaimReferralReq, request: Request, user: dict = Depends(_auth_user)):
    uid = user["id"]
    email = (user.get("email") or "").lower()
    domain = email.split("@")[-1] if "@" in email else ""
    if domain in TEMP_MAIL_DOMAINS:
        raise HTTPException(status_code=400, detail="Temporary email domains are not eligible for referral rewards.")

    my_code = _ref_code_for(uid)
    code = body.ref_code.strip().upper()
    if code == my_code:
        raise HTTPException(status_code=400, detail="Self-referral is not allowed.")

    ip = request.client.host if request.client else ""
    today = datetime.now(timezone.utc).date().isoformat()
    data = await _get_settings_data()
    referrals = data.setdefault("_referrals", [])

    if any(r.get("referred_id") == uid for r in referrals):
        return {"ok": True, "already_claimed": True}

    if body.device_hash and any(r.get("device_hash") == body.device_hash for r in referrals):
        raise HTTPException(status_code=429, detail="This device has already claimed a referral reward.")

    ip_today = [r for r in referrals if r.get("ip_addr") == ip and str(r.get("created_at", "")).startswith(today)]
    if ip and len(ip_today) >= 4:
        raise HTTPException(status_code=429, detail="Daily IP referral limit reached.")

    reward_chars = 2500 if body.mode == "user" else 500
    commission_inr = 30 if body.mode == "creator" else 0
    referrals.append({
        "id": str(uuid.uuid4()),
        "referrer_code": code,
        "referred_id": uid,
        "referred_email": email,
        "mode": body.mode,
        "reward_chars": reward_chars,
        "commission_inr": commission_inr,
        "status": "credited",
        "device_hash": body.device_hash,
        "ip_addr": ip,
        "created_at": datetime.now(timezone.utc).isoformat(),
    })
    await _save_settings_data(data)
    return {"ok": True, "reward_chars": reward_chars, "mode": body.mode}


@extra_router.post("/api/affiliate/method")
async def save_payout_method(body: PayoutMethodReq, user: dict = Depends(_auth_user)):
    uid = user["id"]
    email = user.get("email", "")
    if body.payout_method == "bank":
        if not body.bank_holder.strip() or not body.bank_account.strip() or not body.bank_ifsc.strip():
            raise HTTPException(status_code=400, detail="Please enter Bank Holder Name, Account Number, and IFSC code.")
    else:
        if not body.upi_id.strip() or "@" not in body.upi_id:
            raise HTTPException(status_code=400, detail="Please enter a valid UPI ID (e.g. name@upi).")

    data = await _get_settings_data()
    creators = data.setdefault("_creators", {})
    existing = creators.get(uid) or {}
    last_edit = existing.get("last_method_edit_at")
    if last_edit:
        try:
            dt = datetime.fromisoformat(last_edit.replace("Z", "+00:00"))
            unlock_dt = dt + timedelta(days=30)
            if datetime.now(timezone.utc) < unlock_dt:
                raise HTTPException(
                    status_code=429,
                    detail=f"Payout method can only be edited once every 30 days. Next edit allowed on {unlock_dt.strftime('%d %b %Y')}.",
                )
        except HTTPException:
            raise
        except Exception:
            pass

    now_iso = datetime.now(timezone.utc).isoformat()
    creators[uid] = {
        "user_id": uid,
        "email": email,
        "payout_method": body.payout_method,
        "bank_holder": body.bank_holder.strip(),
        "bank_account": body.bank_account.strip(),
        "bank_ifsc": body.bank_ifsc.strip().upper(),
        "upi_id": body.upi_id.strip(),
        "last_method_edit_at": now_iso,
    }
    await _save_settings_data(data)
    return {"ok": True, "profile": creators[uid]}


@extra_router.post("/api/affiliate/withdraw")
async def request_withdrawal(body: WithdrawReq, user: dict = Depends(_auth_user)):
    uid = user["id"]
    email = user.get("email", "")
    code = _ref_code_for(uid)
    data = await _get_settings_data()
    creators = data.get("_creators") or {}
    profile = creators.get(uid) or {}
    if body.method == "bank" and not profile.get("bank_account"):
        raise HTTPException(status_code=400, detail="Please save your Bank Account details first.")
    if body.method == "upi" and not profile.get("upi_id"):
        raise HTTPException(status_code=400, detail="Please save your UPI ID first.")

    referrals = data.get("_referrals") or []
    payouts = data.setdefault("_payouts", [])
    total_comm = sum(int(r.get("commission_inr", 0) or 0) for r in referrals if r.get("referrer_code") == code)
    used = sum(int(p.get("amount_inr", 0) or 0) for p in payouts if p.get("user_id") == uid and p.get("status") in ("pending", "approved"))
    avail = max(0, total_comm - used)
    if body.amount_inr > avail:
        raise HTTPException(status_code=400, detail=f"Available commission balance is ₹{avail}. Minimum withdrawal is ₹200.")

    details = (
        {"bank_holder": profile.get("bank_holder"), "bank_account": profile.get("bank_account"), "bank_ifsc": profile.get("bank_ifsc")}
        if body.method == "bank"
        else {"upi_id": profile.get("upi_id")}
    )
    req_obj = {
        "id": str(uuid.uuid4())[:8].upper(),
        "user_id": uid,
        "email": email,
        "amount_inr": body.amount_inr,
        "method": body.method,
        "details": details,
        "status": "pending",
        "admin_note": "",
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    payouts.append(req_obj)
    await _save_settings_data(data)
    return {"ok": True, "request": req_obj}



class CreatorVerifyReq(BaseModel):
    platform: str = Field(..., min_length=2, max_length=40)
    custom_platform: str = Field(default="", max_length=40)
    channel_name: str = Field(..., min_length=2, max_length=80)
    channel_url: str = Field(..., min_length=5, max_length=240)
    followers: str = Field(default="0", max_length=30)


class AdminCreatorDecisionReq(BaseModel):
    status: Literal["verified", "rejected"]


@extra_router.post("/api/affiliate/verify-creator")
async def apply_creator_verify(body: CreatorVerifyReq, user: dict = Depends(_auth_user)):
    uid = user["id"]
    email = user.get("email", "")
    plat = body.custom_platform.strip() if body.platform == "Other" and body.custom_platform.strip() else body.platform
    data = await _get_settings_data()
    creators = data.setdefault("_creators", {})
    prof = creators.setdefault(uid, {"user_id": uid, "email": email, "payout_method": "upi"})
    prof["email"] = email
    prof["creator_status"] = "pending"
    prof["creator_info"] = {
        "platform": plat,
        "channel_name": body.channel_name.strip(),
        "channel_url": body.channel_url.strip(),
        "followers": body.followers.strip(),
        "applied_at": datetime.now(timezone.utc).isoformat(),
    }
    await _save_settings_data(data)
    return {"ok": True, "creator_status": "pending", "creator_info": prof["creator_info"]}


@extra_router.post("/api/admin/creators/{target_uid}/verify")
async def admin_verify_creator(target_uid: str, body: AdminCreatorDecisionReq, _admin: dict = Depends(_require_admin)):
    data = await _get_settings_data()
    creators = data.get("_creators") or {}
    prof = creators.get(target_uid)
    if not prof:
        raise HTTPException(status_code=404, detail="Creator profile not found")
    prof["creator_status"] = body.status
    await _save_settings_data(data)
    return {"ok": True, "creator_status": body.status}

@extra_router.get("/api/admin/payouts")
async def admin_list_payouts(_admin: dict = Depends(_require_admin)):
    data = await _get_settings_data()
    creators = data.get("_creators") or {}
    verifs = [c for c in creators.values() if c.get("creator_status") in ("pending", "verified", "rejected")]
    return {
        "payouts": list(reversed(data.get("_payouts") or [])),
        "puranverse_orders": list(reversed(data.get("_pv_orders") or [])),
        "creator_verifications": list(reversed(verifs)),
        "referrals": list(reversed((data.get("_referrals") or [])[-30:])),
    }


@extra_router.post("/api/admin/payouts/{req_id}/decide")
async def admin_decide_payout(req_id: str, body: AdminPayoutDecisionReq, _admin: dict = Depends(_require_admin)):
    data = await _get_settings_data()
    payouts = data.get("_payouts") or []
    target = next((p for p in payouts if p.get("id") == req_id), None)
    if not target:
        raise HTTPException(status_code=404, detail="Payout request not found")
    target["status"] = body.status
    target["admin_note"] = body.note or ("Payment verified & sent" if body.status == "approved" else "Rejected by admin")
    target["updated_at"] = datetime.now(timezone.utc).isoformat()
    await _save_settings_data(data)
    return {"ok": True, "payout": target}


# ---------------- THE PURAN VERSE (COURSE + SADE SATI + KUNDALI + PDF + SMTP) ----------------

class CalcAstroReq(BaseModel):
    type: Literal["sade_sati", "kundali"]
    name: str = Field(..., min_length=1, max_length=80)
    dob: str = Field(..., min_length=4, max_length=20)
    tob: str = Field(default="06:30", max_length=12)
    city: str = Field(default="Pune, India", max_length=80)
    rashi_idx: int | None = Field(default=None, ge=0, le=11)


class PVOrderReq(BaseModel):
    item_type: Literal["course", "sade_sati", "kundali"]
    meta: dict[str, Any] = Field(default_factory=dict)


class PVVerifyReq(BaseModel):
    item_type: Literal["course", "sade_sati", "kundali"]
    razorpay_order_id: str
    razorpay_payment_id: str
    razorpay_signature: str
    meta: dict[str, Any] = Field(default_factory=dict)


def _compute_vedic(req: CalcAstroReq) -> dict[str, Any]:
    seed = sum(ord(c) for c in f"{req.name.lower()}|{req.dob}|{req.city.lower()}|{req.tob}")
    rashi_idx = req.rashi_idx if req.rashi_idx is not None else (seed % 12)
    rashi_name, lord, nature = RASHIS[rashi_idx]

    # Saturn transit in Meena (11)
    diff = (11 - rashi_idx + 12) % 12
    if diff == 11:
        phase = "1st Charan (Rising Phase)"
        impact = "New responsibilities, long-term career restructuring, and mindful expense control."
    elif diff == 0:
        phase = "2nd Charan (Peak Phase)"
        impact = "Peak karmic testing, deep spiritual maturity, patience in decisions, and steady discipline."
    elif diff == 1:
        phase = "3rd Charan (Setting Phase)"
        impact = "Relief begins, delayed rewards manifest, and family/financial stability improves."
    else:
        phase = "Clear Transit (No Active Sade Sati)"
        impact = "Shani is outside your 12th/1st/2nd Moon houses; favourable window for growth and learning."

    lagna_idx = (rashi_idx + (seed % 5) + 1) % 12
    lagna_name = RASHIS[lagna_idx][0]
    nakshatras = ["Ashwini", "Rohini", "Mrigashira", "Pushya", "Magha", "Hasta", "Swati", "Anuradha", "Mula", "Shravana", "Revati"]
    nakshatra = nakshatras[seed % len(nakshatras)]
    dasha_lords = ["Shani Mahadasha", "Budha Mahadasha", "Ketu Mahadasha", "Shukra Mahadasha", "Guru Mahadasha"]
    dasha = dasha_lords[(seed // 3) % len(dasha_lords)]

    if req.type == "sade_sati":
        preview_lines = [
            f"Name: {req.name} | DOB: {req.dob}",
            f"Janma Rashi (Moon Sign): {rashi_name} · Lord: {lord}",
            f"Current Shani Transit (Meena): {phase}",
            f"Key Effect: {impact}",
            "Remedy Preview: Saturday sesame oil lamp & Hanuman Chalisa recitation.",
            "Unlock full 6-page Sade Sati PDF with exact date windows & Vedic remedies below.",
        ]
    else:
        preview_lines = [
            f"Name: {req.name} | Birth: {req.dob} at {req.tob} ({req.city})",
            f"Lagna (Ascendant): {lagna_name} | Janma Rashi: {rashi_name}",
            f"Janma Nakshatra: {nakshatra} | Active Period: {dasha}",
            f"Shani Status: {phase} — {impact}",
            "Planetary Highlights: Guru & Budha support career, study & wealth yoga.",
            "Unlock full Janma Kundali PDF (12-House Lagna Chart + Dasha + Remedies) below.",
        ]

    return {
        "type": req.type,
        "name": req.name,
        "dob": req.dob,
        "tob": req.tob,
        "city": req.city,
        "rashi_idx": rashi_idx,
        "rashi": rashi_name,
        "lord": lord,
        "nature": nature,
        "lagna": lagna_name,
        "nakshatra": nakshatra,
        "dasha": dasha,
        "phase": phase,
        "impact": impact,
        "preview_lines": preview_lines,
    }


def _safe_ascii(text: str) -> str:
    return text.encode("latin-1", "replace").decode("latin-1")


def _build_pdf_bytes(item_type: str, computed: dict[str, Any], email: str) -> bytes:
    try:
        from fpdf import FPDF
        pdf = FPDF()
        pdf.set_auto_page_break(auto=True, margin=15)
        pdf.add_page()
        pdf.set_fill_color(30, 27, 75)
        pdf.rect(0, 0, 210, 34, "F")
        pdf.set_text_color(255, 255, 255)
        pdf.set_font("Helvetica", "B", 18)
        title = {
            "sade_sati": "The Puran Verse - Shani Sade Sati Report",
            "kundali": "The Puran Verse - Janma Kundali Report",
            "course": "Grey Face Storytelling Course - Welcome Kit",
        }[item_type]
        pdf.set_xy(14, 10)
        pdf.cell(0, 10, _safe_ascii(title), ln=True)
        pdf.set_font("Helvetica", "", 10)
        pdf.set_x(14)
        pdf.cell(0, 6, _safe_ascii(f"Issued to: {email} | Powered by AwaazLab (awaazlabs.in)"), ln=True)

        pdf.set_text_color(15, 23, 42)
        pdf.set_y(44)
        if item_type == "course":
            lines = [
                ("Course", "Grey Face Storytelling Course (20 Lessons + Templates)"),
                ("Status", "ACTIVE & ENROLLED"),
                ("Module 1-5", "Moody monochrome silhouettes, expressive scenes & parallax depth"),
                ("Module 6-12", "Word-synced subtitles, atmospheric color grading & epic SFX mixing"),
                ("Module 13-20", "Starter project, setup scripts & copy-paste viral prompt library"),
                ("Support", "Contact prathmeshchindhe2008@gmail.com for private community access."),
            ]
        else:
            lines = [
                ("Name", computed.get("name", "")),
                ("Birth Details", f"{computed.get('dob', '')} | {computed.get('tob', '')} | {computed.get('city', '')}"),
                ("Janma Rashi", f"{computed.get('rashi', '')} (Lord: {computed.get('lord', '')})"),
                ("Lagna & Nakshatra", f"{computed.get('lagna', '')} | {computed.get('nakshatra', '')}"),
                ("Active Dasha", computed.get("dasha", "")),
                ("Shani Transit (Meena)", computed.get("phase", "")),
                ("Karmic Analysis", computed.get("impact", "")),
                ("Vedic Remedies", "1. Light sesame oil diya on Saturdays. 2. Chant Om Sham Shanicharaya Namah (108x). 3. Donate black til or urad dal to needy."),
                ("Career & Finance", "Disciplined long-term execution brings steady compounding gains over the next 18 months."),
            ]

        for k, v in lines:
            pdf.set_font("Helvetica", "B", 11)
            pdf.cell(52, 8, _safe_ascii(f"{k}:"), border=0)
            pdf.set_font("Helvetica", "", 11)
            pdf.multi_cell(0, 8, _safe_ascii(str(v)))
            pdf.ln(1)

        out = pdf.output()
        return bytes(out) if isinstance(out, (bytes, bytearray)) else out.encode("latin-1")
    except Exception:
        from PIL import Image, ImageDraw
        img = Image.new("RGB", (800, 1000), (248, 250, 252))
        d = ImageDraw.Draw(img)
        d.text((40, 40), f"The Puran Verse - {item_type.upper()}", fill=(30, 27, 75))
        d.text((40, 90), f"Issued to: {email}", fill=(15, 23, 42))
        buf = io.BytesIO()
        img.save(buf, format="PDF")
        return buf.getvalue()


def _send_pdf_email(to_email: str, item_type: str, pdf_bytes: bytes) -> bool:
    if not SMTP_PASS or not to_email:
        return False
    try:
        msg = EmailMessage()
        subjects = {
            "sade_sati": "Your Full Shani Sade Sati PDF Report — The Puran Verse",
            "kundali": "Your Full Janma Kundali PDF Report — The Puran Verse",
            "course": "Welcome to Grey Face Storytelling Course — AwaazLab",
        }
        msg["Subject"] = subjects.get(item_type, "Your AwaazLab Report")
        msg["From"] = SMTP_USER
        msg["To"] = to_email
        msg.set_content(
            "Namaste!\n\nThank you for your order on AwaazLab / The Puran Verse.\n"
            "Your complete PDF report is attached to this email.\n\n"
            "Warm regards,\nAwaazLab (https://awaazlabs.in)"
        )
        msg.add_attachment(
            pdf_bytes,
            maintype="application",
            subtype="pdf",
            filename=f"awaazlab-{item_type}-report.pdf",
        )
        with smtplib.SMTP_SSL(SMTP_HOST, SMTP_PORT, timeout=12) as srv:
            srv.login(SMTP_USER, SMTP_PASS)
            srv.send_message(msg)
        return True
    except Exception:
        return False


@extra_router.post("/api/puranverse/calculate")
async def puranverse_calculate(req: CalcAstroReq):
    return _compute_vedic(req)


async def _pv_price_inr(item_type: str) -> int:
    defaults = {"course": 399, "sade_sati": 21, "kundali": 101}
    data = await _get_settings_data()
    pv = data.get("puranverse") or {}
    key_map = {"course": "coursePrice", "sade_sati": "sadeSatiPrice", "kundali": "kundaliPrice"}
    val = pv.get(key_map[item_type])
    try:
        if val and int(val) > 0:
            return int(val)
    except Exception:
        pass
    return defaults[item_type]


@extra_router.post("/api/puranverse/create-order")
async def puranverse_create_order(body: PVOrderReq, user: dict = Depends(_auth_user)):
    amount_inr = await _pv_price_inr(body.item_type)
    if not RAZORPAY_KEY_ID or not RAZORPAY_KEY_SECRET:
        raise HTTPException(status_code=500, detail="Razorpay keys not configured")
    async with httpx.AsyncClient(timeout=10.0) as client:
        r = await client.post(
            "https://api.razorpay.com/v1/orders",
            auth=(RAZORPAY_KEY_ID, RAZORPAY_KEY_SECRET),
            json={
                "amount": amount_inr * 100,
                "currency": "INR",
                "notes": {"item_type": body.item_type, "user_id": user["id"], "email": user.get("email", "")},
            },
        )
    if r.status_code not in (200, 201):
        raise HTTPException(status_code=502, detail="Failed to create Razorpay order")
    order = r.json()
    return {
        "order_id": order["id"],
        "amount": amount_inr * 100,
        "amount_inr": amount_inr,
        "currency": "INR",
        "key_id": RAZORPAY_KEY_ID,
        "email": user.get("email", ""),
    }


@extra_router.post("/api/puranverse/verify-and-send")
async def puranverse_verify_and_send(body: PVVerifyReq, user: dict = Depends(_auth_user)):
    expected = hmac.new(
        RAZORPAY_KEY_SECRET.encode(),
        f"{body.razorpay_order_id}|{body.razorpay_payment_id}".encode(),
        hashlib.sha256,
    ).hexdigest()
    if not hmac.compare_digest(expected, body.razorpay_signature):
        raise HTTPException(status_code=400, detail="Invalid Razorpay signature")

    email = user.get("email", "")
    amount_inr = await _pv_price_inr(body.item_type)
    computed = {}
    if body.item_type in ("sade_sati", "kundali"):
        calc_req = CalcAstroReq(
            type=body.item_type,
            name=str(body.meta.get("name") or email.split("@")[0] or "Seeker"),
            dob=str(body.meta.get("dob") or "1998-01-01"),
            tob=str(body.meta.get("tob") or "06:30"),
            city=str(body.meta.get("city") or "Pune, India"),
            rashi_idx=body.meta.get("rashi_idx"),
        )
        computed = _compute_vedic(calc_req)

    pdf_bytes = _build_pdf_bytes(body.item_type, computed, email)
    email_sent = _send_pdf_email(email, body.item_type, pdf_bytes)

    data = await _get_settings_data()
    orders = data.setdefault("_pv_orders", [])
    orders.append({
        "id": str(uuid.uuid4())[:8].upper(),
        "user_id": user["id"],
        "email": email,
        "item_type": body.item_type,
        "amount_inr": amount_inr,
        "payment_id": body.razorpay_payment_id,
        "email_sent": email_sent,
        "created_at": datetime.now(timezone.utc).isoformat(),
    })
    await _save_settings_data(data)

    return {
        "ok": True,
        "item_type": body.item_type,
        "email_sent": email_sent,
        "email": email,
        "pdf_b64": base64.b64encode(pdf_bytes).decode("ascii"),
        "filename": f"awaazlab-{body.item_type}-report.pdf",
    }


# ---------------- ZARA TIMER & ADMIN CONTROL ----------------

class ZaraConfigReq(BaseModel):
    active_mins: int = Field(60, ge=5, le=1440)
    lock_hours: int = Field(5, ge=1, le=72)
    login_required: bool = True


@extra_router.get("/api/zara/status")
async def zara_status(user: dict = Depends(_auth_user)):
    uid = user["id"]
    email = (user.get("email") or "").lower()
    is_admin = email in ADMIN_EMAILS
    data = await _get_settings_data()
    cfg = data.get("_zara_cfg") or {"active_mins": 60, "lock_hours": 5, "login_required": True}
    if is_admin:
        return {"is_admin": True, "unlimited": True, "rem_secs": 999999, "lock_secs": 0, "cfg": cfg}

    timers = data.setdefault("_zara_timers", {})
    rec = timers.get(uid)
    now = datetime.now(timezone.utc)
    if not rec:
        rec = {"email": email, "window_start": now.isoformat(), "lock_until": None}
        timers[uid] = rec
        await _save_settings_data(data)

    active_secs = int(cfg.get("active_mins", 60)) * 60
    lock_hrs = int(cfg.get("lock_hours", 5))
    lock_until = rec.get("lock_until")
    if lock_until:
        try:
            lu = datetime.fromisoformat(lock_until.replace("Z", "+00:00"))
            if now < lu:
                return {"is_admin": False, "unlimited": False, "rem_secs": 0, "lock_secs": int((lu - now).total_seconds()), "cfg": cfg}
            rec["window_start"] = now.isoformat()
            rec["lock_until"] = None
            await _save_settings_data(data)
        except Exception:
            pass

    ws = datetime.fromisoformat(rec["window_start"].replace("Z", "+00:00"))
    elapsed = int((now - ws).total_seconds())
    if elapsed >= active_secs:
        lu = now + timedelta(hours=lock_hrs)
        rec["lock_until"] = lu.isoformat()
        await _save_settings_data(data)
        return {"is_admin": False, "unlimited": False, "rem_secs": 0, "lock_secs": lock_hrs * 3600, "cfg": cfg}

    return {"is_admin": False, "unlimited": False, "rem_secs": active_secs - elapsed, "lock_secs": 0, "cfg": cfg}


@extra_router.get("/api/admin/zara-control")
async def admin_get_zara_control(_admin: dict = Depends(_require_admin)):
    data = await _get_settings_data()
    cfg = data.get("_zara_cfg") or {"active_mins": 60, "lock_hours": 5, "login_required": True}
    timers = data.get("_zara_timers") or {}
    return {"cfg": cfg, "timers": [{"user_id": k, **v} for k, v in timers.items()]}


@extra_router.put("/api/admin/zara-control")
async def admin_set_zara_control(body: ZaraConfigReq, _admin: dict = Depends(_require_admin)):
    data = await _get_settings_data()
    data["_zara_cfg"] = body.model_dump()
    await _save_settings_data(data)
    return {"ok": True, "cfg": data["_zara_cfg"]}


@extra_router.post("/api/admin/zara-unlock/{target_uid}")
async def admin_unlock_zara_user(target_uid: str, _admin: dict = Depends(_require_admin)):
    data = await _get_settings_data()
    timers = data.get("_zara_timers") or {}
    if target_uid in timers:
        timers[target_uid]["window_start"] = datetime.now(timezone.utc).isoformat()
        timers[target_uid]["lock_until"] = None
        await _save_settings_data(data)
    return {"ok": True}

@extra_router.get("/api/admin/live-bundle")
async def admin_live_bundle(_admin: dict = Depends(_require_admin)):
    import asyncio
    async with httpx.AsyncClient(timeout=8.0) as client:
        s_task = client.get(f"{SUPABASE_URL}/rest/v1/site_settings", params={"id": "eq.1", "select": "data"}, headers=_sb_headers())
        u_task = client.get(f"{SUPABASE_URL}/rest/v1/user_usage", params={"select": "*", "order": "usage_date.desc"}, headers=_sb_headers())
        t_task = client.get(f"{SUPABASE_URL}/rest/v1/subscriptions", params={"select": "*", "order": "created_at.desc"}, headers=_sb_headers())
        s_res, u_res, t_res = await asyncio.gather(s_task, u_task, t_task, return_exceptions=True)

    data = s_res.json()[0].get("data") or {} if not isinstance(s_res, Exception) and s_res.status_code == 200 and s_res.json() else {}
    users = u_res.json() if not isinstance(u_res, Exception) and u_res.status_code == 200 else []
    txs = t_res.json() if not isinstance(t_res, Exception) and t_res.status_code == 200 else []
    rev = sum(int(t.get("amount_inr", 0) or 0) for t in txs if t.get("status") in ("captured", "paid", "active"))

    creators = data.get("_creators") or {}
    verifs = [c for c in creators.values() if c.get("creator_status") in ("pending", "verified", "rejected")]
    cfg = data.get("_zara_cfg") or {"active_mins": 60, "lock_hours": 5, "login_required": True}
    timers = [{"user_id": k, **v} for k, v in (data.get("_zara_timers") or {}).items()]

    return {
        "users": users,
        "total_revenue_inr": rev,
        "payouts": list(reversed(data.get("_payouts") or [])),
        "puranverse_orders": list(reversed(data.get("_pv_orders") or [])),
        "creator_verifications": list(reversed(verifs)),
        "referrals": list(reversed((data.get("_referrals") or [])[-30:])),
        "zara_cfg": cfg,
        "zara_timers": timers,
        "settings": {k: v for k, v in data.items() if not str(k).startswith("_")},
    }

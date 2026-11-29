import hashlib
import hmac
import os
import re

import httpx
from fastapi import APIRouter, Depends, Header, HTTPException, Request
from pydantic import BaseModel

router = APIRouter(prefix="/api/payments", tags=["razorpay"])

RAZORPAY_KEY_ID = "".join(os.getenv("RAZORPAY_KEY_ID", "").split())
RAZORPAY_KEY_SECRET = "".join(os.getenv("RAZORPAY_KEY_SECRET", "").split())
RAZORPAY_WEBHOOK_SECRET = "".join(os.getenv("RAZORPAY_WEBHOOK_SECRET", "").split())
SUPABASE_URL = "".join(os.getenv("SUPABASE_URL", "").split()).rstrip("/")
SUPABASE_ANON_KEY = "".join(os.getenv("SUPABASE_ANON_KEY", "").split())
SUPABASE_SERVICE_ROLE_KEY = "".join(os.getenv("SUPABASE_SERVICE_ROLE_KEY", "").split())


class CreateOrderReq(BaseModel):
    plan: str


class VerifyPaymentReq(BaseModel):
    plan: str
    razorpay_order_id: str
    razorpay_payment_id: str
    razorpay_signature: str


def sb_headers() -> dict[str, str]:
    return {
        "apikey": SUPABASE_SERVICE_ROLE_KEY,
        "Authorization": f"Bearer {SUPABASE_SERVICE_ROLE_KEY}",
        "Content-Type": "application/json",
    }


async def get_plan_amount_paise(plan_key: str) -> int:
    defaults = {"pro": 9900, "yearly": 99900}
    try:
        async with httpx.AsyncClient(timeout=8.0) as client:
            resp = await client.get(
                f"{SUPABASE_URL}/rest/v1/site_settings",
                params={"id": "eq.1", "select": "data"},
                headers=sb_headers(),
            )
            if resp.status_code == 200 and resp.json():
                plans = resp.json()[0]["data"].get("plans", {})
                p = plans.get(plan_key)
                if p:
                    digits = re.sub(r"[^0-9]", "", str(p.get("price", "0")))
                    if digits:
                        return int(digits) * 100
    except Exception:
        pass
    return defaults.get(plan_key, 0)


async def get_auth_user(authorization: str = Header(default="")) -> dict:
    if not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Log in required before payment")
    token = authorization.removeprefix("Bearer ").strip()
    async with httpx.AsyncClient(timeout=10.0) as client:
        resp = await client.get(
            f"{SUPABASE_URL}/auth/v1/user",
            headers={"apikey": SUPABASE_ANON_KEY, "Authorization": f"Bearer {token}"},
        )
    if resp.status_code != 200:
        raise HTTPException(status_code=401, detail="Invalid or expired session")
    return resp.json()


@router.post("/create-order")
async def create_razorpay_order(body: CreateOrderReq, user: dict = Depends(get_auth_user)):
    amount = await get_plan_amount_paise(body.plan)
    if amount <= 0:
        raise HTTPException(status_code=400, detail="Invalid or free plan")
    if not RAZORPAY_KEY_ID or not RAZORPAY_KEY_SECRET:
        raise HTTPException(status_code=500, detail="Razorpay keys not configured")

    async with httpx.AsyncClient(timeout=10.0) as client:
        resp = await client.post(
            "https://api.razorpay.com/v1/orders",
            auth=(RAZORPAY_KEY_ID, RAZORPAY_KEY_SECRET),
            json={
                "amount": amount,
                "currency": "INR",
                "notes": {"plan": body.plan, "user_id": user["id"], "email": user.get("email", "")},
            },
        )
    if resp.status_code not in (200, 201):
        raise HTTPException(status_code=502, detail="Failed to create Razorpay order")
    order = resp.json()
    return {
        "order_id": order["id"],
        "amount": amount,
        "currency": "INR",
        "key_id": RAZORPAY_KEY_ID,
        "email": user.get("email", ""),
    }


@router.post("/verify")
async def verify_razorpay_payment(body: VerifyPaymentReq, user: dict = Depends(get_auth_user)):
    expected = hmac.new(
        RAZORPAY_KEY_SECRET.encode(),
        f"{body.razorpay_order_id}|{body.razorpay_payment_id}".encode(),
        hashlib.sha256,
    ).hexdigest()
    if not hmac.compare_digest(expected, body.razorpay_signature):
        raise HTTPException(status_code=400, detail="Invalid Razorpay signature")

    amount_inr = (await get_plan_amount_paise(body.plan)) // 100
    async with httpx.AsyncClient(timeout=10.0) as client:
        await client.post(
            f"{SUPABASE_URL}/rest/v1/subscriptions",
            headers=sb_headers(),
            json={
                "user_id": user["id"],
                "user_email": user.get("email", ""),
                "plan": body.plan,
                "amount_inr": amount_inr,
                "razorpay_order_id": body.razorpay_order_id,
                "razorpay_payment_id": body.razorpay_payment_id,
                "status": "captured",
            },
        )
        await client.patch(
            f"{SUPABASE_URL}/rest/v1/user_usage",
            params={"user_id": f"eq.{user['id']}"},
            headers=sb_headers(),
            json={"plan": body.plan},
        )
    return {"status": "verified", "plan": body.plan}


@router.post("/webhook")
async def razorpay_webhook(request: Request, x_razorpay_signature: str = Header(default="")):
    raw = await request.body()
    if RAZORPAY_WEBHOOK_SECRET:
        expected = hmac.new(RAZORPAY_WEBHOOK_SECRET.encode(), raw, hashlib.sha256).hexdigest()
        if not hmac.compare_digest(expected, x_razorpay_signature):
            raise HTTPException(status_code=400, detail="Invalid webhook signature")
    return {"ok": True}

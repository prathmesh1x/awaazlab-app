import hashlib
import hmac
import os
from fastapi import APIRouter, Depends, Header, HTTPException, Request
import httpx
from pydantic import BaseModel

router = APIRouter(prefix="/api/payments", tags=["razorpay"])

RAZORPAY_KEY_ID = os.getenv("RAZORPAY_KEY_ID", "")
RAZORPAY_KEY_SECRET = os.getenv("RAZORPAY_KEY_SECRET", "")
RAZORPAY_WEBHOOK_SECRET = os.getenv("RAZORPAY_WEBHOOK_SECRET", "")
SUPABASE_URL = os.getenv("SUPABASE_URL", "").rstrip("/")
SUPABASE_SERVICE_ROLE_KEY = os.getenv("SUPABASE_SERVICE_ROLE_KEY", "")

PLAN_PRICES_PAISE = {"pro": 9900, "yearly": 99900}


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


@router.post("/create-order")
async def create_razorpay_order(body: CreateOrderReq):
    amount = PLAN_PRICES_PAISE.get(body.plan)
    if not amount:
        raise HTTPException(status_code=400, detail="Invalid plan")
    if not RAZORPAY_KEY_ID or not RAZORPAY_KEY_SECRET:
        raise HTTPException(status_code=500, detail="Razorpay keys not configured")

    async with httpx.AsyncClient(timeout=10.0) as client:
        resp = await client.post(
            "https://api.razorpay.com/v1/orders",
            auth=(RAZORPAY_KEY_ID, RAZORPAY_KEY_SECRET),
            json={"amount": amount, "currency": "INR", "notes": {"plan": body.plan}},
        )
    if resp.status_code not in (200, 201):
        raise HTTPException(status_code=502, detail="Failed to create Razorpay order")
    order = resp.json()
    return {"order_id": order["id"], "amount": amount, "currency": "INR", "key_id": RAZORPAY_KEY_ID}


@router.post("/verify")
async def verify_razorpay_payment(body: VerifyPaymentReq, user_id: str = "", user_email: str = ""):
    expected = hmac.new(
        RAZORPAY_KEY_SECRET.encode(),
        f"{body.razorpay_order_id}|{body.razorpay_payment_id}".encode(),
        hashlib.sha256,
    ).hexdigest()
    if not hmac.compare_digest(expected, body.razorpay_signature):
        raise HTTPException(status_code=400, detail="Invalid Razorpay signature")

    amount_inr = PLAN_PRICES_PAISE.get(body.plan, 9900) // 100
    async with httpx.AsyncClient(timeout=10.0) as client:
        await client.post(
            f"{SUPABASE_URL}/rest/v1/subscriptions",
            headers=sb_headers(),
            json={
                "user_id": user_id or None,
                "user_email": user_email,
                "plan": body.plan,
                "amount_inr": amount_inr,
                "razorpay_order_id": body.razorpay_order_id,
                "razorpay_payment_id": body.razorpay_payment_id,
                "status": "captured",
            },
        )
        if user_id:
            await client.patch(
                f"{SUPABASE_URL}/rest/v1/user_usage",
                params={"user_id": f"eq.{user_id}"},
                headers=sb_headers(),
                json={"plan": body.plan},
            )
    return {"status": "verified", "plan": body.plan}


@router.post("/webhook")
async def razorpay_webhook(request: Request, x_razorpay_signature: str = Header(default="")):
    raw = await request.body()
    expected = hmac.new(RAZORPAY_WEBHOOK_SECRET.encode(), raw, hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, x_razorpay_signature):
        raise HTTPException(status_code=400, detail="Invalid webhook signature")
    return {"ok": True}

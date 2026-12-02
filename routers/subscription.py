from fastapi import APIRouter, Request, Depends
from fastapi.responses import HTMLResponse, RedirectResponse, JSONResponse

from dependencies import templates, get_current_user
from utils import (
    activate_stub_subscription,
    cancel_stub_subscription,
    get_storage_limit,
    get_storage_usage,
    get_subscription_status,
)

subscription_router = APIRouter(prefix="/subscription", tags=["Subscription"])


@subscription_router.get("", response_class=HTMLResponse)
async def subscription_page(request: Request, current_user: dict = Depends(get_current_user)):
    status = get_subscription_status(current_user["id"])
    usage = get_storage_usage(current_user["id"])
    limit = get_storage_limit(current_user["id"])
    return templates.TemplateResponse(request, "subscription.html", context={
        "user": current_user,
        "subscription": status,
        "storage_used": usage,
        "storage_limit": limit,
        "storage_percent": 0 if limit is None else min(100, round(usage / limit * 100, 1)) if limit else 0,
    })


@subscription_router.post("/activate")
async def activate_subscription(current_user: dict = Depends(get_current_user)):
    """Временная заглушка оплаты: активирует подписку на настроенный срок."""
    activate_stub_subscription(current_user["id"])
    return RedirectResponse("/subscription?success=activated", status_code=303)


@subscription_router.post("/cancel")
async def cancel_subscription(current_user: dict = Depends(get_current_user)):
    cancel_stub_subscription(current_user["id"])
    return RedirectResponse("/subscription?success=cancelled", status_code=303)


@subscription_router.get("/status")
async def subscription_status(current_user: dict = Depends(get_current_user)):
    status = get_subscription_status(current_user["id"])
    usage = get_storage_usage(current_user["id"])
    limit = get_storage_limit(current_user["id"])
    return JSONResponse({
        "subscription": status,
        "storage_used": usage,
        "storage_limit": limit,
        "storage_unlimited": limit is None,
    })

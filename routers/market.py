from uuid import UUID
from typing import Optional

from fastapi import APIRouter, Request, Depends, HTTPException, status, Query
from fastapi.responses import HTMLResponse, RedirectResponse
import psycopg2.extras

from dependencies import templates, require_subscription
from utils import get_db_connection

market_router = APIRouter(prefix="/market", tags=["Marketplace"])


def _asset_query() -> str:
    return """
        SELECT a.id, a.asset_type, a.title, a.description, a.cover_image_url,
               a.license_type, a.author_id, a.created_at, a.updated_at,
               a.is_published, u.username AS author_name,
               COALESCE(mp.map_image_url, cm.token_url, au.audio_url) AS content_url,
               COALESCE(mp.grid_width, 30) AS grid_width,
               COALESCE(mp.grid_height, 30) AS grid_height,
               cm.armor_class, cm.hit_points, cm.challenge_rating,
               cs.level AS spell_level, cs.school AS spell_school
        FROM marketplace_assets a
        JOIN users u ON u.id = a.author_id
        LEFT JOIN custom_maps mp ON mp.asset_id = a.id
        LEFT JOIN custom_monsters cm ON cm.asset_id = a.id
        LEFT JOIN custom_audio au ON au.asset_id = a.id
        LEFT JOIN custom_spells cs ON cs.asset_id = a.id
    """


@market_router.get("", response_class=HTMLResponse)
async def market_catalog(
        request: Request,
        q: Optional[str] = Query(None),
        license_type: Optional[str] = Query(None),
        asset_type: Optional[str] = Query(None),
        current_user: dict = Depends(require_subscription),
):
    query = _asset_query() + " WHERE a.is_published = TRUE"
    params = []
    if q:
        query += " AND (a.title ILIKE %s OR a.description ILIKE %s)"
        params.extend([f"%{q.strip()}%", f"%{q.strip()}%"])
    if license_type in {"personal", "commercial"}:
        query += " AND a.license_type = %s"
        params.append(license_type)
    if asset_type in {"map", "monster", "spell", "class", "music"}:
        query += " AND a.asset_type = %s"
        params.append(asset_type)
    query += " ORDER BY a.created_at DESC"

    with get_db_connection() as conn:
        with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            cur.execute(query, params)
            assets = cur.fetchall()
            cur.execute("SELECT asset_id FROM user_library WHERE user_id = %s", (current_user["id"],))
            library_ids = {str(row["asset_id"]) for row in cur.fetchall()}

    for asset in assets:
        asset["is_owned"] = str(asset["id"]) in library_ids or asset["author_id"] == current_user["id"]
        asset["is_author"] = asset["author_id"] == current_user["id"]

    return templates.TemplateResponse(request, "market/catalog.html", context={
        "user": current_user,
        "assets": assets,
        "search_query": q or "",
        "selected_license": license_type or "all",
        "selected_type": asset_type or "all",
    })


@market_router.get("/asset/{asset_id}", response_class=HTMLResponse)
async def asset_details(asset_id: UUID, request: Request, current_user: dict = Depends(require_subscription)):
    with get_db_connection() as conn:
        with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            cur.execute(_asset_query() + " WHERE a.id = %s AND a.is_published = TRUE", (str(asset_id),))
            asset = cur.fetchone()
            if not asset:
                raise HTTPException(status_code=404, detail="Ассет не найден или не опубликован")
            cur.execute("SELECT 1 FROM user_library WHERE user_id = %s AND asset_id = %s", (current_user["id"], str(asset_id)))
            is_owned = cur.fetchone() is not None or asset["author_id"] == current_user["id"]

    asset["is_owned"] = is_owned
    return templates.TemplateResponse(request, "market/asset_detail.html", context={
        "user": current_user,
        "asset": asset,
    })


@market_router.post("/asset/{asset_id}/add")
async def add_asset_to_library(asset_id: UUID, current_user: dict = Depends(require_subscription)):
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT author_id FROM marketplace_assets WHERE id = %s AND is_published = TRUE", (str(asset_id),))
            asset = cur.fetchone()
            if not asset:
                raise HTTPException(status_code=404, detail="Ассет не найден или не опубликован")
            cur.execute("""
                INSERT INTO user_library (user_id, asset_id, acquired_via)
                VALUES (%s, %s, 'market_free')
                ON CONFLICT (user_id, asset_id) DO NOTHING
            """, (current_user["id"], str(asset_id)))
            conn.commit()
    return RedirectResponse(f"/market/asset/{asset_id}?success=added", status_code=status.HTTP_303_SEE_OTHER)


@market_router.get("/pack/{pack_id}")
async def legacy_pack_redirect(pack_id: UUID, current_user: dict = Depends(require_subscription)):
    return RedirectResponse("/market", status_code=status.HTTP_303_SEE_OTHER)


@market_router.post("/pack/{pack_id}/buy")
async def legacy_buy_redirect(pack_id: UUID, current_user: dict = Depends(require_subscription)):
    return RedirectResponse("/market", status_code=status.HTTP_303_SEE_OTHER)

"""Brand profiles: list, read, update (each save is a new profile version)."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request

from harness.api.deps import get_conn
from harness.brand import profile
from harness.brand.palette import colors_from_logo
from harness.models import BrandProfile

router = APIRouter(tags=["brands"])


@router.get("/brands")
def list_brands(conn=Depends(get_conn)):
    return profile.list_all(conn)


@router.get("/brands/{brand_id}")
def get_brand(brand_id: str, conn=Depends(get_conn)):
    p = profile.get(conn, brand_id)
    if p is None:
        raise HTTPException(404, "brand not found")
    return p.model_dump()


@router.put("/brands/{brand_id}")
def put_brand(brand_id: str, body: BrandProfile, conn=Depends(get_conn)):
    if body.id != brand_id:
        raise HTTPException(422, {"errors": [{"field": "id", "message": "The id in the body must match the URL"}]})
    if profile.get(conn, brand_id) is None:
        raise HTTPException(404, "brand not found")
    return profile.save(conn, body).model_dump()


@router.get("/brands/{brand_id}/logo/{variant}")
def brand_logo(brand_id: str, variant: str, conn=Depends(get_conn)):
    from fastapi.responses import FileResponse
    from harness import filestore, settings
    p = profile.get(conn, brand_id)
    if p is None or variant not in ("light", "dark"):
        raise HTTPException(404, "logo not found")
    rel = p.visual.logo_light if variant == "light" else p.visual.logo_dark
    if not rel:
        raise HTTPException(404, "logo not found")
    from pathlib import Path
    path = Path(rel) if Path(rel).is_absolute() else settings.DATA / rel
    path = filestore.inside_data(path)
    if not path.exists():
        raise HTTPException(404, "logo not found")
    return FileResponse(path)


@router.post("/brands/{brand_id}/logo")
async def upload_logo(brand_id: str, request: Request, conn=Depends(get_conn)):
    """Set the brand logo from an uploaded image (PNG, JPG or WebP, up to 5 MB). Stored as PNG inside data/."""
    import io

    from PIL import Image, UnidentifiedImageError

    from harness import filestore
    brand = profile.get(conn, brand_id)
    if brand is None:
        raise HTTPException(404, "brand not found")
    body = await request.body()
    if len(body) > 5 * 2**20:
        raise HTTPException(413, {"message": "লোগো ৫ MB-এর বেশি হতে পারবে না"})
    try:
        with Image.open(io.BytesIO(body)) as im:
            im.load()
            logo = im.convert("RGBA")
    except (UnidentifiedImageError, OSError) as exc:
        raise HTTPException(422, {"message": "এটা ছবি নয়; PNG বা JPG দিন"}) from exc
    if min(logo.size) < 16:
        raise HTTPException(422, {"message": "লোগো খুব ছোট"})
    folder = filestore.brand_dir(brand_id) / "logo"
    folder.mkdir(parents=True, exist_ok=True)
    out = io.BytesIO()
    logo.save(out, "PNG")
    filestore.write_atomic(folder / "logo.png", out.getvalue())
    changes: dict = {"logo": f"brands/{brand_id}/logo/logo.png"}
    # A brand still on its starting colours takes them from its logo; colours someone chose are kept.
    colours = colors_from_logo(logo) if profile.has_starting_colours(brand) else None
    if colours:
        changes.update(colours)
    saved = profile.update_simple(conn, brand_id, changes)
    return {"brand_id": brand_id, "logo": saved.visual.logo_light, "profile_version": saved.profile_version,
            "colors_from_logo": colours}

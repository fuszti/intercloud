from fastapi import APIRouter
from app.providers import icloud as icloud_provider

router = APIRouter(prefix="/api/icloud", tags=["icloud"])


@router.get("/status")
async def status():
    return {
        "authenticated": icloud_provider.is_authenticated(),
        "two_fa_pending": icloud_provider.is_2fa_pending(),
    }


@router.get("/folders")
async def list_folders(path: str = ""):
    if not icloud_provider.is_authenticated():
        return {"error": "Not authenticated", "items": []}
    if path == "" or path == "/":
        items = await icloud_provider.list_top_level_folders()
    else:
        items = await icloud_provider.list_folder_at_path(path)
    return {"items": items}


@router.post("/reconnect")
async def reconnect():
    ok = await icloud_provider.connect()
    return {"success": ok, "two_fa_pending": icloud_provider.is_2fa_pending()}

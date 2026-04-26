from fastapi import APIRouter
from app.providers import gdrive as gdrive_provider

router = APIRouter(prefix="/api/gdrive", tags=["gdrive"])


@router.get("/status")
async def status():
    return {"authenticated": gdrive_provider.is_authenticated()}


@router.get("/folders")
async def list_folders(folder_id: str = "root"):
    if not gdrive_provider.is_authenticated():
        return {"error": "Not authenticated", "items": []}
    if folder_id == "root":
        items = await gdrive_provider.list_top_level_folders()
    else:
        items = await gdrive_provider.list_folder_by_id(folder_id)
    return {"items": items}


@router.post("/reconnect")
async def reconnect():
    ok = await gdrive_provider.connect()
    return {"success": ok}

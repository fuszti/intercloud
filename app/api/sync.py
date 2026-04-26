from fastapi import APIRouter, HTTPException
from app.sync import engine, scheduler, state

router = APIRouter(prefix="/api/sync", tags=["sync"])


@router.get("/status")
async def status():
    return {
        "running": engine.is_running(),
        "last_sync_at": engine.last_sync_at(),
        "next_run_at": scheduler.next_run_at(),
        "icloud_ok": True,
        "gdrive_ok": True,
    }


@router.post("/run")
async def run_now():
    if engine.is_running():
        return {"message": "Sync already in progress"}
    import asyncio
    asyncio.create_task(engine.sync_all_pairs())
    return {"message": "Sync started"}


@router.post("/run/{pair_id}")
async def run_pair(pair_id: int):
    pair = await state.get_pair(pair_id)
    if pair is None:
        raise HTTPException(status_code=404, detail="Pair not found")
    import asyncio
    asyncio.create_task(engine.sync_pair(pair_id))
    return {"message": f"Sync started for pair {pair_id}"}


@router.get("/log")
async def get_log(limit: int = 100):
    rows = await state.get_recent_log(limit)
    return {"entries": [dict(r) for r in rows]}

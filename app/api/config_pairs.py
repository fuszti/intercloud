from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from app.sync import state

router = APIRouter(prefix="/api/config/pairs", tags=["config"])


class PairCreate(BaseModel):
    icloud_path: str
    gdrive_id: str
    gdrive_path: str


class PairUpdate(BaseModel):
    enabled: bool


@router.get("")
async def list_pairs():
    rows = await state.get_all_pairs()
    return {"pairs": [dict(r) for r in rows]}


@router.post("")
async def create_pair(body: PairCreate):
    pair_id = await state.create_pair(body.icloud_path, body.gdrive_id, body.gdrive_path)
    return {"id": pair_id}


@router.delete("/{pair_id}")
async def delete_pair(pair_id: int):
    pair = await state.get_pair(pair_id)
    if pair is None:
        raise HTTPException(status_code=404, detail="Pair not found")
    await state.delete_pair(pair_id)
    return {"deleted": pair_id}


@router.patch("/{pair_id}")
async def update_pair(pair_id: int, body: PairUpdate):
    pair = await state.get_pair(pair_id)
    if pair is None:
        raise HTTPException(status_code=404, detail="Pair not found")
    await state.set_pair_enabled(pair_id, body.enabled)
    return {"id": pair_id, "enabled": body.enabled}

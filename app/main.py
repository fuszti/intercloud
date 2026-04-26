import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, Form
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from fastapi.staticfiles import StaticFiles

from app.config import settings
from app.database import init_db, close_db
from app.providers import icloud as icloud_provider
from app.providers import gdrive as gdrive_provider
from app.sync import scheduler, state
from app.api import icloud as icloud_api
from app.api import gdrive as gdrive_api
from app.api import sync as sync_api
from app.api import config_pairs as config_api

logging.basicConfig(
    level=getattr(logging, settings.log_level.upper(), logging.INFO),
    format="%(asctime)s %(levelname)s %(name)s %(message)s",
)
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    await init_db()
    logger.info("Database initialised")

    await icloud_provider.connect()
    await gdrive_provider.connect()

    scheduler.start()

    yield

    scheduler.stop()
    await close_db()


app = FastAPI(title="InterCloud", lifespan=lifespan)

templates = Jinja2Templates(directory="app/templates")

app.include_router(icloud_api.router)
app.include_router(gdrive_api.router)
app.include_router(sync_api.router)
app.include_router(config_api.router)


@app.get("/", response_class=HTMLResponse)
async def index(request: Request):
    if icloud_provider.is_2fa_pending():
        return RedirectResponse("/setup/2fa")

    pairs = await state.get_all_pairs()
    log_entries = await state.get_recent_log(50)
    return templates.TemplateResponse("index.html", {
        "request": request,
        "pairs": [dict(p) for p in pairs],
        "log_entries": [dict(e) for e in log_entries],
        "icloud_ok": icloud_provider.is_authenticated(),
        "gdrive_ok": gdrive_provider.is_authenticated(),
        "sync_running": scheduler.get_scheduler() is not None,
        "next_run_at": scheduler.next_run_at(),
        "last_sync_at": await state.get_app_state("last_sync_at"),
        "sync_interval": settings.sync_interval_minutes,
    })


@app.get("/setup/2fa", response_class=HTMLResponse)
async def setup_2fa_get(request: Request):
    return templates.TemplateResponse("setup_2fa.html", {"request": request, "error": None})


@app.post("/setup/2fa", response_class=HTMLResponse)
async def setup_2fa_post(request: Request, code: str = Form(...)):
    ok = await icloud_provider.validate_2fa(code)
    if ok:
        return RedirectResponse("/", status_code=303)
    return templates.TemplateResponse("setup_2fa.html", {"request": request, "error": "Invalid code, try again."})

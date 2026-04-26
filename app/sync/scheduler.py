import logging

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.interval import IntervalTrigger

from app.config import settings
from app.sync.engine import sync_all_pairs

logger = logging.getLogger(__name__)

_scheduler: AsyncIOScheduler | None = None


def get_scheduler() -> AsyncIOScheduler | None:
    return _scheduler


def start() -> None:
    global _scheduler
    _scheduler = AsyncIOScheduler()
    _scheduler.add_job(
        sync_all_pairs,
        trigger=IntervalTrigger(minutes=settings.sync_interval_minutes),
        id="sync_all",
        name="Bidirectional sync",
        replace_existing=True,
        max_instances=1,
    )
    _scheduler.start()
    logger.info("Scheduler started — interval: %d min", settings.sync_interval_minutes)


def stop() -> None:
    global _scheduler
    if _scheduler and _scheduler.running:
        _scheduler.shutdown(wait=False)
    _scheduler = None


def next_run_at() -> str | None:
    if _scheduler is None:
        return None
    job = _scheduler.get_job("sync_all")
    if job and job.next_run_time:
        return job.next_run_time.isoformat()
    return None

import logging
from collections.abc import Callable

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.interval import IntervalTrigger
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from jod562_gis_backend.core.config import settings
from jod562_gis_backend.services.usage_batch import flush_usage_batch
from jod562_gis_backend.services.usage_reconciliation import run_nightly_reconciliation

logger = logging.getLogger(__name__)

_scheduler: AsyncIOScheduler | None = None


async def _batch_job_wrapper(
    redis: Redis, session_factory: Callable[[], AsyncSession]
) -> None:
    try:
        await flush_usage_batch(redis, session_factory)
    except Exception as e:  # noqa: BLE001
        logger.error("Unhandled error in usage batch flush job: %s", e)


async def _reconciliation_job_wrapper(
    session_factory: Callable[[], AsyncSession],
) -> None:
    try:
        await run_nightly_reconciliation(session_factory)
    except Exception as e:  # noqa: BLE001
        logger.error("Unhandled error in nightly reconciliation job: %s", e)


async def _log_cleanup_job_wrapper() -> None:
    try:
        from jod562_gis_backend.core.logging import cleanup_old_logs

        purged = cleanup_old_logs(settings.LOG_DIR, settings.LOG_RETENTION_DAYS)
        if purged:
            logger.info(
                "Daily scheduler log retention cleanup: purged %d expired item(s)",
                purged,
            )
    except Exception as e:  # noqa: BLE001
        logger.error("Unhandled error in scheduled log cleanup job: %s", e)


async def _traffic_rollup_job_wrapper(
    redis: Redis, session_factory: Callable[[], AsyncSession]
) -> None:
    try:
        from jod562_gis_backend.services.traffic import TrafficService

        async with session_factory() as session:
            service = TrafficService(db=session, redis=redis)
            archived = await service.run_historical_aggregation_job()
            if archived:
                logger.info(
                    "Traffic history periodic rollup: archived %d active records",
                    archived,
                )
    except Exception as e:  # noqa: BLE001
        logger.error("Unhandled error in traffic history rollup job: %s", e)


def start_scheduler(
    redis: Redis, session_factory: Callable[[], AsyncSession]
) -> AsyncIOScheduler:
    """Initialize and start background APScheduler for batch flush, nightly reconciliation, log retention, and traffic rollup."""
    global _scheduler
    if _scheduler is not None and _scheduler.running:
        return _scheduler

    scheduler = AsyncIOScheduler()
    scheduler.add_job(
        _batch_job_wrapper,
        IntervalTrigger(seconds=settings.USAGE_BATCH_INTERVAL_SECONDS),
        args=[redis, session_factory],
        id="usage_batch_flush",
        replace_existing=True,
    )
    scheduler.add_job(
        _reconciliation_job_wrapper,
        CronTrigger.from_crontab(settings.USAGE_RECONCILIATION_CRON),
        args=[session_factory],
        id="nightly_reconciliation",
        replace_existing=True,
    )
    scheduler.add_job(
        _traffic_rollup_job_wrapper,
        IntervalTrigger(minutes=settings.TRAFFIC_HISTORY_ROLLUP_INTERVAL_MINUTES),
        args=[redis, session_factory],
        id="traffic_history_rollup",
        replace_existing=True,
    )
    if settings.FILE_LOGGING_ENABLED:
        scheduler.add_job(
            _log_cleanup_job_wrapper,
            CronTrigger(hour=3, minute=0),
            id="log_retention_cleanup",
            replace_existing=True,
        )

    scheduler.start()
    _scheduler = scheduler
    logger.info(
        "Started background scheduler: batch flush + reconciliation (%s) + log retention cleanup + traffic rollup (%dm)",
        settings.USAGE_RECONCILIATION_CRON,
        settings.TRAFFIC_HISTORY_ROLLUP_INTERVAL_MINUTES,
    )
    return _scheduler


def stop_scheduler() -> None:
    """Shutdown background APScheduler gracefully."""
    global _scheduler
    if _scheduler is not None and _scheduler.running:
        _scheduler.shutdown(wait=False)
        logger.info("Shutdown usage tracking scheduler")
    _scheduler = None


__all__ = ["start_scheduler", "stop_scheduler"]

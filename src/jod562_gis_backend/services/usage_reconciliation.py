import logging
import uuid
from collections.abc import Callable
from datetime import UTC, datetime

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from jod562_gis_backend.models.api_key import ApiKey
from jod562_gis_backend.models.usage_reconciliation_log import UsageReconciliationLog

logger = logging.getLogger(__name__)


async def run_nightly_reconciliation(
    session_factory: Callable[[], AsyncSession],
) -> None:
    """Audit live api_keys.monthly_usage against usage_reconciliation_log sums for the month.

    Detects Redis losses or manual DB changes, records drift rows in
    usage_reconciliation_log, and logs alerts.
    """
    now = datetime.now(UTC)
    month_start = datetime(now.year, now.month, 1, 0, 0, 0, tzinfo=UTC)

    async with session_factory() as session:
        try:
            # 1. Sum all 2xx flushes logged this month per key_id
            log_stmt = (
                select(
                    UsageReconciliationLog.key_id,
                    UsageReconciliationLog.org_id,
                    func.sum(UsageReconciliationLog.count).label("total_logged"),
                )
                .where(
                    UsageReconciliationLog.status == "2xx",
                    UsageReconciliationLog.row_type == "flush",
                    UsageReconciliationLog.window_start >= month_start,
                )
                .group_by(UsageReconciliationLog.key_id, UsageReconciliationLog.org_id)
            )
            log_results = await session.execute(log_stmt)
            logged_by_key = {
                row.key_id: (row.org_id, int(row.total_logged or 0))
                for row in log_results
            }

            # 2. Fetch current monthly_usage on all API keys
            keys_stmt = select(ApiKey)
            keys_res = await session.execute(keys_stmt)
            api_keys = keys_res.scalars().all()

            drift_records: list[UsageReconciliationLog] = []

            for key in api_keys:
                key_id_str = str(key.id)
                _org_id, logged_count = logged_by_key.get(key_id_str, (key.org_id, 0))
                current_usage = key.monthly_usage

                drift = current_usage - logged_count
                if drift != 0:
                    logger.warning(
                        "Reconciliation drift detected for key %s (org %s): DB monthly_usage=%d, logged_2xx=%d, drift=%d",
                        key_id_str,
                        key.org_id,
                        current_usage,
                        logged_count,
                        drift,
                    )
                    drift_records.append(
                        UsageReconciliationLog(
                            id=uuid.uuid4(),
                            org_id=key.org_id,
                            key_id=key_id_str,
                            endpoint="reconciliation",
                            window_start=month_start,
                            window_end=now,
                            count=drift,
                            batch_id=f"drift_{now.strftime('%Y%m%d_%H%M%S')}",
                            synced_at=now,
                            row_type="reconciliation_drift",
                            status="2xx",
                            error_reason=f"drift_detected:{drift}",
                        )
                    )

            if drift_records:
                session.add_all(drift_records)
                await session.commit()
                logger.info(
                    "Reconciliation complete: recorded %d drift entries",
                    len(drift_records),
                )
            else:
                logger.info(
                    "Reconciliation complete: 0 drift detected across all API keys"
                )
        except Exception as e:
            await session.rollback()
            logger.error("Error during nightly usage reconciliation: %s", e)


__all__ = ["run_nightly_reconciliation"]

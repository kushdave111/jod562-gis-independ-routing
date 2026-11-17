import logging
from typing import Annotated, Any

from fastapi import Depends

from jod562_gis_backend.api.deps import DbSessionDep, RedisDep
from jod562_gis_backend.core.exceptions import NotFoundError
from jod562_gis_backend.models.survey import SurveyPlace
from jod562_gis_backend.repositories.survey import SurveyRepository
from jod562_gis_backend.schemas.survey import (
    SurveyPlaceResult,
    SurveyPublishRequest,
    SurveyPublishResponse,
    SurveyReviewRequest,
    SurveyStatsResponse,
    SurveySyncRequest,
    SurveySyncResponse,
)
from jod562_gis_backend.services.base import BaseGISService

logger = logging.getLogger(__name__)


def get_survey_repository(db: DbSessionDep) -> SurveyRepository:
    """Dependency factory for SurveyRepository."""
    return SurveyRepository(session=db)


SurveyRepoDep = Annotated[SurveyRepository, Depends(get_survey_repository)]


class SurveyService(BaseGISService):
    """Domain service orchestrating survey data ingestion, QC, desk review, and core map publishing."""

    def __init__(
        self,
        db: DbSessionDep,
        redis: RedisDep,
        repo: SurveyRepoDep,
    ) -> None:
        super().__init__(db=db, redis=redis)
        self.repo = repo

    async def invalidate_place_caches(self) -> list[str]:
        """Invalidate all Redis cache keys for place autocomplete and search."""
        invalidated: list[str] = []
        if self.redis is None:
            return invalidated

        try:
            if hasattr(self.redis, "scan"):
                cursor: Any = b"0"
                while True:
                    cursor, keys = await self.redis.scan(
                        cursor=cursor, match="places:*", count=100
                    )
                    if keys:
                        await self.redis.delete(*keys)
                        invalidated.extend(
                            k.decode("utf-8") if isinstance(k, bytes) else str(k)
                            for k in keys
                        )
                    if cursor in (0, b"0", "0"):
                        break
            elif hasattr(self.redis, "data"):
                keys_to_del = [k for k in self.redis.data if k.startswith("places:")]
                if keys_to_del:
                    await self.redis.delete(*keys_to_del)
                    invalidated.extend(keys_to_del)
        except Exception as exc:
            logger.warning("Redis cache invalidation encountered an issue: %s", exc)

        return invalidated

    async def process_sync_request(
        self, payload: SurveySyncRequest
    ) -> SurveySyncResponse:
        """Process incoming survey data push with full idempotency guarantee."""
        # 1. Check idempotency: if event_id has already been processed, replay cached result
        existing_event = await self.repo.get_sync_event(payload.event_id)
        if existing_event is not None:
            logger.info(
                "Idempotency hit: event_id '%s' already processed. Returning cached response.",
                payload.event_id,
            )
            cached_results = [
                SurveyPlaceResult(**item)
                for item in existing_event.response_data.get("results", [])
            ]
            return SurveySyncResponse(
                success=True,
                event_id=payload.event_id,
                results=cached_results,
            )

        results: list[SurveyPlaceResult] = []

        # 2. Process all places within a single transaction
        for item in payload.places:
            try:
                if item.action == "delete":
                    await self.repo.soft_delete_place(
                        place_id=item.id, reason=item.reason
                    )
                    results.append(SurveyPlaceResult(id=item.id, status="deleted"))
                else:
                    # Upsert parent place
                    parent_place = await self.repo.upsert_place_record(
                        place_id=item.id,
                        place_type=item.type,
                        status=item.status or "confirmed",
                        lat=item.latitude if item.latitude is not None else 0.0,
                        lng=item.longitude if item.longitude is not None else 0.0,
                        name=item.name,
                        parent_id=None,
                        added_by_user_id=item.added_by_user_id,
                        details=item.details,
                        photo_urls=item.photo_urls,
                        created_at=item.created_at,
                        updated_at=item.updated_at,
                    )

                    # Replace child units for buildings
                    if item.type == "building":
                        await self.repo.delete_children(
                            parent_id=item.id, child_type="unit"
                        )
                        if item.units:
                            for u in item.units:
                                await self.repo.upsert_place_record(
                                    place_id=u.id,
                                    place_type="unit",
                                    status=u.status,
                                    lat=u.latitude,
                                    lng=u.longitude,
                                    name=u.name,
                                    parent_id=item.id,
                                    added_by_user_id=item.added_by_user_id,
                                    details=u.details,
                                    photo_urls=u.photo_urls,
                                )

                    # Replace child houses for societies
                    elif item.type == "society":
                        await self.repo.delete_children(
                            parent_id=item.id, child_type="house"
                        )
                        if item.houses:
                            for h in item.houses:
                                await self.repo.upsert_place_record(
                                    place_id=h.id,
                                    place_type="house",
                                    status=h.status,
                                    lat=h.latitude,
                                    lng=h.longitude,
                                    name=h.name,
                                    parent_id=item.id,
                                    added_by_user_id=item.added_by_user_id,
                                    details=h.details,
                                    photo_urls=h.photo_urls,
                                )

                    results.append(
                        SurveyPlaceResult(
                            id=item.id,
                            status="ok",
                            gis_id=parent_place.gis_id,
                        )
                    )
            except Exception as exc:
                logger.error("Failed processing survey place %s: %s", item.id, exc)
                results.append(
                    SurveyPlaceResult(
                        id=item.id,
                        status="error",
                        message=str(exc),
                    )
                )

        # 3. Save sync event for durable idempotency replay
        response_dict = {
            "success": True,
            "event_id": payload.event_id,
            "results": [r.model_dump() for r in results],
        }
        await self.repo.save_sync_event(
            event_id=payload.event_id,
            event_type=payload.event_type,
            source=payload.source,
            places_count=len(payload.places),
            response_data=response_dict,
        )

        await self.db.commit()

        return SurveySyncResponse(
            success=True,
            event_id=payload.event_id,
            results=results,
        )

    async def get_place_details(self, place_id: str) -> dict[str, Any]:
        """Fetch place details with nested children for inspection."""
        place = await self.repo.get_place_by_id(place_id)
        if not place:
            raise NotFoundError(f"Survey place '{place_id}' not found")

        children = await self.repo.get_children(place_id)

        return {
            "id": place.id,
            "gis_id": place.gis_id,
            "parent_id": place.parent_id,
            "type": place.type,
            "status": place.status,
            "name": place.name,
            "latitude": place.latitude,
            "longitude": place.longitude,
            "details": place.details,
            "photo_urls": place.photo_urls,
            "qc_status": place.qc_status,
            "qc_issues": place.qc_issues,
            "verification_status": place.verification_status,
            "reviewed_by": place.reviewed_by,
            "reviewed_at": place.reviewed_at,
            "review_note": place.review_note,
            "is_published": place.is_published,
            "published_at": place.published_at,
            "published_poi_id": place.published_poi_id,
            "published_footprint_id": place.published_footprint_id,
            "delete_reason": place.delete_reason,
            "deleted_at": place.deleted_at,
            "created_at": place.created_at,
            "updated_at": place.updated_at,
            "synced_at": place.synced_at,
            "children": [
                {
                    "id": c.id,
                    "gis_id": c.gis_id,
                    "type": c.type,
                    "name": c.name,
                    "latitude": c.latitude,
                    "longitude": c.longitude,
                    "details": c.details,
                    "photo_urls": c.photo_urls,
                }
                for c in children
            ],
        }

    async def review_place(
        self, place_id: str, payload: SurveyReviewRequest
    ) -> dict[str, Any]:
        """Execute Stage 2 GIS desk review action (verify or reject)."""
        place = await self.repo.review_place(
            place_id=place_id,
            action=payload.action,
            reviewer_id=payload.reviewer_id,
            note=payload.note,
        )
        if not place:
            raise NotFoundError(f"Survey place '{place_id}' not found")

        await self.db.commit()

        return {
            "id": place.id,
            "gis_id": place.gis_id,
            "status": place.status,
            "verification_status": place.verification_status,
            "reviewed_by": place.reviewed_by,
            "reviewed_at": place.reviewed_at,
            "review_note": place.review_note,
        }

    async def publish_places(
        self, payload: SurveyPublishRequest
    ) -> SurveyPublishResponse:
        """Publish verified survey places into public core map layers and invalidate caches."""
        places_to_publish: list[SurveyPlace] = []

        if payload.place_ids:
            for pid in payload.place_ids:
                p = await self.repo.get_place_by_id(pid)
                if p and p.verification_status == "verified":
                    places_to_publish.append(p)
        elif payload.all_verified:
            verified_list, _ = await self.repo.list_places(
                verification_status="verified",
                is_published=False,
                limit=500,
            )
            places_to_publish.extend(verified_list)

        published_info: list[dict[str, Any]] = []

        for p in places_to_publish:
            poi_id, fp_id = await self.repo.publish_to_core(
                p, published_by=payload.published_by
            )
            published_info.append(
                {
                    "id": p.id,
                    "gis_id": p.gis_id,
                    "published_poi_id": poi_id,
                    "published_footprint_id": fp_id,
                }
            )

            # Also publish any child units or houses
            children = await self.repo.get_children(p.id)
            for c in children:
                c_poi_id, _ = await self.repo.publish_to_core(
                    c, published_by=payload.published_by
                )
                published_info.append(
                    {
                        "id": c.id,
                        "gis_id": c.gis_id,
                        "published_poi_id": c_poi_id,
                    }
                )

        await self.db.commit()

        # Invalidate Redis place caches
        invalidated_caches = await self.invalidate_place_caches()

        return SurveyPublishResponse(
            success=True,
            published_count=len(published_info),
            published_places=published_info,
            invalidated_caches=invalidated_caches,
        )

    async def list_places(
        self,
        verification_status: str | None = None,
        place_type: str | None = None,
        status: str | None = None,
        is_published: bool | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[list[dict[str, Any]], int]:
        """List places with metadata for desk review."""
        places, total = await self.repo.list_places(
            verification_status=verification_status,
            place_type=place_type,
            status=status,
            is_published=is_published,
            limit=limit,
            offset=offset,
        )
        data = [
            {
                "id": p.id,
                "gis_id": p.gis_id,
                "parent_id": p.parent_id,
                "type": p.type,
                "status": p.status,
                "name": p.name,
                "latitude": p.latitude,
                "longitude": p.longitude,
                "qc_status": p.qc_status,
                "qc_issues": p.qc_issues,
                "verification_status": p.verification_status,
                "is_published": p.is_published,
                "synced_at": p.synced_at,
            }
            for p in places
        ]
        return data, total

    async def get_stats(self) -> SurveyStatsResponse:
        """Fetch survey statistics."""
        data = await self.repo.get_stats()
        return SurveyStatsResponse(**data)

    async def export_geojson(
        self,
        place_type: str | None = None,
        bbox: tuple[float, float, float, float] | None = None,
        limit: int = 100,
    ) -> dict[str, Any]:
        """Export FeatureCollection."""
        return await self.repo.get_export_geojson(
            place_type=place_type, bbox=bbox, limit=limit
        )


SurveyServiceDep = Annotated[SurveyService, Depends(SurveyService)]

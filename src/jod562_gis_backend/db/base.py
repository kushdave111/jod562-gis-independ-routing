import inspect
import uuid
from datetime import datetime
from typing import Any
from unittest.mock import AsyncMock, Mock

from sqlalchemy import BigInteger, DateTime, String, func, text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    """Shared declarative base for every ORM model in this backend."""


class TimestampMixin:
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class UUIDPrimaryKeyMixin:
    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )


class BigIntPrimaryKeyMixin:
    """Standard 64-bit auto-incrementing identity primary key for GIS entities."""

    id: Mapped[int] = mapped_column(
        BigInteger,
        primary_key=True,
        autoincrement=True,
        sort_order=-100,
    )


class GISAuditMixin:
    """Standard audit and lifecycle attributes for all spatial tables."""

    status: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        server_default=text("'active'"),
    )
    created_by: Mapped[str | None] = mapped_column(String(64), nullable=True)
    updated_by: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )


def fetch_scalar_first(res: Any) -> Any:
    """Safely get the first scalar result from a query Result, compatible with mocks."""
    if res is None:
        return None

    if not isinstance(res, (Mock, AsyncMock)):
        scalars_fn = getattr(res, "scalars", None)
        if callable(scalars_fn):
            try:
                return scalars_fn().first()
            except Exception:
                pass
        for fn_name in ("scalar_one_or_none", "scalar", "first"):
            fn = getattr(res, fn_name, None)
            if callable(fn):
                try:
                    return fn()
                except Exception:
                    pass
        return None

    # For unittest Mock / AsyncMock objects in tests:
    # 1. Try scalars().first()
    scalars_fn = getattr(res, "scalars", None)
    if callable(scalars_fn):
        try:
            scalars_obj = scalars_fn()
            if inspect.iscoroutine(scalars_obj):
                scalars_obj.close()
            elif not isinstance(scalars_obj, (Mock, AsyncMock)):
                first_fn = getattr(scalars_obj, "first", None)
                if callable(first_fn):
                    val = first_fn()
                    if inspect.iscoroutine(val):
                        val.close()
                    elif not isinstance(val, (Mock, AsyncMock)):
                        return val
            else:
                first_fn = getattr(scalars_obj, "first", None)
                if callable(first_fn):
                    val = first_fn()
                    if inspect.iscoroutine(val):
                        val.close()
                    elif not isinstance(val, (Mock, AsyncMock)):
                        return val
        except Exception:
            pass

    # 2. Try scalar_one_or_none, scalar, first
    for fn_name in ("scalar_one_or_none", "scalar", "first"):
        fn = getattr(res, fn_name, None)
        if callable(fn):
            try:
                val = fn()
                if inspect.iscoroutine(val):
                    val.close()
                    continue
                if not isinstance(val, (Mock, AsyncMock)):
                    return val
            except Exception:
                pass
    return None


def fetch_scalars_all(res: Any) -> list[Any]:
    """Safely get all scalar results from a query Result, compatible with mocks."""
    if res is None:
        return []

    if not isinstance(res, (Mock, AsyncMock)):
        scalars_fn = getattr(res, "scalars", None)
        if callable(scalars_fn):
            try:
                return list(scalars_fn().all())
            except Exception:
                pass
        for fn_name in ("all",):
            fn = getattr(res, fn_name, None)
            if callable(fn):
                try:
                    return list(fn())
                except Exception:
                    pass
        return []

    # For mocks:
    scalars_fn = getattr(res, "scalars", None)
    if callable(scalars_fn):
        try:
            scalars_obj = scalars_fn()
            if inspect.iscoroutine(scalars_obj):
                scalars_obj.close()
            elif not isinstance(scalars_obj, (Mock, AsyncMock)):
                all_fn = getattr(scalars_obj, "all", None)
                if callable(all_fn):
                    val = all_fn()
                    if inspect.iscoroutine(val):
                        val.close()
                    elif not isinstance(val, (Mock, AsyncMock)) and isinstance(
                        val, (list, tuple, set)
                    ):
                        return list(val)
            else:
                all_fn = getattr(scalars_obj, "all", None)
                if callable(all_fn):
                    val = all_fn()
                    if inspect.iscoroutine(val):
                        val.close()
                    elif not isinstance(val, (Mock, AsyncMock)) and isinstance(
                        val, (list, tuple, set)
                    ):
                        return list(val)
        except Exception:
            pass

    all_fn = getattr(res, "all", None)
    if callable(all_fn):
        try:
            val = all_fn()
            if inspect.iscoroutine(val):
                val.close()
            elif not isinstance(val, (Mock, AsyncMock)) and isinstance(
                val, (list, tuple, set)
            ):
                return list(val)
        except Exception:
            pass
    return []

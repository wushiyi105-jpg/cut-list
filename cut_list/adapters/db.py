"""SQLite 适配器。业务层不导入这里。"""

from __future__ import annotations

import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, cast

from sqlalchemy import JSON, DateTime, String, create_engine, select, update
from sqlalchemy.engine import CursorResult
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, sessionmaker

ROOT = Path(__file__).resolve().parents[2]
DB_PATH = Path(os.getenv("CUT_LIST_DB", str(ROOT / "data" / "cut-list.db")))


class Base(DeclarativeBase):
    pass


class Record(Base):
    __tablename__ = "records"
    id: Mapped[str] = mapped_column(String(24), primary_key=True)
    kind: Mapped[str] = mapped_column(String(48), index=True)
    status: Mapped[str] = mapped_column(String(16), default="ok")
    fields: Mapped[dict[str, Any]] = mapped_column(JSON)
    result: Mapped[dict[str, Any]] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))


DB_PATH.parent.mkdir(parents=True, exist_ok=True)
engine = create_engine(f"sqlite:///{DB_PATH}", future=True)
SessionLocal = sessionmaker(bind=engine, expire_on_commit=False, class_=Session)


def init_db() -> None:
    Base.metadata.create_all(engine)


class SqlStore:
    def save(self, kind: str, status: str, fields: dict[str, Any], result: dict[str, Any], record_id: str) -> str:
        with SessionLocal.begin() as db:
            if db.get(Record, record_id) is not None:
                return record_id
            db.add(Record(id=record_id, kind=kind, status=status, fields=fields, result=result))
        return record_id

    def get(self, record_id: str) -> dict[str, Any] | None:
        with SessionLocal() as db:
            row = db.get(Record, record_id)
            if row is None:
                return None
            return {
                "id": row.id,
                "kind": row.kind,
                "status": row.status,
                "fields": row.fields,
                "result": row.result,
                "created_at": row.created_at.isoformat(),
            }

    def update_result(
        self,
        record_id: str,
        result: dict[str, Any],
        status: str | None = None,
        expected_revision: int | None = None,
    ) -> bool:
        """按期望 revision 原子更新复核记录，不碰源排布记录。"""
        with SessionLocal.begin() as db:
            if expected_revision is None:
                row = db.get(Record, record_id)
                if row is None:
                    return False
                row.result = result
                if status is not None:
                    row.status = status
                row.updated_at = datetime.now(timezone.utc)
                return True
            changed = cast(CursorResult[Any], db.execute(
                update(Record)
                .where(
                    Record.id == record_id,
                    Record.kind == "cut-list-review",
                    Record.result["revision"].as_integer() == expected_revision,
                )
                .values(result=result, status=status or "ok", updated_at=datetime.now(timezone.utc))
            ))
            return changed.rowcount == 1

    def list(self, kind: str, limit: int = 20) -> list[dict[str, Any]]:
        with SessionLocal() as db:
            rows = db.scalars(
                select(Record).where(Record.kind == kind).order_by(Record.created_at.desc()).limit(limit)
            ).all()
            return [
                {
                    "id": r.id,
                    "status": r.status,
                    "summary": r.result.get("summary", ""),
                    "created_at": r.created_at.isoformat(),
                }
                for r in rows
            ]

    def latest(self, kind: str) -> dict[str, Any] | None:
        with SessionLocal() as db:
            row = db.scalars(
                select(Record).where(Record.kind == kind).order_by(Record.created_at.desc()).limit(1)
            ).first()
            if row is None:
                return None
            return {
                "id": row.id,
                "kind": row.kind,
                "status": row.status,
                "fields": row.fields,
                "result": row.result,
                "created_at": row.created_at.isoformat(),
            }


store = SqlStore()

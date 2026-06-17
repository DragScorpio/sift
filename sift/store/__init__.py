"""Event store: DuckDB schema and queries that back the anomaly, correlation, and eval engines."""

from __future__ import annotations

from .schema import SCHEMA_SQL, connect, reset

__all__ = ["SCHEMA_SQL", "connect", "reset"]

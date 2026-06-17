"""Smoke tests: the package imports and the core wiring is present. Real coverage comes with the logic."""

from __future__ import annotations


def test_package_imports():
    import sift

    assert sift.__version__


def test_llm_factory_is_provider_agnostic():
    from sift.ai.llm import get_llm_client

    # Default provider resolves without importing any vendor SDK at module load.
    client = get_llm_client()
    assert hasattr(client, "complete")


def test_schema_present():
    from sift.store.schema import SCHEMA_SQL

    assert "CREATE TABLE" in SCHEMA_SQL

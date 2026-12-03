"""Guarda que impide ejecutar pruebas contra la base real (FR-021, SC-011)."""

import pytest
from sqlalchemy.engine import make_url

from conftest import misma_base

POOLER = "aws-1-us-east-1.pooler.supabase.com"


@pytest.mark.parametrize(
    "real, prueba",
    [
        ("postgresql://u:x@db.local:5432/app", "postgresql://u:y@DB.local/app"),
        ("postgresql://postgres:x@db.local/app", "postgresql://otro:y@db.local/app"),
        (
            f"postgresql://postgres.abc:x@{POOLER}:5432/postgres",
            f"postgresql://postgres.ABC:y@{POOLER}:5432/postgres",
        ),
    ],
    ids=["misma-url", "otro-rol-mismo-servidor", "mismo-proyecto-del-pooler"],
)
def test_detecta_la_misma_base(real: str, prueba: str) -> None:
    assert misma_base(make_url(real), make_url(prueba))


@pytest.mark.parametrize(
    "real, prueba",
    [
        ("postgresql://u:x@db.local/app", "postgresql://u:x@otro.local/app"),
        ("postgresql://u:x@db.local:5432/app", "postgresql://u:x@db.local:5433/app"),
        ("postgresql://u:x@db.local/app", "postgresql://u:x@db.local/app_pruebas"),
        (
            f"postgresql://postgres.abc:x@{POOLER}:5432/postgres",
            f"postgresql://postgres.xyz:y@{POOLER}:5432/postgres",
        ),
    ],
    ids=["otro-host", "otro-puerto", "otra-base", "otro-proyecto-del-pooler"],
)
def test_distingue_bases_distintas(real: str, prueba: str) -> None:
    assert not misma_base(make_url(real), make_url(prueba))

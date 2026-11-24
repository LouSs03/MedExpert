"""Carga completa de la base de conocimiento en el motor (Principio VIII, integración)."""

import pytest
from sqlalchemy import Engine

from application.casos_uso.cargar_base_conocimiento import CargarBaseConocimiento
from infrastructure.db.postgres_regla_repository import PostgresReglaRepository
from infrastructure.inference.fabrica_entorno import FabricaEntornoClips

# Prueban el motor anterior (reglas del esquema v1), que ya no se ejecuta. No se borran: su
# cobertura es la referencia para el motor de cinco niveles.
pytestmark = [
    pytest.mark.integration,
    pytest.mark.skip(reason="se rehace con el motor de cinco niveles"),
]


def test_carga_las_30_reglas_y_las_construye_en_clips(engine_pruebas: Engine) -> None:
    base = CargarBaseConocimiento(PostgresReglaRepository(engine_pruebas)).ejecutar()

    assert len(base.reglas) == 30
    entorno = FabricaEntornoClips(base.reglas).crear()
    assert sorted(r.name for r in entorno.rules()) == sorted(
        f"{r.codigo}-v{r.version}" for r in base.reglas
    )

"""Consultas simultáneas (SC-008) y orden estable (SC-010) con el motor de cinco niveles."""

from concurrent.futures import ThreadPoolExecutor
from typing import Any

import pytest
from sqlalchemy import Engine

from domain.catalogo import Catalogo, DatosConsulta
from domain.evaluacion import EvaluacionMotor
from infrastructure.db.postgres_catalogo_repository import PostgresCatalogoRepository
from infrastructure.db.postgres_conocimiento_repository import PostgresConocimientoRepository
from infrastructure.inference.motor_clips import FabricaEntornoMotor, MotorClips
from integration.aceptacion.test_aceptacion_motor import CASOS, datos_de

pytestmark = [pytest.mark.integration, pytest.mark.lento]


@pytest.fixture(scope="module")
def motor(engine_pruebas: Engine) -> MotorClips:
    conocimiento = PostgresConocimientoRepository(engine_pruebas).obtener_conocimiento()
    return MotorClips(FabricaEntornoMotor(conocimiento))


@pytest.fixture(scope="module")
def consultas(engine_pruebas: Engine) -> list[DatosConsulta]:
    catalogo: Catalogo = PostgresCatalogoRepository(engine_pruebas).obtener_catalogo()
    casos: list[dict[str, Any]] = [
        c for c in CASOS if all(m[0] != "SEGUNDO_AINE_PRUEBA" for m in c["medicamentos"])
    ]
    return [datos_de(c, catalogo) for c in casos[:20]]


def test_veinte_consultas_simultaneas_igual_que_en_secuencia(
    motor: MotorClips, consultas: list[DatosConsulta]
) -> None:
    assert len(consultas) == 20
    secuencial: list[EvaluacionMotor] = [motor.evaluar(c) for c in consultas]

    with ThreadPoolExecutor(max_workers=20) as grupo:
        concurrente = list(grupo.map(motor.evaluar, consultas))

    assert concurrente == secuencial


@pytest.mark.parametrize("indice", range(6))
def test_diez_repeticiones_dan_el_mismo_orden(
    motor: MotorClips, consultas: list[DatosConsulta], indice: int
) -> None:
    resultados = [motor.evaluar(consultas[indice]) for _ in range(10)]

    assert all(r == resultados[0] for r in resultados)

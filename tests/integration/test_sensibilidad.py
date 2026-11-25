"""Análisis de sensibilidad: la prueba por pares detecta motores rotos a propósito (lenta).

Una prueba solo vale si detecta errores. Se rompe el motor de cuatro maneras, una en cada parte
(reglas de la base, cálculo del nivel 1, comparación de la frecuencia y reglas del sistema), y se
evalúan los mismos casos por pares contra el mismo oráculo. El motor correcto debe dar 0
discrepancias y cada motor roto, al menos una.

Las mutaciones se aplican con monkeypatch sobre los constructos CLIPS en memoria: el código del
repositorio no cambia. Cada una comprueba que su texto existe, para no pasar en silencio si el
motor cambia y la mutación deja de aplicarse.
"""

from collections.abc import Callable
from dataclasses import replace

import pytest
from sqlalchemy import Engine

from domain.conocimiento import ConocimientoMotor
from infrastructure.db.postgres_catalogo_repository import PostgresCatalogoRepository
from infrastructure.db.postgres_conocimiento_repository import PostgresConocimientoRepository
from infrastructure.inference import motor_clips
from infrastructure.inference.motor_clips import FabricaEntornoMotor, MotorClips
from integration.test_pares import (
    _leer,
    discrepancias_con_el_oraculo,
    oraculo,
    preparar_pares,
)

pytestmark = [pytest.mark.integration, pytest.mark.lento]


def _mutar(constructos: tuple[str, ...], viejo: str, nuevo: str) -> tuple[str, ...]:
    """Reemplaza `viejo` por `nuevo`; falla si `viejo` no aparece (mutación no aplicada)."""
    assert any(viejo in c for c in constructos), f"la mutación no se aplica: {viejo!r}"
    return tuple(c.replace(viejo, nuevo) for c in constructos)


def _sin_n2_09(conocimiento: ConocimientoMotor, _: pytest.MonkeyPatch) -> ConocimientoMotor:
    """Reglas de la base: se pierde N2-09 (ibuprofeno con losartán)."""
    assert any(r.codigo == "N2-09" for r in conocimiento.reglas)
    return replace(
        conocimiento, reglas=tuple(r for r in conocimiento.reglas if r.codigo != "N2-09")
    )


def _umbral_mas_alto(conocimiento: ConocimientoMotor, mp: pytest.MonkeyPatch) -> ConocimientoMotor:
    """Nivel 1: el umbral toma el mg_max_automedicacion MÁS ALTO en vez del más bajo."""
    mp.setattr(
        motor_clips,
        "REGLAS_NIVEL_1",
        _mutar(
            motor_clips.REGLAS_NIVEL_1,
            "(< ?l:mg-max-automedicacion ?umbral)",
            "(> ?l:mg-max-automedicacion ?umbral)",
        ),
    )
    return conocimiento


def _intervalo_sin_contexto(
    conocimiento: ConocimientoMotor, mp: pytest.MonkeyPatch
) -> ConocimientoMotor:
    """Nivel 1: la frecuencia se compara solo con el intervalo de la presentación."""
    mp.setattr(
        motor_clips,
        "REGLAS_NIVEL_1",
        _mutar(
            motor_clips.REGLAS_NIVEL_1,
            "(if (> ?a:horas ?i) then (bind ?i ?a:horas))",
            "(bind ?i ?i)",
        ),
    )
    return conocimiento


def _sin_salvaguarda(conocimiento: ConocimientoMotor, mp: pytest.MonkeyPatch) -> ConocimientoMotor:
    """Nivel 4: se quita la salvaguarda de cobertura por síntoma (regla del sistema)."""
    assert motor_clips.REGLAS_SISTEMA_NIVEL_4
    mp.setattr(motor_clips, "REGLAS_SISTEMA_NIVEL_4", ())
    return conocimiento


Mutante = Callable[[ConocimientoMotor, pytest.MonkeyPatch], ConocimientoMotor]
MUTANTES: dict[str, Mutante] = {
    "Sin N2-09": _sin_n2_09,
    "Umbral más alto": _umbral_mas_alto,
    "Intervalo sin contexto": _intervalo_sin_contexto,
    "Sin salvaguarda": _sin_salvaguarda,
}


def test_la_prueba_por_pares_detecta_cada_motor_roto(
    engine_pruebas: Engine, informe: Callable[[str], None]
) -> None:
    ref = _leer(engine_pruebas)
    _, _, casos = preparar_pares(ref)
    esperados = [oraculo(ref, c) for c in casos]
    conocimiento = PostgresConocimientoRepository(engine_pruebas).obtener_conocimiento()
    catalogo = PostgresCatalogoRepository(engine_pruebas).obtener_catalogo()
    ids = {r.id: r.codigo for r in conocimiento.reglas}

    def contar(base: ConocimientoMotor) -> int:
        motor = MotorClips(FabricaEntornoMotor(base))
        return len(discrepancias_con_el_oraculo(motor, casos, esperados, catalogo, ref, ids))

    resultados = {"Motor correcto": contar(conocimiento)}
    for nombre, mutante in MUTANTES.items():
        with pytest.MonkeyPatch.context() as mp:
            resultados[nombre] = contar(mutante(conocimiento, mp))

    informe(f"Sensibilidad ({len(casos)} casos por pares; discrepancias con el oráculo):")
    for nombre, cantidad in resultados.items():
        informe(f"  {nombre}: {cantidad}")
    assert resultados["Motor correcto"] == 0
    no_detectados = [n for n in MUTANTES if resultados[n] == 0]
    assert no_detectados == [], f"motores rotos que la prueba no detecta: {no_detectados}"

"""Carga del conocimiento de referencia del motor."""

import logging
from dataclasses import replace

import pytest

from application.casos_uso.cargar_conocimiento import CargarConocimiento, ConocimientoNoDisponible
from fakes.catalogo import MENSAJE_FALLO_SIMULADO
from fakes.conocimiento import CONOCIMIENTO, ConocimientoRepositoryEnMemoria


def test_devuelve_el_conocimiento() -> None:
    assert CargarConocimiento(ConocimientoRepositoryEnMemoria()).ejecutar() == CONOCIMIENTO


def test_un_error_de_lectura_no_revela_secretos() -> None:
    repositorio = ConocimientoRepositoryEnMemoria(error=RuntimeError(MENSAJE_FALLO_SIMULADO))

    with pytest.raises(ConocimientoNoDisponible) as error:
        CargarConocimiento(repositorio).ejecutar()

    assert "RuntimeError" in error.value.motivo
    assert "secreto" not in str(error.value)
    assert error.value.__cause__ is None


def test_sin_medicamentos_no_esta_disponible() -> None:
    vacio = replace(CONOCIMIENTO, medicamentos=())

    with pytest.raises(ConocimientoNoDisponible, match="No hay medicamentos"):
        CargarConocimiento(ConocimientoRepositoryEnMemoria(vacio)).ejecutar()


def test_avisa_si_un_principio_activo_no_tiene_limite_general(
    caplog: pytest.LogCaptureFixture,
) -> None:
    sin_general = replace(
        CONOCIMIENTO,
        limites=tuple(
            li
            for li in CONOCIMIENTO.limites
            if (li.principio_activo, li.contexto) != ("IBUPROFENO", "GENERAL")
        ),
    )

    with caplog.at_level(logging.WARNING):
        CargarConocimiento(ConocimientoRepositoryEnMemoria(sin_general)).ejecutar()

    assert "IBUPROFENO" in caplog.text


@pytest.mark.parametrize(
    "tipo, codigo",
    [
        ("MEDICAMENTO", "ASPIRINA_INFANTIL"),
        ("PRINCIPIO_ACTIVO", "NAPROXENO"),
        ("FAMILIA", "OPIOIDE"),
        ("CONTEO_FAMILIA", "OPIOIDE"),
    ],
)
def test_una_regla_con_un_sujeto_inexistente_no_se_carga(tipo: str, codigo: str) -> None:
    from domain.nivel import Nivel
    from domain.regla_motor import Premisa, ReglaMotor, TipoPremisa

    regla = ReglaMotor(
        id=1,
        codigo="X2-1",
        version=1,
        nivel_motor=2,
        tipo="prueba",
        nivel=Nivel.ADVERTIR,
        especificidad=1,
        premisas=(Premisa(TipoPremisa(tipo), codigo, "=" if tipo != "CONTEO_FAMILIA" else ">="),),
        mensajes=("Mensaje de prueba.",),
    )
    repositorio = ConocimientoRepositoryEnMemoria(replace(CONOCIMIENTO, reglas=(regla,)))

    with pytest.raises(ConocimientoNoDisponible, match=f"X2-1 usa {tipo} {codigo}"):
        CargarConocimiento(repositorio).ejecutar()

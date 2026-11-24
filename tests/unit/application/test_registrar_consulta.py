"""Registro de la consulta del formulario de cuatro pasos."""

import logging

import pytest

from application.casos_uso.registrar_consulta import RegistrarConsulta
from domain.catalogo import DatosConsulta, TomaMedicamento
from fakes.catalogo import FIEBRE, PARACETAMOL, RegistroConsultaEnMemoria

DATOS = DatosConsulta(
    (TomaMedicamento(PARACETAMOL, PARACETAMOL.presentaciones[0], 8),),
    dias_tratamiento=3,
    sintomas=(FIEBRE,),
)


def test_registra_y_devuelve_el_id() -> None:
    repositorio = RegistroConsultaEnMemoria()

    resultado = RegistrarConsulta(repositorio).ejecutar(DATOS)

    assert resultado.registrada
    assert repositorio.registradas == [(resultado.consulta_id, DATOS)]


def test_un_fallo_tecnico_no_interrumpe_ni_revela_secretos(
    caplog: pytest.LogCaptureFixture,
) -> None:
    with caplog.at_level(logging.ERROR):
        resultado = RegistrarConsulta(RegistroConsultaEnMemoria(fallar=True)).ejecutar(DATOS)

    assert not resultado.registrada
    assert resultado.consulta_id is None
    assert "RuntimeError" in caplog.text
    assert "secreto" not in caplog.text

"""Carga del catálogo del formulario."""

import logging
from dataclasses import replace

import pytest

from application.casos_uso.cargar_catalogo import CargarCatalogo, CatalogoNoDisponible
from domain.catalogo import MedicamentoCatalogo
from fakes.catalogo import (
    CATALOGO,
    MENSAJE_FALLO_SIMULADO,
    PARACETAMOL,
    CatalogoRepositoryEnMemoria,
)


def test_devuelve_el_catalogo_y_las_reglas_aprobadas() -> None:
    cargado = CargarCatalogo(CatalogoRepositoryEnMemoria(CATALOGO, reglas=33)).ejecutar()

    assert cargado.catalogo == CATALOGO
    assert cargado.reglas_aprobadas == 33


def test_un_error_de_lectura_no_revela_secretos() -> None:
    repositorio = CatalogoRepositoryEnMemoria(error=RuntimeError(MENSAJE_FALLO_SIMULADO))

    with pytest.raises(CatalogoNoDisponible) as error:
        CargarCatalogo(repositorio).ejecutar()

    assert "RuntimeError" in error.value.motivo
    assert "secreto" not in str(error.value)
    assert error.value.__cause__ is None


def test_no_ofrece_medicamentos_sin_presentacion(caplog: pytest.LogCaptureFixture) -> None:
    sin_dosis = MedicamentoCatalogo(9, "SIN_DOSIS", "Sin dosis", ())
    catalogo = replace(CATALOGO, medicamentos=(PARACETAMOL, sin_dosis))

    with caplog.at_level(logging.WARNING):
        cargado = CargarCatalogo(CatalogoRepositoryEnMemoria(catalogo)).ejecutar()

    assert cargado.catalogo.medicamentos == (PARACETAMOL,)
    assert "Sin dosis" in caplog.text


def test_sin_medicamentos_el_catalogo_no_esta_disponible() -> None:
    catalogo = replace(CATALOGO, medicamentos=())

    with pytest.raises(CatalogoNoDisponible, match="No hay medicamentos"):
        CargarCatalogo(CatalogoRepositoryEnMemoria(catalogo)).ejecutar()

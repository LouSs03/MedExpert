"""Proveedores para `Depends` (Principio V).

Los routers nunca instancian repositorios ni el motor: los reciben de aquí.
"""

import logging
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends, FastAPI, Request
from fastapi.templating import Jinja2Templates

from application.casos_uso.atender_consulta import AtenderConsulta
from application.casos_uso.cargar_catalogo import (
    CargarCatalogo,
    CatalogoCargado,
    CatalogoNoDisponible,
)
from application.casos_uso.cargar_conocimiento import CargarConocimiento, ConocimientoNoDisponible
from domain.catalogo import Catalogo
from domain.conocimiento import ConocimientoMotor
from infrastructure.db.engine import Sesion, get_session
from infrastructure.db.postgres_catalogo_repository import PostgresCatalogoRepository
from infrastructure.db.postgres_conocimiento_repository import PostgresConocimientoRepository
from infrastructure.db.postgres_consulta_repository import PostgresConsultaRepository
from infrastructure.inference.motor_clips import FabricaEntornoMotor, MotorClips

logger = logging.getLogger(__name__)


class ServicioNoDisponible(Exception):
    """El catálogo o el motor no están cargados: no se atiende (FR-018)."""


def cargar_catalogo(app: FastAPI) -> CatalogoCargado | None:
    """Lee el catálogo de la base y lo guarda en el estado de la app; None si no se pudo."""
    try:
        cargado = CargarCatalogo(PostgresCatalogoRepository(app.state.engine)).ejecutar()
    except CatalogoNoDisponible as error:
        logger.error("Catálogo no disponible: %s", error.motivo)
        return None
    app.state.catalogo = cargado
    logger.info(
        "Catálogo cargado: %d medicamentos, %d reglas aprobadas.",
        len(cargado.catalogo.medicamentos),
        cargado.reglas_aprobadas,
    )
    return cargado


def get_catalogo_opcional(request: Request) -> CatalogoCargado | None:
    """Devuelve el catálogo cargado; si falló al arrancar, lo intenta leer de nuevo."""
    cargado: CatalogoCargado | None = getattr(request.app.state, "catalogo", None)
    if cargado is None and getattr(request.app.state, "engine", None) is not None:
        cargado = cargar_catalogo(request.app)
    return cargado


def get_catalogo_cargado(
    cargado: Annotated[CatalogoCargado | None, Depends(get_catalogo_opcional)],
) -> CatalogoCargado:
    """Devuelve el catálogo con la cifra de reglas, o lanza ServicioNoDisponible."""
    if cargado is None:
        raise ServicioNoDisponible
    return cargado


def get_catalogo(cargado: Annotated[CatalogoCargado, Depends(get_catalogo_cargado)]) -> Catalogo:
    """Devuelve las opciones del formulario leídas de la base."""
    return cargado.catalogo


def get_plantillas(request: Request) -> Jinja2Templates:
    """Devuelve el motor de plantillas configurado en la aplicación."""
    plantillas: Jinja2Templates = request.app.state.plantillas
    return plantillas


def get_sesion(request: Request) -> Iterator[Sesion]:
    """Entrega una sesión de base de datos por petición."""
    yield from get_session(request.app.state.engine)


@dataclass(frozen=True)
class MotorCargado:
    """Motor de cinco niveles listo y el conocimiento con el que razona."""

    conocimiento: ConocimientoMotor
    motor: MotorClips


def cargar_motor(app: FastAPI) -> MotorCargado | None:
    """Lee el conocimiento, traduce las reglas y deja el motor en el estado de la app.

    Si el conocimiento no se puede leer o alguna regla no se puede traducir, no hay motor: el
    formulario no evalúa nada antes que evaluar con una base incompleta.
    """
    try:
        conocimiento = CargarConocimiento(
            PostgresConocimientoRepository(app.state.engine)
        ).ejecutar()
        cargado = MotorCargado(conocimiento, MotorClips(FabricaEntornoMotor(conocimiento)))
    except (ConocimientoNoDisponible, ValueError) as error:
        motivo = error.motivo if isinstance(error, ConocimientoNoDisponible) else str(error)
        logger.error("Motor no disponible: %s", motivo)
        return None
    app.state.motor_cargado = cargado
    logger.info("Motor de cinco niveles listo: %d reglas.", len(conocimiento.reglas))
    return cargado


def get_motor_opcional(request: Request) -> MotorCargado | None:
    """Devuelve el motor cargado; si falló al arrancar, lo intenta cargar de nuevo."""
    cargado: MotorCargado | None = getattr(request.app.state, "motor_cargado", None)
    if cargado is None and getattr(request.app.state, "engine", None) is not None:
        cargado = cargar_motor(request.app)
    return cargado


def get_motor_cargado(
    cargado: Annotated[MotorCargado | None, Depends(get_motor_opcional)],
) -> MotorCargado:
    """Devuelve el motor o lanza ServicioNoDisponible."""
    if cargado is None:
        raise ServicioNoDisponible
    return cargado


def get_atender_consulta(
    request: Request,
    cargado: Annotated[MotorCargado, Depends(get_motor_cargado)],
    sesion: Annotated[Sesion, Depends(get_sesion)],
) -> AtenderConsulta:
    """Arma el caso de uso que evalúa y registra la consulta del formulario."""
    return AtenderConsulta(
        cargado.motor, PostgresConsultaRepository(sesion), request.app.state.salvaguarda
    )

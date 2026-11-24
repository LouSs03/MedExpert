"""Proveedores para `Depends` (Principio V).

Los routers nunca instancian repositorios ni el motor: los reciben de aquí.
"""

import logging
from collections.abc import Iterator
from typing import Annotated

from fastapi import Depends, FastAPI, Request
from fastapi.templating import Jinja2Templates

from application.casos_uso.cargar_catalogo import (
    CargarCatalogo,
    CatalogoCargado,
    CatalogoNoDisponible,
)
from application.casos_uso.evaluar_consulta import EvaluarConsulta
from application.casos_uso.registrar_consulta import RegistrarConsulta
from domain.base_conocimiento import BaseConocimiento
from domain.catalogo import Catalogo
from domain.vocabulario import Vocabulario
from infrastructure.db.engine import Sesion, get_session
from infrastructure.db.postgres_catalogo_repository import PostgresCatalogoRepository
from infrastructure.db.postgres_consulta_repository import PostgresConsultaRepository

logger = logging.getLogger(__name__)


class ServicioNoDisponible(Exception):
    """El catálogo o la base de conocimiento no están cargados: no se atiende (FR-018)."""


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


def get_base_opcional(request: Request) -> BaseConocimiento | None:
    """Devuelve la base de reglas del motor anterior, o None (no se carga con el esquema v2)."""
    base: BaseConocimiento | None = getattr(request.app.state, "base", None)
    return base


def get_base(
    base: Annotated[BaseConocimiento | None, Depends(get_base_opcional)],
) -> BaseConocimiento:
    """Devuelve la base de conocimiento o lanza ServicioNoDisponible."""
    if base is None:
        raise ServicioNoDisponible
    return base


def get_vocabulario(base: Annotated[BaseConocimiento, Depends(get_base)]) -> Vocabulario:
    """Devuelve el vocabulario cerrado de la base cargada."""
    return base.vocabulario


def get_plantillas(request: Request) -> Jinja2Templates:
    """Devuelve el motor de plantillas configurado en la aplicación."""
    plantillas: Jinja2Templates = request.app.state.plantillas
    return plantillas


def get_sesion(request: Request) -> Iterator[Sesion]:
    """Entrega una sesión de base de datos por petición."""
    yield from get_session(request.app.state.engine)


def get_registrar_consulta(
    sesion: Annotated[Sesion, Depends(get_sesion)],
) -> RegistrarConsulta:
    """Arma el caso de uso que registra la consulta del formulario de cuatro pasos."""
    return RegistrarConsulta(PostgresConsultaRepository(sesion))


def get_evaluar_consulta(
    request: Request,
    base: Annotated[BaseConocimiento, Depends(get_base)],
    sesion: Annotated[Sesion, Depends(get_sesion)],
) -> EvaluarConsulta:
    """Arma el caso de uso EvaluarConsulta del motor anterior (API JSON)."""
    estado = request.app.state
    return EvaluarConsulta(
        vocabulario=base.vocabulario,
        motor=estado.motor,
        estrategia=estado.estrategia,
        consultas=PostgresConsultaRepository(sesion),
        salvaguarda=estado.salvaguarda,
    )

"""Composición de la aplicación (raíz de composición).

Se arranca con `uvicorn api.main:create_app --factory --app-dir src`: no hay objeto `app` a nivel de
módulo, y el estado se asigna una sola vez en el ciclo de vida.
"""

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from api.dependencias import ServicioNoDisponible, cargar_catalogo
from api.esquemas import AVISO, ErrorValidacionDTO
from api.routers import consulta, salud
from domain.resolucion_nivel import ResolucionPorSeveridad
from infrastructure.config import cargar_configuracion
from infrastructure.db.engine import crear_engine
from infrastructure.logging import configurar_logging

DIRECTORIO = Path(__file__).resolve().parent
logger = logging.getLogger(__name__)


@asynccontextmanager
async def ciclo_de_vida(app: FastAPI) -> AsyncIterator[None]:
    """Carga la configuración y el catálogo al arrancar; libera el engine al cerrar."""
    configuracion = cargar_configuracion()
    configurar_logging(configuracion)
    engine = crear_engine(configuracion.database_url)
    app.state.engine = engine
    app.state.salvaguarda = configuracion.salvaguarda
    app.state.estrategia = ResolucionPorSeveridad()
    # El motor anterior no sabe leer las reglas del esquema v2 (regla_premisa) y el de cinco
    # niveles aún no existe: no se carga ninguna base de reglas, y la API JSON responde 503.
    app.state.base = None
    cargar_catalogo(app)
    try:
        yield
    finally:
        engine.dispose()


def _es_api(request: Request) -> bool:
    return request.url.path.startswith("/api/") or request.url.path == "/salud"


async def _manejar_no_disponible(request: Request, _error: Exception) -> Response:
    if _es_api(request):
        return JSONResponse(
            status_code=503,
            content={"detalle": "La base de conocimiento no está disponible."},
        )
    plantillas: Jinja2Templates = request.app.state.plantillas
    return plantillas.TemplateResponse(
        request, "no_disponible.html", {"aviso": AVISO}, status_code=503
    )


async def _manejar_validacion(request: Request, error: Exception) -> Response:
    if not _es_api(request):
        assert isinstance(error, RequestValidationError)
        return await request_validation_exception_handler(request, error)
    cuerpo = ErrorValidacionDTO(
        detalle="La consulta no es válida: revise el medicamento y los síntomas.",
        valores_rechazados=[],
    )
    return JSONResponse(status_code=422, content=cuerpo.model_dump())


def create_app() -> FastAPI:
    """Crea la aplicación FastAPI con sus rutas, plantillas y manejadores de error."""
    app = FastAPI(title="MedExpert", lifespan=ciclo_de_vida)
    app.state.base = None
    app.state.catalogo = None
    app.state.engine = None
    app.state.plantillas = Jinja2Templates(directory=DIRECTORIO / "plantillas")
    app.mount("/estaticos", StaticFiles(directory=DIRECTORIO / "estaticos"), name="estaticos")
    app.mount("/static", StaticFiles(directory=DIRECTORIO / "static"), name="static")
    app.include_router(consulta.router)
    app.include_router(salud.router)
    app.add_exception_handler(ServicioNoDisponible, _manejar_no_disponible)
    app.add_exception_handler(RequestValidationError, _manejar_validacion)
    return app

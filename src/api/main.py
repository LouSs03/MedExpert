"""Composición de la aplicación (raíz de composición).

Se arranca con `uvicorn api.main:create_app --factory --app-dir src`: no hay objeto `app` a nivel de
módulo, y el estado se asigna una sola vez en el ciclo de vida.
"""

import hashlib
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from api.dependencias import ServicioNoDisponible, cargar_catalogo, cargar_motor
from api.routers import consulta, salud
from domain.mensajes_sistema import ConfiguracionSalvaguarda
from infrastructure.config import cargar_configuracion
from infrastructure.db.engine import crear_engine
from infrastructure.logging import configurar_logging

DIRECTORIO = Path(__file__).resolve().parent
logger = logging.getLogger(__name__)


@asynccontextmanager
async def ciclo_de_vida(app: FastAPI) -> AsyncIterator[None]:
    """Carga la configuración, el catálogo y el motor al arrancar; libera el engine al cerrar."""
    configuracion = cargar_configuracion()
    configurar_logging(configuracion)
    engine = crear_engine(configuracion.database_url)
    app.state.engine = engine
    app.state.salvaguarda = configuracion.salvaguarda
    cargar_catalogo(app)
    cargar_motor(app)
    try:
        yield
    finally:
        engine.dispose()


async def _manejar_no_disponible(request: Request, _error: Exception) -> Response:
    plantillas: Jinja2Templates = request.app.state.plantillas
    return plantillas.TemplateResponse(request, "no_disponible.html", status_code=503)


def _version_estaticos() -> str:
    """Huella corta del contenido de los estáticos (CSS y JS), para romper la caché del navegador.

    Las plantillas la añaden como `?v=...` a cada recurso: la URL cambia solo cuando cambia el
    contenido, así una edición de los estilos siempre se carga y nunca queda una versión cacheada.
    """
    sello = hashlib.sha1(usedforsecurity=False)
    for carpeta in ("estaticos", "static"):
        raiz = DIRECTORIO / carpeta
        for ruta in sorted(raiz.rglob("*")):
            if ruta.is_file() and ruta.suffix in (".css", ".js"):
                sello.update(ruta.read_bytes())
    return sello.hexdigest()[:10]


def create_app() -> FastAPI:
    """Crea la aplicación FastAPI con sus rutas, plantillas y manejadores de error."""
    app = FastAPI(title="MedExpert", lifespan=ciclo_de_vida)
    app.state.catalogo = None
    app.state.motor_cargado = None
    app.state.engine = None
    app.state.salvaguarda = ConfiguracionSalvaguarda()
    plantillas = Jinja2Templates(directory=DIRECTORIO / "plantillas")
    plantillas.env.globals["v_estaticos"] = _version_estaticos()
    app.state.plantillas = plantillas
    app.mount("/estaticos", StaticFiles(directory=DIRECTORIO / "estaticos"), name="estaticos")
    app.mount("/static", StaticFiles(directory=DIRECTORIO / "static"), name="static")
    app.include_router(consulta.router)
    app.include_router(salud.router)
    app.add_exception_handler(ServicioNoDisponible, _manejar_no_disponible)
    return app

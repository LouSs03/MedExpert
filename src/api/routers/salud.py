"""Estado del servicio."""

from typing import Annotated

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse

from api.dependencias import get_catalogo_opcional
from application.casos_uso.cargar_catalogo import CatalogoCargado

router = APIRouter()


@router.get("/salud")
def salud(
    cargado: Annotated[CatalogoCargado | None, Depends(get_catalogo_opcional)],
) -> JSONResponse:
    """Indica si el catálogo del formulario está disponible; el motor aún está en construcción."""
    if cargado is None:
        return JSONResponse(status_code=503, content={"catalogo": "no_disponible"})
    return JSONResponse(
        content={
            "catalogo": "disponible",
            "medicamentos": len(cargado.catalogo.medicamentos),
            "reglas_aprobadas": cargado.reglas_aprobadas,
            "motor": "en_construccion",
        }
    )

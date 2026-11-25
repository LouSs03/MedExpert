"""Estado del servicio."""

from typing import Annotated

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse

from api.dependencias import MotorCargado, get_catalogo_opcional, get_motor_opcional
from application.casos_uso.cargar_catalogo import CatalogoCargado

router = APIRouter()


@router.get("/salud")
def salud(
    cargado: Annotated[CatalogoCargado | None, Depends(get_catalogo_opcional)],
    motor: Annotated[MotorCargado | None, Depends(get_motor_opcional)],
) -> JSONResponse:
    """Indica si el catálogo y el motor de cinco niveles están disponibles."""
    if cargado is None or motor is None:
        return JSONResponse(
            status_code=503,
            content={
                "catalogo": "disponible" if cargado else "no_disponible",
                "motor": "disponible" if motor else "no_disponible",
            },
        )
    return JSONResponse(
        content={
            "catalogo": "disponible",
            "medicamentos": len(cargado.catalogo.medicamentos),
            "reglas_aprobadas": cargado.reglas_aprobadas,
            "motor": "disponible",
            "reglas_en_el_motor": len(motor.conocimiento.reglas),
        }
    )

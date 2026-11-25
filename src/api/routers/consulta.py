"""Rutas de la consulta: portada, formulario de cuatro pasos y resultado del motor."""

from typing import Annotated

from fastapi import APIRouter, Depends, Path, Request
from fastapi.responses import HTMLResponse, Response
from fastapi.templating import Jinja2Templates
from starlette.concurrency import run_in_threadpool

from api.aviso import AVISO
from api.dependencias import (
    MotorCargado,
    get_atender_consulta,
    get_catalogo,
    get_catalogo_cargado,
    get_motor_cargado,
    get_plantillas,
)
from api.formulario import PASO_RESUMEN, TOTAL_PASOS, Estado
from api.validacion import Errores, datos_consulta, primer_paso_incompleto
from api.vista_pasos import contexto_formulario
from api.vista_resultado import contexto_resultado
from application.casos_uso.atender_consulta import AtenderConsulta
from application.casos_uso.cargar_catalogo import CatalogoCargado
from domain.catalogo import Catalogo

router = APIRouter()

CABECERA_PERSISTIDA = "X-Consulta-Persistida"

Plantillas = Annotated[Jinja2Templates, Depends(get_plantillas)]
CatalogoDep = Annotated[Catalogo, Depends(get_catalogo)]
Atender = Annotated[AtenderConsulta, Depends(get_atender_consulta)]
MotorDep = Annotated[MotorCargado, Depends(get_motor_cargado)]


def _marcar_persistencia(respuesta: Response, persistida: bool) -> None:
    """Añade la marca interna de persistencia (FR-019); no se muestra como texto."""
    respuesta.headers[CABECERA_PERSISTIDA] = "true" if persistida else "false"


def _enumerar(nombres: list[str]) -> str:
    """Une nombres en español: «A», «A y B», «A, B y C» («e» ante sonido /i/)."""
    if len(nombres) <= 1:
        return "".join(nombres)
    ultimo = nombres[-1]
    conjuncion = "e" if ultimo.lower().startswith(("i", "hi")) else "y"
    return f"{', '.join(nombres[:-1])} {conjuncion} {ultimo}"


def _paso(
    request: Request,
    plantillas: Jinja2Templates,
    catalogo: Catalogo,
    paso: int,
    estado: Estado,
    errores: Errores | None = None,
) -> HTMLResponse:
    return plantillas.TemplateResponse(
        request,
        "consulta.html",
        {"aviso": AVISO, **contexto_formulario(paso, estado, catalogo, errores)},
        status_code=422 if errores else 200,
    )


@router.get("/", response_class=HTMLResponse)
def mostrar_portada(
    request: Request,
    plantillas: Plantillas,
    cargado: Annotated[CatalogoCargado, Depends(get_catalogo_cargado)],
) -> HTMLResponse:
    """Muestra la portada con cifras reales leídas de la base."""
    catalogo = cargado.catalogo
    return plantillas.TemplateResponse(
        request,
        "portada.html",
        {
            "aviso": AVISO,
            "num_reglas": cargado.reglas_aprobadas,
            "medicamentos": _enumerar([m.nombre for m in catalogo.medicamentos]),
            "num_medicamentos": len(catalogo.medicamentos),
            "num_sintomas": len(catalogo.sintomas),
            "num_condiciones": len(catalogo.condiciones),
        },
    )


@router.get("/consulta/paso/{paso}", response_class=HTMLResponse)
def mostrar_paso(
    request: Request,
    plantillas: Plantillas,
    catalogo: CatalogoDep,
    paso: Annotated[int, Path(ge=1, le=TOTAL_PASOS)],
) -> HTMLResponse:
    """Muestra uno de los cuatro pasos con el estado que viaja en la URL.

    Si algún paso anterior está incompleto (al avanzar o al manipular la URL), se muestra ese
    paso con sus errores junto a cada campo y estado 422.
    """
    estado = Estado.desde(request.query_params)
    accion = request.query_params.get("accion", "")
    if paso == 1 and accion:
        # «Agregar» o «Quitar» sin JavaScript: vuelve al paso 1 sin validar.
        estado = estado.aplicar(accion, maximo=len(catalogo.medicamentos))
        return _paso(request, plantillas, catalogo, 1, estado)
    incompleto = primer_paso_incompleto(paso, estado, catalogo)
    if incompleto is not None:
        anterior, errores = incompleto
        return _paso(request, plantillas, catalogo, anterior, estado, errores)
    return _paso(request, plantillas, catalogo, paso, estado)


@router.post("/consulta", response_class=HTMLResponse)
async def enviar_consulta(
    request: Request,
    plantillas: Plantillas,
    catalogo: CatalogoDep,
    motor: MotorDep,
    atender: Atender,
) -> HTMLResponse:
    """Evalúa la consulta de los cuatro pasos con el motor, la registra y muestra el resultado.

    Vuelve a validar todo lo recibido: si falta algo, muestra el primer paso incompleto (422) y
    no evalúa ni registra nada.
    """
    estado = Estado.desde(await request.form())
    incompleto = primer_paso_incompleto(PASO_RESUMEN, estado, catalogo)
    if incompleto is not None:
        paso, errores = incompleto
        return _paso(request, plantillas, catalogo, paso, estado, errores)
    datos = datos_consulta(estado, catalogo)
    resultado = await run_in_threadpool(atender.ejecutar, datos)
    respuesta = plantillas.TemplateResponse(
        request,
        "resultado.html",
        {"aviso": AVISO, **contexto_resultado(resultado, datos, motor.conocimiento.nombres())},
    )
    _marcar_persistencia(respuesta, resultado.registrada)
    return respuesta

"""Rutas de la consulta: portada, formulario de cuatro pasos y API JSON (contracts/http.md)."""

from typing import Annotated

from fastapi import APIRouter, Depends, Path, Request
from fastapi.responses import HTMLResponse, JSONResponse, Response
from fastapi.templating import Jinja2Templates
from starlette.concurrency import run_in_threadpool

from api.dependencias import (
    get_base,
    get_catalogo,
    get_catalogo_cargado,
    get_evaluar_consulta,
    get_plantillas,
    get_registrar_consulta,
)
from api.esquemas import (
    AVISO,
    ConsultaEntradaDTO,
    ErrorValidacionDTO,
    ResultadoDTO,
    a_resultado_dto,
)
from api.formulario import PASO_RESUMEN, TOTAL_PASOS, Estado
from api.validacion import Errores, datos_consulta, primer_paso_incompleto
from api.vista_pasos import contexto_formulario
from application.casos_uso.cargar_catalogo import CatalogoCargado
from application.casos_uso.evaluar_consulta import EvaluarConsulta
from application.casos_uso.registrar_consulta import RegistrarConsulta
from domain.catalogo import Catalogo
from domain.errores import VocabularioInvalido

router = APIRouter()

CABECERA_PERSISTIDA = "X-Consulta-Persistida"

Plantillas = Annotated[Jinja2Templates, Depends(get_plantillas)]
CatalogoDep = Annotated[Catalogo, Depends(get_catalogo)]
CasoDeUso = Annotated[EvaluarConsulta, Depends(get_evaluar_consulta)]
Registrar = Annotated[RegistrarConsulta, Depends(get_registrar_consulta)]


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
    request: Request, plantillas: Plantillas, catalogo: CatalogoDep, registrar: Registrar
) -> HTMLResponse:
    """Registra la consulta de los cuatro pasos y muestra la página provisional.

    Vuelve a validar todo lo recibido: si falta algo, muestra el primer paso incompleto (422) y
    no registra nada. El motor aún no existe: la consulta se guarda sin nivel.
    """
    estado = Estado.desde(await request.form())
    incompleto = primer_paso_incompleto(PASO_RESUMEN, estado, catalogo)
    if incompleto is not None:
        paso, errores = incompleto
        return _paso(request, plantillas, catalogo, paso, estado, errores)
    resultado = await run_in_threadpool(registrar.ejecutar, datos_consulta(estado, catalogo))
    respuesta = plantillas.TemplateResponse(
        request, "consulta_enviada.html", {"aviso": AVISO, "persistida": resultado.registrada}
    )
    _marcar_persistencia(respuesta, resultado.registrada)
    return respuesta


@router.post(
    "/api/v1/consultas",
    dependencies=[Depends(get_base)],
    response_model=ResultadoDTO,
    responses={422: {"model": ErrorValidacionDTO}},
)
def consultar_api(
    entrada: ConsultaEntradaDTO, caso: CasoDeUso, respuesta: Response
) -> Response | ResultadoDTO:
    """Evalúa una consulta en JSON con el motor anterior (503 hasta el motor de cinco niveles)."""
    try:
        resultado = caso.ejecutar(entrada.medicamento, entrada.sintomas, entrada.condiciones)
    except VocabularioInvalido as error:
        cuerpo = ErrorValidacionDTO(
            detalle=" ".join(error.problemas) or "La consulta contiene valores no reconocidos.",
            valores_rechazados=list(error.valores_rechazados),
        )
        return JSONResponse(status_code=422, content=cuerpo.model_dump())
    _marcar_persistencia(respuesta, resultado.persistida)
    return a_resultado_dto(resultado)

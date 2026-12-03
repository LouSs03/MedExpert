"""Contexto de cada paso del formulario a partir del estado, el catálogo y los errores.

Todas las opciones salen del catálogo leído de la base; aquí solo se arman las etiquetas.
"""

from decimal import Decimal
from typing import Any

from api.formulario import OPCIONES_DIAS, Estado, contexto_paso
from api.validacion import MENSAJES, Errores, grupos_paso_2
from domain.catalogo import (
    FRECUENCIAS_HORAS,
    Catalogo,
    MedicamentoCatalogo,
    Presentacion,
    Termino,
)


def _numero(valor: Decimal) -> str:
    """500.00 → «500»; 250.50 → «250,5» (coma decimal)."""
    texto = format(valor.normalize(), "f")
    return texto.replace(".", ",")


def etiqueta_presentacion(presentacion: Presentacion) -> str:
    """«<mg> mg (<unidades> tableta/s)», p. ej. «500 mg (2 tabletas)»."""
    unidades = presentacion.unidades_por_toma
    tabletas = "tableta" if unidades == 1 else "tabletas"
    return f"{_numero(presentacion.mg)} mg ({unidades} {tabletas})"


def etiqueta_frecuencia(horas: int) -> str:
    """«Cada 8 horas»."""
    return f"Cada {horas} horas"


def _opciones_dosis(medicamento: MedicamentoCatalogo) -> list[tuple[str, str]]:
    return [(str(p.id), etiqueta_presentacion(p)) for p in medicamento.presentaciones]


def _contexto_paso_1(estado: Estado, catalogo: Catalogo, errores: Errores) -> dict[str, Any]:
    tarjetas = []
    for n, tarjeta in enumerate(estado.tarjetas, start=1):
        medicamento = catalogo.medicamento(tarjeta.medicamento)
        tarjetas.append(
            {
                "numero": n,
                "medicamento": tarjeta.medicamento,
                "dosis": tarjeta.dosis,
                "frecuencia": tarjeta.frecuencia,
                # Sin medicamento elegido, dosis y frecuencia quedan deshabilitadas.
                "opciones_dosis": _opciones_dosis(medicamento) if medicamento else None,
                "errores": {
                    campo: errores.get(f"{campo}_{n}")
                    for campo in ("medicamento", "dosis", "frecuencia")
                },
            }
        )
    return {
        "tarjetas": tarjetas,
        "medicamentos": [(m.codigo, m.nombre) for m in catalogo.medicamentos],
        "frecuencias": [(str(h), etiqueta_frecuencia(h)) for h in FRECUENCIAS_HORAS],
        "opciones_dias": OPCIONES_DIAS,
        "error_dias": errores.get("dias"),
        # Una tarjeta por producto como máximo: con todas ocupadas no se ofrece agregar otra.
        "maximo_tarjetas": len(catalogo.medicamentos),
        "datos_js": {
            "presentaciones": {m.codigo: _opciones_dosis(m) for m in catalogo.medicamentos},
            "nombres": {m.codigo: m.nombre for m in catalogo.medicamentos},
            "maximo": len(catalogo.medicamentos),
            "mensajes": MENSAJES,
        },
    }


def _contexto_paso_2(estado: Estado, catalogo: Catalogo, errores: Errores) -> dict[str, Any]:
    grupos = []
    for grupo in grupos_paso_2(catalogo):
        elegidos: tuple[str, ...] = getattr(estado, grupo.clave)
        grupos.append(
            {
                "id": grupo.id,
                "campo": grupo.clave,
                "pregunta": grupo.pregunta,
                "aclaracion": grupo.aclaracion,
                "opciones": [(o.codigo, o.nombre, o.codigo in elegidos) for o in grupo.opciones],
                "campo_ninguna": grupo.campo_ninguna,
                "ninguna": grupo.ninguna,
                "ninguna_marcada": getattr(estado, grupo.campo_ninguna),
                "error": errores.get(grupo.id),
            }
        )
    return {"grupos": grupos, "datos_js": {"mensajes": MENSAJES}}


def _contexto_paso_3(estado: Estado, catalogo: Catalogo, errores: Errores) -> dict[str, Any]:
    return {
        "opciones": [(s.codigo, s.nombre, s.codigo in estado.sintomas) for s in catalogo.sintomas],
        "error": errores.get("grupo-sintomas"),
    }


def _nombres(codigos: tuple[str, ...], opciones: tuple[Termino, ...]) -> list[str]:
    por_codigo = {o.codigo: o.nombre for o in opciones}
    return [por_codigo[c] for c in codigos if c in por_codigo]


def _contexto_paso_4(estado: Estado, catalogo: Catalogo) -> dict[str, Any]:
    """Resumen reconstruido con el estado real que llega en la petición, no con uno guardado."""
    dias = dict(OPCIONES_DIAS).get(estado.dias, estado.dias)
    medicamentos = []
    for tarjeta in estado.tarjetas:
        medicamento = catalogo.medicamento(tarjeta.medicamento)
        presentacion = medicamento.presentacion(int(tarjeta.dosis)) if medicamento else None
        if medicamento is None or presentacion is None:  # no ocurre: la ruta valida antes
            continue
        medicamentos.append(
            {
                "nombre": medicamento.nombre,
                "dosis": etiqueta_presentacion(presentacion),
                "frecuencia": etiqueta_frecuencia(int(tarjeta.frecuencia)),
                "dias": dias,
            }
        )
    grupos = [
        {
            "id": f"resumen-{g.clave}",
            "titulo": g.titulo,
            "elegidos": _nombres(getattr(estado, g.clave), g.opciones) or [g.ninguna],
            "editar": g.editar,
        }
        for g in grupos_paso_2(catalogo)
    ]
    return {
        "resumen": {
            "medicamentos": medicamentos,
            "grupos": grupos,
            "sintomas": _nombres(estado.sintomas, catalogo.sintomas) or ["Ninguno"],
        },
        "editar": {paso: estado.url(paso, volver_resumen=True) for paso in (1, 2, 3)},
    }


def contexto_formulario(
    paso: int, estado: Estado, catalogo: Catalogo, errores: Errores | None = None
) -> dict[str, Any]:
    """Contexto completo de consulta.html para un paso, con sus errores (si los hay)."""
    errores = errores or {}
    contexto = contexto_paso(paso, estado)
    contexto["errores"] = errores
    if paso == 1:
        contexto.update(_contexto_paso_1(estado, catalogo, errores))
    elif paso == 2:
        contexto.update(_contexto_paso_2(estado, catalogo, errores))
    elif paso == 3:
        contexto.update(_contexto_paso_3(estado, catalogo, errores))
    else:
        contexto.update(_contexto_paso_4(estado, catalogo))
    return contexto

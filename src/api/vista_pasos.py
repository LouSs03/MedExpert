"""Contexto de cada paso del formulario a partir del estado, el catálogo y los errores.

Todas las opciones salen del catálogo leído de la base; aquí solo se arman las etiquetas.
"""

from decimal import Decimal
from typing import Any

from api.formulario import OPCIONES_DIAS, Estado, contexto_paso
from api.validacion import MENSAJES, Errores, grupos_paso_2
from domain.catalogo import FRECUENCIAS_HORAS, Catalogo, MedicamentoCatalogo, Presentacion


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
    return contexto

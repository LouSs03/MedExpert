"""Contexto de la página de resultado del motor de cinco niveles.

Ningún texto clínico se escribe aquí: los mensajes salen de regla_mensaje (vía el hallazgo) y el
de combinación no cubierta es el texto del sistema que ya existía. Este módulo solo pone
etiquetas de interfaz (qué significa cada nivel, qué mide cada cifra) y arma la explicación con
datos reales del motor.
"""

from decimal import Decimal
from typing import Any

from api.formulario import DIAS_MAS_DE_MAXIMO, DIAS_MAXIMO_LISTADO
from api.vista_pasos import etiqueta_frecuencia, etiqueta_presentacion
from application.casos_uso.atender_consulta import ResultadoConsulta
from domain.catalogo import DatosConsulta
from domain.evaluacion import Cifra, Hallazgo, TipoCifra
from domain.mensajes_sistema import enumerar
from domain.nivel import Nivel

# (complemento del título, párrafo). Textos de interfaz ya aprobados: explican el nivel.
ENCABEZADOS = {
    Nivel.ORIENTAR: (
        "lee las recomendaciones",
        "Las reglas aplicadas permiten orientarte en este caso. Lee las recomendaciones antes de "
        "tomar el medicamento.",
    ),
    Nivel.ADVERTIR: (
        "consulta antes de usar",
        "Las reglas aplicadas piden precaución en este caso. Lee las recomendaciones y consulta a "
        "un médico o farmacéutico antes de usar el medicamento.",
    ),
    Nivel.DERIVAR: (
        "acude a un profesional",
        "Las reglas aplicadas indican que este caso debe evaluarlo un médico.",
    ),
}
ENCABEZADO_SIN_REGLA = (
    "caso no cubierto",
    "Ninguna regla validada cubre esta combinación, así que el sistema no da una orientación "
    "propia y te remite a un médico.",
)
GENERAL = "CONSULTA"
"""data-medicamento del grupo de hallazgos que no son de un medicamento concreto."""


def _numero(valor: Decimal) -> str:
    """5500.0 → «5500»; 250.50 → «250,5»."""
    return format(valor.normalize(), "f").replace(".", ",")


def _dias(dias: int) -> str:
    return f"más de {DIAS_MAXIMO_LISTADO}" if dias >= DIAS_MAS_DE_MAXIMO else str(dias)


def _cifra(cifra: Cifra, nombres: dict[str, str]) -> tuple[str, str]:
    """(etiqueta, valor) de una cifra del nivel 1."""
    referente = nombres.get(cifra.referente or "", cifra.referente or "")
    if cifra.tipo is TipoCifra.DOSIS_DIARIA:
        return f"Dosis diaria calculada de {referente.lower()}", f"{_numero(cifra.valor)} mg"
    if cifra.tipo is TipoCifra.UMBRAL:
        return "Umbral superado", f"{_numero(cifra.valor)} mg al día"
    if cifra.tipo is TipoCifra.PRESENTACION_MG:
        return "Presentación", f"{_numero(cifra.valor)} mg"
    if cifra.tipo is TipoCifra.FRECUENCIA:
        return "Frecuencia declarada", f"cada {_numero(cifra.valor)} horas"
    if cifra.tipo is TipoCifra.INTERVALO_MINIMO:
        return "Intervalo mínimo exigido", f"{_numero(cifra.valor)} horas"
    if cifra.tipo is TipoCifra.DIAS:
        return "Días declarados", _dias(int(cifra.valor))
    return f"Productos con {referente.lower()}", _numero(cifra.valor)


def _hallazgo(h: Hallazgo, nombres: dict[str, str]) -> dict[str, Any]:
    return {
        "codigo": h.codigo,
        "nivel": h.nivel.value,
        "nivel_etiqueta": h.nivel.etiqueta,
        "mensajes": h.mensajes,
        "cifras": [_cifra(c, nombres) for c in h.cifras],
    }


def contexto_resultado(
    resultado: ResultadoConsulta, datos: DatosConsulta, nombres: dict[str, str]
) -> dict[str, Any]:
    """Contexto de resultado.html con datos reales del motor."""
    evaluacion = resultado.evaluacion
    resolucion = evaluacion.resolucion
    nombre = {t.medicamento.codigo: t.medicamento.nombre for t in datos.medicamentos}
    complemento, parrafo = (
        ENCABEZADO_SIN_REGLA if resolucion.sin_regla else ENCABEZADOS[resolucion.nivel]
    )

    grupos = []
    for toma in datos.medicamentos:
        hallazgos = evaluacion.hallazgos_de(toma.medicamento.codigo)
        grupos.append(
            {
                "codigo": toma.medicamento.codigo,
                "nombre": toma.medicamento.nombre,
                "dosis": etiqueta_presentacion(toma.presentacion),
                "frecuencia": etiqueta_frecuencia(toma.frecuencia_horas),
                "hallazgos": [_hallazgo(h, nombres) for h in hallazgos],
            }
        )
    general = [_hallazgo(h, nombres) for h in evaluacion.hallazgos_de(None)]

    aplicadas = [
        (codigo, enumerar([nombre[m] for m in meds]) if meds else "la consulta en conjunto")
        for codigo, meds in evaluacion.reglas_aplicadas()
    ]
    sintomas = {s.codigo: s.nombre for s in datos.sintomas}

    def causas(reglas: tuple[str, ...], salvaguarda: tuple[str, ...]) -> str:
        partes = list(reglas)
        if salvaguarda:
            nombrados = enumerar([f"«{sintomas[c]}»" for c in salvaguarda])
            partes.append(f"la salvaguarda de cobertura ({nombrados})")
        return enumerar(partes)

    subidas = [
        {
            "nivel_motor": s.nivel_motor,
            "desde": s.desde.etiqueta if s.desde else None,
            "hasta": s.hasta.etiqueta,
            "reglas": causas(s.reglas, s.salvaguarda),
        }
        for s in resolucion.subidas
    ]

    dosis_por_principio = [
        (nombres.get(p.codigo, p.codigo), f"{_numero(p.mg_al_dia)} mg al día")
        for p in evaluacion.abstraccion.principios_activos
    ]
    return {
        "nivel": resolucion.nivel.value,
        "nivel_etiqueta": resolucion.nivel.etiqueta,
        "sin_regla": resolucion.sin_regla,
        "titulo_complemento": complemento,
        "parrafo": parrafo,
        "persistida": resultado.registrada,
        "salvaguarda": bool(resolucion.sintomas_no_cubiertos),
        "mensajes_sistema": resultado.mensajes_sistema,
        "grupos": grupos,
        "general": general,
        "grupo_general": GENERAL,
        "aplicadas": aplicadas,
        "subidas": subidas,
        "metricas": {
            "reglas": len(aplicadas),
            "dosis": dosis_por_principio,
            "dias": _dias(datos.dias_tratamiento),
        },
    }

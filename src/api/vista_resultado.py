"""Contexto de la página de resultado del motor de cinco niveles.

Ningún texto clínico se escribe aquí: los mensajes salen de regla_mensaje (vía el hallazgo) y el
de combinación no cubierta es el texto del sistema que ya existía. Este módulo solo pone
etiquetas de interfaz (qué significa cada nivel, qué mide cada cifra) y arma la explicación con
datos reales del motor.

Dos bloques después de los mensajes de las reglas:
- «Lo que va a tomar», siempre: cifras del nivel 1 y de limite_dosis, no consejo.
- «Cómo tomarlo», solo si el nivel final es ORIENTAR: los textos de medicamento_informacion, en
  orden. En ADVERTIR o DERIVAR no se muestra: explicar cómo tomar algo que el sistema acaba de
  desaconsejar sería contradictorio.
"""

from decimal import Decimal
from typing import Any

from api.formulario import DIAS_MAS_DE_MAXIMO, DIAS_MAXIMO_LISTADO
from api.vista_pasos import etiqueta_frecuencia, etiqueta_presentacion
from application.casos_uso.atender_consulta import ResultadoConsulta
from domain.catalogo import DatosConsulta, TomaMedicamento
from domain.conocimiento import ConocimientoMotor
from domain.evaluacion import Abstraccion, Cifra, Hallazgo, TipoCifra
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


def _dias_en_palabras(dias: int) -> str:
    return f"{_dias(dias)} {'día' if dias == 1 else 'días'}"


def _lo_declarado(toma: TomaMedicamento, dias: int) -> str:
    """«2 tabletas de 500 mg cada 6 horas, durante 5 días»."""
    unidades = toma.presentacion.unidades_por_toma
    return (
        f"{unidades} {'tableta' if unidades == 1 else 'tabletas'} de "
        f"{_numero(toma.presentacion.mg)} mg cada {toma.frecuencia_horas} horas, "
        f"durante {_dias_en_palabras(dias)}"
    )


def _lo_que_va_a_tomar(
    datos: DatosConsulta, abstraccion: Abstraccion, nombres: dict[str, str]
) -> list[dict[str, Any]]:
    """Por medicamento: lo declarado en palabras y las cifras del nivel 1 (nunca consejo)."""
    nombre = {t.medicamento.codigo: t.medicamento.nombre for t in datos.medicamentos}
    condicion = {c.codigo: c.nombre for c in datos.condiciones}
    bloque = []
    for toma in datos.medicamentos:
        calculo = abstraccion.toma(toma.medicamento.codigo)
        if calculo is None:
            continue
        pa = abstraccion.principio_activo(calculo.principio_activo)
        assert pa is not None
        dosis_diaria = f"{_numero(pa.mg_al_dia)} mg"
        if pa.productos > 1:
            productos = [
                nombre[t.medicamento] for t in abstraccion.tomas if t.principio_activo == pa.codigo
            ]
            dosis_diaria += f", suma de {enumerar(productos)}"
        if pa.umbral_mg is None:
            maximo = "No registrado"
        elif pa.condiciones_umbral:
            causas = enumerar([condicion[c].lower() for c in pa.condiciones_umbral])
            maximo = f"{_numero(pa.umbral_mg)} mg, reducido por {causas}"
        else:
            maximo = f"{_numero(pa.umbral_mg)} mg, límite general"
        nombre_pa = nombres.get(pa.codigo, pa.codigo).lower()
        bloque.append(
            {
                "codigo": toma.medicamento.codigo,
                "nombre": toma.medicamento.nombre,
                "declarado": _lo_declarado(toma, datos.dias_tratamiento),
                "cifras": [
                    ("Dosis por toma", f"{_numero(calculo.mg_por_toma)} mg"),
                    ("Tomas al día", _numero(calculo.tomas_al_dia)),
                    (f"Dosis diaria de {nombre_pa}", dosis_diaria),
                    ("Máximo diario aplicable", maximo),
                    ("Intervalo mínimo exigido", f"{calculo.intervalo_exigido_horas} horas"),
                ],
            }
        )
    return bloque


def _como_tomarlo(datos: DatosConsulta, conocimiento: ConocimientoMotor) -> list[dict[str, Any]]:
    """Textos de medicamento_informacion por medicamento, en orden, con sus fuentes."""
    bloque = []
    for toma in datos.medicamentos:
        informacion = conocimiento.informacion_de(toma.medicamento.codigo)
        if informacion:
            bloque.append(
                {
                    "codigo": toma.medicamento.codigo,
                    "nombre": toma.medicamento.nombre,
                    "textos": [i.texto for i in informacion],
                    "fuentes": list(dict.fromkeys(i.fuente for i in informacion)),
                }
            )
    return bloque


def _hallazgo(h: Hallazgo, nombres: dict[str, str]) -> dict[str, Any]:
    return {
        "codigo": h.codigo,
        "nivel": h.nivel.value,
        "nivel_etiqueta": h.nivel.etiqueta,
        "mensajes": h.mensajes,
        "cifras": [_cifra(c, nombres) for c in h.cifras],
    }


def contexto_resultado(
    resultado: ResultadoConsulta, datos: DatosConsulta, conocimiento: ConocimientoMotor
) -> dict[str, Any]:
    """Contexto de resultado.html con datos reales del motor."""
    nombres = conocimiento.nombres()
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

    def causas(
        reglas: tuple[str, ...], salvaguarda: tuple[str, ...], no_verificados: tuple[str, ...]
    ) -> str:
        partes = list(reglas)
        if salvaguarda:
            nombrados = enumerar([f"«{sintomas[c]}»" for c in salvaguarda])
            partes.append(f"la salvaguarda de cobertura ({nombrados})")
        if no_verificados:
            nombrados = enumerar([nombre[c] for c in no_verificados])
            partes.append(f"la salvaguarda de verificación ({nombrados})")
        return enumerar(partes)

    subidas = [
        {
            "nivel_motor": s.nivel_motor,
            "desde": s.desde.etiqueta if s.desde else None,
            "hasta": s.hasta.etiqueta,
            "reglas": causas(s.reglas, s.salvaguarda, s.medicamentos_no_verificados),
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
        "lo_que_va_a_tomar": _lo_que_va_a_tomar(datos, evaluacion.abstraccion, nombres),
        "como_tomarlo": (
            _como_tomarlo(datos, conocimiento) if resolucion.nivel is Nivel.ORIENTAR else []
        ),
        "metricas": {
            "reglas": len(aplicadas),
            "dosis": dosis_por_principio,
            "dias": _dias(datos.dias_tratamiento),
        },
    }

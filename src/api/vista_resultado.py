"""Contexto de la página de resultado del motor de cinco niveles.

La página es para quien consulta: dice si debe preocuparse y por qué, en lenguaje llano. No
muestra códigos de regla, niveles del motor ni qué regla subió el resultado. Esos datos se
conservan en la clave `explicabilidad` para la vista de explicabilidad, que aún no existe.

Ningún texto clínico se escribe aquí: los mensajes salen de regla_mensaje (vía el hallazgo) y los
del sistema ya estaban definidos. Este módulo solo pone textos de interfaz (en «usted»).

Orden de la página:
1. Veredicto: titular, apoyo y nombre del nivel.
2. Por qué: los mensajes en dos grupos, «Lo más importante» (nivel igual al final) y «Además,
   tenga en cuenta» (el resto), en el orden del nivel 5. Un grupo vacío no se dibuja.
3. «Lo que va a tomar»: cada cifra una sola vez, en frases; en negrita la que causó el veredicto.
4. «Cómo tomarlo», solo si el nivel final es ORIENTAR: explicar cómo tomar algo que el sistema
   acaba de desaconsejar sería contradictorio.
"""

from decimal import Decimal
from typing import Any

from api.formulario import DIAS_MAS_DE_MAXIMO, DIAS_MAXIMO_LISTADO
from application.casos_uso.atender_consulta import ResultadoConsulta
from domain.catalogo import DatosConsulta, TomaMedicamento
from domain.conocimiento import ConocimientoMotor
from domain.evaluacion import Cifra, EvaluacionMotor, Hallazgo, TipoCifra
from domain.mensajes_sistema import MensajeSistema, TipoMensajeSistema, enumerar
from domain.nivel import Nivel

VEREDICTOS = {
    Nivel.ORIENTAR: (
        "No encontramos ningún problema",
        "Con lo que nos indicó no hay conflictos. Aun así, revise las indicaciones de abajo.",
    ),
    Nivel.ADVERTIR: (
        "Consulte antes de tomarlo",
        "Hay algo que conviene revisar con un médico o farmacéutico.",
    ),
    Nivel.DERIVAR: ("No lo tome por su cuenta", "Este caso debe evaluarlo un profesional."),
}
"""(titular, apoyo) por nivel. El sistema informa; nunca dice que se puede tomar algo."""
NIVEL_DE_MENSAJE_SISTEMA = {
    TipoMensajeSistema.COMBINACION_NO_CUBIERTA: Nivel.DERIVAR,
    TipoMensajeSistema.MEDICAMENTO_NO_VERIFICADO: Nivel.DERIVAR,
    TipoMensajeSistema.SINTOMA_NO_CUBIERTO: Nivel.ADVERTIR,
}
"""Nivel que aporta cada mensaje del sistema: decide en qué grupo de «Por qué» se muestra."""
GENERAL = "CONSULTA"
"""data-medicamento de los mensajes que no son de un medicamento concreto."""

Frase = list[tuple[str, bool]]
"""Una frase como trozos (texto, en negrita)."""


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


def _trozos(*trozos: str | tuple[str, bool]) -> Frase:
    return [(t, False) if isinstance(t, str) else t for t in trozos]


def _cifras_causantes(evaluacion: EvaluacionMotor) -> set[tuple[str, str]]:
    """(dato, referente) de las cifras que provocaron el veredicto, para destacarlas.

    Son las de los hallazgos cuyo nivel es el final. Con ORIENTAR no hay nada que «provoque» el
    veredicto, así que no se destaca nada.
    """
    resolucion = evaluacion.resolucion
    if resolucion.nivel is Nivel.ORIENTAR:
        return set()
    causantes: set[tuple[str, str]] = set()
    principios = {p.codigo: p for p in evaluacion.abstraccion.principios_activos}
    for hallazgo in evaluacion.hallazgos:
        if hallazgo.nivel is not resolucion.nivel:
            continue
        medicamento = hallazgo.medicamento or ""
        for cifra in hallazgo.cifras:
            referente = cifra.referente or ""
            if cifra.tipo is TipoCifra.DOSIS_DIARIA:
                causantes.add(("total", referente))
            elif cifra.tipo is TipoCifra.UMBRAL:
                # Si la regla compara con otro número, el máximo de la persona no fue la causa.
                principio = principios.get(referente)
                if principio is not None and cifra.valor == principio.umbral_mg:
                    causantes.add(("maximo", referente))
            elif cifra.tipo in (TipoCifra.FRECUENCIA, TipoCifra.INTERVALO_MINIMO):
                causantes.add(("intervalo", medicamento))
            elif cifra.tipo is TipoCifra.PRESENTACION_MG:
                causantes.add(("presentacion", medicamento))
            elif cifra.tipo is TipoCifra.DIAS:
                causantes.add(("dias", ""))
            elif referente in principios:  # PRODUCTOS con un mismo principio activo
                causantes.add(("total", referente))
    if resolucion.nivel is Nivel.DERIVAR:
        causantes |= {("sin_maximo", m) for m in resolucion.medicamentos_no_verificados}
    return causantes


def _lo_declarado(toma: TomaMedicamento, dias: int, causantes: set[tuple[str, str]]) -> Frase:
    """«2 tabletas de 500 mg cada 6 horas, durante 5 días»."""
    unidades = toma.presentacion.unidades_por_toma
    codigo = toma.medicamento.codigo
    return _trozos(
        f"{unidades} {'tableta' if unidades == 1 else 'tabletas'} de ",
        (f"{_numero(toma.presentacion.mg)} mg", ("presentacion", codigo) in causantes),
        " ",
        (f"cada {toma.frecuencia_horas} horas", ("intervalo", codigo) in causantes),
        ", ",
        (f"durante {_dias_en_palabras(dias)}", ("dias", "") in causantes),
    )


def _lo_que_va_a_tomar(
    datos: DatosConsulta, evaluacion: EvaluacionMotor, nombres: dict[str, str]
) -> list[dict[str, Any]]:
    """Por medicamento, frases con lo declarado y las cifras del nivel 1 (nunca consejo).

    La suma diaria y el máximo son del principio activo: si varios productos lo comparten, se
    dicen una sola vez, en la primera tarjeta, y las demás remiten a ella.
    """
    abstraccion = evaluacion.abstraccion
    nombre = {t.medicamento.codigo: t.medicamento.nombre for t in datos.medicamentos}
    condicion = {c.codigo: c.nombre for c in datos.condiciones}
    causantes = _cifras_causantes(evaluacion)
    ya_dicho: dict[str, str] = {}
    bloque = []
    for toma in datos.medicamentos:
        codigo = toma.medicamento.codigo
        calculo = abstraccion.toma(codigo)
        if calculo is None:
            continue
        pa = abstraccion.principio_activo(calculo.principio_activo)
        assert pa is not None
        nombre_pa = nombres.get(pa.codigo, pa.codigo).lower()
        frases = [_lo_declarado(toma, datos.dias_tratamiento, causantes)]
        if pa.codigo in ya_dicho:
            frases.append(
                _trozos(
                    f"Lo que suma al día y su máximo están en {ya_dicho[pa.codigo]}, porque "
                    f"también contiene {nombre_pa}"
                )
            )
        else:
            ya_dicho[pa.codigo] = toma.medicamento.nombre
            total = ("total", pa.codigo) in causantes
            if pa.productos > 1:
                otros = [
                    nombre[t.medicamento]
                    for t in abstraccion.tomas
                    if t.principio_activo == pa.codigo and t.medicamento != codigo
                ]
                cantidad = (f"{_numero(pa.mg_al_dia)} mg de {nombre_pa} al día", total)
                frases.append(_trozos(f"Junto con {enumerar(otros)}, esto suma ", cantidad))
            else:
                cantidad = (f"{_numero(pa.mg_al_dia)} mg al día", total)
                frases.append(_trozos("Esto suma ", cantidad))
            if pa.umbral_mg is None:
                sin_maximo = ("no está registrado", ("sin_maximo", codigo) in causantes)
                frases.append(_trozos("El máximo para usted ", sin_maximo))
            else:
                causas = enumerar([condicion[c].lower() for c in pa.condiciones_umbral])
                maximo = (
                    f"{_numero(pa.umbral_mg)} mg al día",
                    ("maximo", pa.codigo) in causantes,
                )
                motivo = f", reducido por {causas}" if causas else ""
                frases.append(_trozos("El máximo para usted es ", maximo, motivo))
        intervalo = (
            f"{calculo.intervalo_exigido_horas} horas",
            ("intervalo", codigo) in causantes,
        )
        frases.append(_trozos("Debe dejar al menos ", intervalo, " entre tomas"))
        bloque.append({"codigo": codigo, "nombre": toma.medicamento.nombre, "frases": frases})
    return bloque


def _por_que(
    datos: DatosConsulta,
    evaluacion: EvaluacionMotor,
    mensajes_sistema: tuple[MensajeSistema, ...],
) -> list[dict[str, Any]]:
    """Los dos grupos de «Por qué»; solo los que tienen mensajes.

    Cada regla sale una sola vez aunque se haya disparado para varios medicamentos. Con más de un
    medicamento se dice a cuáles se refiere: algunos mensajes dicen «este producto».
    """
    final = evaluacion.resolucion.nivel
    nombre = {t.medicamento.codigo: t.medicamento.nombre for t in datos.medicamentos}
    importantes: list[dict[str, Any]] = []
    ademas: list[dict[str, Any]] = []
    for mensaje in mensajes_sistema:
        destino = importantes if NIVEL_DE_MENSAJE_SISTEMA[mensaje.tipo] is final else ademas
        destino.append({"sistema": mensaje})

    reglas: dict[str, list[Hallazgo]] = {}
    for hallazgo in evaluacion.hallazgos:
        reglas.setdefault(hallazgo.codigo, []).append(hallazgo)
    for codigo, hallazgos in reglas.items():
        primero = hallazgos[0]
        medicamentos = [h.medicamento for h in hallazgos if h.medicamento is not None]
        varios = len(datos.medicamentos) > 1 and bool(medicamentos)
        (importantes if primero.nivel is final else ademas).append(
            {
                "sistema": None,
                "codigo": codigo,
                "nivel": primero.nivel.value,
                "medicamentos": " ".join(medicamentos) or GENERAL,
                "sobre": enumerar([nombre[m] for m in medicamentos]) if varios else None,
                "textos": primero.mensajes,
            }
        )
    grupos = [
        {"clave": "importante", "titulo": "Lo más importante", "mensajes": importantes},
        {"clave": "ademas", "titulo": "Además, tenga en cuenta", "mensajes": ademas},
    ]
    return [g for g in grupos if g["mensajes"]]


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
    """Hallazgo completo, para la vista de explicabilidad."""
    return {
        "codigo": h.codigo,
        "nivel": h.nivel.value,
        "nivel_etiqueta": h.nivel.etiqueta,
        "medicamento": h.medicamento,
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
    titular, apoyo = VEREDICTOS[resolucion.nivel]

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
        "titular": titular,
        "apoyo": apoyo,
        "sin_regla": resolucion.sin_regla,
        "persistida": resultado.registrada,
        "salvaguarda": bool(resolucion.sintomas_no_cubiertos),
        "hay_mensajes_sistema": bool(resultado.mensajes_sistema),
        "por_que": _por_que(datos, evaluacion, resultado.mensajes_sistema),
        "lo_que_va_a_tomar": _lo_que_va_a_tomar(datos, evaluacion, nombres),
        "como_tomarlo": (
            _como_tomarlo(datos, conocimiento) if resolucion.nivel is Nivel.ORIENTAR else []
        ),
        # No se dibuja: son los datos de la futura vista de explicabilidad.
        "explicabilidad": {
            "aplicadas": aplicadas,
            "subidas": subidas,
            "hallazgos": [_hallazgo(h, nombres) for h in evaluacion.hallazgos],
            "metricas": {
                "reglas": len(aplicadas),
                "dosis": dosis_por_principio,
                "dias": _dias(datos.dias_tratamiento),
            },
        },
    }

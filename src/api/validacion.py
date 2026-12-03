"""Validación del formulario de cuatro pasos: el formulario comprueba que esté completo.

Si lo indicado es seguro (dosis, frecuencia, días) no se valida aquí: lo decide el motor. Los
mensajes viven solo en este módulo; la plantilla se los pasa al JavaScript para que la validación
en el navegador muestre exactamente los mismos textos.

Los errores se devuelven como {id del campo: mensaje}; en el paso 2 el id es el del grupo.
"""

from dataclasses import dataclass

from api.formulario import OPCIONES_DIAS, Estado
from domain.catalogo import FRECUENCIAS_HORAS, Catalogo, DatosConsulta, Termino, TomaMedicamento

MENSAJES = {
    "medicamento": "Elige el medicamento.",
    "medicamento_desconocido": "Elige un medicamento de la lista.",
    "medicamento_repetido": (
        "Ya elegiste {nombre} en otra tarjeta. Elige otro medicamento o quita esta tarjeta."
    ),
    "dosis": "Elige la dosis por toma.",
    "dosis_desconocida": "Elige una dosis de la lista.",
    "frecuencia": "Elige la frecuencia.",
    "frecuencia_desconocida": "Elige una frecuencia de la lista.",
    "dias": "Elige los días de tratamiento.",
    "dias_desconocidos": "Elige los días de la lista.",
    "alergias": "Marca tus alergias o «Ninguna».",
    "condiciones": "Marca tus condiciones o «Ninguna».",
    "tratamientos": "Marca tus tratamientos o «Ninguno».",
    "opcion_desconocida": "Marca solo opciones de la lista.",
}

Errores = dict[str, str]


@dataclass(frozen=True)
class Grupo:
    """Un grupo de casillas del paso 2 con su casilla excluyente y cómo se nombra en el resumen."""

    clave: str
    pregunta: str
    aclaracion: str
    ninguna: str
    titulo: str
    editar: str
    opciones: tuple[Termino, ...]

    @property
    def id(self) -> str:
        """Id del fieldset (y clave de su error)."""
        return f"grupo-{self.clave}"

    @property
    def campo_ninguna(self) -> str:
        """Nombre del campo de la casilla excluyente."""
        return f"sin_{self.clave}"


def grupos_paso_2(catalogo: Catalogo) -> tuple[Grupo, ...]:
    """Los grupos del paso 2 con opciones en la base; un grupo sin opciones no se pregunta."""
    grupos = (
        Grupo(
            "alergias",
            "¿Tienes alguna alergia conocida?",
            "",
            "Ninguna",
            "Alergias",
            "las alergias",
            catalogo.alergias,
        ),
        Grupo(
            "condiciones",
            "¿Padeces alguna de estas condiciones?",
            "",
            "Ninguna",
            "Condiciones",
            "las condiciones",
            catalogo.otras_condiciones,
        ),
        Grupo(
            "tratamientos",
            "¿Estás tomando alguno de estos tratamientos?",
            "(los que tomas de forma regular)",
            "Ninguno",
            "Tratamientos",
            "los tratamientos",
            catalogo.tratamientos,
        ),
    )
    return tuple(g for g in grupos if g.opciones)


def _marcados(estado: Estado, clave: str) -> tuple[tuple[str, ...], bool]:
    elegidos: tuple[str, ...] = getattr(estado, clave)
    ninguna: bool = getattr(estado, f"sin_{clave}")
    return elegidos, ninguna


def _errores_paso_1(estado: Estado, catalogo: Catalogo) -> Errores:
    errores: Errores = {}
    vistos: set[str] = set()
    for n, tarjeta in enumerate(estado.tarjetas, start=1):
        campo_med, campo_dosis, campo_frec = f"medicamento_{n}", f"dosis_{n}", f"frecuencia_{n}"
        medicamento = catalogo.medicamento(tarjeta.medicamento)
        if not tarjeta.medicamento:
            errores[campo_med] = MENSAJES["medicamento"]
            continue
        if medicamento is None:
            errores[campo_med] = MENSAJES["medicamento_desconocido"]
            continue
        # Por producto, nunca por principio activo: Paracetamol y Panadol sí pueden ir juntos.
        if medicamento.codigo in vistos:
            errores[campo_med] = MENSAJES["medicamento_repetido"].format(nombre=medicamento.nombre)
        vistos.add(medicamento.codigo)
        if not tarjeta.dosis:
            errores[campo_dosis] = MENSAJES["dosis"]
        elif not tarjeta.dosis.isdigit() or medicamento.presentacion(int(tarjeta.dosis)) is None:
            errores[campo_dosis] = MENSAJES["dosis_desconocida"]
        if not tarjeta.frecuencia:
            errores[campo_frec] = MENSAJES["frecuencia"]
        elif tarjeta.frecuencia not in {str(h) for h in FRECUENCIAS_HORAS}:
            errores[campo_frec] = MENSAJES["frecuencia_desconocida"]
    if not estado.dias:
        errores["dias"] = MENSAJES["dias"]
    elif estado.dias not in {valor for valor, _ in OPCIONES_DIAS}:
        errores["dias"] = MENSAJES["dias_desconocidos"]
    return errores


def _errores_paso_2(estado: Estado, catalogo: Catalogo) -> Errores:
    """Cada grupo exige una respuesta: sin ella no se distingue «no tengo» de «no contesté»."""
    errores: Errores = {}
    for grupo in grupos_paso_2(catalogo):
        elegidos, ninguna = _marcados(estado, grupo.clave)
        validos = {o.codigo for o in grupo.opciones}
        if any(codigo not in validos for codigo in elegidos):
            errores[grupo.id] = MENSAJES["opcion_desconocida"]
        elif not elegidos and not ninguna:
            errores[grupo.id] = MENSAJES[grupo.clave]
    return errores


def _errores_paso_3(estado: Estado, catalogo: Catalogo) -> Errores:
    """Los síntomas son opcionales; solo se rechazan códigos que no están en el catálogo."""
    validos = {s.codigo for s in catalogo.sintomas}
    if any(codigo not in validos for codigo in estado.sintomas):
        return {"grupo-sintomas": MENSAJES["opcion_desconocida"]}
    return {}


def errores_paso(paso: int, estado: Estado, catalogo: Catalogo) -> Errores:
    """Errores del paso indicado (vacío si está completo)."""
    if paso == 1:
        return _errores_paso_1(estado, catalogo)
    if paso == 2:
        return _errores_paso_2(estado, catalogo)
    if paso == 3:
        return _errores_paso_3(estado, catalogo)
    return {}


def primer_paso_incompleto(
    antes_de: int, estado: Estado, catalogo: Catalogo
) -> tuple[int, Errores] | None:
    """Primer paso anterior a `antes_de` con errores, para no saltarse ninguno."""
    for paso in range(1, antes_de):
        errores = errores_paso(paso, estado, catalogo)
        if errores:
            return paso, errores
    return None


def datos_consulta(estado: Estado, catalogo: Catalogo) -> DatosConsulta:
    """Convierte un estado ya validado en los datos que se registran.

    Lanza ValueError si el estado no está completo: hay que validarlo antes.
    """
    if primer_paso_incompleto(4, estado, catalogo) is not None:
        raise ValueError("El formulario no está completo.")
    tomas = []
    for tarjeta in estado.tarjetas:
        medicamento = catalogo.medicamento(tarjeta.medicamento)
        assert medicamento is not None
        presentacion = medicamento.presentacion(int(tarjeta.dosis))
        assert presentacion is not None
        tomas.append(TomaMedicamento(medicamento, presentacion, int(tarjeta.frecuencia)))

    def terminos(codigos: tuple[str, ...], opciones: tuple[Termino, ...]) -> tuple[Termino, ...]:
        por_codigo = {o.codigo: o for o in opciones}
        return tuple(por_codigo[c] for c in codigos)

    return DatosConsulta(
        medicamentos=tuple(tomas),
        dias_tratamiento=int(estado.dias),
        condiciones=terminos(estado.alergias, catalogo.alergias)
        + terminos(estado.condiciones, catalogo.otras_condiciones),
        sintomas=terminos(estado.sintomas, catalogo.sintomas),
        tratamientos=terminos(estado.tratamientos, catalogo.tratamientos),
    )

"""Motor de cinco niveles con CLIPS: adaptador del puerto MotorInferencia.

Cada consulta se evalúa en un entorno CLIPS nuevo que se descarta al terminar: no hay estado
compartido entre consultas. Los hechos se afirman con la API de plantillas de clipspy, nunca
interpolando texto en el código CLIPS.
"""

from collections.abc import Mapping
from decimal import Decimal
from typing import Any

import clips

from domain.catalogo import DatosConsulta
from domain.conocimiento import ConocimientoMotor
from domain.evaluacion import (
    Abstraccion,
    CalculoPrincipioActivo,
    CalculoToma,
    EvaluacionMotor,
    Hallazgo,
    Resolucion,
    Subida,
    cifras_del_hallazgo,
)
from domain.nivel import Nivel
from domain.regla_motor import ReglaMotor
from infrastructure.inference.modulos_clips import (
    DEFMODULOS,
    MODULOS,
    PLANTILLAS,
    REGLAS_NIVEL_1,
    REGLAS_NIVEL_5,
    REGLAS_SISTEMA_NIVEL_4,
)
from infrastructure.inference.traductor_premisas import traducir

LIMITE_DISPAROS = 10_000
"""Tope defensivo de disparos por consulta."""

NIL = clips.Symbol("nil")


def _simbolo(valor: str) -> clips.Symbol:
    return clips.Symbol(valor)


def _numero(valor: Decimal | int | None) -> float | clips.Symbol:
    return NIL if valor is None else float(valor)


def _decimal(valor: Any) -> Decimal:
    return Decimal(str(valor))


class FabricaEntornoMotor:
    """Guarda los constructos y el conocimiento, y crea un entorno nuevo por consulta.

    Las reglas de la base se traducen una sola vez, al construir la fábrica: si alguna no se
    puede traducir, el arranque falla en lugar de evaluar con una base incompleta.
    """

    def __init__(self, conocimiento: ConocimientoMotor) -> None:
        self._conocimiento = conocimiento
        self._constructos: tuple[str, ...] = (
            *PLANTILLAS,
            *DEFMODULOS,
            *REGLAS_NIVEL_1,
            *(traducir(regla) for regla in conocimiento.reglas),
            *REGLAS_SISTEMA_NIVEL_4,
            *REGLAS_NIVEL_5,
        )
        self._reglas = {r.id: r for r in conocimiento.reglas}

    @property
    def reglas_por_id(self) -> Mapping[int, ReglaMotor]:
        """Reglas cargadas indexadas por id (para las cifras de cada hallazgo)."""
        return self._reglas

    def crear(self) -> clips.Environment:
        """Devuelve un entorno con los cinco módulos y el conocimiento de referencia afirmado."""
        entorno = clips.Environment()
        for constructo in self._constructos:
            entorno.build(constructo)  # clipspy acepta un solo constructo por llamada
        entorno.reset()
        self._afirmar_conocimiento(entorno)
        return entorno

    def _afirmar_conocimiento(self, entorno: clips.Environment) -> None:
        c = self._conocimiento
        producto = entorno.find_template("producto")
        presentacion = entorno.find_template("presentacion")
        for m in c.medicamentos:
            producto.assert_fact(
                codigo=_simbolo(m.codigo),
                **{
                    "principio-activo": _simbolo(m.principio_activo),
                    "familia": _simbolo(m.familia),
                },
            )
            for p in m.presentaciones:
                presentacion.assert_fact(
                    id=p.id,
                    medicamento=_simbolo(m.codigo),
                    mg=float(p.mg),
                    unidades=p.unidades_por_toma,
                    **{"intervalo-minimo": p.intervalo_minimo_horas},
                )
        limite = entorno.find_template("limite-dosis")
        for li in c.limites:
            limite.assert_fact(
                **{
                    "principio-activo": _simbolo(li.principio_activo),
                    "contexto": _simbolo(li.contexto),
                    "mg-max-automedicacion": _numero(li.mg_max_automedicacion),
                    "intervalo-minimo": _numero(li.intervalo_minimo_horas),
                }
            )
        contexto = entorno.find_template("contexto-condicion")
        for cc in c.contextos:
            contexto.assert_fact(contexto=_simbolo(cc.contexto), condicion=_simbolo(cc.condicion))
        indicacion = entorno.find_template("indicacion")
        for i in c.indicaciones:
            indicacion.assert_fact(medicamento=_simbolo(i.medicamento), sintoma=_simbolo(i.sintoma))


def _afirmar_consulta(entorno: clips.Environment, datos: DatosConsulta) -> None:
    toma = entorno.find_template("toma")
    for t in datos.medicamentos:
        toma.assert_fact(
            medicamento=_simbolo(t.medicamento.codigo),
            presentacion=t.presentacion.id,
            frecuencia=t.frecuencia_horas,
        )
    for plantilla, terminos in (
        ("condicion", datos.condiciones),
        ("sintoma", datos.sintomas),
        ("tratamiento", datos.tratamientos),
    ):
        hecho = entorno.find_template(plantilla)
        for termino in terminos:
            hecho.assert_fact(codigo=_simbolo(termino.codigo))
    entorno.find_template("consulta").assert_fact(dias=datos.dias_tratamiento)


def _hechos(entorno: clips.Environment) -> dict[str, list[Mapping[str, Any]]]:
    por_plantilla: dict[str, list[Mapping[str, Any]]] = {}
    for hecho in entorno.facts():
        por_plantilla.setdefault(hecho.template.name, []).append(dict(hecho))
    return por_plantilla


def _abstraccion(hechos: dict[str, list[Mapping[str, Any]]], datos: DatosConsulta) -> Abstraccion:
    def codigos(plantilla: str, slot: str) -> set[str]:
        return {str(h[slot]) for h in hechos.get(plantilla, [])}

    def por_clave(plantilla: str, clave: str, valor: str) -> dict[str, Any]:
        return {str(h[clave]): h[valor] for h in hechos.get(plantilla, [])}

    frecuencia_menor = codigos("frecuencia-menor-al-intervalo", "medicamento")
    intervalo_exigido = por_clave("intervalo-exigido", "medicamento", "horas")
    sin_indicacion = codigos("sin-indicacion", "medicamento")
    dosis = {str(h["medicamento"]): h for h in hechos.get("dosis-toma", [])}
    frecuencias = {t.medicamento.codigo: t.frecuencia_horas for t in datos.medicamentos}
    tomas = tuple(
        CalculoToma(
            medicamento=codigo,
            principio_activo=str(d["principio-activo"]),
            familia=str(d["familia"]),
            mg_presentacion=_decimal(d["mg-presentacion"]),
            mg_por_toma=_decimal(d["mg-por-toma"]),
            frecuencia_horas=frecuencias[codigo],
            tomas_al_dia=_decimal(d["tomas-al-dia"]),
            mg_al_dia=_decimal(d["mg-al-dia"]),
            intervalo_exigido_horas=int(intervalo_exigido[codigo]),
            frecuencia_menor_al_intervalo=codigo in frecuencia_menor,
            sin_indicacion=codigo in sin_indicacion,
        )
        for codigo in (t.medicamento.codigo for t in datos.medicamentos)
        if (d := dosis.get(codigo)) is not None
    )
    dosis_diaria = por_clave("dosis-diaria", "principio-activo", "mg")
    productos = por_clave("conteo-principio-activo", "codigo", "productos")
    umbrales = por_clave("umbral", "principio-activo", "mg")
    bajaron = {
        pa: {str(c) for c in condiciones}
        for pa, condiciones in por_clave("umbral", "principio-activo", "condiciones").items()
    }
    intervalos = por_clave("intervalo-aplicable", "principio-activo", "horas")
    principios = tuple(
        CalculoPrincipioActivo(
            codigo=pa,
            mg_al_dia=_decimal(dosis_diaria[pa]),
            productos=int(productos[pa]),
            umbral_mg=_decimal(umbrales[pa]) if pa in umbrales else None,
            intervalo_minimo_horas=int(intervalos[pa]) if pa in intervalos else None,
            condiciones_umbral=tuple(
                c.codigo for c in datos.condiciones if c.codigo in bajaron.get(pa, set())
            ),
        )
        for pa in dict.fromkeys(t.principio_activo for t in tomas)
    )
    return Abstraccion(
        tomas=tomas,
        principios_activos=principios,
        productos_por_familia={
            k: int(v) for k, v in por_clave("conteo-familia", "codigo", "productos").items()
        },
        contextos_activos=frozenset(codigos("contexto-activo", "contexto")),
        dias=datos.dias_tratamiento,
        verificacion_completa="verificacion-completa" in hechos,
    )


def _nivel(valor: Any) -> Nivel | None:
    texto = str(valor)
    return None if texto == "nil" else Nivel(texto)


def _resolucion(hechos: dict[str, list[Mapping[str, Any]]], datos: DatosConsulta) -> Resolucion:
    """Lo que afirmó el nivel 5: nivel final, orden de las reglas y subidas del nivel."""
    (resolucion,) = hechos["resolucion"]
    orden = sorted(hechos.get("orden-regla", []), key=lambda h: int(h["posicion"]))
    hallazgos = hechos.get("hallazgo", [])
    no_cubiertos = {str(h["sintoma"]) for h in hechos.get("sintoma-no-cubierto", [])}
    sintomas = tuple(s.codigo for s in datos.sintomas if s.codigo in no_cubiertos)
    no_verificados_hecho = {
        str(h["medicamento"]) for h in hechos.get("medicamento-no-verificado", [])
    }
    medicamentos = tuple(
        t.medicamento.codigo
        for t in datos.medicamentos
        if t.medicamento.codigo in no_verificados_hecho
    )
    subidas = []
    for s in sorted(hechos.get("subida", []), key=lambda h: int(h["nivel-motor"])):
        hasta = Nivel(str(s["hasta"]))
        reglas = sorted(
            {
                str(h["codigo"])
                for h in hallazgos
                if int(h["nivel-motor"]) == int(s["nivel-motor"]) and str(h["nivel"]) == hasta.value
            }
        )
        nivel_motor = int(s["nivel-motor"])
        # La salvaguarda por síntoma sube a ADVERTIR; la de verificación, a DERIVAR. Cada una se
        # nombra en la subida cuyo nivel alcanzó.
        salvaguarda = sintomas if nivel_motor == 4 and hasta is Nivel.ADVERTIR else ()
        no_verificados = medicamentos if nivel_motor == 4 and hasta is Nivel.DERIVAR else ()
        subidas.append(
            Subida(
                int(s["nivel-motor"]),
                _nivel(s["desde"]),
                hasta,
                tuple(reglas),
                salvaguarda,
                no_verificados,
            )
        )
    nivel = _nivel(resolucion["nivel"])
    assert nivel is not None
    sin_regla = str(resolucion["sin-regla"]) == "TRUE"
    return Resolucion(
        nivel=nivel,
        sin_regla=sin_regla,
        reglas_en_orden=tuple(int(h["regla-id"]) for h in orden),
        subidas=tuple(subidas),
        sintomas_no_cubiertos=sintomas,
        medicamentos_no_verificados=medicamentos,
    )


def _hallazgos(
    hechos: dict[str, list[Mapping[str, Any]]],
    abstraccion: Abstraccion,
    resolucion: Resolucion,
    reglas: Mapping[int, ReglaMotor],
) -> tuple[Hallazgo, ...]:
    """Un hallazgo por regla y medicamento, con las cifras del nivel 1, en el orden del nivel 5.

    El sujeto del hecho decide a qué medicamentos corresponde: el propio medicamento, todos los
    productos declarados de ese principio activo o familia, o ninguno (hallazgo general).
    """

    def afectados(hecho: Mapping[str, Any]) -> tuple[list[str | None], str | None]:
        if str(hecho["medicamento"]) != "nil":
            return [str(hecho["medicamento"])], None
        pa = str(hecho["principio-activo"])
        if pa != "nil":
            return [t.medicamento for t in abstraccion.tomas if t.principio_activo == pa], pa
        familia = str(hecho["familia"])
        if familia != "nil":
            return [t.medicamento for t in abstraccion.tomas if t.familia == familia], None
        return [None], None

    vistos: dict[tuple[int, str | None], Hallazgo] = {}
    for hecho in hechos.get("hallazgo", []):
        regla_id = int(hecho["regla-id"])
        medicamentos, pa = afectados(hecho)
        for medicamento in medicamentos:
            if (regla_id, medicamento) in vistos:
                continue
            vistos[(regla_id, medicamento)] = Hallazgo(
                regla_id=regla_id,
                codigo=str(hecho["codigo"]),
                nivel_motor=int(hecho["nivel-motor"]),
                nivel=Nivel(str(hecho["nivel"])),
                especificidad=int(hecho["especificidad"]),
                mensajes=tuple(str(m) for m in hecho["mensajes"]),
                medicamento=medicamento,
                cifras=cifras_del_hallazgo(reglas[regla_id], medicamento, pa, abstraccion),
            )
    posicion = {regla_id: i for i, regla_id in enumerate(resolucion.reglas_en_orden)}
    orden_med = {t.medicamento: i for i, t in enumerate(abstraccion.tomas)}
    return tuple(
        sorted(
            vistos.values(),
            key=lambda h: (
                posicion[h.regla_id],
                len(orden_med) if h.medicamento is None else orden_med[h.medicamento],
            ),
        )
    )


class MotorClips:
    """Adaptador de MotorInferencia: un entorno CLIPS limpio por consulta (pila de foco)."""

    def __init__(self, fabrica: FabricaEntornoMotor) -> None:
        self._fabrica = fabrica

    def evaluar(self, datos: DatosConsulta) -> EvaluacionMotor:
        """Ejecuta los cinco niveles en orden y devuelve lo que dedujo cada uno."""
        entorno = self._fabrica.crear()
        _afirmar_consulta(entorno, datos)
        entorno.eval(f"(focus {' '.join(MODULOS)})")
        entorno.run(LIMITE_DISPAROS)
        hechos = _hechos(entorno)
        abstraccion = _abstraccion(hechos, datos)
        resolucion = _resolucion(hechos, datos)
        return EvaluacionMotor(
            abstraccion=abstraccion,
            hallazgos=_hallazgos(hechos, abstraccion, resolucion, self._fabrica.reglas_por_id),
            resolucion=resolucion,
        )

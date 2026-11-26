"""Prueba exhaustiva por pares (all-pairs) del motor de cinco niveles contra un oráculo (lenta).

El espacio v2 es demasiado grande para recorrerlo entero. Se cubre cada PAR de valores de 30
factores: primer medicamento (presentación), segundo medicamento (ninguno o una presentación de
otro producto), sus frecuencias, los días, y una casilla sí/no por cada condición, tratamiento y
síntoma de la base. Los pares cubren todas las interacciones de dos factores; las reglas con más
premisas se ejercitan además en la biblioteca de aceptación.

El ORÁCULO se escribe aquí, desde la semántica de los cinco niveles (docs/motor-cinco-niveles.md),
sin usar el código bajo prueba: lee las tablas con SQL directo y evalúa las premisas en Python.
Solo usa la base de pruebas (FR-021).
"""

import operator
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from decimal import Decimal
from itertools import combinations
from typing import Any

import pytest
from sqlalchemy import Engine, text

from domain.catalogo import Catalogo, DatosConsulta, TomaMedicamento
from domain.evaluacion import EvaluacionMotor
from infrastructure.db.postgres_catalogo_repository import PostgresCatalogoRepository
from infrastructure.db.postgres_conocimiento_repository import PostgresConocimientoRepository
from infrastructure.inference.motor_clips import FabricaEntornoMotor, MotorClips

pytestmark = [pytest.mark.integration, pytest.mark.lento]

FRECUENCIAS = (4, 6, 8, 12, 24)
DIAS = (1, 3, 4, 5, 6, 10, 11)  # bordes de N4-01 (> 3) y N4-03 (> 5), y «más de 10» (11)
SEVERIDAD = {"ORIENTAR": 1, "ADVERTIR": 2, "DERIVAR": 3}
NIVEL_DE = {v: k for k, v in SEVERIDAD.items()}
OPERADOR: dict[str, Callable[[Any, Any], bool]] = {
    "=": operator.eq, ">": operator.gt, ">=": operator.ge, "<": operator.lt, "<=": operator.le,
}  # fmt: skip
SUJETO = {
    "MEDICAMENTO", "PRINCIPIO_ACTIVO", "FAMILIA", "PRESENTACION_MG", "FRECUENCIA",
    "SIN_INDICACION", "DOSIS_DIARIA",
}  # fmt: skip
GENERALES = {
    "CONDICION",
    "TRATAMIENTO",
    "SINTOMA",
    "DIAS",
    "CONTEO_PRINCIPIO_ACTIVO",
    "CONTEO_FAMILIA",
}
RESOLUCION = {"VERIFICACION_COMPLETA", "SIN_CONFLICTO"}
"""Premisas del nivel 5: la verificación del conocimiento y la ausencia de conflicto."""
CONFLICTO = {"ADVERTIR", "DERIVAR"}
CONOCIDOS = SUJETO | GENERALES | RESOLUCION
"""Tipos de premisa con semántica escrita en el oráculo. Uno nuevo debe definirse aquí antes de
que la prueba lo acepte: el oráculo nunca evalúa a ciegas una premisa que no conoce."""


# ── Datos de referencia leídos con SQL directo (independientes de los repositorios) ──────────


@dataclass(frozen=True)
class Referencia:
    productos: dict[str, tuple[str, str]]  # código → (principio activo, familia)
    presentaciones: dict[int, tuple[str, Decimal, int, int]]  # id → (producto, mg, uds, h)
    limites: list[tuple[str, str, Decimal | None, int | None]]
    contextos: list[tuple[str, str]]  # (contexto, condición)
    indicaciones: set[tuple[str, str]]  # (producto, síntoma)
    reglas: list[dict[str, Any]]
    condiciones: list[str]
    tratamientos: list[str]
    sintomas: list[str]


def _leer(engine: Engine) -> Referencia:
    with engine.connect() as c:

        def filas(sql: str) -> list[Any]:
            return list(c.execute(text(sql)).all())

        return Referencia(
            productos={
                m: (pa, f)
                for m, pa, f in filas(
                    "select m.codigo, pa.codigo, f.codigo from medicamento m "
                    "join principio_activo pa on pa.id = m.principio_activo_id "
                    "join familia f on f.id = m.familia_id"
                )
            },
            presentaciones={
                i: (m, mg, u, h)
                for i, m, mg, u, h in filas(
                    "select p.id, m.codigo, p.mg, p.unidades_por_toma, p.intervalo_minimo_horas "
                    "from presentacion p join medicamento m on m.id = p.medicamento_id "
                    "order by p.id"
                )
            },
            limites=filas(
                "select pa.codigo, l.contexto, l.mg_max_automedicacion, l.intervalo_minimo_horas "
                "from limite_dosis l join principio_activo pa on pa.id = l.principio_activo_id"
            ),
            contextos=filas(
                "select l.contexto, c.codigo from limite_contexto_condicion l "
                "join condicion c on c.id = l.condicion_id"
            ),
            indicaciones=set(
                filas(
                    "select m.codigo, s.codigo from indicacion i "
                    "join medicamento m on m.id = i.medicamento_id "
                    "join sintoma s on s.id = i.sintoma_id"
                )
            ),
            reglas=[
                dict(f._mapping)
                for f in filas(
                    "select r.id, v.codigo, v.nivel_resultado, v.especificidad, v.premisas "
                    "from v_reglas_motor v join regla r "
                    "on r.codigo = v.codigo and r.version = v.version"
                )
            ],
            condiciones=[f[0] for f in filas("select codigo from condicion order by id")],
            tratamientos=[f[0] for f in filas("select codigo from tratamiento order by id")],
            sintomas=[f[0] for f in filas("select codigo from sintoma order by id")],
        )


# ── Generación por pares ──────────────────────────────────────────────────────────────────────


Factor = tuple[str, tuple[Any, ...]]


def generar_pares(
    factores: Sequence[Factor], valido: Callable[[dict[str, Any]], bool]
) -> list[dict[str, Any]]:
    """Casos que cubren cada par válido de valores de dos factores (voraz y determinista)."""
    nombres = [n for n, _ in factores]
    valores = dict(factores)

    def par_valido(a: str, va: Any, b: str, vb: Any) -> bool:
        return valido({a: va, b: vb})

    pendientes = {
        (a, ia, b, ib)
        for a, b in combinations(nombres, 2)
        for ia, va in enumerate(valores[a])
        for ib, vb in enumerate(valores[b])
        if par_valido(a, va, b, vb)
    }
    orden = {n: i for i, n in enumerate(nombres)}
    casos: list[dict[str, Any]] = []
    while pendientes:
        a, ia, b, ib = min(pendientes, key=lambda p: (orden[p[0]], p[1], orden[p[2]], p[3]))
        caso_idx = {a: ia, b: ib}
        for factor in nombres:
            if factor in caso_idx:
                continue
            mejor, mejor_cubre = None, -1
            for i, v in enumerate(valores[factor]):
                parcial = {n: valores[n][k] for n, k in caso_idx.items()} | {factor: v}
                if not valido(parcial):
                    continue
                cubre = sum(
                    1
                    for otro, k in caso_idx.items()
                    if (
                        (factor, i, otro, k)
                        if orden[factor] < orden[otro]
                        else (otro, k, factor, i)
                    )
                    in pendientes
                )
                if cubre > mejor_cubre:
                    mejor, mejor_cubre = i, cubre
            assert mejor is not None, factor
            caso_idx[factor] = mejor
        for x, y in combinations(nombres, 2):
            pendientes.discard((x, caso_idx[x], y, caso_idx[y]))
        casos.append({n: valores[n][k] for n, k in caso_idx.items()})
    return casos


def pares_cubiertos(
    casos: list[dict[str, Any]],
    factores: Sequence[Factor],
    valido: Callable[[dict[str, Any]], bool],
) -> tuple[int, int]:
    """(pares válidos, pares válidos cubiertos por los casos)."""
    nombres = [n for n, _ in factores]
    valores = dict(factores)
    validos = {
        (a, va, b, vb)
        for a, b in combinations(nombres, 2)
        for va in valores[a]
        for vb in valores[b]
        if valido({a: va, b: vb})
    }
    cubiertos = {(a, c[a], b, c[b]) for c in casos for a, b in combinations(nombres, 2)}
    return len(validos), len(validos & cubiertos)


# ── Oráculo ───────────────────────────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class Esperado:
    nivel: str
    sin_regla: bool
    reglas: dict[str, frozenset[str]]  # código → medicamentos afectados (vacío: general)
    orden: list[str]
    sintomas_no_cubiertos: frozenset[str]
    medicamentos_no_verificados: frozenset[str]
    dosis: dict[str, Decimal]
    umbrales: dict[str, Decimal | None]


def oraculo(ref: Referencia, caso: dict[str, Any]) -> Esperado:
    """Semántica de los cinco niveles, escrita sin el código bajo prueba."""
    tomas = [(caso["m1"], caso["f1"])] + ([(caso["m2"], caso["f2"])] if caso["m2"] else [])
    condiciones = {c for c in ref.condiciones if caso[f"c:{c}"]}
    tratamientos = {t for t in ref.tratamientos if caso[f"t:{t}"]}
    sintomas = [s for s in ref.sintomas if caso[f"s:{s}"]]
    dias = caso["dias"]

    # Nivel 1.
    producto = {}
    for pres, frecuencia in tomas:
        m, mg, unidades, intervalo = ref.presentaciones[pres]
        pa, familia = ref.productos[m]
        producto[m] = {
            "pa": pa, "familia": familia, "mg": mg, "frecuencia": frecuencia,
            "mg_dia": mg * unidades * Decimal(24) / frecuencia, "intervalo": intervalo,
        }  # fmt: skip
    dosis: dict[str, Decimal] = {}
    for p in producto.values():
        dosis[p["pa"]] = dosis.get(p["pa"], Decimal(0)) + p["mg_dia"]
    por_pa = {pa: sum(1 for p in producto.values() if p["pa"] == pa) for pa in dosis}
    por_familia: dict[str, int] = {}
    for p in producto.values():
        por_familia[p["familia"]] = por_familia.get(p["familia"], 0) + 1
    contextos = {ctx for ctx, cond in ref.contextos if cond in condiciones}
    aplicables = {
        pa: [li for li in ref.limites if li[0] == pa and (li[1] == "GENERAL" or li[1] in contextos)]
        for pa in dosis
    }
    umbral = {
        pa: min((li[2] for li in filas if li[2] is not None), default=None)
        for pa, filas in aplicables.items()
    }
    intervalo_ctx = {
        pa: max((li[3] for li in filas if li[3] is not None), default=0)
        for pa, filas in aplicables.items()
    }
    for m, p in producto.items():
        p["frecuencia_insuficiente"] = p["frecuencia"] < max(p["intervalo"], intervalo_ctx[p["pa"]])
        p["sin_indicacion"] = bool(sintomas) and not any(
            (m, s) in ref.indicaciones for s in sintomas
        )

    # Niveles 2 a 5: mismo tipo → O, tipos distintos → Y.
    def comparar(p: dict[str, Any], a: Any, b: Any) -> bool:
        return b is not None and OPERADOR[p["operador"]](a, b)

    def valor(p: dict[str, Any]) -> Decimal | None:
        return None if p["valor"] is None else Decimal(str(p["valor"]))

    # Salvaguarda de verificación: un producto sin umbral aplicable (no se pudo comparar la dosis)
    # o sin intervalo mínimo en su presentación (no se pudo comparar la frecuencia). En orden
    # declarado. VERIFICACION_COMPLETA es verdadera cuando no hay ninguno.
    no_verificados = tuple(
        m for m in producto if umbral[producto[m]["pa"]] is None or producto[m]["intervalo"] is None
    )
    no_cubiertos = frozenset(
        s for s in sintomas if not any((m, s) in ref.indicaciones for m in producto)
    )
    por_codigo = {r["codigo"]: r for r in ref.reglas}
    disparadas: dict[str, frozenset[str]] = {}

    def cumple_general(tipo: str, ps: list[dict[str, Any]]) -> bool:
        if tipo == "VERIFICACION_COMPLETA":
            return not no_verificados
        if tipo == "SIN_CONFLICTO":
            # Ningún hallazgo ADVERTIR ni DERIVAR, ni salvaguarda del sistema (las dos son
            # ADVERTIR). Los hallazgos ORIENTAR no cuentan.
            return (
                not no_cubiertos
                and not no_verificados
                and not any(por_codigo[c]["nivel_resultado"] in CONFLICTO for c in disparadas)
            )
        if tipo == "CONDICION":
            return any(p["codigo"] in condiciones for p in ps)
        if tipo == "TRATAMIENTO":
            return any(p["codigo"] in tratamientos for p in ps)
        if tipo == "SINTOMA":
            return any(p["codigo"] in sintomas for p in ps)
        if tipo == "DIAS":
            return any(comparar(p, dias, valor(p)) for p in ps)
        conteo = por_pa if tipo == "CONTEO_PRINCIPIO_ACTIVO" else por_familia
        return any(
            comparar(p, n, valor(p))
            for p in ps
            for codigo, n in conteo.items()
            if p["codigo"] is None or p["codigo"] == codigo
        )

    def cumple_producto(m: str, tipo: str, ps: list[dict[str, Any]]) -> bool:
        p = producto[m]
        if tipo == "MEDICAMENTO":
            return any(x["codigo"] == m for x in ps)
        if tipo == "PRINCIPIO_ACTIVO":
            return any(x["codigo"] == p["pa"] for x in ps)
        if tipo == "FAMILIA":
            return any(x["codigo"] == p["familia"] for x in ps)
        if tipo == "PRESENTACION_MG":
            return any(comparar(x, p["mg"], valor(x)) for x in ps)
        if tipo == "FRECUENCIA":
            return bool(p["frecuencia_insuficiente"])
        if tipo == "SIN_INDICACION":
            return bool(p["sin_indicacion"])
        # DOSIS_DIARIA: la del principio activo del producto, contra un valor o el umbral.
        return any(
            comparar(
                x,
                dosis[p["pa"]],
                umbral[p["pa"]] if x["codigo"] == "LIMITE_AUTOMEDICACION" else valor(x),
            )
            for x in ps
        )

    # SIN_CONFLICTO se evalúa al final, con los hallazgos de todas las demás reglas ya decididos.
    def tiene_sin_conflicto(regla: dict[str, Any]) -> bool:
        return any(p["tipo"] == "SIN_CONFLICTO" for p in regla["premisas"])

    for regla in sorted(ref.reglas, key=tiene_sin_conflicto):
        por_tipo: dict[str, list[dict[str, Any]]] = {}
        for p in regla["premisas"]:
            por_tipo.setdefault(p["tipo"], []).append(p)
        desconocidos = set(por_tipo) - CONOCIDOS
        if desconocidos:
            raise ValueError(
                f"El oráculo no tiene semántica para {sorted(desconocidos)} (regla "
                f"{regla['codigo']}): hay que escribirla antes de comparar con el motor."
            )
        if not all(cumple_general(t, ps) for t, ps in por_tipo.items() if t not in SUJETO):
            continue
        de_producto = {t: ps for t, ps in por_tipo.items() if t in SUJETO}
        if not de_producto:
            disparadas[regla["codigo"]] = frozenset()
            continue
        afectados = frozenset(
            m for m in producto if all(cumple_producto(m, t, ps) for t, ps in de_producto.items())
        )
        if afectados:
            disparadas[regla["codigo"]] = afectados

    # Nivel 5: resolución.
    no_verif = frozenset(no_verificados)
    if not disparadas and not no_verificados:
        # Sin regla: DERIVAR; los síntomas sin orientación se nombran igual.
        return Esperado("DERIVAR", True, {}, [], no_cubiertos, frozenset(), dosis, umbral)
    severidad = max((SEVERIDAD[por_codigo[c]["nivel_resultado"]] for c in disparadas), default=0)
    if no_cubiertos:  # salvaguarda de cobertura (ADVERTIR)
        severidad = max(severidad, SEVERIDAD["ADVERTIR"])
    if no_verificados:  # salvaguarda de verificación (ADVERTIR): no hay «sin regla»
        severidad = max(severidad, SEVERIDAD["ADVERTIR"])
    orden = sorted(
        disparadas,
        key=lambda c: (
            -SEVERIDAD[por_codigo[c]["nivel_resultado"]], -por_codigo[c]["especificidad"], c,
        ),
    )  # fmt: skip
    return Esperado(
        NIVEL_DE[severidad], False, disparadas, orden, no_cubiertos, no_verif, dosis, umbral
    )


# ── La prueba ─────────────────────────────────────────────────────────────────────────────────


def _observado(evaluacion: EvaluacionMotor, ids: dict[int, str]) -> Esperado:
    resolucion = evaluacion.resolucion
    return Esperado(
        nivel=resolucion.nivel.value,
        sin_regla=resolucion.sin_regla,
        reglas={c: frozenset(meds) for c, meds in evaluacion.reglas_aplicadas()},
        orden=[ids[i] for i in resolucion.reglas_en_orden],
        sintomas_no_cubiertos=frozenset(resolucion.sintomas_no_cubiertos),
        medicamentos_no_verificados=frozenset(resolucion.medicamentos_no_verificados),
        dosis={p.codigo: p.mg_al_dia for p in evaluacion.abstraccion.principios_activos},
        umbrales={p.codigo: p.umbral_mg for p in evaluacion.abstraccion.principios_activos},
    )


def _datos(caso: dict[str, Any], catalogo: Catalogo, ref: Referencia) -> DatosConsulta:
    tomas = []
    for pres, frecuencia in [(caso["m1"], caso["f1"]), (caso["m2"], caso["f2"])]:
        if pres is None:
            continue
        medicamento = catalogo.medicamento(ref.presentaciones[pres][0])
        assert medicamento is not None
        presentacion = medicamento.presentacion(pres)
        assert presentacion is not None
        tomas.append(TomaMedicamento(medicamento, presentacion, frecuencia))
    return DatosConsulta(
        medicamentos=tuple(tomas),
        dias_tratamiento=caso["dias"],
        condiciones=tuple(c for c in catalogo.condiciones if caso[f"c:{c.codigo}"]),
        sintomas=tuple(s for s in catalogo.sintomas if caso[f"s:{s.codigo}"]),
        tratamientos=tuple(t for t in catalogo.tratamientos if caso[f"t:{t.codigo}"]),
    )


def preparar_pares(
    ref: Referencia,
) -> tuple[list[Factor], Callable[[dict[str, Any]], bool], list[dict[str, Any]]]:
    """Factores, restricción de validez y casos por pares (deterministas)."""
    presentaciones = tuple(ref.presentaciones)
    factores: list[Factor] = [
        ("m1", presentaciones),
        ("m2", (None, *presentaciones)),
        ("f1", FRECUENCIAS),
        ("f2", FRECUENCIAS),
        ("dias", DIAS),
        *((f"c:{c}", (False, True)) for c in ref.condiciones),
        *((f"t:{t}", (False, True)) for t in ref.tratamientos),
        *((f"s:{s}", (False, True)) for s in ref.sintomas),
    ]

    def valido(parcial: dict[str, Any]) -> bool:
        """El mismo producto no puede ir en las dos tarjetas (regla del formulario)."""
        m1, m2 = parcial.get("m1"), parcial.get("m2")
        return not (
            m1 is not None
            and m2 is not None
            and ref.presentaciones[m1][0] == ref.presentaciones[m2][0]
        )

    return factores, valido, generar_pares(factores, valido)


def discrepancias_con_el_oraculo(
    motor: MotorClips,
    casos: list[dict[str, Any]],
    esperados: list[Esperado],
    catalogo: Catalogo,
    ref: Referencia,
    ids: dict[int, str],
) -> list[tuple[int, dict[str, Any], Esperado, Esperado]]:
    """(número, caso, esperado, observado) de cada caso en que el motor no coincide."""
    discrepancias = []
    for numero, (caso, esperado) in enumerate(zip(casos, esperados, strict=True), 1):
        observado = _observado(motor.evaluar(_datos(caso, catalogo, ref)), ids)
        if observado != esperado:
            discrepancias.append((numero, caso, esperado, observado))
    return discrepancias


def test_todos_los_pares_coinciden_con_el_oraculo(
    engine_pruebas: Engine, informe: Callable[[str], None]
) -> None:
    ref = _leer(engine_pruebas)
    factores, valido, casos = preparar_pares(ref)
    total, cubiertos = pares_cubiertos(casos, factores, valido)
    assert cubiertos == total, "el generador debe cubrir todos los pares válidos"

    conocimiento = PostgresConocimientoRepository(engine_pruebas).obtener_conocimiento()
    catalogo = PostgresCatalogoRepository(engine_pruebas).obtener_catalogo()
    motor = MotorClips(FabricaEntornoMotor(conocimiento))
    ids = {r.id: r.codigo for r in conocimiento.reglas}

    # La prueba solo vale si los casos son variados: los tres niveles y todas las reglas
    # alcanzables (N3-05 es un hueco conocido: un solo AINE en el catálogo).
    esperados = [oraculo(ref, c) for c in casos]
    assert {e.nivel for e in esperados} == set(SEVERIDAD)
    ejercitadas = {codigo for e in esperados for codigo in e.reglas}
    assert {r["codigo"] for r in ref.reglas} - ejercitadas == {"N3-05"}

    discrepancias = discrepancias_con_el_oraculo(motor, casos, esperados, catalogo, ref, ids)

    niveles = {n: sum(1 for e in esperados if e.nivel == n) for n in SEVERIDAD}
    informe(f"Por pares: {len(casos)} casos cubren {cubiertos} de {total} pares válidos.")
    informe(
        "  Niveles: "
        + ", ".join(f"{n} {c}" for n, c in sorted(niveles.items(), key=lambda x: -x[1]))
        + f"; sin regla {sum(e.sin_regla for e in esperados)}"
        + f"; con salvaguarda de síntoma {sum(1 for e in esperados if e.sintomas_no_cubiertos)}"
        + "; con salvaguarda de verificación "
        + f"{sum(1 for e in esperados if e.medicamentos_no_verificados)}"
    )
    informe(f"  Reglas ejercitadas: {len(ejercitadas)} de {len(ref.reglas)}")
    informe(f"  Discrepancias con el oráculo: {len(discrepancias)}")
    assert discrepancias == [], discrepancias[:3]

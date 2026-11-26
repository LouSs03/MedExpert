"""Traducción de premisas a defrule (niveles 2 a 5) con CLIPS real y reglas de prueba.

Las reglas de aquí son de prueba (códigos X*-*) con mensajes de prueba: la biblioteca de
aceptación con las 33 reglas reales y su texto exacto va contra la base de pruebas.
"""

from dataclasses import replace
from decimal import Decimal

import pytest

from domain.catalogo import DatosConsulta, MedicamentoCatalogo, Presentacion, TomaMedicamento
from domain.conocimiento import ConocimientoMotor, MedicamentoFarmacologico
from domain.nivel import Nivel
from domain.regla_motor import Premisa, ReglaMotor
from domain.regla_motor import TipoPremisa as T
from fakes.catalogo import IBUPROFENO
from fakes.conocimiento import CONOCIMIENTO, consulta
from infrastructure.inference.modulos_clips import MODULOS
from infrastructure.inference.motor_clips import FabricaEntornoMotor, MotorClips, _afirmar_consulta
from infrastructure.inference.traductor_premisas import PremisaNoAdmitida, nombre_regla, traducir

_ids = iter(range(1000, 2000))


def regla(
    *premisas: Premisa, nivel_motor: int = 2, nivel: Nivel = Nivel.ADVERTIR, codigo: str = ""
) -> ReglaMotor:
    numero = next(_ids)
    return ReglaMotor(
        id=numero,
        codigo=codigo or f"X{nivel_motor}-{numero}",
        version=1,
        nivel_motor=nivel_motor,
        tipo="prueba",
        nivel=nivel,
        especificidad=len(premisas),
        premisas=premisas,
        mensajes=(f"Mensaje de prueba {numero}.",),
    )


def P(tipo: T, codigo: str | None = None, op: str | None = "=", valor: str | None = None,
      unidad: str | None = None) -> Premisa:  # fmt: skip
    return Premisa(tipo, codigo, op, None if valor is None else Decimal(valor), unidad)


def _motor(*reglas: ReglaMotor, base: ConocimientoMotor = CONOCIMIENTO) -> MotorClips:
    return MotorClips(FabricaEntornoMotor(replace(base, reglas=reglas)))


def _codigos(r: ReglaMotor, datos: DatosConsulta) -> dict[str, tuple[str, ...]]:
    """{código: medicamentos afectados} de los hallazgos de esa consulta."""
    return dict(_motor(r).evaluar(datos).reglas_aplicadas())


def _dispara(r: ReglaMotor, datos: DatosConsulta) -> bool:
    return r.codigo in _codigos(r, datos)


def _total_disparos(r: ReglaMotor, datos: DatosConsulta, defrule: str | None = None) -> int:
    """Total de reglas disparadas en la consulta (lo que devuelve run(), no hechos afirmados:
    CLIPS no duplica hechos idénticos, así que contar hechos no detectaría un disparo doble).

    Con `defrule`, se construye ese texto en lugar de la traducción de `r`.
    """
    entorno = FabricaEntornoMotor(replace(CONOCIMIENTO, reglas=() if defrule else (r,))).crear()
    if defrule:
        entorno.build(defrule)
    _afirmar_consulta(entorno, datos)
    entorno.eval(f"(focus {' '.join(MODULOS)})")
    disparos = int(entorno.run())
    # La salvaguarda de cobertura (regla del sistema) se dispara una vez por síntoma no
    # indicado y afirma un hecho distinto por cada uno: se descuenta para medir solo la regla.
    salvaguarda = int(entorno.eval("(length$ (find-all-facts ((?s sintoma-no-cubierto)) TRUE))"))
    return disparos - salvaguarda


# ── Ubicación y forma ─────────────────────────────────────────────────────────


@pytest.mark.parametrize("nivel_motor", [2, 3, 4, 5])
def test_cada_regla_va_al_modulo_de_su_nivel(nivel_motor: int) -> None:
    r = regla(P(T.MEDICAMENTO, "CETIRIZINA"), nivel_motor=nivel_motor)

    assert nombre_regla(r) == f"NIVEL-{nivel_motor}::{r.codigo}-v1"
    assert traducir(r).startswith(f"(defrule NIVEL-{nivel_motor}::")


@pytest.mark.parametrize("nivel_motor", [1, 0, 6])
def test_el_nivel_1_no_tiene_reglas_de_la_base(nivel_motor: int) -> None:
    with pytest.raises(ValueError, match="solo los niveles 2 a 5"):
        regla(P(T.MEDICAMENTO, "CETIRIZINA"), nivel_motor=nivel_motor)


# ── Nivel 5: VERIFICACION_COMPLETA y SIN_CONFLICTO ────────────────────────────


def _n5(*premisas: Premisa) -> ReglaMotor:
    return regla(*premisas, nivel_motor=5, nivel=Nivel.ORIENTAR)


VERIFICADA = P(T.VERIFICACION_COMPLETA, op=None)
SIN_CONFLICTO = P(T.SIN_CONFLICTO, op=None)


@pytest.mark.parametrize("tipo", [T.VERIFICACION_COMPLETA, T.SIN_CONFLICTO])
@pytest.mark.parametrize("nivel_motor", [2, 3, 4])
def test_las_premisas_de_resolucion_solo_van_en_el_nivel_5(tipo: T, nivel_motor: int) -> None:
    with pytest.raises(ValueError, match="solo se evalúan en el nivel 5"):
        regla(P(tipo, op=None), nivel_motor=nivel_motor)


@pytest.mark.parametrize(
    "premisa",
    [
        P(T.VERIFICACION_COMPLETA, "GENERAL", None),
        P(T.SIN_CONFLICTO, None, "="),
        P(T.SIN_CONFLICTO, None, ">", "1"),
    ],
)
def test_las_premisas_de_resolucion_no_admiten_codigo_operador_ni_valor(premisa: Premisa) -> None:
    with pytest.raises(PremisaNoAdmitida, match="no admite código, operador ni valor"):
        traducir(_n5(premisa))


def test_la_regla_del_nivel_5_corre_antes_de_resolver_el_nivel() -> None:
    assert "(declare (salience 30))" in traducir(_n5(VERIFICADA))
    assert "(declare (salience 25))" in traducir(_n5(VERIFICADA, SIN_CONFLICTO))
    assert "salience" not in traducir(regla(P(T.MEDICAMENTO, "CETIRIZINA")))


def test_verificacion_completa_se_dispara_sola_sin_conflicto() -> None:
    r = _n5(VERIFICADA, SIN_CONFLICTO)

    dos = consulta(("PARACETAMOL", 1, 6), ("CETIRIZINA", 9, 24))
    control = regla(P(T.MEDICAMENTO, "IBUPROFENO"))  # no se dispara: mide el resto del motor

    assert _codigos(r, consulta(("PARACETAMOL", 1, 6))) == {r.codigo: ()}  # hallazgo general
    # Una sola vez aunque haya dos medicamentos: no tiene sujeto.
    assert _total_disparos(r, dos) - _total_disparos(control, dos) == 1


def test_sin_conflicto_no_cuenta_los_hallazgos_orientar() -> None:
    orientar = regla(P(T.MEDICAMENTO, "CETIRIZINA"), nivel=Nivel.ORIENTAR)
    n5 = _n5(VERIFICADA, SIN_CONFLICTO)

    codigos = dict(_motor(orientar, n5).evaluar(consulta(("CETIRIZINA", 9, 24))).reglas_aplicadas())

    assert set(codigos) == {orientar.codigo, n5.codigo}


@pytest.mark.parametrize("nivel", [Nivel.ADVERTIR, Nivel.DERIVAR])
def test_un_hallazgo_advertir_o_derivar_es_conflicto(nivel: Nivel) -> None:
    otra = regla(P(T.MEDICAMENTO, "CETIRIZINA"), nivel=nivel)
    n5 = _n5(VERIFICADA, SIN_CONFLICTO)

    codigos = dict(_motor(otra, n5).evaluar(consulta(("CETIRIZINA", 9, 24))).reglas_aplicadas())

    assert set(codigos) == {otra.codigo}


def test_la_salvaguarda_por_sintoma_es_conflicto() -> None:
    n5 = _n5(VERIFICADA, SIN_CONFLICTO)

    assert not _dispara(n5, consulta(("PARACETAMOL", 1, 6), sintomas=("CALAMBRES",)))
    assert _dispara(n5, consulta(("PARACETAMOL", 1, 6), sintomas=("DOLOR_CABEZA",)))


def test_sin_conflicto_ve_los_hallazgos_de_las_demas_reglas_del_nivel_5() -> None:
    advertir = regla(P(T.MEDICAMENTO, "CETIRIZINA"), nivel_motor=5, nivel=Nivel.ADVERTIR)
    n5 = _n5(VERIFICADA, SIN_CONFLICTO)

    codigos = dict(_motor(n5, advertir).evaluar(consulta(("CETIRIZINA", 9, 24))).reglas_aplicadas())

    assert set(codigos) == {advertir.codigo}


def test_sin_umbral_aplicable_no_se_verifica_y_n5_01_no_se_dispara() -> None:
    """Un medicamento sin umbral aplicable rompe VERIFICACION_COMPLETA, así que N5-01 no orienta;
    la salvaguarda de verificación (regla del sistema) lo nombra y eleva a ADVERTIR."""
    sin_limite = replace(
        CONOCIMIENTO,
        limites=tuple(li for li in CONOCIMIENTO.limites if li.principio_activo != "IBUPROFENO"),
    )
    n5 = _n5(VERIFICADA, SIN_CONFLICTO)
    motor = _motor(n5, base=sin_limite)

    solo = motor.evaluar(consulta(("IBUPROFENO", 6, 8)))
    con_otro = motor.evaluar(consulta(("PARACETAMOL", 1, 6), ("IBUPROFENO", 6, 8)))

    for evaluacion in (solo, con_otro):
        assert evaluacion.abstraccion.verificacion_completa is False
        assert evaluacion.hallazgos == ()  # N5-01 no es hallazgo porque no se dispara
        assert evaluacion.resolucion.medicamentos_no_verificados == ("IBUPROFENO",)
        assert (evaluacion.resolucion.nivel, evaluacion.resolucion.sin_regla) == (
            Nivel.ADVERTIR, False,
        )  # fmt: skip


def test_el_hallazgo_lleva_codigo_nivel_especificidad_y_mensajes() -> None:
    r = regla(P(T.MEDICAMENTO, "CETIRIZINA"), P(T.CONDICION, "EMBARAZO"), nivel=Nivel.DERIVAR)

    (h,) = _motor(r).evaluar(consulta(("CETIRIZINA", 9, 24), condiciones=("EMBARAZO",))).hallazgos

    assert (h.regla_id, h.codigo, h.nivel_motor, h.nivel, h.especificidad) == (
        r.id, r.codigo, 2, Nivel.DERIVAR, 2,
    )  # fmt: skip
    assert h.mensajes == r.mensajes
    assert h.medicamento == "CETIRIZINA"


def test_los_mensajes_salen_tal_cual_aunque_tengan_comillas_o_barras() -> None:
    texto = 'Tome "una" sola dosis \\ no más; (assert (hallazgo)) ¿sí?'
    r = replace(regla(P(T.MEDICAMENTO, "CETIRIZINA")), mensajes=(texto, "Segundo."))

    (h,) = _motor(r).evaluar(consulta(("CETIRIZINA", 9, 24))).hallazgos

    assert h.mensajes == (texto, "Segundo.")


# ── Y entre tipos, O dentro de un tipo ───────────────────────────────────────


def test_tipos_distintos_se_combinan_con_y() -> None:
    r = regla(P(T.MEDICAMENTO, "IBUPROFENO"), P(T.CONDICION, "EMBARAZO"))

    assert _dispara(r, consulta(("IBUPROFENO", 6, 8), condiciones=("EMBARAZO",)))
    assert not _dispara(r, consulta(("IBUPROFENO", 6, 8)))
    assert not _dispara(r, consulta(("PARACETAMOL", 1, 8), condiciones=("EMBARAZO",)))


@pytest.mark.parametrize(
    "tipo, campo",
    [(T.CONDICION, "condiciones"), (T.TRATAMIENTO, "tratamientos"), (T.SINTOMA, "sintomas")],
)
def test_el_mismo_tipo_se_combina_con_o_y_dispara_una_sola_vez(tipo: T, campo: str) -> None:
    r = regla(P(T.MEDICAMENTO, "CETIRIZINA"), P(tipo, "AAA"), P(tipo, "BBB"))
    toma = ("CETIRIZINA", 9, 24)

    assert _dispara(r, consulta(toma, **{campo: ("AAA",)}))  # type: ignore[arg-type]
    assert _dispara(r, consulta(toma, **{campo: ("BBB",)}))  # type: ignore[arg-type]
    assert not _dispara(r, consulta(toma, **{campo: ("CCC",)}))  # type: ignore[arg-type]
    # Las dos alternativas presentes: (exists (or ...)) dispara UNA vez, no dos.
    una = consulta(toma, **{campo: ("AAA",)})  # type: ignore[arg-type]
    ambas = consulta(toma, **{campo: ("AAA", "BBB")})  # type: ignore[arg-type]
    assert _total_disparos(r, ambas) == _total_disparos(r, una)
    assert "(exists (or " in traducir(r)


def test_control_sin_exists_la_regla_se_dispararia_dos_veces() -> None:
    """Demuestra que la medición anterior detecta un disparo doble."""
    r = regla(P(T.MEDICAMENTO, "CETIRIZINA"), P(T.CONDICION, "AAA"), P(T.CONDICION, "BBB"))
    sin_exists = (
        f"(defrule {nombre_regla(r)}\n"
        "  (medicamento (codigo ?m&CETIRIZINA))\n"
        "  (or (condicion (codigo AAA)) (condicion (codigo BBB)))\n"
        "  =>\n"
        f'  (assert (hallazgo (regla-id {r.id}) (codigo "{r.codigo}"))))'
    )
    toma = ("CETIRIZINA", 9, 24)

    una = _total_disparos(r, consulta(toma, condiciones=("AAA",)), sin_exists)
    ambas = _total_disparos(r, consulta(toma, condiciones=("AAA", "BBB")), sin_exists)

    assert ambas == una + 1


def test_alternativas_de_medicamento_dan_un_solo_hallazgo_con_ambos() -> None:
    r = regla(P(T.MEDICAMENTO, "PARACETAMOL"), P(T.MEDICAMENTO, "PANADOL"))

    codigos = _codigos(r, consulta(("PARACETAMOL", 1, 8), ("PANADOL", 4, 8)))

    assert codigos == {r.codigo: ("PARACETAMOL", "PANADOL")}


# ── Cada tipo de premisa ──────────────────────────────────────────────────────


def test_principio_activo_afecta_a_todos_sus_productos() -> None:
    r = regla(P(T.PRINCIPIO_ACTIVO, "PARACETAMOL"), P(T.CONDICION, "TERCERA_EDAD"))

    codigos = _codigos(
        r,
        consulta(
            ("PANADOL", 4, 8), ("IBUPROFENO", 6, 8), ("PARACETAMOL", 1, 8),
            condiciones=("TERCERA_EDAD",),
        ),
    )  # fmt: skip

    assert codigos == {r.codigo: ("PANADOL", "PARACETAMOL")}


def test_familia() -> None:
    r = regla(P(T.FAMILIA, "AINE_NO_SELECTIVO"))

    assert _codigos(r, consulta(("IBUPROFENO", 6, 8))) == {r.codigo: ("IBUPROFENO",)}
    assert not _dispara(r, consulta(("PARACETAMOL", 1, 8)))


@pytest.mark.parametrize(
    "op, valor, presentacion, dispara",
    [
        (">=", "800", 8, True), (">=", "800", 7, False), (">", "600", 7, False),
        ("=", "600", 7, True), ("<", "500", 6, True), ("<=", "400", 6, True),
    ],
)  # fmt: skip
def test_presentacion_mg(op: str, valor: str, presentacion: int, dispara: bool) -> None:
    r = regla(P(T.MEDICAMENTO, "IBUPROFENO"), P(T.PRESENTACION_MG, None, op, valor, "mg"))

    assert _dispara(r, consulta(("IBUPROFENO", presentacion, 8))) is dispara


def test_presentacion_mg_es_la_del_mismo_medicamento() -> None:
    """Paracetamol 1000 mg no hace que «Ibuprofeno con presentación ≥ 800» se dispare."""
    r = regla(P(T.MEDICAMENTO, "IBUPROFENO"), P(T.PRESENTACION_MG, None, ">=", "800", "mg"))

    assert not _dispara(r, consulta(("IBUPROFENO", 6, 8), ("PARACETAMOL", 3, 8)))


def test_dosis_diaria_con_valor_es_la_del_principio_activo_de_la_regla() -> None:
    r = regla(P(T.PRINCIPIO_ACTIVO, "PARACETAMOL"), P(T.DOSIS_DIARIA, None, ">", "2000", "mg"))

    # Paracetamol 1500 + Panadol 1500 = 3000 agregados por principio activo.
    assert _dispara(r, consulta(("PARACETAMOL", 1, 8), ("PANADOL", 4, 8)))
    assert not _dispara(r, consulta(("PARACETAMOL", 1, 8)))  # 1500
    # 2400 de ibuprofeno no cuentan como dosis de paracetamol.
    assert not _dispara(r, consulta(("PARACETAMOL", 1, 8), ("IBUPROFENO", 6, 4)))


@pytest.mark.parametrize(
    "tomas, condiciones, esperado",
    [
        ((("PARACETAMOL", 1, 8),), (), None),  # 1500 ≤ 3000
        ((("PARACETAMOL", 3, 6),), (), ("PARACETAMOL",)),  # 4000 > 3000
        ((("PARACETAMOL", 3, 8),), (), None),  # 3000 = 3000: no lo supera
        ((("PARACETAMOL", 3, 8),), ("TERCERA_EDAD",), ("PARACETAMOL",)),  # 3000 > 2250
        ((("PARACETAMOL", 2, 8), ("PANADOL", 4, 8)), (), ("PARACETAMOL", "PANADOL")),  # 4500
        ((("IBUPROFENO", 7, 6),), (), ("IBUPROFENO",)),  # 2400 > 1200
        ((("CETIRIZINA", 9, 12),), ("ENFERMEDAD_RENAL",), ("CETIRIZINA",)),  # 20 > 10
    ],
)
def test_dosis_diaria_contra_el_umbral_del_nivel_1(
    tomas: tuple[tuple[str, int, int], ...],
    condiciones: tuple[str, ...],
    esperado: tuple[str, ...] | None,
) -> None:
    r = regla(P(T.DOSIS_DIARIA, "LIMITE_AUTOMEDICACION", ">", None, "mg"), nivel_motor=3)

    assert _codigos(r, consulta(*tomas, condiciones=condiciones)).get(r.codigo) == esperado


@pytest.mark.parametrize("dias, dispara", [(3, False), (4, True), (11, True)])
def test_dias(dias: int, dispara: bool) -> None:
    r = regla(P(T.DIAS, None, ">", "3", "dias"), nivel_motor=4)

    resultado = _codigos(r, consulta(("PARACETAMOL", 1, 8), dias=dias))

    assert (r.codigo in resultado) is dispara
    if dispara:
        assert resultado[r.codigo] == ()  # no es de un medicamento concreto


def test_frecuencia_usa_el_hecho_del_nivel_1() -> None:
    r = regla(P(T.FRECUENCIA, "INTERVALO_MINIMO", "<", None, "h"), nivel_motor=3)

    assert _codigos(r, consulta(("PARACETAMOL", 1, 6), condiciones=("HIGADO_GRASO",))) == {
        r.codigo: ("PARACETAMOL",)
    }
    assert not _dispara(r, consulta(("PARACETAMOL", 1, 6)))


def test_conteo_de_principio_activo_es_general_y_dispara_una_vez() -> None:
    r = regla(P(T.CONTEO_PRINCIPIO_ACTIVO, None, ">=", "2"), nivel_motor=3)
    datos = consulta(("PARACETAMOL", 1, 8), ("PANADOL", 4, 8))

    assert _codigos(r, datos) == {r.codigo: ()}
    assert "(exists " in traducir(r)  # una vez aunque varios principios activos cumplan
    assert not _dispara(r, consulta(("PARACETAMOL", 1, 8), ("IBUPROFENO", 6, 8)))


def test_conteo_de_familia() -> None:
    otro_aine = MedicamentoFarmacologico(
        "NAPROXENO_PRUEBA",
        "NAPROXENO",
        "AINE_NO_SELECTIVO",
        (Presentacion(99, Decimal("250"), 1, 8),),
    )
    base = replace(CONOCIMIENTO, medicamentos=(*CONOCIMIENTO.medicamentos, otro_aine))
    r = regla(P(T.CONTEO_FAMILIA, "AINE_NO_SELECTIVO", ">=", "2"), nivel_motor=3)
    naproxeno = MedicamentoCatalogo(99, "NAPROXENO_PRUEBA", "Naproxeno", otro_aine.presentaciones)
    datos = DatosConsulta(
        (
            TomaMedicamento(IBUPROFENO, IBUPROFENO.presentaciones[0], 8),
            TomaMedicamento(naproxeno, naproxeno.presentaciones[0], 8),
        ),
        dias_tratamiento=2,
    )

    hallazgos = _motor(r, base=base).evaluar(datos).hallazgos

    assert [(h.codigo, h.medicamento) for h in hallazgos] == [(r.codigo, None)]
    assert not _dispara(r, consulta(("IBUPROFENO", 6, 8)))


def test_sin_indicacion_usa_el_hecho_del_nivel_1() -> None:
    r = regla(P(T.SIN_INDICACION), nivel_motor=4)

    assert _codigos(
        r, consulta(("CETIRIZINA", 9, 24), ("PARACETAMOL", 1, 8), sintomas=("FIEBRE",))
    ) == {r.codigo: ("CETIRIZINA",)}
    assert not _dispara(r, consulta(("CETIRIZINA", 9, 24)))  # sin síntomas


def test_medicamento_y_principio_activo_deben_ser_del_mismo_producto() -> None:
    r = regla(
        P(T.PRINCIPIO_ACTIVO, "PARACETAMOL"),
        P(T.PRESENTACION_MG, None, ">=", "800", "mg"),
    )

    assert _dispara(r, consulta(("PARACETAMOL", 3, 8)))  # paracetamol de 1000 mg
    # Los 800 mg son del ibuprofeno, no de un producto con paracetamol: no se dispara.
    assert not _dispara(r, consulta(("PANADOL", 4, 8), ("IBUPROFENO", 8, 8)))


# ── Premisas sin traducción: la regla no se carga ─────────────────────────────


@pytest.mark.parametrize(
    "premisa, mensaje",
    [
        (P(T.FRECUENCIA, "OTRA_COSA", "<"), "FRECUENCIA solo admite"),
        (P(T.FRECUENCIA, "INTERVALO_MINIMO", ">"), "FRECUENCIA solo admite"),
        (P(T.DOSIS_DIARIA, "OTRO_LIMITE", ">"), "DOSIS_DIARIA admite"),
        (P(T.DIAS, None, ">", "3", "horas"), "unidad"),
        (P(T.DIAS, None, ">"), "necesita un valor"),
        (P(T.MEDICAMENTO, "IBUPROFENO", ">"), "solo admite '='"),
        (P(T.CONDICION, "X) (assert (hallazgo"), "código no admitido"),
        (P(T.CONDICION, None), "código no admitido"),
    ],
)
def test_premisas_sin_traduccion(premisa: Premisa, mensaje: str) -> None:
    with pytest.raises(PremisaNoAdmitida, match=mensaje):
        traducir(regla(premisa))


def test_no_mezcla_umbral_y_valor_fijo_en_dosis_diaria() -> None:
    r = regla(
        P(T.DOSIS_DIARIA, "LIMITE_AUTOMEDICACION", ">", None, "mg"),
        P(T.DOSIS_DIARIA, None, ">", "2000", "mg"),
    )

    with pytest.raises(PremisaNoAdmitida, match="no ambos"):
        traducir(r)


def test_una_regla_sin_traduccion_impide_crear_la_fabrica() -> None:
    with pytest.raises(PremisaNoAdmitida):
        FabricaEntornoMotor(replace(CONOCIMIENTO, reglas=(regla(P(T.FRECUENCIA, "X", "<")),)))

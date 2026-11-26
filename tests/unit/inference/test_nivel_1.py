"""Nivel 1 del motor (abstracción y cálculo) con CLIPS real y el conocimiento de prueba.

Presentaciones de prueba (las de la base): Paracetamol 1=500x1, 2=500x2, 3=1000x1; Panadol
4=500x1, 5=500x2; Ibuprofeno 6=400, 7=600, 8=800 (intervalo 8 h); Cetirizina 9=10 (12 h).
"""

from decimal import Decimal

import clips
import pytest

from domain.conocimiento import ConocimientoMotor, LimiteDosis
from domain.evaluacion import Abstraccion
from fakes.conocimiento import AINE, ANALGESICO, CONOCIMIENTO, consulta
from infrastructure.inference.modulos_clips import MODULOS
from infrastructure.inference.motor_clips import FabricaEntornoMotor, MotorClips, _afirmar_consulta

MOTOR = MotorClips(FabricaEntornoMotor(CONOCIMIENTO))


def _nivel_1(*tomas: tuple[str, int, int], **kwargs: object) -> Abstraccion:
    return MOTOR.evaluar(consulta(*tomas, **kwargs)).abstraccion  # type: ignore[arg-type]


def test_cinco_modulos_en_orden() -> None:
    entorno = FabricaEntornoMotor(CONOCIMIENTO).crear()

    assert MODULOS == ("NIVEL-1", "NIVEL-2", "NIVEL-3", "NIVEL-4", "NIVEL-5")
    assert [m.name for m in entorno.modules()] == ["MAIN", *MODULOS]


def test_principio_activo_y_familia_de_cada_medicamento() -> None:
    a = _nivel_1(("PANADOL", 4, 8), ("IBUPROFENO", 6, 8))

    assert [(t.medicamento, t.principio_activo, t.familia) for t in a.tomas] == [
        ("PANADOL", "PARACETAMOL", ANALGESICO),
        ("IBUPROFENO", "IBUPROFENO", AINE),
    ]


@pytest.mark.parametrize(
    "presentacion, horas, mg_toma, tomas, mg_dia",
    [
        (1, 8, "500", "3", "1500"),
        (2, 6, "1000", "4", "4000"),
        (3, 24, "1000", "1", "1000"),
        (1, 4, "500", "6", "3000"),
        (2, 12, "1000", "2", "2000"),
    ],
)
def test_dosis_por_toma_y_tomas_al_dia(
    presentacion: int, horas: int, mg_toma: str, tomas: str, mg_dia: str
) -> None:
    (toma,) = _nivel_1(("PARACETAMOL", presentacion, horas)).tomas

    assert toma.mg_por_toma == Decimal(mg_toma)
    assert toma.tomas_al_dia == Decimal(tomas)
    assert toma.mg_al_dia == Decimal(mg_dia)


def test_la_dosis_diaria_se_agrega_por_principio_activo_no_por_producto() -> None:
    a = _nivel_1(("PARACETAMOL", 2, 6), ("PANADOL", 4, 8))

    (paracetamol,) = a.principios_activos
    assert paracetamol.codigo == "PARACETAMOL"
    assert paracetamol.mg_al_dia == Decimal("5500")  # 1000x4 + 500x3
    assert paracetamol.productos == 2
    assert a.productos_por_familia == {ANALGESICO: 2}


def test_composicion_tercera_edad_con_tres_productos() -> None:
    """El caso de composición de la especificación del motor."""
    a = _nivel_1(
        ("PARACETAMOL", 2, 6),
        ("PANADOL", 4, 8),
        ("IBUPROFENO", 7, 8),
        dias=5,
        condiciones=("TERCERA_EDAD", "HIPERTENSION"),
        tratamientos=("LOSARTAN",),
        sintomas=("DOLOR_CABEZA", "FIEBRE"),
    )

    paracetamol = a.principio_activo("PARACETAMOL")
    ibuprofeno = a.principio_activo("IBUPROFENO")
    assert paracetamol is not None and ibuprofeno is not None
    assert paracetamol.mg_al_dia == Decimal("5500")
    assert paracetamol.umbral_mg == Decimal("2250")  # baja por la tercera edad
    assert ibuprofeno.mg_al_dia == Decimal("1800")  # 600x3
    assert ibuprofeno.umbral_mg == Decimal("1200")  # solo GENERAL
    assert a.contextos_activos == {"TERCERA_EDAD"}
    assert a.productos_por_familia == {ANALGESICO: 2, AINE: 1}
    assert not any(t.sin_indicacion for t in a.tomas)
    assert not any(t.frecuencia_menor_al_intervalo for t in a.tomas)


@pytest.mark.parametrize(
    "condiciones, umbral, intervalo, contextos",
    [
        ((), "3000", None, set()),
        (("TERCERA_EDAD",), "2250", None, {"TERCERA_EDAD"}),
        (("HIGADO_GRASO",), "2000", 8, {"DANO_HEPATICO", "AFECCION_RENAL_HEPATICA"}),
        (
            ("TERCERA_EDAD", "HEPATOTOXICIDAD"),
            "2000",
            8,
            {"TERCERA_EDAD", "DANO_HEPATICO", "AFECCION_RENAL_HEPATICA"},
        ),
        (("EMBARAZO",), "3000", None, set()),
    ],
)
def test_umbral_el_mas_bajo_de_general_y_contextos_activos(
    condiciones: tuple[str, ...], umbral: str, intervalo: int | None, contextos: set[str]
) -> None:
    a = _nivel_1(("PARACETAMOL", 1, 8), condiciones=condiciones)

    (paracetamol,) = a.principios_activos
    assert paracetamol.umbral_mg == Decimal(umbral)
    assert paracetamol.intervalo_minimo_horas == intervalo
    assert a.contextos_activos == contextos


def test_umbral_e_intervalo_de_cetirizina_con_afeccion_renal() -> None:
    a = _nivel_1(("CETIRIZINA", 9, 12), condiciones=("ENFERMEDAD_RENAL",))

    (cetirizina,) = a.principios_activos
    assert (cetirizina.mg_al_dia, cetirizina.umbral_mg) == (Decimal("20"), Decimal("10"))
    assert cetirizina.intervalo_minimo_horas == 24


def test_sin_limite_no_se_afirma_umbral() -> None:
    sin_limites = ConocimientoMotor(
        CONOCIMIENTO.medicamentos,
        tuple(li for li in CONOCIMIENTO.limites if li.principio_activo != "IBUPROFENO"),
        CONOCIMIENTO.contextos,
        CONOCIMIENTO.indicaciones,
    )
    motor = MotorClips(FabricaEntornoMotor(sin_limites))

    (ibuprofeno,) = motor.evaluar(consulta(("IBUPROFENO", 6, 8))).abstraccion.principios_activos

    assert ibuprofeno.umbral_mg is None
    assert ibuprofeno.intervalo_minimo_horas is None


def test_un_limite_sin_mg_no_cuenta_para_el_umbral() -> None:
    con_nulo = ConocimientoMotor(
        CONOCIMIENTO.medicamentos,
        (*CONOCIMIENTO.limites, LimiteDosis("PARACETAMOL", "TERCERA_EDAD_SIN_MG", None, 12)),
        CONOCIMIENTO.contextos,
        CONOCIMIENTO.indicaciones,
    )

    abstraccion = MotorClips(FabricaEntornoMotor(con_nulo)).evaluar(consulta(("PARACETAMOL", 1, 8)))

    (paracetamol,) = abstraccion.abstraccion.principios_activos
    assert paracetamol.umbral_mg == Decimal("3000")


@pytest.mark.parametrize(
    "presentacion, horas, menor",
    [(8, 4, True), (8, 6, True), (8, 8, False), (8, 12, False), (6, 6, False), (6, 4, True)],
)
def test_frecuencia_menor_al_intervalo_de_la_presentacion(
    presentacion: int, horas: int, menor: bool
) -> None:
    (toma,) = _nivel_1(("IBUPROFENO", presentacion, horas)).tomas

    assert toma.frecuencia_menor_al_intervalo is menor


@pytest.mark.parametrize(
    "toma, condiciones, exigido, menor",
    [
        (("PARACETAMOL", 1, 6), ("HIGADO_GRASO",), 8, True),  # el contexto exige 8 h
        (("PARACETAMOL", 1, 6), ("HEPATOTOXICIDAD",), 8, True),
        (("PARACETAMOL", 1, 8), ("HIGADO_GRASO",), 8, False),
        (("PARACETAMOL", 1, 6), (), 6, False),
        (("PARACETAMOL", 1, 6), ("TERCERA_EDAD",), 6, False),
        (("CETIRIZINA", 9, 12), ("ENFERMEDAD_RENAL",), 24, True),  # afección renal: 24 h
        (("CETIRIZINA", 9, 12), (), 12, False),
        (("IBUPROFENO", 8, 6), ("HIGADO_GRASO",), 8, True),  # el de la presentación es mayor
    ],
)
def test_frecuencia_contra_el_intervalo_mas_restrictivo(
    toma: tuple[str, int, int], condiciones: tuple[str, ...], exigido: int, menor: bool
) -> None:
    """Gana el intervalo más largo entre el de la presentación y el de los contextos activos."""
    (calculo,) = _nivel_1(toma, condiciones=condiciones).tomas

    assert calculo.intervalo_exigido_horas == exigido
    assert calculo.frecuencia_menor_al_intervalo is menor


@pytest.mark.parametrize(
    "medicamento, sintomas, sin_indicacion",
    [
        ("CETIRIZINA", ("FIEBRE",), True),
        ("CETIRIZINA", ("FIEBRE", "CONGESTION"), False),
        ("PARACETAMOL", ("FIEBRE",), False),
        ("PARACETAMOL", ("DIARREA", "COLICO"), True),
        ("PARACETAMOL", (), False),  # sin síntomas no hay falta de indicación
        ("CETIRIZINA", (), False),
    ],
)
def test_sin_indicacion(medicamento: str, sintomas: tuple[str, ...], sin_indicacion: bool) -> None:
    presentacion = {"CETIRIZINA": 9, "PARACETAMOL": 1}[medicamento]

    (toma,) = _nivel_1((medicamento, presentacion, 24), sintomas=sintomas).tomas

    assert toma.sin_indicacion is sin_indicacion


def test_sin_indicacion_se_evalua_por_producto() -> None:
    a = _nivel_1(("PARACETAMOL", 1, 8), ("CETIRIZINA", 9, 24), sintomas=("FIEBRE",))

    assert {t.medicamento: t.sin_indicacion for t in a.tomas} == {
        "PARACETAMOL": False,
        "CETIRIZINA": True,
    }


def test_un_entorno_nuevo_por_consulta_no_arrastra_estado() -> None:
    primera = MOTOR.evaluar(
        consulta(("PARACETAMOL", 2, 6), ("PANADOL", 4, 8), condiciones=("TERCERA_EDAD",))
    ).abstraccion
    segunda = MOTOR.evaluar(consulta(("CETIRIZINA", 9, 24), sintomas=("FIEBRE",))).abstraccion

    assert [p.codigo for p in segunda.principios_activos] == ["CETIRIZINA"]
    assert segunda.contextos_activos == frozenset()
    assert segunda.productos_por_familia == {"ANTIHISTAMINICO_H1_2G": 1}
    assert segunda.tomas[0].sin_indicacion is True
    # La primera no cambió por la segunda, y repetirla da lo mismo.
    tercera = MOTOR.evaluar(
        consulta(("PARACETAMOL", 2, 6), ("PANADOL", 4, 8), condiciones=("TERCERA_EDAD",))
    ).abstraccion
    assert tercera == primera


def test_cada_consulta_usa_un_entorno_distinto() -> None:
    fabrica = FabricaEntornoMotor(CONOCIMIENTO)

    assert fabrica.crear() is not fabrica.crear()


# ── Por qué es ese el umbral ──────────────────────────────────────────────────


@pytest.mark.parametrize(
    "condiciones, umbral, bajaron",
    [
        ((), "3000", ()),
        (("TERCERA_EDAD",), "2250", ("TERCERA_EDAD",)),
        (("HIGADO_GRASO",), "2000", ("HIGADO_GRASO",)),
        # Gana el más bajo: hepatotoxicidad (2000) y no la tercera edad (2250).
        (("TERCERA_EDAD", "HEPATOTOXICIDAD"), "2000", ("HEPATOTOXICIDAD",)),
        (("HEPATOTOXICIDAD", "HIGADO_GRASO"), "2000", ("HEPATOTOXICIDAD", "HIGADO_GRASO")),
        (("EMBARAZO",), "3000", ()),
    ],
)
def test_el_umbral_guarda_las_condiciones_que_lo_bajaron(
    condiciones: tuple[str, ...], umbral: str, bajaron: tuple[str, ...]
) -> None:
    (paracetamol,) = _nivel_1(("PARACETAMOL", 1, 8), condiciones=condiciones).principios_activos

    assert paracetamol.umbral_mg == Decimal(umbral)
    assert paracetamol.condiciones_umbral == bajaron


def test_si_un_contexto_iguala_al_general_no_lo_bajo() -> None:
    igual = ConocimientoMotor(
        CONOCIMIENTO.medicamentos,
        (*CONOCIMIENTO.limites, LimiteDosis("IBUPROFENO", "TERCERA_EDAD", Decimal("1200"), None)),
        CONOCIMIENTO.contextos,
        CONOCIMIENTO.indicaciones,
    )
    motor = MotorClips(FabricaEntornoMotor(igual))

    (ibuprofeno,) = motor.evaluar(
        consulta(("IBUPROFENO", 6, 8), condiciones=("TERCERA_EDAD",))
    ).abstraccion.principios_activos

    assert (ibuprofeno.umbral_mg, ibuprofeno.condiciones_umbral) == (Decimal("1200"), ())


# ── Verificación completa ─────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "tomas",
    [
        (("PARACETAMOL", 1, 6),),
        (("PARACETAMOL", 3, 4), ("PANADOL", 4, 6)),  # aunque la dosis sea alta: se pudo comparar
        (("IBUPROFENO", 8, 4), ("CETIRIZINA", 9, 24)),
    ],
)
def test_verificacion_completa_con_umbral_e_intervalo_para_todos(
    tomas: tuple[tuple[str, int, int], ...],
) -> None:
    assert _nivel_1(*tomas).verificacion_completa is True


def test_sin_umbral_para_un_principio_activo_la_verificacion_no_esta_completa() -> None:
    sin_ibuprofeno = ConocimientoMotor(
        CONOCIMIENTO.medicamentos,
        tuple(li for li in CONOCIMIENTO.limites if li.principio_activo != "IBUPROFENO"),
        CONOCIMIENTO.contextos,
        CONOCIMIENTO.indicaciones,
    )
    motor = MotorClips(FabricaEntornoMotor(sin_ibuprofeno))

    assert motor.evaluar(consulta(("PARACETAMOL", 1, 6))).abstraccion.verificacion_completa
    assert not motor.evaluar(
        consulta(("PARACETAMOL", 1, 6), ("IBUPROFENO", 6, 8))
    ).abstraccion.verificacion_completa


def test_un_limite_solo_de_un_contexto_inactivo_no_basta() -> None:
    """Una fila de limite_dosis que no aplica (contexto inactivo) no permite comparar la dosis."""
    solo_contexto = ConocimientoMotor(
        CONOCIMIENTO.medicamentos,
        (
            *(li for li in CONOCIMIENTO.limites if li.principio_activo != "IBUPROFENO"),
            LimiteDosis("IBUPROFENO", "TERCERA_EDAD", Decimal("800"), None),
        ),
        CONOCIMIENTO.contextos,
        CONOCIMIENTO.indicaciones,
    )
    motor = MotorClips(FabricaEntornoMotor(solo_contexto))

    assert not motor.evaluar(consulta(("IBUPROFENO", 6, 8))).abstraccion.verificacion_completa
    assert motor.evaluar(
        consulta(("IBUPROFENO", 6, 8), condiciones=("TERCERA_EDAD",))
    ).abstraccion.verificacion_completa


def _activa_verificacion(intervalo: object) -> bool:
    """¿Se activa NIVEL-1::verificacion-completa con ese intervalo en la presentación 1?

    Se mira la agenda sin ejecutar: con un intervalo nil, las demás reglas del nivel 1 fallarían
    al comparar, y la prueba pasaría por la razón equivocada.
    """
    entorno = FabricaEntornoMotor(CONOCIMIENTO).crear()
    (presentacion,) = [
        f for f in entorno.facts() if f.template.name == "presentacion" and f["id"] == 1
    ]
    presentacion.modify_slots(**{"intervalo-minimo": intervalo})
    _afirmar_consulta(entorno, consulta(("PARACETAMOL", 1, 24)))
    entorno.find_template("umbral").assert_fact(
        **{"principio-activo": clips.Symbol("PARACETAMOL"), "mg": 3000.0}
    )
    entorno.eval("(set-current-module NIVEL-1)")
    return any(a.name == "verificacion-completa" for a in entorno.activations())


def test_una_presentacion_sin_intervalo_minimo_no_esta_verificada() -> None:
    """La columna es NOT NULL en la base; se prueba la regla CLIPS quitando el valor del hecho."""
    assert _activa_verificacion(6) is True
    assert _activa_verificacion(clips.Symbol("nil")) is False

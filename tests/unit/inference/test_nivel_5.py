"""Nivel 5 (resolución y explicación) con CLIPS real y reglas de prueba."""

from dataclasses import replace
from decimal import Decimal
from itertools import count

import pytest

from domain.catalogo import DatosConsulta
from domain.evaluacion import Cifra, EvaluacionMotor, Subida, TipoCifra
from domain.nivel import Nivel
from domain.regla_motor import Premisa, ReglaMotor
from domain.regla_motor import TipoPremisa as T
from fakes.conocimiento import CONOCIMIENTO, consulta
from infrastructure.inference.motor_clips import FabricaEntornoMotor, MotorClips

_ids = count(3000)


def regla(
    *premisas: Premisa,
    nivel: Nivel,
    nivel_motor: int = 2,
    especificidad: int = 1,
    codigo: str = "",
) -> ReglaMotor:
    numero = next(_ids)
    return ReglaMotor(
        numero, codigo or f"X{nivel_motor}-{numero}", 1, nivel_motor, "prueba", nivel,
        especificidad, premisas, (f"Mensaje de prueba {numero}.",),
    )  # fmt: skip


def cetirizina(nivel: Nivel, **kwargs: object) -> ReglaMotor:
    """Regla que se dispara con solo declarar cetirizina."""
    return regla(Premisa(T.MEDICAMENTO, "CETIRIZINA", "="), nivel=nivel, **kwargs)  # type: ignore[arg-type]


def evaluar(datos: DatosConsulta, *reglas: ReglaMotor) -> EvaluacionMotor:
    return MotorClips(FabricaEntornoMotor(replace(CONOCIMIENTO, reglas=reglas))).evaluar(datos)


CETIRIZINA = consulta(("CETIRIZINA", 9, 24))


@pytest.mark.parametrize(
    "niveles, final",
    [
        ((Nivel.ORIENTAR,), Nivel.ORIENTAR),
        ((Nivel.ORIENTAR, Nivel.ADVERTIR), Nivel.ADVERTIR),
        ((Nivel.ADVERTIR, Nivel.DERIVAR, Nivel.ORIENTAR), Nivel.DERIVAR),
        ((Nivel.DERIVAR, Nivel.DERIVAR), Nivel.DERIVAR),
    ],
)
def test_el_nivel_final_es_el_mas_restrictivo(niveles: tuple[Nivel, ...], final: Nivel) -> None:
    resolucion = evaluar(CETIRIZINA, *(cetirizina(n) for n in niveles)).resolucion

    assert resolucion.nivel is final
    assert resolucion.sin_regla is False


def test_sin_ninguna_regla_deriva() -> None:
    otra = regla(Premisa(T.MEDICAMENTO, "IBUPROFENO", "="), nivel=Nivel.ORIENTAR)

    evaluacion = evaluar(CETIRIZINA, otra)

    assert evaluacion.resolucion.nivel is Nivel.DERIVAR
    assert evaluacion.resolucion.sin_regla is True
    assert evaluacion.resolucion.reglas_en_orden == ()
    assert evaluacion.resolucion.subidas == ()
    assert evaluacion.hallazgos == ()


def test_orden_nivel_luego_especificidad_luego_codigo() -> None:
    a = cetirizina(Nivel.ADVERTIR, especificidad=1, codigo="X2-30")
    b = cetirizina(Nivel.DERIVAR, especificidad=1, codigo="X2-90")
    c = cetirizina(Nivel.ADVERTIR, especificidad=3, codigo="X2-20")
    d = cetirizina(Nivel.ADVERTIR, especificidad=3, codigo="X2-10")
    e = cetirizina(Nivel.ORIENTAR, especificidad=5, codigo="X2-01")

    evaluacion = evaluar(CETIRIZINA, a, b, c, d, e)

    esperado = (b, d, c, a, e)
    assert evaluacion.resolucion.reglas_en_orden == tuple(r.id for r in esperado)
    assert [h.codigo for h in evaluacion.hallazgos] == [r.codigo for r in esperado]


def test_subidas_por_nivel_del_motor() -> None:
    n2 = cetirizina(Nivel.ADVERTIR, nivel_motor=2, codigo="X2-1")
    n3 = cetirizina(Nivel.DERIVAR, nivel_motor=3, codigo="X3-1")
    n4 = cetirizina(Nivel.ORIENTAR, nivel_motor=4, codigo="X4-1")

    subidas = evaluar(CETIRIZINA, n2, n3, n4).resolucion.subidas

    assert subidas == (
        Subida(2, None, Nivel.ADVERTIR, ("X2-1",)),
        Subida(3, Nivel.ADVERTIR, Nivel.DERIVAR, ("X3-1",)),
    )


def test_sin_hallazgos_en_el_nivel_2_la_primera_subida_es_la_del_3() -> None:
    n3 = cetirizina(Nivel.ORIENTAR, nivel_motor=3, codigo="X3-1")
    n4 = cetirizina(Nivel.ADVERTIR, nivel_motor=4, codigo="X4-1")

    assert evaluar(CETIRIZINA, n3, n4).resolucion.subidas == (
        Subida(3, None, Nivel.ORIENTAR, ("X3-1",)),
        Subida(4, Nivel.ORIENTAR, Nivel.ADVERTIR, ("X4-1",)),
    )


def test_umbral_una_vez_por_medicamento_con_sus_cifras() -> None:
    """Como N3-01: cada medicamento recibe el hallazgo con la dosis y el umbral de SU principio
    activo; el texto es el de la regla, sin cambios."""
    limite = regla(
        Premisa(T.DOSIS_DIARIA, "LIMITE_AUTOMEDICACION", ">", None, "mg"),
        nivel=Nivel.DERIVAR,
        nivel_motor=3,
    )
    datos = consulta(("PARACETAMOL", 3, 6), ("PANADOL", 4, 8), ("IBUPROFENO", 7, 4))

    evaluacion = evaluar(datos, limite)

    assert [(h.codigo, h.medicamento, h.cifras) for h in evaluacion.hallazgos] == [
        (limite.codigo, medicamento, cifras)
        for medicamento, cifras in [
            ("PARACETAMOL", (Cifra(TipoCifra.DOSIS_DIARIA, Decimal("5500"), "PARACETAMOL"),
                             Cifra(TipoCifra.UMBRAL, Decimal("3000"), "PARACETAMOL"))),
            ("PANADOL", (Cifra(TipoCifra.DOSIS_DIARIA, Decimal("5500"), "PARACETAMOL"),
                         Cifra(TipoCifra.UMBRAL, Decimal("3000"), "PARACETAMOL"))),
            ("IBUPROFENO", (Cifra(TipoCifra.DOSIS_DIARIA, Decimal("3600"), "IBUPROFENO"),
                            Cifra(TipoCifra.UMBRAL, Decimal("1200"), "IBUPROFENO"))),
        ]
    ]  # fmt: skip
    assert all(h.mensajes == limite.mensajes for h in evaluacion.hallazgos)
    # Una sola regla disparada (una fila en consulta_regla_disparada).
    assert evaluacion.resolucion.reglas_en_orden == (limite.id,)


def test_umbral_fijo_de_la_regla_como_cifra() -> None:
    fijo = regla(
        Premisa(T.PRINCIPIO_ACTIVO, "PARACETAMOL", "="),
        Premisa(T.DOSIS_DIARIA, None, ">", Decimal("2000"), "mg"),
        nivel=Nivel.DERIVAR,
        nivel_motor=3,
    )

    (h,) = evaluar(consulta(("PARACETAMOL", 3, 8)), fijo).hallazgos

    assert h.cifras == (
        Cifra(TipoCifra.DOSIS_DIARIA, Decimal("3000"), "PARACETAMOL"),
        Cifra(TipoCifra.UMBRAL, Decimal("2000"), "PARACETAMOL"),
    )


def test_hallazgos_generales_van_sin_medicamento() -> None:
    dias = regla(
        Premisa(T.DIAS, None, ">", Decimal("3"), "dias"), nivel=Nivel.ORIENTAR, nivel_motor=4
    )
    duplicacion = regla(
        Premisa(T.CONTEO_PRINCIPIO_ACTIVO, None, ">=", Decimal("2")),
        nivel=Nivel.DERIVAR,
        nivel_motor=3,
    )

    evaluacion = evaluar(
        consulta(("PARACETAMOL", 1, 8), ("PANADOL", 4, 8), dias=11), dias, duplicacion
    )

    assert evaluacion.hallazgos_de(None) == evaluacion.hallazgos
    assert [(h.codigo, h.cifras) for h in evaluacion.hallazgos] == [
        (duplicacion.codigo, (Cifra(TipoCifra.PRODUCTOS, Decimal("2"), "PARACETAMOL"),)),
        (dias.codigo, (Cifra(TipoCifra.DIAS, Decimal("11")),)),
    ]
    assert evaluacion.reglas_aplicadas() == ((duplicacion.codigo, ()), (dias.codigo, ()))


def test_frecuencia_con_su_intervalo_exigido() -> None:
    frecuencia = regla(
        Premisa(T.FRECUENCIA, "INTERVALO_MINIMO", "<", None, "h"),
        nivel=Nivel.ADVERTIR,
        nivel_motor=3,
    )

    (h,) = evaluar(
        consulta(("PARACETAMOL", 1, 6), condiciones=("HIGADO_GRASO",)), frecuencia
    ).hallazgos

    assert h.medicamento == "PARACETAMOL"
    assert h.cifras == (
        Cifra(TipoCifra.FRECUENCIA, Decimal("6")),
        Cifra(TipoCifra.INTERVALO_MINIMO, Decimal("8")),
    )


def test_dentro_de_una_regla_los_medicamentos_van_en_el_orden_declarado() -> None:
    pa = regla(
        Premisa(T.PRINCIPIO_ACTIVO, "PARACETAMOL", "="), Premisa(T.CONDICION, "EMBARAZO", "="),
        nivel=Nivel.ORIENTAR,
    )  # fmt: skip

    evaluacion = evaluar(
        consulta(
            ("PANADOL", 4, 8),
            ("IBUPROFENO", 6, 8),
            ("PARACETAMOL", 1, 8),
            condiciones=("EMBARAZO",),
        ),
        pa,
    )

    assert [h.medicamento for h in evaluacion.hallazgos] == ["PANADOL", "PARACETAMOL"]
    assert evaluacion.hallazgos_de("IBUPROFENO") == ()


# ── Salvaguarda de cobertura por síntoma (FR-020, nivel 4) ──────────────────────

PARACETAMOL_CABEZA_CALAMBRES = consulta(
    ("PARACETAMOL", 1, 8), sintomas=("DOLOR_CABEZA", "CALAMBRES")
)


def test_un_sintoma_no_indicado_para_ningun_medicamento_eleva_a_advertir() -> None:
    """Paracetamol está indicado para el dolor de cabeza pero no para los calambres: N4-04 no
    se dispara (algún síntoma sí está indicado), pero los calambres no pueden quedar en silencio."""
    orientar = regla(Premisa(T.MEDICAMENTO, "PARACETAMOL", "="), nivel=Nivel.ORIENTAR)

    resolucion = evaluar(PARACETAMOL_CABEZA_CALAMBRES, orientar).resolucion

    assert resolucion.nivel is Nivel.ADVERTIR
    assert resolucion.sintomas_no_cubiertos == ("CALAMBRES",)
    assert resolucion.subidas == (
        Subida(2, None, Nivel.ORIENTAR, (orientar.codigo,)),
        Subida(4, Nivel.ORIENTAR, Nivel.ADVERTIR, (), ("CALAMBRES",)),
    )


def test_la_salvaguarda_nunca_baja_el_nivel() -> None:
    derivar = regla(Premisa(T.MEDICAMENTO, "PARACETAMOL", "="), nivel=Nivel.DERIVAR)

    resolucion = evaluar(PARACETAMOL_CABEZA_CALAMBRES, derivar).resolucion

    assert resolucion.nivel is Nivel.DERIVAR
    assert resolucion.sintomas_no_cubiertos == ("CALAMBRES",)
    assert all(s.salvaguarda == () for s in resolucion.subidas)


def test_basta_que_un_medicamento_cubra_el_sintoma() -> None:
    """La fiebre no está indicada para cetirizina, pero sí para paracetamol: no es un hueco."""
    orientar = cetirizina(Nivel.ORIENTAR)

    resolucion = evaluar(
        consulta(("CETIRIZINA", 9, 24), ("PARACETAMOL", 1, 8), sintomas=("FIEBRE",)), orientar
    ).resolucion

    assert resolucion.sintomas_no_cubiertos == ()
    assert resolucion.nivel is Nivel.ORIENTAR


def test_sin_ninguna_regla_los_sintomas_no_cubiertos_se_nombran_igual() -> None:
    resolucion = evaluar(PARACETAMOL_CABEZA_CALAMBRES).resolucion

    assert (resolucion.nivel, resolucion.sin_regla) == (Nivel.DERIVAR, True)
    assert resolucion.sintomas_no_cubiertos == ("CALAMBRES",)
    assert resolucion.subidas == ()


def test_solo_con_reglas_del_nivel_4_la_subida_tambien_nombra_la_salvaguarda() -> None:
    n4 = regla(
        Premisa(T.DIAS, None, ">", Decimal("0"), "dias"), nivel=Nivel.ORIENTAR, nivel_motor=4
    )

    subidas = evaluar(PARACETAMOL_CABEZA_CALAMBRES, n4).resolucion.subidas

    assert subidas == (Subida(4, None, Nivel.ADVERTIR, (), ("CALAMBRES",)),)

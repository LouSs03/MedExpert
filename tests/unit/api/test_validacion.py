"""Validación del formulario: comprueba que esté completo, nunca si es seguro."""

from dataclasses import replace

import pytest
from starlette.datastructures import QueryParams

from api.formulario import Estado, Tarjeta
from api.validacion import (
    MENSAJES,
    datos_consulta,
    errores_paso,
    grupos_paso_2,
    primer_paso_incompleto,
)
from fakes.catalogo import CATALOGO, CATALOGO_FICTICIO, IBUPROFENO, PARACETAMOL

TARJETA = Tarjeta("PARACETAMOL", "2", "8")
COMPLETO = Estado(
    tarjetas=(TARJETA,),
    dias="3",
    sin_alergias=True,
    sin_condiciones=True,
    sin_tratamientos=True,
)


def _paso_1(*tarjetas: Tarjeta, dias: str = "3") -> dict[str, str]:
    return errores_paso(1, Estado(tarjetas=tarjetas, dias=dias), CATALOGO)


def test_paso_1_completo_no_tiene_errores() -> None:
    assert _paso_1(TARJETA) == {}


@pytest.mark.parametrize(
    "tarjeta, esperados",
    [
        (Tarjeta(), {"medicamento_1": MENSAJES["medicamento"]}),
        (Tarjeta("ASPIRINA", "1", "8"), {"medicamento_1": MENSAJES["medicamento_desconocido"]}),
        (Tarjeta("PARACETAMOL", "", "8"), {"dosis_1": MENSAJES["dosis"]}),
        (Tarjeta("PARACETAMOL", "4", "8"), {"dosis_1": MENSAJES["dosis_desconocida"]}),
        (Tarjeta("PARACETAMOL", "x", "8"), {"dosis_1": MENSAJES["dosis_desconocida"]}),
        (Tarjeta("PARACETAMOL", "1", ""), {"frecuencia_1": MENSAJES["frecuencia"]}),
        (Tarjeta("PARACETAMOL", "1", "5"), {"frecuencia_1": MENSAJES["frecuencia_desconocida"]}),
        (
            Tarjeta("PARACETAMOL", "", ""),
            {"dosis_1": MENSAJES["dosis"], "frecuencia_1": MENSAJES["frecuencia"]},
        ),
    ],
    ids=[
        "sin-medicamento",
        "medicamento-fuera-del-catalogo",
        "sin-dosis",
        "dosis-de-otro-medicamento",
        "dosis-no-numerica",
        "sin-frecuencia",
        "frecuencia-no-ofrecida",
        "sin-dosis-ni-frecuencia",
    ],
)
def test_paso_1_cada_campo_incompleto(tarjeta: Tarjeta, esperados: dict[str, str]) -> None:
    assert _paso_1(tarjeta) == esperados


def test_sin_medicamento_no_se_marcan_dosis_ni_frecuencia() -> None:
    """Están deshabilitadas: el error va solo en el medicamento."""
    assert set(_paso_1(Tarjeta("", "1", "8"))) == {"medicamento_1"}


def test_el_mismo_producto_en_dos_tarjetas_es_un_error_en_la_segunda() -> None:
    errores = _paso_1(TARJETA, Tarjeta("PARACETAMOL", "3", "6"))

    assert errores == {
        "medicamento_2": MENSAJES["medicamento_repetido"].format(nombre="Paracetamol")
    }
    assert "Paracetamol" in errores["medicamento_2"]


def test_paracetamol_y_panadol_juntos_si() -> None:
    """Mismo principio activo, productos distintos: detectarlo es de N3-02, no del formulario."""
    assert _paso_1(TARJETA, Tarjeta("PANADOL", "4", "8")) == {}


@pytest.mark.parametrize("frecuencia", ["4", "6"])
def test_frecuencia_menor_al_intervalo_minimo_se_acepta(frecuencia: str) -> None:
    """Ibuprofeno 800 mg tiene intervalo mínimo de 8 h: lo detecta el motor (N3-06)."""
    assert _paso_1(Tarjeta("IBUPROFENO", "8", frecuencia)) == {}


@pytest.mark.parametrize("dias", ["1", "10", "11"])
def test_dias_ofrecidos_sin_maximo_clinico(dias: str) -> None:
    assert _paso_1(TARJETA, dias=dias) == {}


@pytest.mark.parametrize(
    "dias, mensaje",
    [
        ("", MENSAJES["dias"]),
        ("0", MENSAJES["dias_desconocidos"]),
        ("12", MENSAJES["dias_desconocidos"]),
        ("30", MENSAJES["dias_desconocidos"]),
        ("x", MENSAJES["dias_desconocidos"]),
    ],
)
def test_dias_faltantes_o_fuera_de_la_lista(dias: str, mensaje: str) -> None:
    assert _paso_1(TARJETA, dias=dias) == {"dias": mensaje}


def test_paso_2_exige_una_respuesta_en_cada_grupo() -> None:
    errores = errores_paso(2, Estado(), CATALOGO)

    assert errores == {
        "grupo-alergias": MENSAJES["alergias"],
        "grupo-condiciones": MENSAJES["condiciones"],
        "grupo-tratamientos": MENSAJES["tratamientos"],
    }


def test_paso_2_ninguna_u_opciones_completan_cada_grupo() -> None:
    estado = Estado(
        sin_alergias=True, condiciones=("ENFERMEDAD_RENAL",), tratamientos=("LOSARTAN",)
    )
    assert errores_paso(2, estado, CATALOGO) == {}


@pytest.mark.parametrize(
    "cambios",
    [
        {"alergias": ("EMBARAZO",)},  # no es una alergia
        {"condiciones": ("ALERGIA_LACTOSA",)},  # es una alergia, no una condición
        {"tratamientos": ("NO_EXISTE",)},
    ],
)
def test_paso_2_rechaza_codigos_fuera_de_su_grupo(cambios: dict[str, tuple[str, ...]]) -> None:
    valido = Estado(
        alergias=("ALERGIA_LACTOSA",), condiciones=("EMBARAZO",), tratamientos=("LOSARTAN",)
    )
    assert errores_paso(2, valido, CATALOGO) == {}

    errores = errores_paso(2, replace(valido, **cambios), CATALOGO)

    assert list(errores.values()) == [MENSAJES["opcion_desconocida"]]


def test_un_grupo_sin_opciones_en_la_base_no_se_pregunta_ni_se_exige() -> None:
    assert [g.clave for g in grupos_paso_2(CATALOGO_FICTICIO)] == ["alergias", "condiciones"]
    estado = Estado(sin_alergias=True, sin_condiciones=True)
    assert errores_paso(2, estado, CATALOGO_FICTICIO) == {}


def test_paso_3_sintomas_opcionales() -> None:
    assert errores_paso(3, COMPLETO, CATALOGO) == {}
    assert errores_paso(3, replace(COMPLETO, sintomas=("NO_EXISTE",)), CATALOGO) == {
        "grupo-sintomas": MENSAJES["opcion_desconocida"]
    }


def test_primer_paso_incompleto() -> None:
    assert primer_paso_incompleto(1, Estado(), CATALOGO) is None
    assert primer_paso_incompleto(2, Estado(), CATALOGO) == (
        1,
        {"medicamento_1": MENSAJES["medicamento"], "dias": MENSAJES["dias"]},
    )
    paso, _ = primer_paso_incompleto(4, replace(COMPLETO, sin_alergias=False), CATALOGO) or (0, {})
    assert paso == 2
    assert primer_paso_incompleto(4, COMPLETO, CATALOGO) is None


def test_datos_consulta_desde_un_estado_completo() -> None:
    estado = Estado.desde(
        QueryParams(
            "medicamento_1=PARACETAMOL&dosis_1=2&frecuencia_1=8"
            "&medicamento_2=IBUPROFENO&dosis_2=8&frecuencia_2=4&dias=11"
            "&alergias=ALERGIA_LACTOSA&condiciones=EMBARAZO&tratamientos=LOSARTAN"
            "&sintomas=FIEBRE&sintomas=DOLOR_CABEZA"
        )
    )

    datos = datos_consulta(estado, CATALOGO)

    assert [
        (t.medicamento, t.presentacion.id, t.unidades, t.frecuencia_horas)
        for t in datos.medicamentos
    ] == [(PARACETAMOL, 2, 2, 8), (IBUPROFENO, 8, 1, 4)]
    assert datos.dias_tratamiento == 11  # «Más de 10 días»
    assert [c.codigo for c in datos.condiciones] == ["ALERGIA_LACTOSA", "EMBARAZO"]
    assert [t.codigo for t in datos.tratamientos] == ["LOSARTAN"]
    assert [s.codigo for s in datos.sintomas] == ["FIEBRE", "DOLOR_CABEZA"]


def test_datos_consulta_exige_un_estado_completo() -> None:
    with pytest.raises(ValueError, match="no está completo"):
        datos_consulta(replace(COMPLETO, dias=""), CATALOGO)

"""Estado, navegación e indicador de progreso del formulario de cuatro pasos."""

from urllib.parse import parse_qsl, urlsplit

import pytest
from starlette.datastructures import QueryParams

from api.formulario import (
    NOMBRES_PASOS,
    Estado,
    Tarjeta,
    contexto_paso,
    navegacion,
    progreso,
)


def _estado(consulta: str) -> Estado:
    return Estado.desde(QueryParams(consulta))


def test_estado_vacio_tiene_una_tarjeta_sin_elegir() -> None:
    estado = _estado("")
    assert estado.tarjetas == (Tarjeta(),)
    assert estado.dias == ""
    assert not estado.volver_resumen


def test_tarjetas_se_ordenan_y_renumeran_desde_uno() -> None:
    estado = _estado(
        "medicamento_5=PANADOL&dosis_5=4&frecuencia_5=8&medicamento_2=PARACETAMOL&dosis_2=1"
    )
    assert estado.tarjetas == (
        Tarjeta("PARACETAMOL", "1", ""),
        Tarjeta("PANADOL", "4", "8"),
    )
    assert estado.campos(2, 3)[:3] == [
        ("medicamento_1", "PARACETAMOL"),
        ("dosis_1", "1"),
        ("frecuencia_1", ""),
    ]


def test_tarjeta_vacia_conserva_su_lugar() -> None:
    """Sin JavaScript, un select deshabilitado no se envía: la tarjeta se lee igual."""
    estado = _estado("medicamento_1=&medicamento_2=IBUPROFENO&dosis_2=6&frecuencia_2=6")
    assert estado.tarjetas == (Tarjeta(), Tarjeta("IBUPROFENO", "6", "6"))


def test_listas_sin_vacios_ni_duplicados_y_ninguna_excluyente() -> None:
    estado = _estado(
        "alergias=ALERGIA_LACTOSA&alergias=ALERGIA_LACTOSA&alergias=&sin_alergias=1"
        "&sin_condiciones=1&sintomas=FIEBRE&sintomas=DIARREA&sintomas=FIEBRE"
    )
    assert estado.alergias == ("ALERGIA_LACTOSA",)
    assert estado.sin_alergias is False  # una opción marcada gana a «Ninguna»
    assert estado.sin_condiciones is True
    assert estado.sintomas == ("FIEBRE", "DIARREA")


def test_la_url_conserva_todo_el_estado() -> None:
    consulta = (
        "medicamento_1=PARACETAMOL&dosis_1=2&frecuencia_1=8&medicamento_2=PANADOL&dosis_2=4"
        "&frecuencia_2=6&dias=3&alergias=ALERGIA_LACTOSA&sin_condiciones=1&sintomas=FIEBRE"
    )
    estado = _estado(consulta)

    url = estado.url(3)

    partes = urlsplit(url)
    assert partes.path == "/consulta/paso/3"
    assert Estado.desde(QueryParams(partes.query)) == estado
    assert ("volver", "resumen") in parse_qsl(urlsplit(estado.url(1, True)).query)


def test_campos_ocultos_excluyen_los_del_paso_que_se_edita() -> None:
    estado = _estado("medicamento_1=PARACETAMOL&dias=3&alergias=ALERGIA_LACTOSA&sintomas=FIEBRE")

    nombres_paso_1 = {n for n, _ in estado.campos(1)}
    nombres_paso_2 = {n for n, _ in estado.campos(2)}

    assert "medicamento_1" not in nombres_paso_1 and "dias" not in nombres_paso_1
    assert {"alergias", "sintomas"} <= nombres_paso_1
    assert "alergias" not in nombres_paso_2
    assert {"medicamento_1", "dias", "sintomas"} <= nombres_paso_2


def test_agregar_y_quitar_tarjetas_sin_javascript() -> None:
    estado = _estado("medicamento_1=PARACETAMOL&medicamento_2=PANADOL&medicamento_3=IBUPROFENO")

    assert len(estado.aplicar("agregar", maximo=4).tarjetas) == 4
    assert estado.aplicar("agregar", maximo=3) == estado  # una tarjeta por producto, como máximo
    quitada = estado.aplicar("quitar-2", maximo=4)
    assert [t.medicamento for t in quitada.tarjetas] == ["PARACETAMOL", "IBUPROFENO"]
    assert estado.aplicar("quitar-1", maximo=4) == estado  # la primera no se quita
    assert estado.aplicar("quitar-9", maximo=4) == estado
    assert estado.aplicar("otra", maximo=4) == estado


@pytest.mark.parametrize("paso", [1, 2, 3, 4])
def test_progreso_etiqueta_y_situaciones(paso: int) -> None:
    contexto = progreso(paso)

    assert contexto["etiqueta"] == f"Paso {paso} de 4 · {NOMBRES_PASOS[paso - 1]}"
    situaciones = [p["situacion"] for p in contexto["pasos"]]
    assert situaciones == (["completado"] * (paso - 1) + ["actual"] + ["pendiente"] * (4 - paso))


def test_nombres_de_los_pasos() -> None:
    assert NOMBRES_PASOS == ("Medicamentos", "Alergias y enfermedades", "Síntomas", "Resumen")


def test_navegacion_normal() -> None:
    estado = Estado()

    assert navegacion(1, estado) == {
        "accion": "/consulta/paso/2",
        "metodo": "get",
        "principal": "Siguiente",
        "atras": None,
    }
    assert navegacion(3, estado)["atras"] == 2
    assert navegacion(4, estado) == {
        "accion": "/consulta",
        "metodo": "post",
        "principal": "Enviar consulta",
        "atras": 3,
    }


@pytest.mark.parametrize("paso", [1, 2, 3])
def test_navegacion_desde_editar_vuelve_al_resumen(paso: int) -> None:
    estado = Estado(volver_resumen=True)

    nav = navegacion(paso, estado)

    assert nav["accion"] == "/consulta/paso/4"
    assert nav["principal"] == "Guardar y volver al resumen"
    assert nav["atras"] == 4
    assert contexto_paso(paso, estado)["volver_resumen"] is True


def test_en_el_resumen_no_se_arrastra_la_marca_de_edicion() -> None:
    assert contexto_paso(4, Estado(volver_resumen=True))["volver_resumen"] is False

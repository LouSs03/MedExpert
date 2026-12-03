"""Pasos 1 (medicamentos) y 2 (tu salud): opciones leídas del catálogo, errores y sin JavaScript."""

import html as html_lib
import json
import re

import pytest
from fastapi.testclient import TestClient

from api.main import create_app
from api.validacion import MENSAJES
from application.casos_uso.cargar_catalogo import CatalogoCargado
from domain.catalogo import Catalogo
from fakes.catalogo import CATALOGO, CATALOGO_FICTICIO

PASO_1 = {"medicamento_1": "PARACETAMOL", "dosis_1": "1", "frecuencia_1": "8", "dias": "3"}
PASO_2 = {"sin_alergias": "1", "sin_condiciones": "1", "sin_tratamientos": "1"}


def _get(paso: int, params: object = None, catalogo: Catalogo = CATALOGO) -> tuple[int, str]:
    app = create_app()
    app.state.catalogo = CatalogoCargado(catalogo, 33)
    respuesta = TestClient(app).get(f"/consulta/paso/{paso}", params=params)  # type: ignore[arg-type]
    return respuesta.status_code, respuesta.text


def _texto(html: str) -> str:
    return html_lib.unescape(" ".join(re.sub(r"<[^>]+>", " ", html).split()))


def _select(html: str, id_: str) -> str:
    encontrado = re.search(rf'<select[^>]*id="{id_}"[^>]*>.*?</select>', html, re.S)
    assert encontrado, id_
    return encontrado.group(0)


def _opciones(html: str, id_: str) -> list[tuple[str, str]]:
    return [
        (valor, html_lib.unescape(texto.strip()))
        for valor, texto in re.findall(
            r'<option value="([^"]*)"[^>]*>([^<]*)</option>', _select(html, id_)
        )
    ]


def _paso_actual(html: str) -> int:
    return int(re.search(r'data-paso="(\d)"', html).group(1))  # type: ignore[union-attr]


# ── Paso 1 ─────────────────────────────────────────────────────────────────────


def test_paso_1_inicial_con_etiquetas_visibles_y_dosis_deshabilitada() -> None:
    estado, html = _get(1)

    assert estado == 200
    texto = _texto(html)
    assert "Medicamento 1" in texto
    for etiqueta in ("Medicamento", "Dosis por toma", "Frecuencia"):
        assert re.search(rf'<label class="campo-etiqueta" for="\w+_1">{etiqueta}</label>', html)
    assert "Días de tratamiento (aplica a todos los medicamentos)" in texto
    for campo in ("dosis_1", "frecuencia_1"):
        select = _select(html, campo)
        assert " disabled" in select
        assert _opciones(html, campo)[0] == ("", "Elige primero el medicamento")
    assert " disabled" not in _select(html, "medicamento_1")
    # La primera tarjeta no se puede quitar.
    assert re.search(r'value="quitar-1"[^>]*data-quitar hidden', html)
    assert "+ Agregar otro medicamento" in texto
    assert "Atrás" not in texto


def test_paso_1_medicamentos_y_dias_salen_del_catalogo() -> None:
    _, html = _get(1, catalogo=CATALOGO_FICTICIO)

    assert _opciones(html, "medicamento_1") == [
        ("", "Elige un medicamento"),
        ("PRUEBAFENO", "Pruebafeno"),
    ]
    datos = json.loads(
        html_lib.unescape(re.search(r'id="datos-formulario">(.*?)</script>', html).group(1))  # type: ignore[union-attr]
    )
    assert datos["presentaciones"] == {"PRUEBAFENO": [["70", "250,5 mg (3 tabletas)"]]}
    assert datos["mensajes"] == MENSAJES


def test_dias_de_1_a_10_y_mas_de_10() -> None:
    _, html = _get(1)

    opciones = _opciones(html, "dias")
    assert opciones[1:] == [
        ("1", "1 día"),
        *((str(n), f"{n} días") for n in range(2, 11)),
        ("11", "Más de 10 días"),
    ]


def test_con_medicamento_elegido_la_dosis_tiene_sus_presentaciones() -> None:
    _, html = _get(1, {"medicamento_1": "PARACETAMOL"})

    assert " disabled" not in _select(html, "dosis_1")
    assert _opciones(html, "dosis_1") == [
        ("", "Elige la dosis"),
        ("1", "500 mg (1 tableta)"),
        ("2", "500 mg (2 tabletas)"),
        ("3", "1000 mg (1 tableta)"),
    ]


def test_siempre_se_ofrecen_las_cinco_frecuencias() -> None:
    """Ibuprofeno 800 mg tiene intervalo mínimo de 8 h y aun así se ofrece «cada 4 horas»."""
    _, html = _get(1, {"medicamento_1": "IBUPROFENO", "dosis_1": "8"})

    assert _opciones(html, "frecuencia_1")[1:] == [
        (str(h), f"Cada {h} horas") for h in (4, 6, 8, 12, 24)
    ]
    assert 'value="8" selected' in _select(html, "dosis_1")


def test_no_avanza_con_el_paso_1_incompleto_y_marca_cada_campo() -> None:
    estado, html = _get(
        2,
        {
            "medicamento_1": "PARACETAMOL",
            "dosis_1": "",
            "frecuencia_1": "",
            "medicamento_2": "",
            "dias": "",
        },
    )

    assert estado == 422
    assert _paso_actual(html) == 1
    for campo, clave in [
        ("dosis_1", "dosis"),
        ("frecuencia_1", "frecuencia"),
        ("medicamento_2", "medicamento"),
        ("dias", "dias"),
    ]:
        select = _select(html, campo)
        assert 'aria-invalid="true"' in select
        assert f'aria-describedby="{campo}-error"' in select
        error = re.search(
            rf'<p class="campo-error" id="{campo}-error" data-para="{campo}">(.*?)</p>', html
        )
        assert error and MENSAJES[clave] in _texto(error.group(1)), campo
    # Lo ya elegido se conserva.
    assert 'value="PARACETAMOL" selected' in _select(html, "medicamento_1")


def test_el_error_va_entre_la_etiqueta_y_el_campo() -> None:
    _, html = _get(2, {**PASO_1, "dias": ""})

    etiqueta = html.index('for="dias"')
    assert etiqueta < html.index('id="dias-error"') < html.index('id="dias"')


def test_el_mismo_producto_dos_veces_no_avanza() -> None:
    estado, html = _get(
        2, {**PASO_1, "medicamento_2": "PARACETAMOL", "dosis_2": "3", "frecuencia_2": "6"}
    )

    assert estado == 422
    assert "Ya elegiste Paracetamol en otra tarjeta" in _texto(html)
    assert 'aria-invalid="true"' in _select(html, "medicamento_2")


def test_paracetamol_y_panadol_juntos_avanzan() -> None:
    estado, html = _get(
        2, {**PASO_1, "medicamento_2": "PANADOL", "dosis_2": "4", "frecuencia_2": "6"}
    )

    assert estado == 200
    assert _paso_actual(html) == 2


@pytest.mark.parametrize("dias", ["10", "11"])
def test_los_dias_no_se_validan_contra_un_maximo(dias: str) -> None:
    assert _get(2, {**PASO_1, "dias": dias})[0] == 200


def test_agregar_sin_javascript_suma_una_tarjeta_quitable() -> None:
    estado, html = _get(1, {**PASO_1, "accion": "agregar"})

    assert estado == 200
    assert "Medicamento 2" in _texto(html)
    assert re.search(r'value="quitar-2"[^>]*data-quitar>', html)
    assert "Quitar el medicamento 2" in _texto(html)
    assert 'value="PARACETAMOL" selected' in _select(html, "medicamento_1")
    assert " disabled" in _select(html, "dosis_2")


def test_quitar_sin_javascript_renumera() -> None:
    _, html = _get(
        1,
        {
            **PASO_1,
            "medicamento_2": "PANADOL",
            "medicamento_3": "IBUPROFENO",
            "accion": "quitar-2",
        },
    )

    assert 'value="IBUPROFENO" selected' in _select(html, "medicamento_2")
    assert 'id="medicamento_3"' not in html


def test_no_se_ofrece_agregar_con_una_tarjeta_por_producto() -> None:
    cuatro = {
        f"medicamento_{n}": m
        for n, m in enumerate(("PARACETAMOL", "PANADOL", "IBUPROFENO", "CETIRIZINA"), 1)
    }

    _, html = _get(1, cuatro)

    assert re.search(r"data-agregar hidden", html)


# ── Paso 2 ─────────────────────────────────────────────────────────────────────


def test_paso_2_tres_grupos_leidos_de_la_base() -> None:
    estado, html = _get(2, PASO_1)

    assert estado == 200
    texto = _texto(html)
    assert "Paso 2 de 4 · Tu salud" in texto
    grupos = re.findall(r'<fieldset class="grupo[^"]*" id="([\w-]+)" data-grupo="(\w+)"', html)
    assert grupos == [
        ("grupo-alergias", "alergias"),
        ("grupo-condiciones", "condiciones"),
        ("grupo-tratamientos", "tratamientos"),
    ]
    assert "¿Tienes alguna alergia conocida?" in texto
    assert "¿Padeces alguna de estas condiciones?" in texto
    assert "¿Estás tomando alguno de estos tratamientos? (los que tomas de forma regular)" in texto

    def valores(campo: str) -> list[str]:
        return re.findall(rf'name="{campo}" value="(\w+)"', html)

    assert valores("alergias") == ["ALERGIA_ANALGESICOS", "ALERGIA_LACTOSA"]
    assert valores("condiciones") == [
        "TERCERA_EDAD",
        "EMBARAZO",
        "HIPERTENSION",
        "ENFERMEDAD_RENAL",
    ]
    assert valores("tratamientos") == ["LOSARTAN"]
    for campo, texto_ninguna in [
        ("sin_alergias", "Ninguna"),
        ("sin_condiciones", "Ninguna"),
        ("sin_tratamientos", "Ninguno"),
    ]:
        assert re.search(
            rf'<div class="casilla-ninguna">\s*<label class="casilla" for="{campo}">\s*'
            rf'<input type="checkbox" id="{campo}" name="{campo}" value="1" data-ninguna>\s*'
            rf"<span>{texto_ninguna}</span>",
            html,
        ), campo


def test_paso_2_un_grupo_sin_respuesta_no_avanza() -> None:
    estado, html = _get(3, {**PASO_1, "sin_alergias": "1", "condiciones": "EMBARAZO"})

    assert estado == 422
    assert _paso_actual(html) == 2
    assert re.search(
        r'id="grupo-tratamientos" data-grupo="tratamientos"'
        r' aria-describedby="grupo-tratamientos-error"',
        html,
    )
    assert re.search(
        r'<p class="campo-error" id="grupo-tratamientos-error"'
        r' data-para="grupo-tratamientos-LOSARTAN">',
        html,
    )
    assert MENSAJES["tratamientos"] in _texto(html)
    assert "grupo-alergias-error" not in html
    # Lo marcado se conserva.
    assert re.search(r'id="sin_alergias"[^>]*checked', html)
    assert re.search(r'value="EMBARAZO" checked', html)


def test_paso_2_completo_avanza() -> None:
    estado, html = _get(3, {**PASO_1, **PASO_2})

    assert estado == 200
    assert _paso_actual(html) == 3


def test_paso_2_sin_tratamientos_en_la_base_no_pregunta_por_ellos() -> None:
    params = {"medicamento_1": "PRUEBAFENO", "dosis_1": "70", "frecuencia_1": "4", "dias": "2"}

    _, html = _get(2, params, catalogo=CATALOGO_FICTICIO)

    assert "grupo-tratamientos" not in html
    assert (
        _get(3, {**params, "sin_alergias": "1", "sin_condiciones": "1"}, CATALOGO_FICTICIO)[0]
        == 200
    )


def test_editar_el_paso_2_con_errores_conserva_la_vuelta_al_resumen() -> None:
    estado, html = _get(4, {**PASO_1, "sin_alergias": "1", "volver": "resumen"})

    assert estado == 422
    assert _paso_actual(html) == 2
    assert ">Guardar y volver al resumen</button>" in html
    assert 'action="/consulta/paso/4"' in html

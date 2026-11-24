"""Paso 3 (síntomas), paso 4 (resumen) y envío con registro de la consulta."""

import html as html_lib
import re
from urllib.parse import parse_qsl, urlencode, urlsplit

import pytest
from fastapi.testclient import TestClient
from httpx import Response

from api.dependencias import get_registrar_consulta
from api.main import create_app
from api.validacion import MENSAJES
from application.casos_uso.cargar_catalogo import CatalogoCargado
from application.casos_uso.registrar_consulta import RegistrarConsulta
from fakes.catalogo import CATALOGO, RegistroConsultaEnMemoria

AVISO = "Prototipo académico: no reemplaza la consulta médica o farmacéutica."
PASO_1 = {"medicamento_1": "PARACETAMOL", "dosis_1": "2", "frecuencia_1": "8", "dias": "11"}
PASO_2 = {"sin_alergias": "1", "sin_condiciones": "1", "sin_tratamientos": "1"}
COMPLETO = {**PASO_1, **PASO_2}
CONSULTA = [
    *PASO_1.items(),
    ("medicamento_2", "PANADOL"),
    ("dosis_2", "4"),
    ("frecuencia_2", "6"),
    ("alergias", "ALERGIA_LACTOSA"),
    ("condiciones", "EMBARAZO"),
    ("condiciones", "ENFERMEDAD_RENAL"),
    ("sin_tratamientos", "1"),
    ("sintomas", "FIEBRE"),
    ("sintomas", "DOLOR_CABEZA"),
]


def _cliente(registro: RegistroConsultaEnMemoria | None = None) -> TestClient:
    app = create_app()
    app.state.catalogo = CatalogoCargado(CATALOGO, 33)
    repositorio = registro or RegistroConsultaEnMemoria()
    app.dependency_overrides[get_registrar_consulta] = lambda: RegistrarConsulta(repositorio)
    return TestClient(app)


def _enviar(cliente: TestClient, pares: list[tuple[str, str]]) -> Response:
    """POST de formulario con campos repetidos (como lo envía el navegador)."""
    return cliente.post(
        "/consulta",
        content=urlencode(pares),
        headers={"Content-Type": "application/x-www-form-urlencoded"},
    )


def _texto(html: str) -> str:
    return html_lib.unescape(" ".join(re.sub(r"<[^>]+>", " ", html).split()))


def _bloque(html: str, id_: str) -> str:
    encontrado = re.search(rf'<section class="resumen-bloque" id="{id_}".*?</section>', html, re.S)
    assert encontrado, id_
    return _texto(encontrado.group(0))


# ── Paso 3 ─────────────────────────────────────────────────────────────────────


def test_paso_3_la_leyenda_es_el_encabezado_y_todas_las_opciones_se_ven() -> None:
    respuesta = _cliente().get("/consulta/paso/3", params=COMPLETO)

    assert respuesta.status_code == 200
    html = respuesta.text
    assert re.search(
        r'<legend class="paso-leyenda">\s*<h1 id="titulo-paso" class="paso-titulo" tabindex="-1">'
        r"¿Qué síntomas presentas\?</h1>",
        html,
    )
    assert re.findall(r'name="sintomas" value="(\w+)"', html) == [
        s.codigo for s in CATALOGO.sintomas
    ]
    assert 'aria-describedby="sintomas-ayuda"' in html
    assert "data-ninguna" not in html  # los síntomas son opcionales: no hay «Ninguno»
    assert '<div class="casillas">' in html


def test_paso_3_sin_sintomas_avanza_al_resumen() -> None:
    respuesta = _cliente().get("/consulta/paso/4", params=COMPLETO)

    assert respuesta.status_code == 200
    assert 'data-paso="4"' in respuesta.text


def test_paso_3_rechaza_sintomas_fuera_del_catalogo() -> None:
    respuesta = _cliente().get("/consulta/paso/4", params={**COMPLETO, "sintomas": "INVENTADO"})

    assert respuesta.status_code == 422
    assert 'data-paso="3"' in respuesta.text
    assert MENSAJES["opcion_desconocida"] in _texto(respuesta.text)


# ── Paso 4 ─────────────────────────────────────────────────────────────────────


def test_resumen_reconstruido_con_el_estado_real() -> None:
    html = _cliente().get("/consulta/paso/4", params=CONSULTA).text

    medicamentos = re.findall(r'<li class="resumen-medicamento">(.*?)</li>', html, re.S)
    assert [_texto(m) for m in medicamentos] == [
        "Paracetamol Dosis por toma 500 mg (2 tabletas) Frecuencia Cada 8 horas "
        "Días de tratamiento Más de 10 días",
        "Panadol Dosis por toma 500 mg (1 tableta) Frecuencia Cada 6 horas "
        "Días de tratamiento Más de 10 días",
    ]
    assert '<ol class="resumen-medicamentos">' in html
    assert _bloque(html, "resumen-alergias") == "Alergias Editar las alergias Alergia a la lactosa"
    assert _bloque(html, "resumen-condiciones") == (
        "Condiciones Editar las condiciones Embarazo Enfermedad renal"
    )
    assert _bloque(html, "resumen-tratamientos") == "Tratamientos Editar los tratamientos Ninguno"
    assert (
        _bloque(html, "resumen-sintomas") == "Síntomas Editar los síntomas Fiebre Dolor de cabeza"
    )


@pytest.mark.parametrize(
    "oculto, paso",
    [
        ("los medicamentos", 1),
        ("las alergias", 2),
        ("las condiciones", 2),
        ("los tratamientos", 2),
        ("los síntomas", 3),
    ],
)
def test_cada_bloque_tiene_editar_hacia_su_paso_y_vuelta_al_resumen(oculto: str, paso: int) -> None:
    html = _cliente().get("/consulta/paso/4", params=CONSULTA).text

    enlace = re.search(
        rf'<a class="resumen-editar" href="([^"]+)">Editar'
        rf'<span class="visualmente-oculto"> {oculto}</span></a>',
        html,
    )
    assert enlace, oculto
    url = urlsplit(html_lib.unescape(enlace.group(1)))
    assert url.path == f"/consulta/paso/{paso}"
    parametros = parse_qsl(url.query)
    assert ("volver", "resumen") in parametros
    assert set(CONSULTA) <= set(parametros)


def test_desde_editar_guardar_vuelve_directo_al_resumen() -> None:
    cliente = _cliente()

    paso_3 = cliente.get("/consulta/paso/3", params=[*CONSULTA, ("volver", "resumen")]).text
    assert 'action="/consulta/paso/4"' in paso_3
    # Se guarda un cambio: el resumen lo muestra sin pasar por ningún paso intermedio.
    cambiado = [(k, v) for k, v in CONSULTA if k != "sintomas"] + [("sintomas", "DIARREA")]
    resumen = cliente.get("/consulta/paso/4", params=[*cambiado, ("volver", "resumen")]).text
    assert _bloque(resumen, "resumen-sintomas") == "Síntomas Editar los síntomas Diarrea"


def test_resumen_envia_todo_por_post_con_campos_ocultos() -> None:
    html = _cliente().get("/consulta/paso/4", params=CONSULTA).text

    assert re.search(r'<form[^>]*method="post"[^>]*action="/consulta"', html)
    for nombre, valor in CONSULTA:
        assert f'<input type="hidden" name="{nombre}" value="{valor}">' in html


# ── Envío y registro ───────────────────────────────────────────────────────────


def test_enviar_registra_la_consulta_y_muestra_la_pagina_provisional() -> None:
    registro = RegistroConsultaEnMemoria()

    respuesta = _enviar(_cliente(registro), CONSULTA)

    assert respuesta.status_code == 200
    assert respuesta.headers["X-Consulta-Persistida"] == "true"
    texto = _texto(respuesta.text)
    assert AVISO in texto
    assert "Consulta enviada" in texto
    assert "en construcción" in texto
    assert 'data-consulta-persistida="true"' in respuesta.text
    ((_, datos),) = registro.registradas
    assert [
        (t.medicamento.codigo, t.presentacion.id, t.unidades, t.frecuencia_horas)
        for t in datos.medicamentos
    ] == [("PARACETAMOL", 2, 2, 8), ("PANADOL", 4, 1, 6)]
    assert datos.dias_tratamiento == 11
    assert [c.codigo for c in datos.condiciones] == [
        "ALERGIA_LACTOSA",
        "EMBARAZO",
        "ENFERMEDAD_RENAL",
    ]
    assert datos.tratamientos == ()
    assert [s.codigo for s in datos.sintomas] == ["FIEBRE", "DOLOR_CABEZA"]


def test_un_fallo_tecnico_solo_cambia_la_marca_interna() -> None:
    bien = _enviar(_cliente(), CONSULTA)
    mal = _enviar(_cliente(RegistroConsultaEnMemoria(fallar=True)), CONSULTA)

    assert mal.status_code == 200
    assert mal.headers["X-Consulta-Persistida"] == "false"
    assert bien.text.replace('data-consulta-persistida="true"', "") == mal.text.replace(
        'data-consulta-persistida="false"', ""
    )


@pytest.mark.parametrize(
    "quitar, paso",
    [("dias", 1), ("sin_tratamientos", 2)],
)
def test_enviar_incompleto_no_registra_y_muestra_el_paso(quitar: str, paso: int) -> None:
    registro = RegistroConsultaEnMemoria()
    datos = [(k, v) for k, v in CONSULTA if k != quitar]

    respuesta = _enviar(_cliente(registro), datos)

    assert respuesta.status_code == 422
    assert f'data-paso="{paso}"' in respuesta.text
    assert "X-Consulta-Persistida" not in respuesta.headers
    assert registro.registradas == []


def test_la_pagina_provisional_tiene_cabecera_y_vuelta_al_inicio() -> None:
    html = _enviar(_cliente(), CONSULTA).text

    assert re.search(r'<p id="aviso"[^>]*>', html)
    assert '<a href="/">Inicio</a>' in html
    assert 'href="/consulta/paso/1">Hacer otra consulta</a>' in html

"""Rutas HTML del formulario de cuatro pasos: armazón, indicador de progreso y portada."""

import re

import pytest
from fastapi.testclient import TestClient

from api.dependencias import MotorCargado
from api.main import create_app
from application.casos_uso.cargar_catalogo import CatalogoCargado
from domain.catalogo import Catalogo
from fakes.catalogo import CATALOGO, CATALOGO_FICTICIO
from fakes.conocimiento import CONOCIMIENTO
from infrastructure.inference.motor_clips import FabricaEntornoMotor, MotorClips

AVISO = "Prototipo académico: no reemplaza la consulta médica o farmacéutica."
NOMBRES = ("Medicamentos", "Tu salud", "Síntomas", "Resumen")
PASO_1 = {"medicamento_1": "PARACETAMOL", "dosis_1": "1", "frecuencia_1": "8", "dias": "3"}
PASO_2 = {"sin_alergias": "1", "sin_condiciones": "1", "sin_tratamientos": "1"}
COMPLETO = {**PASO_1, **PASO_2}
"""Pasos 1 y 2 completos: sin ellos no se puede mostrar un paso posterior."""


def _cliente(
    catalogo: Catalogo | None = CATALOGO, reglas: int = 33, motor: bool = True
) -> TestClient:
    app = create_app()
    app.state.catalogo = CatalogoCargado(catalogo, reglas) if catalogo else None
    app.state.motor_cargado = (
        MotorCargado(CONOCIMIENTO, MotorClips(FabricaEntornoMotor(CONOCIMIENTO))) if motor else None
    )
    return TestClient(app)


def _texto(html: str) -> str:
    return " ".join(re.sub(r"<[^>]+>", " ", html).split())


def _progreso(html: str) -> list[tuple[str, bool]]:
    """(situación, lleva aria-current) de cada paso del indicador, en orden."""
    return [
        (situacion, actual == ' aria-current="step"')
        for situacion, actual in re.findall(
            r'<li class="progreso-paso progreso-(\w+)"( aria-current="step")?>', html
        )
    ]


@pytest.mark.parametrize("paso", [1, 2, 3, 4])
def test_cada_paso_tiene_cabecera_y_progreso(paso: int) -> None:
    respuesta = _cliente().get(f"/consulta/paso/{paso}", params=COMPLETO)

    assert respuesta.status_code == 200
    html = respuesta.text
    assert 'id="aviso"' not in html
    assert AVISO not in _texto(html)
    assert '<a href="/">Inicio</a>' in html
    assert f"Paso {paso} de 4 · {NOMBRES[paso - 1]}" in _texto(html)
    assert _progreso(html) == (
        [("completado", False)] * (paso - 1)
        + [("actual", True)]
        + [("pendiente", False)] * (4 - paso)
    )
    assert html.count('aria-current="step"') == 1
    assert re.search(r'<h1 id="titulo-paso"[^>]*tabindex="-1"', html)


def test_paso_completado_lleva_check_y_los_demas_su_numero() -> None:
    html = _cliente().get("/consulta/paso/3", params=COMPLETO).text
    circulos = re.findall(
        r'<span class="progreso-circulo" aria-hidden="true">(.*?)</span>', html, re.S
    )

    assert len(circulos) == 4
    assert all("<svg" in c for c in circulos[:2])
    assert [c.strip() for c in circulos[2:]] == ["3", "4"]


def test_paso_1_solo_tiene_siguiente() -> None:
    html = _cliente().get("/consulta/paso/1").text

    assert 'action="/consulta/paso/2"' in html
    assert ">Siguiente</button>" in html
    assert "Atrás" not in html


@pytest.mark.parametrize("paso", [2, 3])
def test_pasos_intermedios_tienen_atras_y_siguiente(paso: int) -> None:
    html = _cliente().get(f"/consulta/paso/{paso}", params=COMPLETO).text

    assert f'action="/consulta/paso/{paso + 1}"' in html
    assert ">Siguiente</button>" in html
    assert f'formaction="/consulta/paso/{paso - 1}"' in html
    # El principal va primero en el DOM para que Intro avance y no retroceda.
    assert html.index("data-principal") < html.index("data-atras")


def test_resumen_envia_la_consulta_por_post() -> None:
    html = _cliente().get("/consulta/paso/4", params=COMPLETO).text

    assert re.search(r'<form[^>]*method="post"[^>]*action="/consulta"', html)
    assert ">Enviar consulta</button>" in html
    assert 'formaction="/consulta/paso/3"' in html


@pytest.mark.parametrize("paso", [1, 2, 3])
def test_desde_editar_el_principal_guarda_y_vuelve_al_resumen(paso: int) -> None:
    html = _cliente().get(f"/consulta/paso/{paso}", params={**COMPLETO, "volver": "resumen"}).text

    assert 'action="/consulta/paso/4"' in html
    assert ">Guardar y volver al resumen</button>" in html
    assert '<input type="hidden" name="volver" value="resumen">' in html


def test_el_estado_de_otros_pasos_viaja_en_campos_ocultos() -> None:
    html = (
        _cliente()
        .get(
            "/consulta/paso/2",
            params={**PASO_1, "sintomas": "FIEBRE"},
        )
        .text
    )

    for nombre, valor in [
        ("medicamento_1", "PARACETAMOL"),
        ("dosis_1", "1"),
        ("frecuencia_1", "8"),
        ("dias", "3"),
        ("sintomas", "FIEBRE"),
    ]:
        assert f'<input type="hidden" name="{nombre}" value="{valor}">' in html


@pytest.mark.parametrize("paso", ["0", "5", "x"])
def test_paso_inexistente(paso: str) -> None:
    assert _cliente().get(f"/consulta/paso/{paso}").status_code == 422


def test_portada_hero_y_como_funciona() -> None:
    html = _cliente().get("/").text
    texto = _texto(html)

    # Hero: titular, llamada a la acción y los chips flotantes.
    assert "Piensa antes de automedicarte" in texto
    assert re.search(r'href="/consulta/paso/1"[^>]*>\s*Iniciar consulta', html)
    assert "Orientación en segundos" in texto
    assert "No diagnostica" in texto
    # «Cómo funciona» se mantiene con sus cuatro pasos.
    assert re.findall(r'paso-numero">(\d)', html) == ["1", "2", "3", "4"]


def test_portada_sin_los_apartados_retirados() -> None:
    html = _cliente(CATALOGO_FICTICIO, reglas=7).get("/").text
    texto = _texto(html)

    for ausente in (
        "7 reglas revisadas",  # el bullet de verificación con la cifra de reglas
        "Base de reglas",
        "Acerca del proyecto",
        "Reglas validadas",
        "Sin datos personales",
        "No reemplaza al médico",
    ):
        assert ausente not in texto, ausente
    assert 'id="aviso"' not in html
    assert AVISO not in texto


def test_salud_con_catalogo_y_motor() -> None:
    respuesta = _cliente().get("/salud")

    assert respuesta.status_code == 200
    assert respuesta.json() == {
        "catalogo": "disponible",
        "medicamentos": 4,
        "reglas_aprobadas": 33,
        "motor": "disponible",
        "reglas_en_el_motor": len(CONOCIMIENTO.reglas),
    }


def test_salud_503_sin_motor() -> None:
    respuesta = _cliente(motor=False).get("/salud")

    assert respuesta.status_code == 503
    assert respuesta.json() == {"catalogo": "disponible", "motor": "no_disponible"}


@pytest.mark.parametrize("ruta", ["/", "/consulta/paso/1", "/consulta/paso/4"])
def test_503_html_sin_catalogo(ruta: str) -> None:
    respuesta = _cliente(None).get(ruta)

    assert respuesta.status_code == 503
    assert AVISO not in _texto(respuesta.text)
    assert "no está disponible" in _texto(respuesta.text)


def test_salud_503_sin_catalogo() -> None:
    respuesta = _cliente(None).get("/salud")

    assert respuesta.status_code == 503
    assert respuesta.json() == {"catalogo": "no_disponible", "motor": "disponible"}

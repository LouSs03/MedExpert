"""API JSON del motor anterior (contracts/http.md) con dependencias sustituidas.

Con el esquema v2 la app ya no carga esa base de reglas al arrancar, así que en producción la API
responde 503 hasta que exista el motor de cinco niveles. Estas pruebas inyectan la base de
ejemplo para seguir verificando el contrato.
"""

import pytest
from fastapi.testclient import TestClient

from api.dependencias import get_evaluar_consulta
from api.main import create_app
from application.casos_uso.evaluar_consulta import EvaluarConsulta
from domain.base_conocimiento import BaseConocimiento
from domain.mensajes_sistema import TEXTO_COMBINACION_NO_CUBIERTA, ConfiguracionSalvaguarda
from domain.regla import Regla
from domain.resolucion_nivel import ResolucionPorSeveridad
from fakes.motor import FakeMotorInferencia
from fakes.reglas_ejemplo import R01, R18, REGLAS_EJEMPLO, VOCABULARIO
from fakes.repositorios import ConsultaRepositoryEnMemoria

AVISO = "Prototipo académico: no reemplaza la consulta médica o farmacéutica."
FORMULARIO = {"medicamento": "IBUPROFENO", "sintomas": ["DOLOR_CABEZA", "FIEBRE"]}


def _cliente(
    disparadas: list[Regla] | None = None,
    pendiente: bool = True,
    disponible: bool = True,
    fallar: bool = False,
) -> TestClient:
    app = create_app()
    app.state.base = BaseConocimiento(VOCABULARIO, REGLAS_EJEMPLO) if disponible else None
    app.dependency_overrides[get_evaluar_consulta] = lambda: EvaluarConsulta(
        vocabulario=VOCABULARIO,
        motor=FakeMotorInferencia(disparadas or []),
        estrategia=ResolucionPorSeveridad(),
        consultas=ConsultaRepositoryEnMemoria(fallar=fallar),
        salvaguarda=ConfiguracionSalvaguarda(pendiente_aprobacion=pendiente),
    )
    return TestClient(app)


def test_api_json_resultado_dto() -> None:
    respuesta = _cliente([R18]).post("/api/v1/consultas", json={**FORMULARIO, "condiciones": []})

    assert respuesta.status_code == 200
    assert respuesta.json() == {
        "nivel": "ADVERTIR",
        "nivel_etiqueta": "Advertir",
        "sin_regla": False,
        "reglas_aplicadas": [
            {
                "codigo": "R18",
                "version": 1,
                "nivel": "ORIENTAR",
                "especificidad": 1,
                "mensajes": ["Mensaje de ejemplo R18."],
            }
        ],
        "salvaguarda_activada": True,
        "sintomas_no_cubiertos": [{"codigo": "FIEBRE", "nombre": "Fiebre"}],
        "mensajes_sistema": [
            {
                "tipo": "SINTOMA_NO_CUBIERTO",
                "texto": (
                    "«Fiebre» no tiene orientación específica con Ibuprofeno en la base de "
                    "conocimiento validada. Consulte a un médico o farmacéutico."
                ),
                "pendiente_aprobacion": True,
                "sintoma": "FIEBRE",
            }
        ],
        "persistida": True,
        "aviso": AVISO,
    }


def test_api_elimina_duplicados_y_condiciones_por_defecto() -> None:
    respuesta = _cliente([R01]).post(
        "/api/v1/consultas", json={"medicamento": "PARACETAMOL", "sintomas": ["DOLOR_CABEZA"] * 3}
    )

    assert respuesta.status_code == 200
    assert respuesta.json()["salvaguarda_activada"] is False


def test_api_422_con_valores_rechazados() -> None:
    respuesta = _cliente().post(
        "/api/v1/consultas", json={"medicamento": "PARACETAMOL", "sintomas": ["SINTOMA_X"]}
    )

    assert respuesta.status_code == 422
    cuerpo = respuesta.json()
    assert cuerpo["valores_rechazados"] == ["SINTOMA_X"]
    assert cuerpo["detalle"]


@pytest.mark.parametrize(
    "cuerpo", [{"medicamento": "PARACETAMOL", "sintomas": []}, {"sintomas": ["FIEBRE"]}]
)
def test_api_422_de_validacion_usa_el_formato_del_contrato(cuerpo: dict[str, object]) -> None:
    respuesta = _cliente().post("/api/v1/consultas", json=cuerpo)

    assert respuesta.status_code == 422
    assert set(respuesta.json()) == {"detalle", "valores_rechazados"}
    assert respuesta.json()["valores_rechazados"] == []
    assert "X-Consulta-Persistida" not in respuesta.headers


def test_503_json_cuando_no_hay_base_de_reglas() -> None:
    respuesta = _cliente(disponible=False).post(
        "/api/v1/consultas", json={"medicamento": "PARACETAMOL", "sintomas": ["FIEBRE"]}
    )

    assert respuesta.status_code == 503
    assert set(respuesta.json()) == {"detalle"}


def test_sin_regla_deriva_sin_reglas_aplicadas() -> None:
    respuesta = _cliente([]).post(
        "/api/v1/consultas", json={"medicamento": "IBUPROFENO", "sintomas": ["FIEBRE"]}
    )

    cuerpo = respuesta.json()
    assert cuerpo["nivel"] == "DERIVAR"
    assert cuerpo["nivel_etiqueta"] == "Derivar al médico"
    assert cuerpo["sin_regla"] is True
    assert cuerpo["reglas_aplicadas"] == []
    assert cuerpo["salvaguarda_activada"] is False
    assert cuerpo["sintomas_no_cubiertos"] == []
    assert cuerpo["mensajes_sistema"] == [
        {
            "tipo": "COMBINACION_NO_CUBIERTA",
            "texto": TEXTO_COMBINACION_NO_CUBIERTA,
            "pendiente_aprobacion": False,
            "sintoma": None,
        }
    ]


@pytest.mark.parametrize("fallar, valor", [(False, "true"), (True, "false")])
def test_cabecera_de_persistencia(fallar: bool, valor: str) -> None:
    api = _cliente([R18], fallar=fallar).post("/api/v1/consultas", json=FORMULARIO)

    assert api.status_code == 200
    assert api.headers["X-Consulta-Persistida"] == valor
    assert api.json()["persistida"] is (not fallar)


def test_json_solo_difiere_en_persistida() -> None:
    persistida = _cliente([R18]).post("/api/v1/consultas", json=FORMULARIO).json()
    no_persistida = _cliente([R18], fallar=True).post("/api/v1/consultas", json=FORMULARIO).json()

    assert persistida.pop("persistida") is True
    assert no_persistida.pop("persistida") is False
    assert persistida == no_persistida

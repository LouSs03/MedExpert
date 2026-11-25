"""Caso de uso que evalúa la consulta con el motor y la registra."""

import logging

import pytest

from application.casos_uso.atender_consulta import AtenderConsulta
from domain.evaluacion import Abstraccion, EvaluacionMotor, Hallazgo, Resolucion
from domain.mensajes_sistema import TEXTO_COMBINACION_NO_CUBIERTA, ConfiguracionSalvaguarda
from domain.nivel import Nivel
from fakes.catalogo import RegistroConsultaEnMemoria
from fakes.conocimiento import consulta
from fakes.motor import MotorEnMemoria

DATOS = consulta(("PARACETAMOL", 1, 8), sintomas=("FIEBRE",))
ABSTRACCION = Abstraccion(tomas=(), principios_activos=(), dias=3)
CON_REGLAS = EvaluacionMotor(
    abstraccion=ABSTRACCION,
    hallazgos=(
        Hallazgo(19, "N3-01", 3, Nivel.DERIVAR, 1, ("Texto de prueba.",), "PARACETAMOL"),
        Hallazgo(25, "N4-01", 4, Nivel.ORIENTAR, 1, ("Otro texto de prueba.",)),
    ),
    resolucion=Resolucion(Nivel.DERIVAR, False, (19, 25)),
)
SIN_REGLAS = EvaluacionMotor(abstraccion=ABSTRACCION)


def test_evalua_y_registra_con_el_nivel_y_las_reglas_en_orden() -> None:
    motor, registro = MotorEnMemoria(CON_REGLAS), RegistroConsultaEnMemoria()

    resultado = AtenderConsulta(motor, registro).ejecutar(DATOS)

    assert motor.llamadas == [DATOS]
    assert resultado.evaluacion == CON_REGLAS
    assert resultado.mensajes_sistema == ()
    ((consulta_id, datos, resolucion),) = registro.registradas
    assert (resultado.consulta_id, datos) == (consulta_id, DATOS)
    assert (resolucion.nivel, resolucion.reglas_en_orden) == (Nivel.DERIVAR, (19, 25))


def test_sin_ninguna_regla_deriva_con_el_mensaje_del_sistema() -> None:
    registro = RegistroConsultaEnMemoria()

    resultado = AtenderConsulta(MotorEnMemoria(SIN_REGLAS), registro).ejecutar(DATOS)

    assert resultado.evaluacion.resolucion.nivel is Nivel.DERIVAR
    assert resultado.evaluacion.resolucion.sin_regla
    assert [m.texto for m in resultado.mensajes_sistema] == [TEXTO_COMBINACION_NO_CUBIERTA]
    assert registro.registradas[0][2].sin_regla


def test_un_fallo_del_registro_no_cambia_el_resultado(caplog: pytest.LogCaptureFixture) -> None:
    bien = AtenderConsulta(MotorEnMemoria(CON_REGLAS), RegistroConsultaEnMemoria()).ejecutar(DATOS)
    with caplog.at_level(logging.ERROR):
        mal = AtenderConsulta(
            MotorEnMemoria(CON_REGLAS), RegistroConsultaEnMemoria(fallar=True)
        ).ejecutar(DATOS)

    assert not mal.registrada and bien.registrada
    assert (mal.evaluacion, mal.mensajes_sistema) == (bien.evaluacion, bien.mensajes_sistema)
    assert "RuntimeError" in caplog.text
    assert "secreto" not in caplog.text


def _con_salvaguarda(*sintomas: str) -> EvaluacionMotor:
    return EvaluacionMotor(
        abstraccion=ABSTRACCION,
        hallazgos=CON_REGLAS.hallazgos,
        resolucion=Resolucion(Nivel.DERIVAR, False, (19, 25), sintomas_no_cubiertos=sintomas),
    )


@pytest.mark.parametrize("pendiente", [True, False])
def test_un_mensaje_fr020_por_sintoma_no_cubierto(pendiente: bool) -> None:
    datos = consulta(("PARACETAMOL", 1, 8), ("IBUPROFENO", 6, 8), sintomas=("CALAMBRES", "DIARREA"))

    resultado = AtenderConsulta(
        MotorEnMemoria(_con_salvaguarda("CALAMBRES", "DIARREA")),
        RegistroConsultaEnMemoria(),
        ConfiguracionSalvaguarda(pendiente_aprobacion=pendiente),
    ).ejecutar(datos)

    assert [(m.sintoma, m.texto, m.pendiente_aprobacion) for m in resultado.mensajes_sistema] == [
        (
            codigo,
            f"«{nombre}» no tiene orientación específica con Paracetamol e Ibuprofeno en la base "
            "de conocimiento validada. Consulte a un médico o farmacéutico.",
            pendiente,
        )
        for codigo, nombre in (("CALAMBRES", "Calambres"), ("DIARREA", "Diarrea"))
    ]


def test_sin_reglas_primero_la_combinacion_y_despues_la_salvaguarda() -> None:
    sin_reglas = EvaluacionMotor(
        abstraccion=ABSTRACCION,
        resolucion=Resolucion(Nivel.DERIVAR, True, (), sintomas_no_cubiertos=("CALAMBRES",)),
    )
    datos = consulta(("PARACETAMOL", 1, 24), sintomas=("DOLOR_CABEZA", "CALAMBRES"))

    resultado = AtenderConsulta(MotorEnMemoria(sin_reglas), RegistroConsultaEnMemoria()).ejecutar(
        datos
    )

    assert [m.tipo.value for m in resultado.mensajes_sistema] == [
        "COMBINACION_NO_CUBIERTA",
        "SINTOMA_NO_CUBIERTO",
    ]
    assert resultado.mensajes_sistema[0].texto == TEXTO_COMBINACION_NO_CUBIERTA
    assert resultado.mensajes_sistema[1].texto.startswith(
        "«Calambres» no tiene orientación específica con Paracetamol"
    )

"""Mensajes del sistema (FR-011 y FR-020) con sus textos literales."""

import pytest

from domain.mensajes_sistema import (
    ConfiguracionSalvaguarda,
    TipoMensajeSistema,
    enumerar,
    mensaje_combinacion_no_cubierta,
    mensaje_medicamento_no_verificado,
    mensaje_sintoma_no_cubierto,
)


def test_combinacion_no_cubierta_texto_literal_y_sin_pendiente() -> None:
    mensaje = mensaje_combinacion_no_cubierta()

    assert mensaje.tipo is TipoMensajeSistema.COMBINACION_NO_CUBIERTA
    assert mensaje.texto == (
        "Esta combinación de medicamento, síntomas y condiciones no está cubierta por la base "
        "de conocimiento validada. Consulte con un médico."
    )
    assert mensaje.pendiente_aprobacion is False
    assert mensaje.sintoma is None


def test_sintoma_no_cubierto_texto_literal_fr020() -> None:
    mensaje = mensaje_sintoma_no_cubierto(
        "CALAMBRES", "Calambres", ["Paracetamol"], ConfiguracionSalvaguarda()
    )

    assert mensaje.tipo is TipoMensajeSistema.SINTOMA_NO_CUBIERTO
    assert mensaje.texto == (
        "«Calambres» no tiene orientación específica con Paracetamol en la base de conocimiento "
        "validada. Consulte a un médico o farmacéutico."
    )
    assert mensaje.sintoma == "CALAMBRES"


def test_sintoma_no_cubierto_con_varios_medicamentos() -> None:
    mensaje = mensaje_sintoma_no_cubierto(
        "CALAMBRES",
        "Calambres",
        ["Paracetamol", "Panadol", "Ibuprofeno"],
        ConfiguracionSalvaguarda(),
    )

    assert mensaje.texto.startswith(
        "«Calambres» no tiene orientación específica con Paracetamol, Panadol e Ibuprofeno en "
    )


def test_medicamento_no_verificado_texto_literal() -> None:
    mensaje = mensaje_medicamento_no_verificado(
        "SIN_LIMITE", "Producto sin límite", ConfiguracionSalvaguarda()
    )

    assert mensaje.tipo is TipoMensajeSistema.MEDICAMENTO_NO_VERIFICADO
    assert mensaje.texto == (
        "De Producto sin límite no se conocen todavía sus límites de dosis en la base de "
        "conocimiento validada. Consulte a un médico o farmacéutico."
    )
    assert mensaje.medicamento == "SIN_LIMITE"
    assert mensaje.sintoma is None


@pytest.mark.parametrize("pendiente", [True, False])
def test_salvaguarda_pendiente_de_aprobacion_configurable(pendiente: bool) -> None:
    mensaje = mensaje_sintoma_no_cubierto(
        "DIARREA", "Diarrea", ["Cetirizina"], ConfiguracionSalvaguarda(pendiente)
    )
    verificacion = mensaje_medicamento_no_verificado(
        "SIN_LIMITE", "Producto sin límite", ConfiguracionSalvaguarda(pendiente)
    )

    assert mensaje.pendiente_aprobacion is pendiente
    assert verificacion.pendiente_aprobacion is pendiente


@pytest.mark.parametrize(
    "nombres, esperado",
    [
        ([], ""),
        (["Paracetamol"], "Paracetamol"),
        (["Paracetamol", "Panadol"], "Paracetamol y Panadol"),
        (["Paracetamol", "Ibuprofeno"], "Paracetamol e Ibuprofeno"),
        (["Paracetamol", "Panadol", "Cetirizina"], "Paracetamol, Panadol y Cetirizina"),
    ],
)
def test_enumerar_en_espanol(nombres: list[str], esperado: str) -> None:
    assert enumerar(nombres) == esperado

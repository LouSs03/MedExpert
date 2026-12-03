"""Flujo completo en navegador: los cuatro pasos, el resumen, el resultado y el registro (e2e).

Contra la base de pruebas (FR-021). Las consultas que crean estas pruebas se borran al terminar.
"""

import re
import time
from collections.abc import Iterator
from typing import Any

import pytest
from playwright.sync_api import Browser, Page, expect
from sqlalchemy import Engine, text

pytestmark = pytest.mark.e2e

AVISO = "Prototipo académico: no reemplaza la consulta médica o farmacéutica."


@pytest.fixture
def inicio(engine_pruebas: Engine) -> Iterator[Any]:
    """Hora del servidor al empezar; al terminar, borra las consultas creadas desde entonces."""
    with engine_pruebas.begin() as conexion:
        ahora = conexion.execute(text("select now()")).scalar_one()
    yield ahora
    with engine_pruebas.begin() as conexion:
        conexion.execute(text("delete from consulta where creado_en >= :t"), {"t": ahora})


def _filas(engine: Engine, sql: str, **parametros: Any) -> list[tuple[Any, ...]]:
    with engine.connect() as conexion:
        return [tuple(f) for f in conexion.execute(text(sql), parametros).all()]


def _sin_aviso(page: Page) -> None:
    """El enunciado de prototipo académico no aparece en ninguna vista."""
    expect(page.locator("#aviso")).to_have_count(0)
    expect(page.locator("body")).not_to_contain_text(AVISO)


def _siguiente(page: Page, paso: int) -> None:
    page.click("[data-principal]")
    page.wait_for_url(re.compile(rf"/consulta/paso/{paso}"))
    _sin_aviso(page)
    expect(page.locator("#titulo-paso")).to_be_focused()


def _paso_1(page: Page, servidor: str) -> None:
    """Paracetamol 2 tabletas de 500 mg cada 8 h y Panadol 1 de 500 mg cada 6 h, más de 10 días."""
    page.goto(f"{servidor}/consulta/paso/1")
    _sin_aviso(page)
    expect(page.locator("#titulo-paso")).to_be_focused()
    page.select_option("#medicamento_1", "PARACETAMOL")
    page.select_option("#dosis_1", label="500 mg (2 tabletas)")
    page.select_option("#frecuencia_1", label="Cada 8 horas")
    page.click("[data-agregar]")
    page.select_option("#medicamento_2", "PANADOL")
    page.select_option("#dosis_2", label="500 mg (1 tableta)")
    page.select_option("#frecuencia_2", label="Cada 6 horas")
    page.select_option("#dias", label="Más de 10 días")


def _paso_2(page: Page) -> None:
    page.check("#grupo-alergias-ALERGIA_LACTOSA")
    page.check("#grupo-condiciones-ENFERMEDAD_RENAL")
    page.check("#sin_tratamientos")


def _hasta_el_resumen(page: Page, servidor: str) -> None:
    _paso_1(page, servidor)
    _siguiente(page, 2)
    _paso_2(page)
    _siguiente(page, 3)
    page.check("#grupo-sintomas-FIEBRE")
    page.check("#grupo-sintomas-DOLOR_CABEZA")
    _siguiente(page, 4)


def test_recorrido_completo_registra_la_consulta(
    page: Page, servidor: str, engine_pruebas: Engine, inicio: Any
) -> None:
    _hasta_el_resumen(page, servidor)

    medicamentos = page.locator(".resumen-medicamento")
    expect(medicamentos).to_have_count(2)
    expect(medicamentos.nth(0)).to_contain_text("Paracetamol")
    expect(medicamentos.nth(0)).to_contain_text("500 mg (2 tabletas)")
    expect(medicamentos.nth(0)).to_contain_text("Cada 8 horas")
    expect(medicamentos.nth(0)).to_contain_text("Más de 10 días")
    expect(medicamentos.nth(1)).to_contain_text("Panadol")
    expect(page.locator("#resumen-alergias")).to_contain_text("Alergia a la lactosa")
    expect(page.locator("#resumen-condiciones")).to_contain_text("Enfermedad renal")
    expect(page.locator("#resumen-tratamientos")).to_contain_text("Ninguno")
    expect(page.locator("#resumen-sintomas")).to_contain_text("Fiebre")

    page.click("[data-principal]")

    resultado = page.locator("#resultado")
    expect(resultado).to_have_attribute("data-consulta-persistida", "true")
    expect(resultado).to_have_attribute("data-nivel", "DERIVAR")
    expect(page.locator("#nivel")).to_contain_text("Derivar al médico")
    # Cada regla una sola vez: N3-01 atribuida a ambos; duplicación y días, a la consulta.
    n3_01 = page.locator('[data-regla="N3-01"]')
    expect(n3_01).to_have_count(1)
    expect(n3_01).to_have_attribute("data-medicamento", "PARACETAMOL PANADOL")
    for general in ("N3-02", "N4-01"):
        expect(page.locator(f'[data-regla="{general}"]')).to_have_attribute(
            "data-medicamento", "CONSULTA"
        )
    expect(page.locator('[data-grupo="importante"] [data-regla="N3-01"]')).to_have_count(1)
    expect(page.locator("#lo-que-va-a-tomar")).to_contain_text("5000 mg de paracetamol al día")
    # Ningún código de regla a la vista.
    assert not re.search(r"\bN\d-\d\d\b", resultado.inner_text())
    _sin_aviso(page)
    ((consulta_id, dias, nivel),) = _filas(
        engine_pruebas,
        "select id, dias_tratamiento, nivel_resultado from consulta where creado_en >= :t",
        t=inicio,
    )
    assert (dias, nivel) == (11, "DERIVAR")
    # Reglas disparadas en el orden del nivel 5: severidad, especificidad, código.
    assert _filas(
        engine_pruebas,
        "select r.codigo, d.orden from consulta_regla_disparada d "
        "join regla r on r.id = d.regla_id "
        "where d.consulta_id = :id order by d.orden",
        id=consulta_id,
    ) == [("N3-01", 1), ("N3-02", 2), ("N4-03", 3), ("N4-02", 4), ("N4-01", 5)]
    assert _filas(
        engine_pruebas,
        "select m.codigo, p.mg, cm.unidades, cm.frecuencia_horas from consulta_medicamento cm "
        "join medicamento m on m.id = cm.medicamento_id "
        "join presentacion p on p.id = cm.presentacion_id "
        "where cm.consulta_id = :id order by cm.id",
        id=consulta_id,
    ) == [("PARACETAMOL", 500, 2, 8), ("PANADOL", 500, 1, 6)]
    for tabla, catalogo, columna, esperados in [
        ("consulta_sintoma", "sintoma", "sintoma_id", ["DOLOR_CABEZA", "FIEBRE"]),
        (
            "consulta_condicion",
            "condicion",
            "condicion_id",
            ["ALERGIA_LACTOSA", "ENFERMEDAD_RENAL"],
        ),
        ("consulta_tratamiento", "tratamiento", "tratamiento_id", []),
    ]:
        codigos = _filas(
            engine_pruebas,
            f"select c.codigo from {tabla} x join {catalogo} c on c.id = x.{columna} "
            "where x.consulta_id = :id order by 1",
            id=consulta_id,
        )
        assert [c for (c,) in codigos] == esperados, tabla


def test_editar_desde_el_resumen_vuelve_al_resumen(page: Page, servidor: str) -> None:
    _hasta_el_resumen(page, servidor)

    page.get_by_role("link", name="Editar los síntomas").click()
    page.wait_for_url(re.compile(r"/consulta/paso/3"))
    expect(page.locator("[data-principal]")).to_have_text("Guardar y volver al resumen")
    page.uncheck("#grupo-sintomas-FIEBRE")
    page.click("[data-principal]")
    page.wait_for_url(re.compile(r"/consulta/paso/4"))
    expect(page.locator("#resumen-sintomas")).not_to_contain_text("Fiebre")

    page.get_by_role("link", name="Editar los medicamentos").click()
    page.wait_for_url(re.compile(r"/consulta/paso/1"))
    page.select_option("#frecuencia_2", label="Cada 12 horas")
    page.click("[data-principal]")
    page.wait_for_url(re.compile(r"/consulta/paso/4"))
    expect(page.locator(".resumen-medicamento").nth(1)).to_contain_text("Cada 12 horas")


def test_paso_1_valida_en_el_navegador_y_enfoca_el_primer_error(page: Page, servidor: str) -> None:
    page.goto(f"{servidor}/consulta/paso/1")
    expect(page.locator("#dosis_1")).to_be_disabled()
    expect(page.locator("#dosis_1 option").first).to_have_text("Elige primero el medicamento")

    page.click("[data-principal]")

    expect(page).to_have_url(re.compile(r"/consulta/paso/1$"))
    expect(page.locator("#medicamento_1")).to_be_focused()
    expect(page.locator("#medicamento_1")).to_have_attribute(
        "aria-describedby", "medicamento_1-error"
    )
    expect(page.locator("#dias-error")).to_be_visible()

    page.select_option("#medicamento_1", "IBUPROFENO")
    expect(page.locator("#dosis_1")).to_be_enabled()
    expect(page.locator("#frecuencia_1 option")).to_have_count(6)  # siempre las cinco
    page.select_option("#dosis_1", label="800 mg (1 tableta)")
    page.select_option("#frecuencia_1", label="Cada 4 horas")  # menor al intervalo: lo ve N3-06
    page.click("[data-agregar]")
    page.select_option("#medicamento_2", "IBUPROFENO")
    page.select_option("#dias", "3")
    page.click("[data-principal]")

    expect(page.locator("#medicamento_2-error")).to_contain_text("Ya elegiste Ibuprofeno")


def test_paso_2_obligatorio_con_ninguna_excluyente(page: Page, servidor: str) -> None:
    _paso_1(page, servidor)
    _siguiente(page, 2)

    page.click("[data-principal]")
    expect(page.locator(".grupo .campo-error")).to_have_count(3)
    expect(page.locator("#grupo-alergias-ALERGIA_CORTICOIDES")).to_be_focused()

    page.check("#grupo-alergias-ALERGIA_LACTOSA")
    page.check("#sin_alergias")
    expect(page.locator("#grupo-alergias-ALERGIA_LACTOSA")).not_to_be_checked()
    page.check("#grupo-alergias-ALERGIA_LACTOSA")
    expect(page.locator("#sin_alergias")).not_to_be_checked()


def test_atras_conserva_lo_elegido(page: Page, servidor: str) -> None:
    _paso_1(page, servidor)
    _siguiente(page, 2)
    _paso_2(page)
    _siguiente(page, 3)
    page.check("#grupo-sintomas-DIARREA")

    page.click("[data-atras]")
    page.wait_for_url(re.compile(r"/consulta/paso/2"))
    expect(page.locator("#grupo-condiciones-ENFERMEDAD_RENAL")).to_be_checked()
    page.click("[data-atras]")
    page.wait_for_url(re.compile(r"/consulta/paso/1"))
    expect(page.locator("#medicamento_2")).to_have_value("PANADOL")
    expect(page.locator("#dias")).to_have_value("11")
    _siguiente(page, 2)
    _siguiente(page, 3)
    expect(page.locator("#grupo-sintomas-DIARREA")).to_be_checked()


def test_sin_javascript_el_formulario_funciona(
    browser: Browser, servidor: str, engine_pruebas: Engine, inicio: Any
) -> None:
    contexto = browser.new_context(java_script_enabled=False)
    page = contexto.new_page()
    page.goto(f"{servidor}/consulta/paso/1")
    page.select_option("#medicamento_1", "CETIRIZINA")
    page.click("[data-principal]")  # el servidor devuelve el paso con la dosis habilitada
    expect(page.locator("#dosis_1-error")).to_be_visible()
    page.select_option("#dosis_1", label="10 mg (1 tableta)")
    page.select_option("#frecuencia_1", label="Cada 24 horas")
    page.select_option("#dias", "2")
    page.click("[data-principal]")
    page.wait_for_url(re.compile(r"/consulta/paso/2"))
    for casilla in ("#sin_alergias", "#sin_condiciones", "#sin_tratamientos"):
        page.check(casilla)
    page.click("[data-principal]")
    page.wait_for_url(re.compile(r"/consulta/paso/3"))
    page.click("[data-principal]")
    page.wait_for_url(re.compile(r"/consulta/paso/4"))
    page.click("[data-principal]")

    expect(page.locator("#resultado")).to_have_attribute("data-consulta-persistida", "true")
    filas = _filas(engine_pruebas, "select 1 from consulta where creado_en >= :t", t=inicio)
    assert len(filas) == 1
    contexto.close()


def test_en_celular_ninguna_pantalla_desborda(browser: Browser, servidor: str, inicio: Any) -> None:
    contexto = browser.new_context(viewport={"width": 360, "height": 800})
    page = contexto.new_page()

    def revisar() -> None:
        assert not page.evaluate(
            "document.documentElement.scrollWidth > document.documentElement.clientWidth"
        ), page.url
        pequenos = page.evaluate(
            """[...document.querySelectorAll('a, button, select, label.casilla')]
               .filter(e => e.offsetParent && e.getBoundingClientRect().height < 44)
               .map(e => e.textContent.trim())"""
        )
        assert pequenos == [], (page.url, pequenos)

    _paso_1(page, servidor)
    revisar()
    _siguiente(page, 2)
    revisar()
    _paso_2(page)
    _siguiente(page, 3)
    revisar()
    _siguiente(page, 4)
    revisar()
    page.click("[data-principal]")
    expect(page.locator("#resultado")).to_be_visible()
    revisar()
    contexto.close()


def test_enviar_responde_en_menos_de_2_segundos(page: Page, servidor: str, inicio: Any) -> None:
    _hasta_el_resumen(page, servidor)

    antes = time.monotonic()
    page.click("[data-principal]")
    expect(page.locator("#resultado")).to_be_visible()

    assert time.monotonic() - antes < 2


def test_caso_benigno_orienta_y_muestra_como_tomarlo(
    browser: Browser, servidor: str, engine_pruebas: Engine, inicio: Any
) -> None:
    """Paracetamol 500 mg, una tableta cada 6 horas, dolor de cabeza, 1 día, sin condiciones:
    N5-01 orienta, y se ven «Lo que va a tomar» y «Cómo tomarlo» (en celular, sin desbordar)."""
    contexto = browser.new_context(viewport={"width": 360, "height": 800})
    page = contexto.new_page()
    page.goto(f"{servidor}/consulta/paso/1")
    page.select_option("#medicamento_1", "PARACETAMOL")
    page.select_option("#dosis_1", label="500 mg (1 tableta)")
    page.select_option("#frecuencia_1", label="Cada 6 horas")
    page.select_option("#dias", "1")
    _siguiente(page, 2)
    for casilla in ("#sin_alergias", "#sin_condiciones", "#sin_tratamientos"):
        page.check(casilla)
    _siguiente(page, 3)
    page.check("#grupo-sintomas-DOLOR_CABEZA")
    _siguiente(page, 4)
    page.click("[data-principal]")

    resultado = page.locator("#resultado")
    expect(resultado).to_have_attribute("data-nivel", "ORIENTAR")
    expect(resultado).to_have_attribute("data-sin-regla", "false")
    expect(page.locator('[data-regla="N5-01"][data-medicamento="CONSULTA"]')).to_have_count(1)
    expect(page.locator("#nivel")).to_contain_text("No encontramos ningún problema")
    tomar = page.locator('#lo-que-va-a-tomar [data-tomar="PARACETAMOL"]')
    expect(tomar).to_contain_text("1 tableta de 500 mg cada 6 horas, durante 1 día")
    expect(tomar).to_contain_text("El máximo para usted es 3000 mg al día")
    textos = [
        t
        for (t,) in _filas(
            engine_pruebas,
            "select i.texto from medicamento_informacion i "
            "join medicamento m on m.id = i.medicamento_id "
            "where m.codigo = 'PARACETAMOL' order by i.orden",
        )
    ]
    assert textos, "la base de pruebas no tiene información de uso del paracetamol"
    expect(page.locator('#como-tomarlo [data-como-tomar="PARACETAMOL"] li')).to_have_text(textos)
    assert not page.evaluate(
        "document.documentElement.scrollWidth > document.documentElement.clientWidth"
    )
    ((consulta_id, nivel),) = _filas(
        engine_pruebas,
        "select id, nivel_resultado from consulta where creado_en >= :t",
        t=inicio,
    )
    assert nivel == "ORIENTAR"
    assert _filas(
        engine_pruebas,
        "select r.codigo from consulta_regla_disparada d join regla r on r.id = d.regla_id "
        "where d.consulta_id = :id",
        id=consulta_id,
    ) == [("N5-01",)]
    contexto.close()

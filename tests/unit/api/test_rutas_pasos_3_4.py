"""Paso 3 (síntomas), paso 4 (resumen) y envío: motor de cinco niveles, registro y resultado."""

import html as html_lib
import re
from dataclasses import replace
from decimal import Decimal
from urllib.parse import parse_qsl, urlencode, urlsplit

import pytest
from fastapi.testclient import TestClient
from httpx import Response

from api.dependencias import MotorCargado, get_atender_consulta, get_motor_opcional
from api.main import create_app
from api.validacion import MENSAJES
from application.casos_uso.atender_consulta import AtenderConsulta
from application.casos_uso.cargar_catalogo import CatalogoCargado
from domain.conocimiento import ConocimientoMotor
from domain.mensajes_sistema import TEXTO_COMBINACION_NO_CUBIERTA
from domain.nivel import Nivel
from domain.regla_motor import Premisa, ReglaMotor, TipoPremisa
from fakes.catalogo import CATALOGO, RegistroConsultaEnMemoria
from fakes.conocimiento import CONOCIMIENTO
from infrastructure.inference.motor_clips import FabricaEntornoMotor, MotorClips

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


def _regla(id_: int, codigo: str, nivel: Nivel, nivel_motor: int, *premisas: Premisa) -> ReglaMotor:
    return ReglaMotor(
        id_, codigo, 1, nivel_motor, "prueba", nivel, len(premisas), premisas,
        (f"Mensaje de prueba de {codigo}.",),
    )  # fmt: skip


LIMITE = _regla(
    1, "X3-1", Nivel.DERIVAR, 3, Premisa(TipoPremisa.DOSIS_DIARIA, "LIMITE_AUTOMEDICACION", ">")
)
EMBARAZO = _regla(
    2, "X2-1", Nivel.ORIENTAR, 2,
    Premisa(TipoPremisa.PRINCIPIO_ACTIVO, "PARACETAMOL", "="),
    Premisa(TipoPremisa.CONDICION, "EMBARAZO", "="),
)  # fmt: skip
DIAS = _regla(3, "X4-1", Nivel.ORIENTAR, 4, Premisa(TipoPremisa.DIAS, None, ">", Decimal("3")))
BASE = replace(CONOCIMIENTO, reglas=(LIMITE, EMBARAZO, DIAS))


def _cliente(
    registro: RegistroConsultaEnMemoria | None = None,
    conocimiento: ConocimientoMotor | None = BASE,
) -> TestClient:
    app = create_app()
    app.state.catalogo = CatalogoCargado(CATALOGO, 33)
    repositorio = registro or RegistroConsultaEnMemoria()
    cargado = (
        MotorCargado(conocimiento, MotorClips(FabricaEntornoMotor(conocimiento)))
        if conocimiento is not None
        else None
    )
    app.dependency_overrides[get_motor_opcional] = lambda: cargado
    if cargado is not None:
        app.dependency_overrides[get_atender_consulta] = lambda: AtenderConsulta(
            cargado.motor, repositorio
        )
    return TestClient(app)


def _seccion(html: str, atributo: str) -> str:
    encontrado = re.search(rf"<section [^>]*{atributo}.*?</section>", html, re.S)
    assert encontrado, atributo
    return encontrado.group(0)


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


def test_enviar_evalua_registra_y_muestra_el_resultado() -> None:
    """Paracetamol 500x2 cada 8 h (3000) + Panadol 500 cada 6 h (2000) = 5000 > 3000; embarazo;
    más de 10 días."""
    registro = RegistroConsultaEnMemoria()

    respuesta = _enviar(_cliente(registro), CONSULTA)

    assert respuesta.status_code == 200
    assert respuesta.headers["X-Consulta-Persistida"] == "true"
    html = respuesta.text
    assert re.search(r'<p id="aviso"[^>]*>', html)
    assert re.search(
        r'<section id="resultado"[^>]*data-nivel="DERIVAR"[^>]*data-consulta-persistida="true"',
        html,
    )
    nivel = re.search(r'<h1 id="nivel".*?</h1>', html, re.S)
    assert nivel and "Derivar al médico" in _texto(nivel.group(0))
    assert 'id="mensajes-sistema"' not in html
    ((_, datos, resolucion),) = registro.registradas
    assert (resolucion.nivel, resolucion.reglas_en_orden) == (Nivel.DERIVAR, (1, 2, 3))
    assert datos.dias_tratamiento == 11
    assert [c.codigo for c in datos.condiciones] == [
        "ALERGIA_LACTOSA",
        "EMBARAZO",
        "ENFERMEDAD_RENAL",
    ]
    assert [s.codigo for s in datos.sintomas] == ["FIEBRE", "DOLOR_CABEZA"]


@pytest.mark.parametrize("medicamento", ["PARACETAMOL", "PANADOL"])
def test_el_umbral_sale_una_vez_por_medicamento_con_sus_cifras(medicamento: str) -> None:
    html = _enviar(_cliente(), CONSULTA).text

    grupo = _seccion(html, f'data-medicamento="{medicamento}"')
    assert grupo.count('data-regla="X3-1"') == 1
    texto = _texto(grupo)
    assert "Mensaje de prueba de X3-1." in texto  # el texto de la regla, sin cambios
    assert "Dosis diaria calculada de paracetamol 5000 mg" in texto
    assert "Umbral superado 3000 mg al día" in texto
    assert 'data-regla="X2-1"' in grupo  # paracetamol con embarazo
    assert "X4-1" not in grupo  # los días no son de un medicamento


def test_los_hallazgos_generales_van_en_su_grupo() -> None:
    html = _enviar(_cliente(), CONSULTA).text

    general = _seccion(html, 'data-medicamento="CONSULTA"')
    assert "La consulta en conjunto" in _texto(general)
    assert re.findall(r'data-regla="([\w-]+)"', general) == ["X4-1"]
    assert "Días declarados más de 10" in _texto(general)


def test_explicacion_y_metricas_reales() -> None:
    html = _enviar(_cliente(), CONSULTA).text

    explicacion = re.search(r'<div id="explicacion".*?</div>', html, re.S)
    assert explicacion
    texto = _texto(explicacion.group(0))
    assert "Por qué ves esto" in texto
    assert "Se aplicaron 3 reglas validadas" in texto
    assert "X3-1 Paracetamol y Panadol" in texto
    assert "X4-1 la consulta en conjunto" in texto
    assert "En el nivel 2 del motor el resultado quedó en Orientar por X2-1." in texto
    assert (
        "En el nivel 3 del motor el resultado subió de Orientar a Derivar al médico por X3-1."
        in texto
    )
    assert (
        "El nivel final es el más restrictivo de todos los hallazgos: Derivar al médico." in texto
    )
    metricas = re.search(r'<dl class="metricas">.*?</dl>', html, re.S)
    assert metricas
    texto_metricas = _texto(metricas.group(0))
    assert "Reglas aplicadas 3" in texto_metricas
    assert "Paracetamol: 5000 mg al día" in texto_metricas
    assert "Días declarados más de 10" in texto_metricas


def test_sin_ninguna_regla_deriva_con_el_mensaje_del_sistema() -> None:
    sin_reglas = replace(CONOCIMIENTO, reglas=())

    html = _enviar(_cliente(conocimiento=sin_reglas), CONSULTA).text

    assert re.search(
        r'<section id="resultado"[^>]*data-nivel="DERIVAR"[^>]*data-sin-regla="true"', html
    )
    aside = re.search(r'<aside id="mensajes-sistema".*?</aside>', html, re.S)
    assert aside and TEXTO_COMBINACION_NO_CUBIERTA in _texto(aside.group(0))
    assert "Ninguna regla validada aplica a este medicamento." in _texto(html)
    assert "Ninguna regla validada se aplicó a esta combinación" in _texto(html)
    assert "data-regla" not in html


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
def test_enviar_incompleto_no_evalua_ni_registra(quitar: str, paso: int) -> None:
    registro = RegistroConsultaEnMemoria()
    datos = [(k, v) for k, v in CONSULTA if k != quitar]

    respuesta = _enviar(_cliente(registro), datos)

    assert respuesta.status_code == 422
    assert f'data-paso="{paso}"' in respuesta.text
    assert "X-Consulta-Persistida" not in respuesta.headers
    assert registro.registradas == []


def test_sin_motor_el_envio_responde_503() -> None:
    respuesta = _enviar(_cliente(conocimiento=None), CONSULTA)

    assert respuesta.status_code == 503
    assert AVISO in _texto(respuesta.text)


def test_la_pagina_de_resultado_tiene_cabecera_y_vuelta_al_inicio() -> None:
    html = _enviar(_cliente(), CONSULTA).text

    assert '<a href="/">Inicio</a>' in html
    assert 'href="/consulta/paso/1">Hacer otra consulta</a>' in html


def test_la_salvaguarda_se_muestra_con_su_distintivo_y_su_atributo() -> None:
    """La diarrea no está indicada para paracetamol ni para Panadol (FR-020)."""
    con_diarrea = [*CONSULTA, ("sintomas", "DIARREA")]

    html = _enviar(_cliente(), con_diarrea).text

    assert re.search(r'<section id="resultado"[^>]*data-salvaguarda="true"', html)
    aside = re.search(r'<aside id="mensajes-sistema".*?</aside>', html, re.S)
    assert aside
    mensaje = re.search(
        r'<p class="mensaje-sistema"[^>]*data-sintoma="DIARREA">.*?</p>', aside.group(0), re.S
    )
    assert mensaje
    texto = _texto(mensaje.group(0))
    assert "Pendiente de aprobación médica" in texto
    assert (
        "«Diarrea» no tiene orientación específica con Paracetamol y Panadol en la base de "
        "conocimiento validada. Consulte a un médico o farmacéutico."
    ) in texto


def test_sin_sintomas_no_cubiertos_no_hay_salvaguarda() -> None:
    html = _enviar(_cliente(), CONSULTA).text

    assert re.search(r'<section id="resultado"[^>]*data-salvaguarda="false"', html)


def test_medicamento_sin_limite_advierte_con_su_mensaje_y_atributo() -> None:
    """Ibuprofeno sin límite en la base: salvaguarda de verificación, ADVERTIR, sin «sin regla»."""
    sin_limite = replace(
        BASE, limites=tuple(li for li in BASE.limites if li.principio_activo != "IBUPROFENO")
    )
    pares = [
        ("medicamento_1", "IBUPROFENO"), ("dosis_1", "6"), ("frecuencia_1", "8"), ("dias", "1"),
        ("sin_alergias", "1"), ("sin_condiciones", "1"), ("sin_tratamientos", "1"),
        ("sintomas", "DOLOR_CABEZA"),
    ]  # fmt: skip

    html = _enviar(_cliente(conocimiento=sin_limite), pares).text

    assert re.search(
        r'<section id="resultado"[^>]*data-nivel="ADVERTIR"[^>]*data-sin-regla="false"', html
    )
    aside = re.search(r'<aside id="mensajes-sistema".*?</aside>', html, re.S)
    assert aside
    mensaje = re.search(
        r'<p class="mensaje-sistema"[^>]*data-medicamento="IBUPROFENO">.*?</p>',
        aside.group(0),
        re.S,
    )
    assert mensaje
    texto = _texto(mensaje.group(0))
    assert "Pendiente de aprobación médica" in texto
    assert (
        "De Ibuprofeno no se conocen todavía sus límites de dosis en la base de conocimiento "
        "validada. Consulte a un médico o farmacéutico."
    ) in texto
    assert "Máximo diario aplicable No registrado" in _uso(html, 'data-tomar="IBUPROFENO"')
    # La subida del nivel 4 nombra la salvaguarda de verificación.
    explicacion = re.search(r'<div id="explicacion".*?</div>', html, re.S)
    assert explicacion
    assert "la salvaguarda de verificación (Ibuprofeno)" in _texto(explicacion.group(0))


def test_sin_reglas_la_pagina_muestra_los_dos_mensajes_en_orden() -> None:
    sin_reglas = replace(CONOCIMIENTO, reglas=())

    html = _enviar(_cliente(conocimiento=sin_reglas), [*CONSULTA, ("sintomas", "DIARREA")]).text

    assert re.search(
        r'<section id="resultado"[^>]*data-sin-regla="true"[^>]*data-salvaguarda="true"', html
    )
    aside = re.search(r'<aside id="mensajes-sistema".*?</aside>', html, re.S)
    assert aside
    assert re.findall(r'data-tipo="(\w+)"', aside.group(0)) == [
        "COMBINACION_NO_CUBIERTA",
        "SINTOMA_NO_CUBIERTO",
    ]


# ── Lo que va a tomar y Cómo tomarlo ──────────────────────────────────────────

VERIFICADO = _regla(
    4, "X5-1", Nivel.ORIENTAR, 5,
    Premisa(TipoPremisa.VERIFICACION_COMPLETA), Premisa(TipoPremisa.SIN_CONFLICTO),
)  # fmt: skip
BENIGNO = [
    ("medicamento_1", "PARACETAMOL"),
    ("dosis_1", "1"),
    ("frecuencia_1", "6"),
    ("dias", "1"),
    ("sin_alergias", "1"),
    ("condiciones", "TERCERA_EDAD"),
    ("sin_tratamientos", "1"),
    ("sintomas", "DOLOR_CABEZA"),
]


def _uso(html: str, atributo: str) -> str:
    encontrado = re.search(rf'<div class="uso-medicamento" {atributo}.*?</dl>', html, re.S)
    assert encontrado, atributo
    return _texto(encontrado.group(0))


def test_lo_que_va_a_tomar_se_ve_siempre_con_las_cifras_del_nivel_1() -> None:
    """DERIVAR: Paracetamol 500x2 cada 8 h + Panadol 500 cada 6 h, más de 10 días."""
    html = _enviar(_cliente(), CONSULTA).text

    assert re.search(r'<section id="lo-que-va-a-tomar"', html)
    assert _uso(html, 'data-tomar="PARACETAMOL"') == (
        "Paracetamol 2 tabletas de 500 mg cada 8 horas, durante más de 10 días "
        "Dosis por toma: 1000 mg Tomas al día: 3 "
        "Dosis diaria de paracetamol: 5000 mg, suma de Paracetamol y Panadol "
        "Máximo diario aplicable: 3000 mg, límite general Intervalo mínimo exigido: 6 horas"
    ).replace(": ", " ")
    assert "1 tableta de 500 mg cada 6 horas" in _uso(html, 'data-tomar="PANADOL"')
    assert 'id="como-tomarlo"' not in html  # nivel final DERIVAR


def test_orientar_muestra_como_tomarlo_en_orden_y_el_maximo_reducido() -> None:
    base = replace(CONOCIMIENTO, reglas=(VERIFICADO,))

    html = _enviar(_cliente(conocimiento=base), BENIGNO).text

    assert re.search(
        r'<section id="resultado"[^>]*data-nivel="ORIENTAR"[^>]*data-sin-regla="false"', html
    )
    assert 'data-regla="X5-1"' in _seccion(html, 'data-medicamento="CONSULTA"')
    tomar = _uso(html, 'data-tomar="PARACETAMOL"')
    assert "1 tableta de 500 mg cada 6 horas, durante 1 día" in tomar
    assert "Dosis diaria de paracetamol 2000 mg Máximo" in tomar
    assert "Máximo diario aplicable 2250 mg, reducido por tercera edad" in tomar
    como = re.search(r'<section id="como-tomarlo".*?</section>', html, re.S)
    assert como
    assert _texto(como.group(0)) == (
        "Cómo tomarlo Paracetamol Uso de prueba 1 de paracetamol. "
        "Uso de prueba 2 de paracetamol. Fuente: Fuente de prueba A"
    )
    # Los bloques van después de los mensajes de las reglas y antes de la explicación.
    assert html.index('data-regla="X5-1"') < html.index('id="lo-que-va-a-tomar"')
    assert html.index('id="lo-que-va-a-tomar"') < html.index('id="como-tomarlo"')
    assert html.index('id="como-tomarlo"') < html.index('id="explicacion"')


@pytest.mark.parametrize("nivel", [Nivel.ADVERTIR, Nivel.DERIVAR])
def test_como_tomarlo_no_se_muestra_si_no_es_orientar(nivel: Nivel) -> None:
    edad = _regla(5, "X2-9", nivel, 2, Premisa(TipoPremisa.CONDICION, "TERCERA_EDAD", "="))
    base = replace(CONOCIMIENTO, reglas=(VERIFICADO, edad))

    html = _enviar(_cliente(conocimiento=base), BENIGNO).text

    assert f'data-nivel="{nivel.value}"' in html
    assert 'data-regla="X5-1"' not in html  # hay conflicto
    assert 'id="lo-que-va-a-tomar"' in html
    assert 'id="como-tomarlo"' not in html
    assert "Uso de prueba" not in html


def test_un_medicamento_sin_informacion_de_uso_no_aparece_en_como_tomarlo() -> None:
    pares = [(k, v) for k, v in BENIGNO if k != "condiciones"] + [
        ("sin_condiciones", "1"), ("medicamento_2", "CETIRIZINA"), ("dosis_2", "9"),
        ("frecuencia_2", "24"),
    ]  # fmt: skip
    base = replace(CONOCIMIENTO, reglas=(VERIFICADO,))

    html = _enviar(_cliente(conocimiento=base), pares).text

    assert 'data-nivel="ORIENTAR"' in html
    assert 'data-como-tomar="PARACETAMOL"' in html
    assert 'data-como-tomar="CETIRIZINA"' not in html
    assert "Máximo diario aplicable 20 mg, límite general" in _uso(html, 'data-tomar="CETIRIZINA"')

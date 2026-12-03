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
    assert 'id="aviso"' not in html
    assert AVISO not in _texto(html)
    assert re.search(
        r'<section id="resultado"[^>]*data-nivel="DERIVAR"[^>]*data-consulta-persistida="true"',
        html,
    )
    nivel = re.search(r'<div id="nivel".*?</div>', html, re.S)
    assert nivel
    assert _texto(nivel.group(0)) == (
        "Resultado de su consulta No lo tome por su cuenta Este caso debe evaluarlo un "
        "profesional. Nivel: Derivar al médico"
    )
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


def _grupo(html: str, clave: str) -> str:
    """Contenido de un grupo de «Por qué» (vacío si el grupo no se dibuja)."""
    encontrado = re.search(
        rf'<div class="por-que-grupo" data-grupo="{clave}">.*?</div>', html, re.S
    )
    return encontrado.group(0) if encontrado else ""


def test_por_que_agrupa_por_gravedad_y_cada_regla_sale_una_vez() -> None:
    """Final DERIVAR: X3-1 (DERIVAR) es lo más importante; X2-1 y X4-1 (ORIENTAR), lo demás."""
    html = _enviar(_cliente(), CONSULTA).text

    importante, ademas = _grupo(html, "importante"), _grupo(html, "ademas")
    assert re.findall(r'data-regla="([\w-]+)"', importante) == ["X3-1"]
    assert re.findall(r'data-regla="([\w-]+)"', ademas) == ["X2-1", "X4-1"]
    assert "Lo más importante" in _texto(importante)
    assert "Además, tenga en cuenta" in _texto(ademas)
    # El texto de la regla, sin cambios y una sola vez aunque aplique a dos medicamentos.
    assert _texto(html).count("Mensaje de prueba de X3-1.") == 1
    assert re.search(r'data-regla="X3-1"[^>]*data-medicamento="PARACETAMOL PANADOL"', html)
    assert "Sobre Paracetamol y Panadol:" in _texto(importante)
    # Los mensajes generales no se atribuyen a ningún medicamento.
    assert re.search(r'data-regla="X4-1"[^>]*data-medicamento="CONSULTA"', html)
    assert "Sobre" not in _texto(ademas).split("Mensaje de prueba de X4-1.")[0].split("X2-1.")[-1]


def test_un_grupo_vacio_no_se_dibuja() -> None:
    html = _enviar(_cliente(conocimiento=replace(CONOCIMIENTO, reglas=(LIMITE,))), CONSULTA).text

    assert _grupo(html, "importante")
    assert not _grupo(html, "ademas")
    assert "Además, tenga en cuenta" not in html


def test_con_un_solo_medicamento_no_hace_falta_decir_a_cual_se_refiere() -> None:
    html = _enviar(_cliente(), [(k, v) for k, v in CONSULTA if not k.endswith("_2")]).text

    assert "por-que-sobre" not in html


def test_la_pagina_no_muestra_codigos_ni_jerga_del_motor() -> None:
    html = _enviar(_cliente(), CONSULTA).text

    visible = _texto(re.search(r'<section id="resultado".*</main>', html, re.S).group(0))  # type: ignore[union-attr]
    # Los mensajes de prueba nombran su código; se quitan para buscar códigos en la interfaz.
    interfaz = re.sub(r"Mensaje de prueba de X\d-\d\.", "", visible)
    assert not re.search(r"\bX\d-\d", interfaz), "se ve un código de regla"
    for ausente in (
        "Por qué ves esto",
        "Reglas aplicadas",
        "del motor",
        "regla validada",
        "reglas validadas",
        "Umbral",
        "Dosis diaria calculada",
    ):
        assert ausente not in visible, ausente
    assert 'class="insignia-nivel' not in html
    assert 'class="metricas"' not in html


def test_cada_cifra_se_dice_una_sola_vez_aunque_dos_productos_compartan_principio() -> None:
    html = _enviar(_cliente(), CONSULTA).text

    visible = _texto(re.search(r'<section id="resultado".*</main>', html, re.S).group(0))  # type: ignore[union-attr]
    assert visible.count("5000 mg") == 1
    assert visible.count("3000 mg") == 1


def test_los_datos_de_explicabilidad_se_conservan_en_el_modelo_sin_dibujarse() -> None:
    respuesta = _enviar(_cliente(), CONSULTA)

    explicacion = respuesta.context["explicabilidad"]  # type: ignore[attr-defined]
    assert explicacion["aplicadas"] == [
        ("X3-1", "Paracetamol y Panadol"),
        ("X2-1", "Paracetamol y Panadol"),
        ("X4-1", "la consulta en conjunto"),
    ]
    assert [
        (s["nivel_motor"], s["desde"], s["hasta"], s["reglas"]) for s in explicacion["subidas"]
    ] == [
        (2, None, "Orientar", "X2-1"),
        (3, "Orientar", "Derivar al médico", "X3-1"),
    ]
    assert explicacion["metricas"] == {
        "reglas": 3,
        "dosis": [("Paracetamol", "5000 mg al día")],
        "dias": "más de 10",
    }
    cifras = [h["cifras"] for h in explicacion["hallazgos"] if h["codigo"] == "X3-1"]
    assert cifras[0] == [
        ("Dosis diaria calculada de paracetamol", "5000 mg"),
        ("Umbral superado", "3000 mg al día"),
    ]
    assert len(cifras) == 2  # una por medicamento
    assert "X3-1 Paracetamol" not in respuesta.text


def test_sin_ninguna_regla_deriva_con_el_mensaje_del_sistema() -> None:
    sin_reglas = replace(CONOCIMIENTO, reglas=())

    html = _enviar(_cliente(conocimiento=sin_reglas), CONSULTA).text

    assert re.search(
        r'<section id="resultado"[^>]*data-nivel="DERIVAR"[^>]*data-sin-regla="true"', html
    )
    aside = re.search(r'<section id="mensajes-sistema".*?</section>', html, re.S)
    assert aside and TEXTO_COMBINACION_NO_CUBIERTA in _texto(aside.group(0))
    assert TEXTO_COMBINACION_NO_CUBIERTA in _texto(_grupo(html, "importante"))
    assert not _grupo(html, "ademas")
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
    assert AVISO not in _texto(respuesta.text)
    assert "no está disponible" in _texto(respuesta.text)


def test_la_pagina_de_resultado_tiene_cabecera_y_vuelta_al_inicio() -> None:
    html = _enviar(_cliente(), CONSULTA).text

    assert '<a href="/">Inicio</a>' in html
    assert 'href="/consulta/paso/1">Hacer otra consulta</a>' in html


def test_la_salvaguarda_se_muestra_con_su_distintivo_y_su_atributo() -> None:
    """La diarrea no está indicada para paracetamol ni para Panadol (FR-020)."""
    con_diarrea = [*CONSULTA, ("sintomas", "DIARREA")]

    html = _enviar(_cliente(), con_diarrea).text

    assert re.search(r'<section id="resultado"[^>]*data-salvaguarda="true"', html)
    aside = re.search(r'<section id="mensajes-sistema".*?</section>', html, re.S)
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


def test_medicamento_sin_limite_deriva_con_su_mensaje_y_atributo() -> None:
    """Ibuprofeno sin límite en la base: salvaguarda de verificación, DERIVAR, sin «sin regla»."""
    sin_limite = replace(
        BASE, limites=tuple(li for li in BASE.limites if li.principio_activo != "IBUPROFENO")
    )
    pares = [
        ("medicamento_1", "IBUPROFENO"), ("dosis_1", "6"), ("frecuencia_1", "8"), ("dias", "1"),
        ("sin_alergias", "1"), ("sin_condiciones", "1"), ("sin_tratamientos", "1"),
        ("sintomas", "DOLOR_CABEZA"),
    ]  # fmt: skip

    respuesta = _enviar(_cliente(conocimiento=sin_limite), pares)
    html = respuesta.text

    assert re.search(
        r'<section id="resultado"[^>]*data-nivel="DERIVAR"[^>]*data-sin-regla="false"', html
    )
    aside = re.search(r'<section id="mensajes-sistema".*?</section>', html, re.S)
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
    assert "El máximo para usted no está registrado" in _uso(html, 'data-tomar="IBUPROFENO"')
    assert "<strong>no está registrado</strong>" in html
    # La subida del nivel 4 nombra la salvaguarda de verificación (modelo, no se dibuja).
    subidas = respuesta.context["explicabilidad"]["subidas"]  # type: ignore[attr-defined]
    assert "la salvaguarda de verificación (Ibuprofeno)" in [s["reglas"] for s in subidas]
    assert "salvaguarda de verificación" not in html


def test_sin_reglas_la_pagina_muestra_los_dos_mensajes_en_orden() -> None:
    sin_reglas = replace(CONOCIMIENTO, reglas=())

    html = _enviar(_cliente(conocimiento=sin_reglas), [*CONSULTA, ("sintomas", "DIARREA")]).text

    assert re.search(
        r'<section id="resultado"[^>]*data-sin-regla="true"[^>]*data-salvaguarda="true"', html
    )
    aside = re.search(r'<section id="mensajes-sistema".*?</section>', html, re.S)
    assert aside
    assert re.findall(r'data-tipo="(\w+)"', aside.group(0)) == [
        "COMBINACION_NO_CUBIERTA",
        "SINTOMA_NO_CUBIERTO",
    ]
    # La combinación es de nivel Derivar (importante); la cobertura, de Advertir (lo demás).
    assert "COMBINACION_NO_CUBIERTA" in _grupo(html, "importante")
    assert "SINTOMA_NO_CUBIERTO" in _grupo(html, "ademas")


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
    encontrado = re.search(rf'<div class="uso-medicamento" {atributo}.*?</ul>', html, re.S)
    assert encontrado, atributo
    # Las negritas no separan palabras: se quitan sin dejar espacio.
    return _texto(re.sub(r"</?strong>", "", encontrado.group(0)))


def test_lo_que_va_a_tomar_se_ve_siempre_con_las_cifras_del_nivel_1() -> None:
    """DERIVAR: Paracetamol 500x2 cada 8 h + Panadol 500 cada 6 h, más de 10 días."""
    html = _enviar(_cliente(), CONSULTA).text

    assert re.search(r'<section id="lo-que-va-a-tomar"', html)
    assert _uso(html, 'data-tomar="PARACETAMOL"') == (
        "Paracetamol 2 tabletas de 500 mg cada 8 horas, durante más de 10 días "
        "Junto con Panadol, esto suma 5000 mg de paracetamol al día "
        "El máximo para usted es 3000 mg al día Debe dejar al menos 6 horas entre tomas"
    )
    assert _uso(html, 'data-tomar="PANADOL"') == (
        "Panadol 1 tableta de 500 mg cada 6 horas, durante más de 10 días "
        "Lo que suma al día y su máximo están en Paracetamol, porque también contiene "
        "paracetamol Debe dejar al menos 6 horas entre tomas"
    )
    # En negrita solo lo que causó el veredicto: la suma y el máximo superado, no el intervalo.
    assert "<strong>5000 mg de paracetamol al día</strong>" in html
    assert "<strong>3000 mg al día</strong>" in html
    assert "<strong>6 horas</strong>" not in html
    assert 'id="como-tomarlo"' not in html  # nivel final DERIVAR


def test_orientar_muestra_como_tomarlo_en_orden_y_el_maximo_reducido() -> None:
    base = replace(CONOCIMIENTO, reglas=(VERIFICADO,))

    html = _enviar(_cliente(conocimiento=base), BENIGNO).text

    assert re.search(
        r'<section id="resultado"[^>]*data-nivel="ORIENTAR"[^>]*data-sin-regla="false"', html
    )
    assert re.search(r'data-regla="X5-1"[^>]*data-medicamento="CONSULTA"', html)
    assert "No encontramos ningún problema" in _texto(html)
    tomar = _uso(html, 'data-tomar="PARACETAMOL"')
    assert "1 tableta de 500 mg cada 6 horas, durante 1 día" in tomar
    assert "Esto suma 2000 mg al día" in tomar
    assert "El máximo para usted es 2250 mg al día, reducido por tercera edad" in tomar
    assert "<strong>" not in html  # en Orientar no hay cifra que cause el veredicto
    como = re.search(r'<section id="como-tomarlo".*?</section>', html, re.S)
    assert como
    assert _texto(como.group(0)) == (
        "Cómo tomarlo Paracetamol Uso de prueba 1 de paracetamol. "
        "Uso de prueba 2 de paracetamol. Fuente: Fuente de prueba A"
    )
    # Veredicto, por qué, lo que va a tomar, cómo tomarlo y los botones, en ese orden.
    assert html.index('id="nivel"') < html.index('data-regla="X5-1"')
    assert html.index('data-regla="X5-1"') < html.index('id="lo-que-va-a-tomar"')
    assert html.index('id="lo-que-va-a-tomar"') < html.index('id="como-tomarlo"')
    assert html.index('id="como-tomarlo"') < html.index("Hacer otra consulta")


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
    cetirizina = _uso(html, 'data-tomar="CETIRIZINA"')
    assert "El máximo para usted es 20 mg al día Debe" in cetirizina  # general: sin motivo

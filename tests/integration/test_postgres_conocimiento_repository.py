"""Conocimiento de referencia leído de la base de pruebas, y el nivel 1 con esos datos reales."""

from decimal import Decimal
from typing import Any

import pytest
from sqlalchemy import Engine, text
from sqlmodel import Session

from domain.catalogo import DatosConsulta, Termino, TomaMedicamento
from domain.conocimiento import ConocimientoMotor
from infrastructure.db.postgres_catalogo_repository import PostgresCatalogoRepository
from infrastructure.db.postgres_conocimiento_repository import PostgresConocimientoRepository
from infrastructure.inference.motor_clips import FabricaEntornoMotor, MotorClips

pytestmark = pytest.mark.integration


@pytest.fixture(scope="module")
def conocimiento(engine_pruebas: Engine) -> ConocimientoMotor:
    return PostgresConocimientoRepository(engine_pruebas).obtener_conocimiento()


def _filas(engine: Engine, sql: str) -> list[tuple[Any, ...]]:
    with engine.connect() as conexion:
        return [tuple(f) for f in conexion.execute(text(sql)).all()]


def test_el_conocimiento_coincide_con_las_tablas(
    engine_pruebas: Engine, conocimiento: ConocimientoMotor
) -> None:
    assert [(m.codigo, m.principio_activo, m.familia) for m in conocimiento.medicamentos] == _filas(
        engine_pruebas,
        "select m.codigo, pa.codigo, f.codigo from medicamento m "
        "join principio_activo pa on pa.id = m.principio_activo_id "
        "join familia f on f.id = m.familia_id order by m.id",
    )
    assert sorted(
        (li.principio_activo, li.contexto, li.mg_max_automedicacion, li.intervalo_minimo_horas)
        for li in conocimiento.limites
    ) == sorted(
        _filas(
            engine_pruebas,
            "select pa.codigo, l.contexto, l.mg_max_automedicacion, l.intervalo_minimo_horas "
            "from limite_dosis l join principio_activo pa on pa.id = l.principio_activo_id",
        )
    )
    assert (
        len(conocimiento.contextos)
        == _filas(engine_pruebas, "select count(*) from limite_contexto_condicion")[0][0]
    )
    assert (
        len(conocimiento.indicaciones)
        == _filas(engine_pruebas, "select count(*) from indicacion")[0][0]
    )
    presentaciones = {p.id for m in conocimiento.medicamentos for p in m.presentaciones}
    assert presentaciones == {f[0] for f in _filas(engine_pruebas, "select id from presentacion")}
    assert [(i.medicamento, i.orden, i.texto, i.fuente) for i in conocimiento.informacion] == (
        _filas(
            engine_pruebas,
            "select m.codigo, i.orden, i.texto, i.fuente from medicamento_informacion i "
            "join medicamento m on m.id = i.medicamento_id order by i.medicamento_id, i.orden",
        )
    )


def test_composicion_con_el_conocimiento_real(
    engine_pruebas: Engine, conocimiento: ConocimientoMotor
) -> None:
    """Tercera edad, hipertensión, losartán, dolor de cabeza y fiebre; tres productos, 5 días."""
    catalogo = PostgresCatalogoRepository(engine_pruebas).obtener_catalogo()

    def toma(codigo: str, mg: str, unidades: int, horas: int) -> TomaMedicamento:
        medicamento = catalogo.medicamento(codigo)
        assert medicamento is not None
        (presentacion,) = [
            p
            for p in medicamento.presentaciones
            if (p.mg, p.unidades_por_toma) == (Decimal(mg), unidades)
        ]
        return TomaMedicamento(medicamento, presentacion, horas)

    def terminos(opciones: tuple[Termino, ...], *codigos: str) -> tuple[Termino, ...]:
        return tuple(o for o in opciones if o.codigo in codigos)

    datos = DatosConsulta(
        medicamentos=(
            toma("PARACETAMOL", "500", 2, 6),
            toma("PANADOL", "500", 1, 8),
            toma("IBUPROFENO", "600", 1, 8),
        ),
        dias_tratamiento=5,
        condiciones=terminos(catalogo.condiciones, "TERCERA_EDAD", "HIPERTENSION"),
        sintomas=terminos(catalogo.sintomas, "DOLOR_CABEZA", "FIEBRE"),
        tratamientos=terminos(catalogo.tratamientos, "LOSARTAN"),
    )

    abstraccion = MotorClips(FabricaEntornoMotor(conocimiento)).evaluar(datos).abstraccion

    paracetamol = abstraccion.principio_activo("PARACETAMOL")
    assert paracetamol is not None
    assert paracetamol.mg_al_dia == Decimal("5500")
    assert paracetamol.umbral_mg == Decimal("2250")
    assert paracetamol.productos == 2


def test_las_34_reglas_con_sus_premisas_y_mensajes(
    engine_pruebas: Engine, conocimiento: ConocimientoMotor
) -> None:
    filas = _filas(
        engine_pruebas,
        "select r.id, r.codigo, r.nivel_motor, r.nivel_resultado, "
        "(select count(*) from regla_premisa p where p.regla_id = r.id), "
        "(select count(*) from regla_mensaje m where m.regla_id = r.id) "
        "from regla r where r.estado = 'aprobada' order by r.codigo",
    )

    assert len(conocimiento.reglas) == 34
    assert sorted(
        (r.id, r.codigo, r.nivel_motor, r.nivel.value, len(r.premisas), len(r.mensajes))
        for r in conocimiento.reglas
    ) == sorted(filas)


def test_las_34_reglas_se_traducen_en_el_modulo_de_su_nivel(
    conocimiento: ConocimientoMotor,
) -> None:
    entorno = FabricaEntornoMotor(conocimiento).crear()
    por_modulo = {}
    for modulo in entorno.modules():
        entorno.eval(f"(set-current-module {modulo.name})")
        por_modulo[modulo.name] = sorted(r.name for r in entorno.rules())

    esperadas = {
        nivel: sorted(f"{r.codigo}-v{r.version}" for r in conocimiento.reglas if r.nivel_motor == n)
        for n, nivel in ((2, "NIVEL-2"), (3, "NIVEL-3"), (4, "NIVEL-4"), (5, "NIVEL-5"))
    }
    assert esperadas["NIVEL-5"] == ["N5-01-v1"]
    reglas_sistema_4 = ["salvaguarda-medicamento-no-verificado", "salvaguarda-sintoma-no-cubierto"]
    # NIVEL-4 tiene además las dos salvaguardas del sistema (cobertura por síntoma y verificación
    # por medicamento); NIVEL-5, las reglas del sistema que resuelven el nivel final.
    esperadas["NIVEL-4"] = sorted([*esperadas["NIVEL-4"], *reglas_sistema_4])
    esperadas["NIVEL-5"] = sorted(
        [*esperadas["NIVEL-5"], "explicar-subidas", "ordenar-hallazgos", "resolver-nivel"]
    )
    assert {k: por_modulo[k] for k in esperadas} == esperadas
    assert (
        len(esperadas["NIVEL-2"]),
        len(esperadas["NIVEL-3"]),
        len(esperadas["NIVEL-4"]) - len(reglas_sistema_4),
    ) == (
        23,
        6,
        4,
    )


def test_composicion_hallazgos_de_las_reglas_reales(
    engine_pruebas: Engine, conocimiento: ConocimientoMotor
) -> None:
    """Cada hallazgo esperado sale de leer las premisas de la regla contra el caso."""
    catalogo = PostgresCatalogoRepository(engine_pruebas).obtener_catalogo()

    def toma(codigo: str, mg: str, unidades: int, horas: int) -> TomaMedicamento:
        medicamento = catalogo.medicamento(codigo)
        assert medicamento is not None
        (presentacion,) = [
            p
            for p in medicamento.presentaciones
            if (p.mg, p.unidades_por_toma) == (Decimal(mg), unidades)
        ]
        return TomaMedicamento(medicamento, presentacion, horas)

    datos = DatosConsulta(
        medicamentos=(
            toma("PARACETAMOL", "500", 2, 6),
            toma("PANADOL", "500", 1, 8),
            toma("IBUPROFENO", "600", 1, 8),
        ),
        dias_tratamiento=5,
        condiciones=tuple(
            c for c in catalogo.condiciones if c.codigo in ("TERCERA_EDAD", "HIPERTENSION")
        ),
        sintomas=tuple(s for s in catalogo.sintomas if s.codigo in ("DOLOR_CABEZA", "FIEBRE")),
        tratamientos=tuple(t for t in catalogo.tratamientos if t.codigo == "LOSARTAN"),
    )

    evaluacion = MotorClips(FabricaEntornoMotor(conocimiento)).evaluar(datos)
    niveles = {h.codigo: h.nivel.value for h in evaluacion.hallazgos}
    hallazgos = {codigo: (niveles[codigo], meds) for codigo, meds in evaluacion.reglas_aplicadas()}

    todos = ("PARACETAMOL", "PANADOL", "IBUPROFENO")
    paracetamol = ("PARACETAMOL", "PANADOL")
    assert {codigo: medicamentos for codigo, (_, medicamentos) in hallazgos.items()} == {
        "N2-03": ("IBUPROFENO",),  # ibuprofeno + hipertensión
        "N2-07": ("IBUPROFENO",),  # ibuprofeno + tercera edad
        "N2-09": ("IBUPROFENO",),  # ibuprofeno + losartán
        "N2-12": paracetamol,  # paracetamol + tercera edad
        "N3-01": todos,  # 5500 > 2250 y 1800 > 1200
        "N3-02": (),  # dos productos con paracetamol: duplicación
        "N3-04": paracetamol,  # tercera edad y más de 2250 mg
        "N4-01": (),  # más de 3 días
        "N4-02": paracetamol,  # paracetamol + fiebre + más de 3 días
    }
    assert hallazgos["N3-01"][0] == "DERIVAR"


def _insertar_version_2_de_n2_16(sesion: Session, estado: str) -> int:
    """N2-16 v2 con dos mensajes insertados en orden inverso; devuelve su id (identidad)."""
    nuevo_id: int = sesion.execute(
        text(
            "insert into regla (codigo, version, nivel_motor, tipo, nivel_resultado, "
            "especificidad, estado) values ('N2-16', 2, 2, 'propiedad', 'ADVERTIR', 1, :estado) "
            "returning id"
        ),
        {"estado": estado},
    ).scalar_one()
    sesion.execute(
        text(
            "insert into regla_premisa (regla_id, tipo, codigo, operador) "
            "values (:id, 'MEDICAMENTO', 'CETIRIZINA', '=')"
        ),
        {"id": nuevo_id},
    )
    sesion.execute(
        text(
            "insert into regla_mensaje (regla_id, orden, texto) values "
            "(:id, 2, 'Segundo mensaje de prueba.'), (:id, 1, 'Primer mensaje de prueba.')"
        ),
        {"id": nuevo_id},
    )
    return nuevo_id


def test_una_version_2_pendiente_no_reemplaza_a_la_aprobada(sesion_rollback: Session) -> None:
    _insertar_version_2_de_n2_16(sesion_rollback, "pendiente")

    reglas = (
        PostgresConocimientoRepository(sesion_rollback.connection()).obtener_conocimiento().reglas
    )

    n2_16 = next(r for r in reglas if r.codigo == "N2-16")
    assert n2_16.version == 1
    assert len(reglas) == 34


def test_una_version_2_aprobada_reemplaza_a_la_1_con_sus_mensajes_en_orden(
    sesion_rollback: Session,
) -> None:
    nuevo_id = _insertar_version_2_de_n2_16(sesion_rollback, "aprobada")

    reglas = (
        PostgresConocimientoRepository(sesion_rollback.connection()).obtener_conocimiento().reglas
    )

    n2_16 = next(r for r in reglas if r.codigo == "N2-16")
    assert (n2_16.version, n2_16.id, n2_16.nivel.value) == (2, nuevo_id, "ADVERTIR")
    assert n2_16.mensajes == ("Primer mensaje de prueba.", "Segundo mensaje de prueba.")
    assert len(reglas) == 34

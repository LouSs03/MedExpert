"""Biblioteca de aceptación de las 34 reglas con el motor de cinco niveles (base de pruebas).

Red de regresión (Principio VIII; Buchanan y Shortliffe, 1984): cada regla validada por el
médico tiene un caso con el conjunto mínimo de hechos que la dispara, su nivel y su texto
literal. Si alguien cambia una regla, su caso falla.
"""

from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
import yaml
from sqlalchemy import Engine, text
from sqlmodel import Session

from application.casos_uso.atender_consulta import AtenderConsulta
from domain.catalogo import Catalogo, DatosConsulta, Termino, TomaMedicamento
from domain.conocimiento import ConocimientoMotor
from domain.evaluacion import Cifra, EvaluacionMotor, TipoCifra
from domain.mensajes_sistema import TEXTO_COMBINACION_NO_CUBIERTA
from domain.nivel import Nivel
from fakes.catalogo import RegistroConsultaEnMemoria
from infrastructure.db.postgres_catalogo_repository import PostgresCatalogoRepository
from infrastructure.db.postgres_conocimiento_repository import PostgresConocimientoRepository
from infrastructure.inference.motor_clips import FabricaEntornoMotor, MotorClips

pytestmark = pytest.mark.aceptacion

BIBLIOTECA: dict[str, Any] = yaml.safe_load(
    (Path(__file__).parent / "casos_motor.yaml").read_text(encoding="utf-8")
)
CASOS: list[dict[str, Any]] = BIBLIOTECA["casos"]
NO_VERIFICADOS: list[dict[str, Any]] = BIBLIOTECA["no_verificados"]
VERIFICADOS: list[dict[str, Any]] = BIBLIOTECA["verificados"]
SEGUNDO_AINE = "SEGUNDO_AINE_PRUEBA"
SIN_LIMITE = "SIN_LIMITE_PRUEBA"


@pytest.fixture(scope="module")
def conocimiento(engine_pruebas: Engine) -> ConocimientoMotor:
    return PostgresConocimientoRepository(engine_pruebas).obtener_conocimiento()


@pytest.fixture(scope="module")
def catalogo(engine_pruebas: Engine) -> Catalogo:
    return PostgresCatalogoRepository(engine_pruebas).obtener_catalogo()


def _termino(opciones: tuple[Termino, ...], codigo: str) -> Termino:
    (termino,) = [o for o in opciones if o.codigo == codigo]
    return termino


def datos_de(caso: dict[str, Any], catalogo: Catalogo) -> DatosConsulta:
    """Arma la consulta del caso con opciones reales del catálogo (falla si alguna no existe)."""
    tomas = []
    for codigo, mg, unidades, horas in caso["medicamentos"]:
        medicamento = catalogo.medicamento(codigo)
        assert medicamento is not None, codigo
        (presentacion,) = [
            p
            for p in medicamento.presentaciones
            if (p.mg, p.unidades_por_toma) == (Decimal(mg), unidades)
        ]
        tomas.append(TomaMedicamento(medicamento, presentacion, horas))
    return DatosConsulta(
        medicamentos=tuple(tomas),
        dias_tratamiento=caso["dias"],
        condiciones=tuple(_termino(catalogo.condiciones, c) for c in caso["condiciones"]),
        sintomas=tuple(_termino(catalogo.sintomas, s) for s in caso["sintomas"]),
        tratamientos=tuple(_termino(catalogo.tratamientos, t) for t in caso["tratamientos"]),
    )


def _evaluar(conocimiento: ConocimientoMotor, datos: DatosConsulta) -> EvaluacionMotor:
    return MotorClips(FabricaEntornoMotor(conocimiento)).evaluar(datos)


def _agregar_segundo_aine(sesion: Session) -> None:
    """N3-05 necesita dos AINE y el catálogo solo tiene ibuprofeno: se agrega uno de prueba en
    una transacción que se deshace (hueco de cobertura conocido, docs/motor-cinco-niveles.md)."""
    sesion.execute(
        text(
            """
            with pa as (
              insert into principio_activo (codigo, nombre) values ('AINE_PRUEBA', 'AINE de prueba')
              returning id
            ), med as (
              insert into medicamento (codigo, nombre, principio_activo_id, familia_id)
              select :codigo, 'Segundo AINE de prueba', pa.id, f.id
              from pa, familia f where f.codigo = 'AINE_NO_SELECTIVO'
              returning id
            )
            insert into presentacion (medicamento_id, mg, unidades_por_toma, intervalo_minimo_horas)
            select id, 250, 1, 8 from med
            """
        ),
        {"codigo": SEGUNDO_AINE},
    )


def _agregar_principio_activo_sin_limite(sesion: Session) -> None:
    """Un producto cuyo principio activo no tiene ninguna fila en limite_dosis, de una familia
    propia (ninguna regla lo nombra) e indicado para el dolor de cabeza: no hay conflicto, pero el
    nivel 3 no puede comparar la dosis. Se deshace al terminar la prueba."""
    sesion.execute(
        text(
            """
            with pa as (
              insert into principio_activo (codigo, nombre)
              values ('PA_SIN_LIMITE_PRUEBA', 'Principio activo de prueba sin límite')
              returning id
            ), fam as (
              insert into familia (codigo, nombre)
              values ('FAMILIA_SIN_LIMITE_PRUEBA', 'Familia de prueba') returning id
            ), med as (
              insert into medicamento (codigo, nombre, principio_activo_id, familia_id)
              select :codigo, 'Producto de prueba sin límite', pa.id, fam.id from pa, fam
              returning id
            ), pres as (
              insert into presentacion (medicamento_id, mg, unidades_por_toma,
                                        intervalo_minimo_horas)
              select id, 100, 1, 8 from med returning medicamento_id
            )
            insert into indicacion (medicamento_id, sintoma_id)
            select pres.medicamento_id, s.id from pres, sintoma s where s.codigo = 'DOLOR_CABEZA'
            """
        ),
        {"codigo": SIN_LIMITE},
    )


def test_la_biblioteca_cubre_las_34_reglas(conocimiento: ConocimientoMotor) -> None:
    assert len(CASOS) == 34
    assert sorted(c["codigo"] for c in CASOS) == sorted(r.codigo for r in conocimiento.reglas)


@pytest.mark.parametrize("caso", CASOS, ids=[c["codigo"] for c in CASOS])
def test_caso_de_aceptacion(
    caso: dict[str, Any],
    conocimiento: ConocimientoMotor,
    catalogo: Catalogo,
    engine_pruebas: Engine,
    sesion_rollback: Session,
) -> None:
    if any(m[0] == SEGUNDO_AINE for m in caso["medicamentos"]):
        _agregar_segundo_aine(sesion_rollback)
        conexion = sesion_rollback.connection()
        conocimiento = PostgresConocimientoRepository(conexion).obtener_conocimiento()
        catalogo = PostgresCatalogoRepository(conexion).obtener_catalogo()

    evaluacion = _evaluar(conocimiento, datos_de(caso, catalogo))

    propios = [h for h in evaluacion.hallazgos if h.codigo == caso["codigo"]]
    assert propios, f"{caso['codigo']} no se disparó con su caso mínimo"
    assert {h.nivel for h in propios} == {Nivel(caso["nivel"])}
    assert all(list(h.mensajes) == caso["mensajes"] for h in propios)
    assert evaluacion.resolucion.nivel.severidad >= Nivel(caso["nivel"]).severidad
    # El texto de la biblioteca es el vigente en regla_mensaje (versión aprobada más reciente).
    with engine_pruebas.connect() as conexion:
        vigentes = (
            conexion.execute(
                text(
                    "select m.texto from regla_mensaje m join regla r on r.id = m.regla_id "
                    "where r.id = :id order by m.orden"
                ),
                {"id": propios[0].regla_id},
            )
            .scalars()
            .all()
        )
    assert vigentes == caso["mensajes"]


@pytest.mark.parametrize("caso", NO_VERIFICADOS, ids=[c["id"] for c in NO_VERIFICADOS])
def test_principio_activo_sin_limite_deriva_sin_verificar(
    caso: dict[str, Any], sesion_rollback: Session
) -> None:
    """Un principio activo sin fila en limite_dosis NO orienta aunque no haya conflictos: no se
    verificó nada, así que la salvaguarda de verificación lo nombra y eleva a DERIVAR. No es «sin
    regla»: da un Derivar con una razón concreta (criterio de seguridad del sistema)."""
    _agregar_principio_activo_sin_limite(sesion_rollback)
    conexion = sesion_rollback.connection()
    conocimiento = PostgresConocimientoRepository(conexion).obtener_conocimiento()
    catalogo = PostgresCatalogoRepository(conexion).obtener_catalogo()
    motor = MotorClips(FabricaEntornoMotor(conocimiento))

    resultado = AtenderConsulta(motor, RegistroConsultaEnMemoria()).ejecutar(
        datos_de(caso, catalogo)
    )

    evaluacion = resultado.evaluacion
    assert evaluacion.abstraccion.verificacion_completa is False
    assert evaluacion.resolucion.sintomas_no_cubiertos == ()  # el síntoma sí está indicado
    assert evaluacion.resolucion.medicamentos_no_verificados == (SIN_LIMITE,)
    assert (evaluacion.resolucion.nivel, evaluacion.resolucion.sin_regla) == (
        Nivel.DERIVAR,
        False,
    )
    assert evaluacion.hallazgos == ()  # ninguna regla de la base ni N5-01
    assert [m.texto for m in resultado.mensajes_sistema] == [
        "De Producto de prueba sin límite no se conocen todavía sus límites de dosis en la base "
        "de conocimiento validada. Consulte a un médico o farmacéutico."
    ]
    assert resultado.mensajes_sistema[0].pendiente_aprobacion is True


@pytest.mark.parametrize("caso", VERIFICADOS, ids=[c["id"] for c in VERIFICADOS])
def test_uso_correcto_verificado_orienta_solo_con_n5_01(
    caso: dict[str, Any], conocimiento: ConocimientoMotor, catalogo: Catalogo
) -> None:
    motor = MotorClips(FabricaEntornoMotor(conocimiento))
    resultado = AtenderConsulta(motor, RegistroConsultaEnMemoria()).ejecutar(
        datos_de(caso, catalogo)
    )

    evaluacion = resultado.evaluacion
    assert (evaluacion.resolucion.nivel, evaluacion.resolucion.sin_regla) == (
        Nivel.ORIENTAR, False,
    )  # fmt: skip
    assert [(h.codigo, h.medicamento) for h in evaluacion.hallazgos] == [("N5-01", None)]
    assert resultado.mensajes_sistema == ()


def test_caso_benigno_orienta_con_n5_01(
    conocimiento: ConocimientoMotor, catalogo: Catalogo
) -> None:
    """Paracetamol 500 mg, una tableta cada 6 horas, dolor de cabeza, 1 día, sin condiciones."""
    caso = {
        "medicamentos": [["PARACETAMOL", 500, 1, 6]],
        "dias": 1,
        "condiciones": [],
        "sintomas": ["DOLOR_CABEZA"],
        "tratamientos": [],
    }

    evaluacion = _evaluar(conocimiento, datos_de(caso, catalogo))

    assert evaluacion.abstraccion.verificacion_completa is True
    assert (evaluacion.resolucion.nivel, evaluacion.resolucion.sin_regla) == (
        Nivel.ORIENTAR, False,
    )  # fmt: skip
    assert [h.codigo for h in evaluacion.hallazgos] == ["N5-01"]
    assert [(s.nivel_motor, s.desde, s.hasta, s.reglas) for s in evaluacion.resolucion.subidas] == [
        (5, None, Nivel.ORIENTAR, ("N5-01",))
    ]


def test_cetirizina_muestra_n2_16_y_n5_01_juntas(
    conocimiento: ConocimientoMotor, catalogo: Catalogo
) -> None:
    """N2-16 (somnolencia) es ORIENTAR: no es conflicto y convive con N5-01."""
    caso = {
        "medicamentos": [["CETIRIZINA", 10, 1, 24]],
        "dias": 1,
        "condiciones": [],
        "sintomas": ["CONGESTION"],
        "tratamientos": [],
    }

    evaluacion = _evaluar(conocimiento, datos_de(caso, catalogo))

    assert evaluacion.resolucion.nivel is Nivel.ORIENTAR
    assert sorted(h.codigo for h in evaluacion.hallazgos) == ["N2-16", "N5-01"]


def test_con_un_conflicto_n5_01_no_se_dispara(
    conocimiento: ConocimientoMotor, catalogo: Catalogo
) -> None:
    """Ibuprofeno con hipertensión: N2-03 (ADVERTIR) es conflicto."""
    caso = {
        "medicamentos": [["IBUPROFENO", 400, 1, 8]],
        "dias": 1,
        "condiciones": ["HIPERTENSION"],
        "sintomas": ["DOLOR_CABEZA"],
        "tratamientos": [],
    }

    evaluacion = _evaluar(conocimiento, datos_de(caso, catalogo))

    assert evaluacion.resolucion.nivel is Nivel.ADVERTIR
    assert [h.codigo for h in evaluacion.hallazgos] == ["N2-03"]


def test_composicion_tercera_edad_deriva(
    conocimiento: ConocimientoMotor, catalogo: Catalogo
) -> None:
    """Tercera edad, hipertensión, losartán, dolor de cabeza y fiebre; Paracetamol 500 mg x2 cada
    6 h, Panadol 500 mg cada 8 h e Ibuprofeno 600 mg cada 8 h, durante 5 días."""
    caso = {
        "medicamentos": [
            ["PARACETAMOL", 500, 2, 6],
            ["PANADOL", 500, 1, 8],
            ["IBUPROFENO", 600, 1, 8],
        ],
        "dias": 5,
        "condiciones": ["TERCERA_EDAD", "HIPERTENSION"],
        "sintomas": ["DOLOR_CABEZA", "FIEBRE"],
        "tratamientos": ["LOSARTAN"],
    }

    evaluacion = _evaluar(conocimiento, datos_de(caso, catalogo))

    paracetamol = evaluacion.abstraccion.principio_activo("PARACETAMOL")
    assert paracetamol is not None
    assert (paracetamol.mg_al_dia, paracetamol.umbral_mg) == (Decimal("5500"), Decimal("2250"))
    assert evaluacion.resolucion.nivel is Nivel.DERIVAR
    # N3-01 una vez por medicamento, con la dosis y el umbral de su principio activo.
    assert [(h.medicamento, h.cifras) for h in evaluacion.hallazgos if h.codigo == "N3-01"] == [
        (medicamento, (Cifra(TipoCifra.DOSIS_DIARIA, Decimal(dosis), pa),
                       Cifra(TipoCifra.UMBRAL, Decimal(umbral), pa)))
        for medicamento, pa, dosis, umbral in [
            ("PARACETAMOL", "PARACETAMOL", "5500", "2250"),
            ("PANADOL", "PARACETAMOL", "5500", "2250"),
            ("IBUPROFENO", "IBUPROFENO", "1800", "1200"),
        ]
    ]  # fmt: skip
    # La duplicación y los días no son de un medicamento concreto.
    assert {h.codigo for h in evaluacion.hallazgos_de(None)} == {"N3-02", "N4-01"}
    # El nivel subió de Advertir (nivel 2) a Derivar en el nivel 3.
    assert [(s.nivel_motor, s.desde, s.hasta) for s in evaluacion.resolucion.subidas] == [
        (2, None, Nivel.ADVERTIR),
        (3, Nivel.ADVERTIR, Nivel.DERIVAR),
    ]


def test_salvaguarda_por_sintoma_con_las_reglas_reales(
    conocimiento: ConocimientoMotor, catalogo: Catalogo
) -> None:
    """Paracetamol con dolor de cabeza y calambres: N4-04 no se dispara porque el dolor de cabeza
    sí está indicado, pero los calambres no pueden quedar en silencio (FR-020)."""
    caso = {
        "medicamentos": [["PARACETAMOL", 500, 1, 24]],
        "dias": 4,
        "condiciones": [],
        "sintomas": ["DOLOR_CABEZA", "CALAMBRES"],
        "tratamientos": [],
    }
    motor = MotorClips(FabricaEntornoMotor(conocimiento))

    resultado = AtenderConsulta(motor, RegistroConsultaEnMemoria()).ejecutar(
        datos_de(caso, catalogo)
    )

    evaluacion = resultado.evaluacion
    assert "N4-04" not in {h.codigo for h in evaluacion.hallazgos}
    assert {h.codigo for h in evaluacion.hallazgos} == {"N4-01"}  # Orientar: más de 3 días
    assert evaluacion.resolucion.nivel is Nivel.ADVERTIR  # elevado por la salvaguarda
    assert evaluacion.resolucion.sintomas_no_cubiertos == ("CALAMBRES",)
    assert [m.texto for m in resultado.mensajes_sistema] == [
        "«Calambres» no tiene orientación específica con Paracetamol en la base de conocimiento "
        "validada. Consulte a un médico o farmacéutico."
    ]
    assert resultado.mensajes_sistema[0].pendiente_aprobacion is True


def test_sin_reglas_salen_la_combinacion_y_despues_la_salvaguarda(
    conocimiento: ConocimientoMotor, catalogo: Catalogo
) -> None:
    """Paracetamol con dolor de cabeza y calambres, 1 día, sin condiciones: ninguna regla se
    dispara. Primero el mensaje de combinación no cubierta (no se evaluó nada); después la
    salvaguarda, que nombra el síntoma que queda fuera de la base."""
    caso = {
        "medicamentos": [["PARACETAMOL", 500, 1, 8]],
        "dias": 1,
        "condiciones": [],
        "sintomas": ["DOLOR_CABEZA", "CALAMBRES"],
        "tratamientos": [],
    }
    motor = MotorClips(FabricaEntornoMotor(conocimiento))

    resultado = AtenderConsulta(motor, RegistroConsultaEnMemoria()).ejecutar(
        datos_de(caso, catalogo)
    )

    resolucion = resultado.evaluacion.resolucion
    assert (resolucion.nivel, resolucion.sin_regla) == (Nivel.DERIVAR, True)
    assert resultado.evaluacion.hallazgos == ()
    assert [m.texto for m in resultado.mensajes_sistema] == [
        TEXTO_COMBINACION_NO_CUBIERTA,
        "«Calambres» no tiene orientación específica con Paracetamol en la base de conocimiento "
        "validada. Consulte a un médico o farmacéutico.",
    ]
    assert [m.pendiente_aprobacion for m in resultado.mensajes_sistema] == [False, True]

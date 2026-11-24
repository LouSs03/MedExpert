"""PostgresConsultaRepository (esquema v2) contra la base de pruebas, con transacción deshecha."""

from typing import Any

import pytest
from sqlalchemy import text
from sqlmodel import Session

from domain.catalogo import Catalogo, DatosConsulta, Termino, TomaMedicamento
from domain.consulta import Consulta
from domain.nivel import Nivel
from domain.vocabulario import HechosConsulta, Medicamento, Sintoma
from infrastructure.db.postgres_catalogo_repository import PostgresCatalogoRepository
from infrastructure.db.postgres_consulta_repository import PostgresConsultaRepository

pytestmark = pytest.mark.integration


def _catalogo(sesion: Session) -> Catalogo:
    return PostgresCatalogoRepository(sesion.connection()).obtener_catalogo()


def _filas(sesion: Session, sql: str, consulta_id: object) -> list[tuple[Any, ...]]:
    return [tuple(f) for f in sesion.execute(text(sql), {"id": consulta_id}).all()]


def _toma(catalogo: Catalogo, codigo: str, indice: int, frecuencia: int) -> TomaMedicamento:
    medicamento = catalogo.medicamento(codigo)
    assert medicamento is not None
    return TomaMedicamento(medicamento, medicamento.presentaciones[indice], frecuencia)


def _termino(opcion: Termino | None) -> Termino:
    assert opcion is not None
    return opcion


def _contar_consultas(sesion: Session) -> int:
    total: int = sesion.execute(text("select count(*) from consulta")).scalar_one()
    return total


def test_registra_la_consulta_y_todas_sus_filas_hijas(sesion_rollback: Session) -> None:
    catalogo = _catalogo(sesion_rollback)
    # Paracetamol y Panadol juntos: productos distintos, mismo principio activo (N3-02).
    datos = DatosConsulta(
        medicamentos=(
            _toma(catalogo, "PARACETAMOL", 1, 8),
            _toma(catalogo, "PANADOL", 0, 6),
        ),
        dias_tratamiento=4,
        condiciones=(
            _termino(catalogo.condicion("EMBARAZO")),
            _termino(catalogo.condicion("ALERGIA_LACTOSA")),
        ),
        sintomas=(_termino(catalogo.sintoma("FIEBRE")), _termino(catalogo.sintoma("DOLOR_CABEZA"))),
        tratamientos=(_termino(catalogo.tratamiento("LOSARTAN")),),
    )

    consulta_id = PostgresConsultaRepository(sesion_rollback).registrar(datos)

    (cabecera,) = _filas(
        sesion_rollback,
        "select dias_tratamiento, nivel_resultado, sin_regla, creado_en is not null "
        "from consulta where id = :id",
        consulta_id,
    )
    assert cabecera == (4, None, False, True)
    medicamentos = _filas(
        sesion_rollback,
        "select medicamento_id, presentacion_id, unidades, frecuencia_horas "
        "from consulta_medicamento where consulta_id = :id order by id",
        consulta_id,
    )
    assert medicamentos == [
        (t.medicamento.id, t.presentacion.id, t.unidades, t.frecuencia_horas)
        for t in datos.medicamentos
    ]
    for tabla, columna, esperados in [
        ("consulta_sintoma", "sintoma_id", datos.sintomas),
        ("consulta_condicion", "condicion_id", datos.condiciones),
        ("consulta_tratamiento", "tratamiento_id", datos.tratamientos),
    ]:
        guardados = _filas(
            sesion_rollback,
            f"select {columna} from {tabla} where consulta_id = :id order by 1",
            consulta_id,
        )
        assert [f[0] for f in guardados] == sorted(t.id for t in esperados), tabla
    assert _filas(
        sesion_rollback,
        "select count(*) from consulta_regla_disparada where consulta_id = :id",
        consulta_id,
    ) == [(0,)]


def test_registra_una_consulta_solo_con_medicamento(sesion_rollback: Session) -> None:
    catalogo = _catalogo(sesion_rollback)
    datos = DatosConsulta((_toma(catalogo, "CETIRIZINA", 0, 24),), dias_tratamiento=1)

    consulta_id = PostgresConsultaRepository(sesion_rollback).registrar(datos)

    for tabla in ("consulta_sintoma", "consulta_condicion", "consulta_tratamiento"):
        assert _filas(
            sesion_rollback, f"select count(*) from {tabla} where consulta_id = :id", consulta_id
        ) == [(0,)]
    assert (
        len(
            _filas(
                sesion_rollback,
                "select 1 from consulta_medicamento where consulta_id = :id",
                consulta_id,
            )
        )
        == 1
    )


def test_registro_atomico_si_falla_una_tabla_hija(sesion_rollback: Session) -> None:
    catalogo = _catalogo(sesion_rollback)
    inexistente = Termino(30_000, "NO_EXISTE", "No existe")
    datos = DatosConsulta(
        (_toma(catalogo, "PARACETAMOL", 0, 6),), dias_tratamiento=2, sintomas=(inexistente,)
    )
    antes = _contar_consultas(sesion_rollback)

    with pytest.raises(Exception) as error:
        PostgresConsultaRepository(sesion_rollback).registrar(datos)

    assert "IntegrityError" in type(error.value).__name__
    assert _contar_consultas(sesion_rollback) == antes


def test_guardar_del_motor_anterior_escribe_en_el_esquema_v2(sesion_rollback: Session) -> None:
    catalogo = _catalogo(sesion_rollback)
    ibuprofeno = catalogo.medicamento("IBUPROFENO")
    fiebre = catalogo.sintoma("FIEBRE")
    assert ibuprofeno is not None and fiebre is not None
    consulta = Consulta(
        hechos=HechosConsulta(
            Medicamento(ibuprofeno.id, ibuprofeno.codigo, ibuprofeno.nombre),
            frozenset({Sintoma(fiebre.id, fiebre.codigo, fiebre.nombre)}),
            frozenset(),
        ),
        nivel=Nivel.DERIVAR,
        sin_regla=True,
        reglas_disparadas=(),
    )

    consulta_id = PostgresConsultaRepository(sesion_rollback).guardar(consulta)

    assert _filas(
        sesion_rollback,
        "select dias_tratamiento, nivel_resultado, sin_regla from consulta where id = :id",
        consulta_id,
    ) == [(None, "DERIVAR", True)]
    assert _filas(
        sesion_rollback,
        "select medicamento_id, presentacion_id from consulta_medicamento where consulta_id = :id",
        consulta_id,
    ) == [(ibuprofeno.id, None)]

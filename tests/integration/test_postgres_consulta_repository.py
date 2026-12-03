"""PostgresConsultaRepository (esquema v2) contra la base de pruebas, con transacción deshecha."""

from typing import Any

import pytest
from sqlalchemy import text
from sqlmodel import Session

from domain.catalogo import Catalogo, DatosConsulta, Termino, TomaMedicamento
from domain.evaluacion import Resolucion
from domain.nivel import Nivel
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


def _ids_de(sesion: Session, *codigos: str) -> tuple[int, ...]:
    """Ids de reglas reales (versión aprobada vigente), en el orden pedido."""
    filas = dict(
        sesion.execute(
            text("select codigo, max(id) from regla where estado = 'aprobada' group by codigo")
        ).all()
    )
    return tuple(filas[c] for c in codigos)


SIN_REGLA = Resolucion(Nivel.DERIVAR, True, ())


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

    orden = _ids_de(sesion_rollback, "N3-02", "N2-13", "N4-01")
    resolucion = Resolucion(Nivel.DERIVAR, False, orden)

    consulta_id = PostgresConsultaRepository(sesion_rollback).registrar(datos, resolucion)

    (cabecera,) = _filas(
        sesion_rollback,
        "select dias_tratamiento, nivel_resultado, sin_regla, creado_en is not null "
        "from consulta where id = :id",
        consulta_id,
    )
    assert cabecera == (4, "DERIVAR", False, True)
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
    # Las reglas disparadas, con el orden de presentación que resolvió el nivel 5.
    assert _filas(
        sesion_rollback,
        "select regla_id, orden from consulta_regla_disparada where consulta_id = :id "
        "order by orden",
        consulta_id,
    ) == [(orden[0], 1), (orden[1], 2), (orden[2], 3)]


def test_registra_una_consulta_solo_con_medicamento(sesion_rollback: Session) -> None:
    catalogo = _catalogo(sesion_rollback)
    datos = DatosConsulta((_toma(catalogo, "CETIRIZINA", 0, 24),), dias_tratamiento=1)

    consulta_id = PostgresConsultaRepository(sesion_rollback).registrar(datos, SIN_REGLA)

    assert _filas(
        sesion_rollback,
        "select nivel_resultado, sin_regla from consulta where id = :id",
        consulta_id,
    ) == [("DERIVAR", True)]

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
        PostgresConsultaRepository(sesion_rollback).registrar(datos, SIN_REGLA)

    assert "IntegrityError" in type(error.value).__name__
    assert _contar_consultas(sesion_rollback) == antes

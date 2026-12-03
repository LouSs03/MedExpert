"""PostgresCatalogoRepository contra la base de pruebas: el catálogo sale de la base."""

from collections import defaultdict
from typing import Any

import pytest
from sqlalchemy import Engine, text
from sqlmodel import Session

from infrastructure.db.postgres_catalogo_repository import PostgresCatalogoRepository

pytestmark = pytest.mark.integration


def _consulta(origen: Any, sql: str) -> list[tuple[Any, ...]]:
    return [tuple(f) for f in origen.execute(text(sql)).all()]


def test_el_catalogo_coincide_con_las_tablas(engine_pruebas: Engine) -> None:
    catalogo = PostgresCatalogoRepository(engine_pruebas).obtener_catalogo()

    with engine_pruebas.connect() as conexion:
        for tabla, opciones in [
            ("medicamento", catalogo.medicamentos),
            ("condicion", catalogo.condiciones),
            ("sintoma", catalogo.sintomas),
            ("tratamiento", catalogo.tratamientos),
        ]:
            filas = _consulta(conexion, f"select id, codigo, nombre from {tabla} order by id")
            assert [(o.id, o.codigo, o.nombre) for o in opciones] == filas, tabla

        presentaciones: dict[int, list[tuple[Any, ...]]] = defaultdict(list)
        for medicamento_id, *resto in _consulta(
            conexion,
            "select medicamento_id, id, mg, unidades_por_toma, intervalo_minimo_horas "
            "from presentacion order by medicamento_id, id",
        ):
            presentaciones[medicamento_id].append(tuple(resto))
        reglas = _consulta(
            conexion, "select count(distinct codigo) from regla where estado = 'aprobada'"
        )

    for m in catalogo.medicamentos:
        assert [
            (p.id, p.mg, p.unidades_por_toma, p.intervalo_minimo_horas) for p in m.presentaciones
        ] == presentaciones[m.id], m.codigo
    assert PostgresCatalogoRepository(engine_pruebas).contar_reglas_aprobadas() == reglas[0][0]


def test_enfermedad_renal_llega_sola_desde_la_tabla_condicion(engine_pruebas: Engine) -> None:
    catalogo = PostgresCatalogoRepository(engine_pruebas).obtener_catalogo()

    assert "ENFERMEDAD_RENAL" in {c.codigo for c in catalogo.otras_condiciones}
    assert all(c.codigo.startswith("ALERGIA_") for c in catalogo.alergias)


def test_una_opcion_nueva_en_la_base_aparece_en_el_catalogo(sesion_rollback: Session) -> None:
    sesion_rollback.execute(
        text("insert into sintoma (codigo, nombre) values ('SINTOMA_PRUEBA', 'Síntoma de prueba')")
    )

    catalogo = PostgresCatalogoRepository(sesion_rollback.connection()).obtener_catalogo()

    assert "SINTOMA_PRUEBA" in {s.codigo for s in catalogo.sintomas}

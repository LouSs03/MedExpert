"""Adaptador de CatalogoRepository sobre PostgreSQL (esquema v2; independiente del proveedor)."""

from collections import defaultdict

from sqlalchemy import Connection, Engine, func
from sqlmodel import Session, col, select

from domain.catalogo import Catalogo, MedicamentoCatalogo, Presentacion, Termino
from infrastructure.db.modelos import (
    CondicionTabla,
    MedicamentoTabla,
    PresentacionTabla,
    ReglaTabla,
    SintomaTabla,
    TratamientoTabla,
)


class PostgresCatalogoRepository:
    """Lee las opciones del formulario; nunca escribe.

    Acepta un Engine o una Connection: con una Connection, las lecturas ocurren dentro de su
    transacción (lo usan las pruebas que insertan datos y luego los deshacen).
    """

    def __init__(self, origen: Engine | Connection) -> None:
        self._origen = origen

    def obtener_catalogo(self) -> Catalogo:
        """Devuelve el catálogo ordenado por id, con las presentaciones de cada medicamento."""
        with Session(self._origen) as sesion:
            presentaciones: dict[int, list[Presentacion]] = defaultdict(list)
            for p in sesion.exec(
                select(PresentacionTabla).order_by(
                    col(PresentacionTabla.medicamento_id), col(PresentacionTabla.id)
                )
            ):
                presentaciones[p.medicamento_id].append(
                    Presentacion(p.id, p.mg, p.unidades_por_toma, p.intervalo_minimo_horas)
                )
            medicamentos = tuple(
                MedicamentoCatalogo(m.id, m.codigo, m.nombre, tuple(presentaciones[m.id]))
                for m in sesion.exec(select(MedicamentoTabla).order_by(col(MedicamentoTabla.id)))
            )
            condiciones = tuple(
                Termino(c.id, c.codigo, c.nombre)
                for c in sesion.exec(select(CondicionTabla).order_by(col(CondicionTabla.id)))
            )
            sintomas = tuple(
                Termino(s.id, s.codigo, s.nombre)
                for s in sesion.exec(select(SintomaTabla).order_by(col(SintomaTabla.id)))
            )
            tratamientos = tuple(
                Termino(t.id, t.codigo, t.nombre)
                for t in sesion.exec(select(TratamientoTabla).order_by(col(TratamientoTabla.id)))
            )
        return Catalogo(medicamentos, condiciones, sintomas, tratamientos)

    def contar_reglas_aprobadas(self) -> int:
        """Cuenta las reglas distintas (por código) que tienen alguna versión aprobada."""
        with Session(self._origen) as sesion:
            total = sesion.exec(
                select(func.count(func.distinct(ReglaTabla.codigo))).where(
                    col(ReglaTabla.estado) == "aprobada"
                )
            ).one()
        return int(total)

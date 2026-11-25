"""Registro de consultas sobre PostgreSQL (esquema v2; independiente del proveedor).

En el esquema v2 la consulta ya no guarda el medicamento: cada medicamento es una fila de
`consulta_medicamento`.
"""

from collections.abc import Sequence
from typing import Any
from uuid import UUID

from sqlalchemy import insert
from sqlmodel import Session, col

from domain.catalogo import DatosConsulta
from domain.evaluacion import Resolucion
from infrastructure.db.modelos import (
    ConsultaCondicionTabla,
    ConsultaMedicamentoTabla,
    ConsultaReglaDisparadaTabla,
    ConsultaSintomaTabla,
    ConsultaTabla,
    ConsultaTratamientoTabla,
)


class PostgresConsultaRepository:
    """Registra cada consulta (sin datos personales) en una sola transacción."""

    def __init__(self, sesion: Session) -> None:
        self._sesion = sesion

    def _insertar(self, tabla: type[Any], filas: Sequence[dict[str, Any]]) -> None:
        if filas:
            self._sesion.execute(insert(tabla), list(filas))

    def _nueva_consulta(self, **valores: Any) -> UUID:
        consulta_id: UUID = self._sesion.execute(
            insert(ConsultaTabla).values(**valores).returning(col(ConsultaTabla.id))
        ).scalar_one()
        return consulta_id

    def registrar(self, datos: DatosConsulta, resolucion: Resolucion) -> UUID:
        """Inserta la consulta con su nivel, sus filas hijas y las reglas disparadas en orden."""
        try:
            consulta_id = self._nueva_consulta(
                dias_tratamiento=datos.dias_tratamiento,
                nivel_resultado=resolucion.nivel.value,
                sin_regla=resolucion.sin_regla,
            )
            self._insertar(
                ConsultaMedicamentoTabla,
                [
                    {
                        "consulta_id": consulta_id,
                        "medicamento_id": t.medicamento.id,
                        "presentacion_id": t.presentacion.id,
                        "unidades": t.unidades,
                        "frecuencia_horas": t.frecuencia_horas,
                    }
                    for t in datos.medicamentos
                ],
            )
            self._insertar(
                ConsultaSintomaTabla,
                [{"consulta_id": consulta_id, "sintoma_id": s.id} for s in datos.sintomas],
            )
            self._insertar(
                ConsultaCondicionTabla,
                [{"consulta_id": consulta_id, "condicion_id": c.id} for c in datos.condiciones],
            )
            self._insertar(
                ConsultaTratamientoTabla,
                [{"consulta_id": consulta_id, "tratamiento_id": t.id} for t in datos.tratamientos],
            )
            self._insertar(
                ConsultaReglaDisparadaTabla,
                [
                    {"consulta_id": consulta_id, "regla_id": regla_id, "orden": orden}
                    for orden, regla_id in enumerate(resolucion.reglas_en_orden, start=1)
                ],
            )
            self._sesion.commit()
        except Exception:
            self._sesion.rollback()
            raise
        return consulta_id

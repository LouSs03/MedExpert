"""Adaptador de ConocimientoRepository sobre PostgreSQL (esquema v2)."""

from collections import defaultdict
from decimal import Decimal
from typing import Any

from sqlalchemy import Connection, Engine, text
from sqlmodel import Session, col, select

from domain.catalogo import Presentacion
from domain.conocimiento import (
    ConocimientoMotor,
    ContextoCondicion,
    Indicacion,
    InformacionUso,
    LimiteDosis,
    MedicamentoFarmacologico,
)
from domain.nivel import Nivel
from domain.regla_motor import Premisa, ReglaMotor, TipoPremisa
from infrastructure.db.modelos import (
    CondicionTabla,
    FamiliaTabla,
    IndicacionTabla,
    LimiteContextoCondicionTabla,
    LimiteDosisTabla,
    MedicamentoInformacionTabla,
    MedicamentoTabla,
    PresentacionTabla,
    PrincipioActivoTabla,
    SintomaTabla,
)

SQL_REGLAS = text(
    """
    select r.id, v.codigo, v.version, v.nivel_motor, v.tipo, v.nivel_resultado,
           v.especificidad, v.premisas, v.mensajes
    from v_reglas_motor v
    join regla r on r.codigo = v.codigo and r.version = v.version
    order by v.nivel_motor, v.codigo
    """
)
"""Versión aprobada vigente de cada regla (la vista) con su id, que usa consulta_regla_disparada."""


def _premisa(fila: dict[str, Any]) -> Premisa:
    valor = fila.get("valor")
    return Premisa(
        tipo=TipoPremisa(fila["tipo"]),
        codigo=fila.get("codigo"),
        operador=fila.get("operador"),
        valor=None if valor is None else Decimal(str(valor)),
        unidad=fila.get("unidad"),
    )


class PostgresConocimientoRepository:
    """Lee el conocimiento de referencia del motor; nunca escribe.

    Acepta un Engine o una Connection: con una Connection, las lecturas ocurren dentro de su
    transacción (lo usan las pruebas que insertan datos y luego los deshacen).
    """

    def __init__(self, origen: Engine | Connection) -> None:
        self._origen = origen

    def obtener_conocimiento(self) -> ConocimientoMotor:
        """Devuelve productos, límites, contextos, indicaciones, reglas e información de uso."""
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
                MedicamentoFarmacologico(
                    m.codigo,
                    pa.codigo,
                    familia.codigo,
                    tuple(presentaciones[m.id]),
                    pa.nombre,
                    familia.nombre,
                )
                for m, pa, familia in sesion.exec(
                    select(MedicamentoTabla, PrincipioActivoTabla, FamiliaTabla)
                    .join(
                        PrincipioActivoTabla,
                        col(PrincipioActivoTabla.id) == col(MedicamentoTabla.principio_activo_id),
                    )
                    .join(FamiliaTabla, col(FamiliaTabla.id) == col(MedicamentoTabla.familia_id))
                    .order_by(col(MedicamentoTabla.id))
                )
            )
            limites = tuple(
                LimiteDosis(
                    pa, limite.contexto, limite.mg_max_automedicacion, limite.intervalo_minimo_horas
                )
                for limite, pa in sesion.exec(
                    select(LimiteDosisTabla, PrincipioActivoTabla.codigo)
                    .join(
                        PrincipioActivoTabla,
                        col(PrincipioActivoTabla.id) == col(LimiteDosisTabla.principio_activo_id),
                    )
                    .order_by(col(PrincipioActivoTabla.codigo), col(LimiteDosisTabla.contexto))
                )
            )
            contextos = tuple(
                ContextoCondicion(contexto, condicion)
                for contexto, condicion in sesion.exec(
                    select(LimiteContextoCondicionTabla.contexto, CondicionTabla.codigo)
                    .join(
                        CondicionTabla,
                        col(CondicionTabla.id) == col(LimiteContextoCondicionTabla.condicion_id),
                    )
                    .order_by(
                        col(LimiteContextoCondicionTabla.contexto), col(CondicionTabla.codigo)
                    )
                )
            )
            indicaciones = tuple(
                Indicacion(medicamento, sintoma)
                for medicamento, sintoma in sesion.exec(
                    select(MedicamentoTabla.codigo, SintomaTabla.codigo)
                    .select_from(IndicacionTabla)
                    .join(
                        MedicamentoTabla,
                        col(MedicamentoTabla.id) == col(IndicacionTabla.medicamento_id),
                    )
                    .join(SintomaTabla, col(SintomaTabla.id) == col(IndicacionTabla.sintoma_id))
                    .order_by(col(MedicamentoTabla.codigo), col(SintomaTabla.codigo))
                )
            )
            reglas = tuple(
                ReglaMotor(
                    id=f["id"],
                    codigo=f["codigo"],
                    version=f["version"],
                    nivel_motor=f["nivel_motor"],
                    tipo=f["tipo"],
                    nivel=Nivel(f["nivel_resultado"]),
                    especificidad=f["especificidad"],
                    premisas=tuple(_premisa(p) for p in f["premisas"]),
                    mensajes=tuple(f["mensajes"]),
                )
                for f in sesion.execute(SQL_REGLAS).mappings()
            )
            informacion = tuple(
                InformacionUso(medicamento, i.orden, i.texto, i.fuente)
                for i, medicamento in sesion.exec(
                    select(MedicamentoInformacionTabla, MedicamentoTabla.codigo)
                    .join(
                        MedicamentoTabla,
                        col(MedicamentoTabla.id) == col(MedicamentoInformacionTabla.medicamento_id),
                    )
                    .order_by(
                        col(MedicamentoInformacionTabla.medicamento_id),
                        col(MedicamentoInformacionTabla.orden),
                    )
                )
            )
        return ConocimientoMotor(
            medicamentos, limites, contextos, indicaciones, reglas, informacion
        )

"""Conocimiento con el que razona el motor (esquema v2).

Se lee de la base al arrancar: principio activo y familia de cada producto, sus presentaciones,
los límites de dosis por contexto, qué condiciones activan cada contexto, para qué síntomas está
indicado cada producto y las reglas aprobadas vigentes. Aquí no hay ningún dato escrito a mano.

También la información de uso de cada producto (medicamento_informacion), que el motor no usa: la
página de resultado la muestra solo cuando el nivel final es ORIENTAR.
"""

from dataclasses import dataclass
from decimal import Decimal

from domain.catalogo import Presentacion
from domain.regla_motor import ReglaMotor

CONTEXTO_GENERAL = "GENERAL"
"""Contexto de límite que aplica siempre, además de los que activan las condiciones."""


@dataclass(frozen=True)
class MedicamentoFarmacologico:
    """Producto con su principio activo, su familia y sus presentaciones."""

    codigo: str
    principio_activo: str
    familia: str
    presentaciones: tuple[Presentacion, ...]
    nombre_principio_activo: str = ""
    nombre_familia: str = ""


@dataclass(frozen=True)
class LimiteDosis:
    """Fila de limite_dosis: tope diario de automedicación e intervalo mínimo en un contexto."""

    principio_activo: str
    contexto: str
    mg_max_automedicacion: Decimal | None
    intervalo_minimo_horas: int | None


@dataclass(frozen=True)
class ContextoCondicion:
    """Fila de limite_contexto_condicion: la condición activa ese contexto de límite."""

    contexto: str
    condicion: str


@dataclass(frozen=True)
class Indicacion:
    """Fila de indicacion: el producto está indicado para ese síntoma."""

    medicamento: str
    sintoma: str


@dataclass(frozen=True)
class InformacionUso:
    """Fila de medicamento_informacion: cómo tomar el producto, con la fuente del texto."""

    medicamento: str
    orden: int
    texto: str
    fuente: str


@dataclass(frozen=True)
class ConocimientoMotor:
    """Todo el conocimiento de referencia con el que razona el motor."""

    medicamentos: tuple[MedicamentoFarmacologico, ...]
    limites: tuple[LimiteDosis, ...]
    contextos: tuple[ContextoCondicion, ...]
    indicaciones: tuple[Indicacion, ...]
    reglas: tuple[ReglaMotor, ...] = ()
    informacion: tuple[InformacionUso, ...] = ()

    def informacion_de(self, medicamento: str) -> tuple[InformacionUso, ...]:
        """Información de uso de un producto, en su orden."""
        return tuple(
            sorted(
                (i for i in self.informacion if i.medicamento == medicamento), key=lambda i: i.orden
            )
        )

    def nombres(self) -> dict[str, str]:
        """Nombre visible de cada principio activo y familia, por código (para la página)."""
        nombres = {m.principio_activo: m.nombre_principio_activo for m in self.medicamentos}
        nombres |= {m.familia: m.nombre_familia for m in self.medicamentos}
        return {codigo: nombre for codigo, nombre in nombres.items() if nombre}

    def __post_init__(self) -> None:
        """Comprueba que no se repita ningún producto ni ninguna regla."""
        codigos = [m.codigo for m in self.medicamentos]
        if len(set(codigos)) != len(codigos):
            raise ValueError("Hay productos repetidos en el conocimiento del motor.")
        reglas = [r.codigo for r in self.reglas]
        if len(set(reglas)) != len(reglas):
            raise ValueError("Hay reglas repetidas en el conocimiento del motor.")

"""Catálogo del formulario de consulta (esquema v2) y los datos de una consulta enviada.

El catálogo se lee siempre de la base (medicamento, presentacion, condicion, sintoma,
tratamiento): aquí no hay ninguna opción escrita a mano. Lo único fijo son las frecuencias
candidatas que ofrece el formulario, y de ellas solo se muestran las que respetan el intervalo
mínimo de la presentación elegida.
"""

from collections.abc import Iterable
from dataclasses import dataclass
from decimal import Decimal

FRECUENCIAS_HORAS = (4, 6, 8, 12, 24)
"""Frecuencias candidatas («cada N horas») entre las que el formulario elige las permitidas."""

PREFIJO_ALERGIA = "ALERGIA_"
"""Las condiciones cuyo código empieza así se preguntan como alergias."""


@dataclass(frozen=True)
class Termino:
    """Opción de un catálogo simple (condición, síntoma o tratamiento)."""

    id: int
    codigo: str
    nombre: str


@dataclass(frozen=True)
class Presentacion:
    """Dosis por toma de un medicamento: miligramos, unidades por toma e intervalo mínimo."""

    id: int
    mg: Decimal
    unidades_por_toma: int
    intervalo_minimo_horas: int

    @property
    def frecuencias(self) -> tuple[int, ...]:
        """Frecuencias candidatas iguales o mayores al intervalo mínimo de esta presentación."""
        return tuple(h for h in FRECUENCIAS_HORAS if h >= self.intervalo_minimo_horas)


@dataclass(frozen=True)
class MedicamentoCatalogo:
    """Producto que se puede elegir en el formulario, con sus presentaciones."""

    id: int
    codigo: str
    nombre: str
    presentaciones: tuple[Presentacion, ...]

    def presentacion(self, presentacion_id: int) -> Presentacion | None:
        """Devuelve la presentación de este medicamento con ese id, o None si no es suya."""
        return next((p for p in self.presentaciones if p.id == presentacion_id), None)

    @property
    def frecuencias(self) -> tuple[int, ...]:
        """Frecuencias admitidas por alguna de sus presentaciones (antes de elegir la dosis)."""
        return tuple(
            h for h in FRECUENCIAS_HORAS if any(h in p.frecuencias for p in self.presentaciones)
        )


def _por_codigo[T: (Termino, MedicamentoCatalogo)](opciones: Iterable[T]) -> dict[str, T]:
    return {o.codigo: o for o in opciones}


@dataclass(frozen=True)
class Catalogo:
    """Opciones del formulario, en el orden en que se muestran (por id de la base)."""

    medicamentos: tuple[MedicamentoCatalogo, ...]
    condiciones: tuple[Termino, ...]
    sintomas: tuple[Termino, ...]
    tratamientos: tuple[Termino, ...]

    @property
    def alergias(self) -> tuple[Termino, ...]:
        """Condiciones que son alergias (código con el prefijo ALERGIA_)."""
        return tuple(c for c in self.condiciones if c.codigo.startswith(PREFIJO_ALERGIA))

    @property
    def otras_condiciones(self) -> tuple[Termino, ...]:
        """Condiciones que no son alergias."""
        return tuple(c for c in self.condiciones if not c.codigo.startswith(PREFIJO_ALERGIA))

    def medicamento(self, codigo: str) -> MedicamentoCatalogo | None:
        """Devuelve el medicamento con ese código, o None si no está en el catálogo."""
        return _por_codigo(self.medicamentos).get(codigo)

    def condicion(self, codigo: str) -> Termino | None:
        """Devuelve la condición con ese código, o None."""
        return _por_codigo(self.condiciones).get(codigo)

    def sintoma(self, codigo: str) -> Termino | None:
        """Devuelve el síntoma con ese código, o None."""
        return _por_codigo(self.sintomas).get(codigo)

    def tratamiento(self, codigo: str) -> Termino | None:
        """Devuelve el tratamiento con ese código, o None."""
        return _por_codigo(self.tratamientos).get(codigo)


@dataclass(frozen=True)
class TomaMedicamento:
    """Un medicamento de la consulta con la dosis por toma y la frecuencia elegidas."""

    medicamento: MedicamentoCatalogo
    presentacion: Presentacion
    frecuencia_horas: int

    def __post_init__(self) -> None:
        """Comprueba que la dosis sea del medicamento y que la frecuencia se haya ofrecido."""
        if self.medicamento.presentacion(self.presentacion.id) != self.presentacion:
            raise ValueError("La dosis elegida no corresponde al medicamento.")
        if self.frecuencia_horas not in self.presentacion.frecuencias:
            raise ValueError("La frecuencia elegida no se ofrece para esa dosis.")

    @property
    def unidades(self) -> int:
        """Unidades por toma de la presentación elegida."""
        return self.presentacion.unidades_por_toma


@dataclass(frozen=True)
class DatosConsulta:
    """Lo que la persona indicó en el formulario; se registra sin datos personales.

    Los días solo se comprueban como dato completo (al menos 1): si son seguros o no lo decide
    el motor (reglas N4), nunca el formulario.
    """

    medicamentos: tuple[TomaMedicamento, ...]
    dias_tratamiento: int
    condiciones: tuple[Termino, ...] = ()
    sintomas: tuple[Termino, ...] = ()
    tratamientos: tuple[Termino, ...] = ()

    def __post_init__(self) -> None:
        """Exige al menos un medicamento, sin repetir producto, y días positivos."""
        if not self.medicamentos:
            raise ValueError("Una consulta necesita al menos un medicamento.")
        ids = [t.medicamento.id for t in self.medicamentos]
        if len(set(ids)) != len(ids):
            # Por producto, no por principio activo: Paracetamol y Panadol pueden ir juntos.
            raise ValueError("El mismo medicamento aparece más de una vez.")
        if self.dias_tratamiento < 1:
            raise ValueError("Los días de tratamiento deben ser al menos 1.")

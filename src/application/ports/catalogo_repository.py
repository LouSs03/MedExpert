"""Puertos del formulario de consulta sobre el esquema v2: leer el catálogo y registrar."""

from typing import Protocol
from uuid import UUID

from domain.catalogo import Catalogo, DatosConsulta


class CatalogoRepository(Protocol):
    """Fuente de solo lectura de las opciones del formulario."""

    def obtener_catalogo(self) -> Catalogo:
        """Devuelve medicamentos con sus presentaciones, condiciones, síntomas y tratamientos."""
        ...

    def contar_reglas_aprobadas(self) -> int:
        """Devuelve cuántas reglas distintas tienen alguna versión aprobada."""
        ...


class RegistroConsultaRepository(Protocol):
    """Destino del registro anónimo de cada consulta enviada desde el formulario."""

    def registrar(self, datos: DatosConsulta) -> UUID:
        """Guarda la consulta y sus filas hijas en una sola transacción; devuelve su id."""
        ...

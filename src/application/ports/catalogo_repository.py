"""Puertos del formulario de consulta sobre el esquema v2: leer el catálogo y registrar."""

from typing import Protocol
from uuid import UUID

from domain.catalogo import Catalogo, DatosConsulta
from domain.evaluacion import Resolucion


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

    def registrar(self, datos: DatosConsulta, resolucion: Resolucion) -> UUID:
        """Guarda la consulta, su nivel, sus filas hijas y las reglas disparadas en orden.

        Todo en una sola transacción; devuelve el id de la consulta.
        """
        ...

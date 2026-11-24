"""Caso de uso: leer el catálogo del formulario de la base (esquema v2)."""

import logging
from dataclasses import dataclass, replace

from application.ports.catalogo_repository import CatalogoRepository
from domain.catalogo import Catalogo

logger = logging.getLogger(__name__)


class CatalogoNoDisponible(Exception):
    """El catálogo no se pudo leer o está vacío; el mensaje nunca contiene secretos."""

    def __init__(self, motivo: str) -> None:
        super().__init__(motivo)
        self.motivo = motivo


@dataclass(frozen=True)
class CatalogoCargado:
    """Catálogo listo para el formulario y la cifra de reglas que muestra la portada."""

    catalogo: Catalogo
    reglas_aprobadas: int


class CargarCatalogo:
    """Obtiene el catálogo y descarta lo que el formulario no podría ofrecer completo."""

    def __init__(self, repositorio: CatalogoRepository) -> None:
        self._repositorio = repositorio

    def ejecutar(self) -> CatalogoCargado:
        """Devuelve el catálogo cargado o lanza CatalogoNoDisponible."""
        try:
            catalogo = self._repositorio.obtener_catalogo()
            reglas = self._repositorio.contar_reglas_aprobadas()
        except Exception as error:
            # `from None`: el error original puede contener la cadena de conexión.
            raise CatalogoNoDisponible(
                f"No se pudo leer el catálogo ({type(error).__name__})."
            ) from None

        sin_dosis = [m.nombre for m in catalogo.medicamentos if not m.presentaciones]
        if sin_dosis:
            # Sin presentación no se puede completar la tarjeta: no se ofrece.
            logger.warning("Medicamentos sin presentación, no se ofrecen: %s", ", ".join(sin_dosis))
            catalogo = replace(
                catalogo, medicamentos=tuple(m for m in catalogo.medicamentos if m.presentaciones)
            )
        if not catalogo.medicamentos:
            raise CatalogoNoDisponible("No hay medicamentos con presentación en el catálogo.")
        return CatalogoCargado(catalogo=catalogo, reglas_aprobadas=reglas)

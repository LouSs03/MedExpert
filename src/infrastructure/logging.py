"""Redacción de secretos en los logs (Principio X de la constitución)."""

import logging
import re
from collections.abc import Iterable

from infrastructure.config import Configuracion

REDACTADO = "<redacted>"
PATRON_URL_POSTGRES = re.compile(r"postgres(?:ql)?(?:\+\w+)*://\S+", re.IGNORECASE)
LOGGERS_EXTRA = ("uvicorn", "uvicorn.error", "uvicorn.access")


class FiltroSecretos(logging.Filter):
    """Reemplaza URLs de PostgreSQL y secretos configurados por `<redacted>` en cada registro."""

    def __init__(self, secretos: Iterable[str] = ()) -> None:
        super().__init__()
        self._secretos = tuple(sorted({s for s in secretos if s}, key=len, reverse=True))

    def redactar(self, texto: str) -> str:
        """Devuelve el texto sin secretos configurados ni URLs de PostgreSQL."""
        for secreto in self._secretos:
            texto = texto.replace(secreto, REDACTADO)
        return PATRON_URL_POSTGRES.sub(REDACTADO, texto)

    def _redactar_argumento(self, valor: object) -> object:
        """Devuelve el argumento intacto si no tiene secretos (conserva su tipo, p. ej. para %d)."""
        texto = str(valor)
        limpio = self.redactar(texto)
        return valor if limpio == texto else limpio

    def filter(self, record: logging.LogRecord) -> bool:
        """Sanea mensaje, argumentos, traza de la excepción y pila; nunca descarta el registro.

        Redacta cada argumento por separado, sin aplanarlos: hay formateadores (el de acceso de
        uvicorn) que leen `record.args` por posición. Si el mensaje armado aún conserva un
        secreto (en la plantilla, o repartido entre plantilla y argumentos), se aplana ya
        redactado. La plantilla no se redacta sola: borraría sus marcadores %s.
        """
        if isinstance(record.args, tuple):
            record.args = tuple(self._redactar_argumento(a) for a in record.args)
        elif isinstance(record.args, dict):
            record.args = {k: self._redactar_argumento(v) for k, v in record.args.items()}
        mensaje = record.getMessage()
        if self.redactar(mensaje) != mensaje:
            record.msg = self.redactar(mensaje)
            record.args = None
        if record.exc_info:
            if not record.exc_text:
                record.exc_text = logging.Formatter().formatException(record.exc_info)
            record.exc_text = self.redactar(record.exc_text)
        if record.stack_info:
            record.stack_info = self.redactar(record.stack_info)
        return True


def configurar_logging(config: Configuracion, nivel: int = logging.INFO) -> FiltroSecretos:
    """Instala el filtro de secretos en los manejadores del logger raíz y de uvicorn."""
    raiz = logging.getLogger()
    if not raiz.handlers:
        logging.basicConfig(level=nivel)
    filtro = FiltroSecretos(config.secretos)
    loggers = [raiz, *(logging.getLogger(nombre) for nombre in LOGGERS_EXTRA)]
    for logger in loggers:
        for manejador in logger.handlers:
            if not any(isinstance(f, FiltroSecretos) for f in manejador.filters):
                manejador.addFilter(filtro)
    return filtro

"""Mensajes del sistema autorizados por los Principios I y II de la constitución.

Son los únicos textos orientativos que no provienen de una regla aprobada. Su texto literal está
fijado en la especificación (FR-011 y FR-020). El de FR-020 admite varios medicamentos: se
nombran todos los declarados, enumerados en español.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from enum import Enum

TEXTO_COMBINACION_NO_CUBIERTA = (
    "Esta combinación de medicamento, síntomas y condiciones no está cubierta por la base de "
    "conocimiento validada. Consulte con un médico."
)
PLANTILLA_SINTOMA_NO_CUBIERTO = (
    "«{sintoma}» no tiene orientación específica con {medicamento} en la base de conocimiento "
    "validada. Consulte a un médico o farmacéutico."
)
PLANTILLA_MEDICAMENTO_NO_VERIFICADO = (
    "De {medicamento} no se conocen todavía sus límites de dosis en la base de conocimiento "
    "validada. Consulte a un médico o farmacéutico."
)


def enumerar(nombres: Sequence[str]) -> str:
    """Une nombres en español: «A», «A y B», «A, B y C»; «e» ante sonido /i/ («e Ibuprofeno»)."""
    if len(nombres) <= 1:
        return "".join(nombres)
    ultimo = nombres[-1]
    conjuncion = "e" if ultimo.lower().startswith(("i", "hi")) else "y"
    return f"{', '.join(nombres[:-1])} {conjuncion} {ultimo}"


class TipoMensajeSistema(Enum):
    """Tipos de mensaje del sistema."""

    COMBINACION_NO_CUBIERTA = "COMBINACION_NO_CUBIERTA"
    SINTOMA_NO_CUBIERTO = "SINTOMA_NO_CUBIERTO"
    MEDICAMENTO_NO_VERIFICADO = "MEDICAMENTO_NO_VERIFICADO"


@dataclass(frozen=True)
class ConfiguracionSalvaguarda:
    """Indica si el texto de la salvaguarda sigue pendiente de aprobación del médico."""

    pendiente_aprobacion: bool = True


@dataclass(frozen=True)
class MensajeSistema:
    """Mensaje que solo remite a un profesional y no proviene de ninguna regla."""

    tipo: TipoMensajeSistema
    texto: str
    pendiente_aprobacion: bool
    sintoma: str | None = None
    """Código del síntoma al que se refiere (salvaguarda de cobertura)."""
    medicamento: str | None = None
    """Código del medicamento al que se refiere (salvaguarda de verificación)."""


def mensaje_combinacion_no_cubierta() -> MensajeSistema:
    """Devuelve el mensaje que se muestra cuando no se dispara ninguna regla (FR-011)."""
    return MensajeSistema(
        tipo=TipoMensajeSistema.COMBINACION_NO_CUBIERTA,
        texto=TEXTO_COMBINACION_NO_CUBIERTA,
        pendiente_aprobacion=False,
    )


def mensaje_sintoma_no_cubierto(
    codigo: str,
    sintoma: str,
    medicamentos: Sequence[str],
    configuracion: ConfiguracionSalvaguarda,
) -> MensajeSistema:
    """Salvaguarda de cobertura (FR-020): un síntoma no indicado para ninguno de los medicamentos.

    `sintoma` y `medicamentos` son los nombres visibles; `codigo`, el del síntoma.
    """
    return MensajeSistema(
        tipo=TipoMensajeSistema.SINTOMA_NO_CUBIERTO,
        texto=PLANTILLA_SINTOMA_NO_CUBIERTO.format(
            sintoma=sintoma, medicamento=enumerar(medicamentos)
        ),
        pendiente_aprobacion=configuracion.pendiente_aprobacion,
        sintoma=codigo,
    )


def mensaje_medicamento_no_verificado(
    codigo: str,
    medicamento: str,
    configuracion: ConfiguracionSalvaguarda,
) -> MensajeSistema:
    """Salvaguarda de verificación de un medicamento sin límites de dosis verificables.

    Un medicamento sin un máximo diario aplicable o sin el intervalo mínimo de su presentación: no
    se da una orientación tranquilizadora sobre él. `medicamento` es el nombre visible; `codigo`,
    el del producto.
    """
    return MensajeSistema(
        tipo=TipoMensajeSistema.MEDICAMENTO_NO_VERIFICADO,
        texto=PLANTILLA_MEDICAMENTO_NO_VERIFICADO.format(medicamento=medicamento),
        pendiente_aprobacion=configuracion.pendiente_aprobacion,
        medicamento=codigo,
    )

"""Estado y navegación del formulario de consulta en cuatro pasos.

El estado viaja en la URL (GET) y en campos ocultos: el servidor no guarda nada entre pasos. Los
valores se conservan tal como llegaron (texto) para volver a mostrarlos aunque sean inválidos;
las opciones que se ofrecen salen siempre del catálogo leído de la base.

Campos:
    medicamento_N, dosis_N, frecuencia_N   tarjeta N del paso 1 (código, id de presentación, horas)
    dias                                   días de tratamiento (paso 1)
    alergias, sin_alergias                 paso 2, alergias (condiciones ALERGIA_)
    condiciones, sin_condiciones           paso 2, resto de condiciones
    tratamientos, sin_tratamientos         paso 2, tratamientos de uso regular
    sintomas                               paso 3
    volver=resumen                         se llegó desde «Editar» del resumen
"""

import re
from collections.abc import Iterator
from dataclasses import dataclass, replace
from typing import Any, Protocol
from urllib.parse import urlencode

TOTAL_PASOS = 4
NOMBRES_PASOS = ("Medicamentos", "Tu salud", "Síntomas", "Resumen")
TITULOS_PASOS = (
    "¿Qué medicamentos piensas tomar?",
    "Cuéntanos sobre tu salud",
    "¿Qué síntomas presentas?",
    "Revisa tu consulta antes de enviarla",
)
PASO_RESUMEN = 4
VOLVER_RESUMEN = "resumen"
MAXIMO_TARJETAS = 20
"""Tope defensivo de tarjetas leídas de la URL; el formulario ofrece una por producto."""

DIAS_MAXIMO_LISTADO = 10
DIAS_MAS_DE_MAXIMO = 11
"""«Más de 10 días» se guarda como 11. No es un tope clínico: el motor decide (reglas N4)."""
OPCIONES_DIAS = (
    *((str(n), "1 día" if n == 1 else f"{n} días") for n in range(1, DIAS_MAXIMO_LISTADO + 1)),
    (str(DIAS_MAS_DE_MAXIMO), f"Más de {DIAS_MAXIMO_LISTADO} días"),
)

_CAMPO_TARJETA = re.compile(r"^(medicamento|dosis|frecuencia)_(\d{1,3})$")


class DatosFormulario(Protocol):
    """Parámetros de la URL o del cuerpo del formulario (QueryParams o FormData de Starlette)."""

    def __iter__(self) -> Iterator[str]:
        """Nombres de los campos recibidos."""
        ...

    def getlist(self, key: str) -> list[Any]:
        """Todos los valores de un campo, en orden."""
        ...


@dataclass(frozen=True)
class Tarjeta:
    """Una tarjeta del paso 1, con los valores tal como llegaron."""

    medicamento: str = ""
    dosis: str = ""
    frecuencia: str = ""


def _primero(datos: DatosFormulario, campo: str) -> str:
    valores = datos.getlist(campo)
    return str(valores[0]).strip() if valores else ""


def _lista(datos: DatosFormulario, campo: str) -> tuple[str, ...]:
    """Valores no vacíos de un campo repetido, sin duplicados y en el orden recibido."""
    return tuple(dict.fromkeys(v for v in (str(x).strip() for x in datos.getlist(campo)) if v))


@dataclass(frozen=True)
class Estado:
    """Todo lo que la persona lleva indicado en el formulario."""

    tarjetas: tuple[Tarjeta, ...] = (Tarjeta(),)
    dias: str = ""
    alergias: tuple[str, ...] = ()
    sin_alergias: bool = False
    condiciones: tuple[str, ...] = ()
    sin_condiciones: bool = False
    tratamientos: tuple[str, ...] = ()
    sin_tratamientos: bool = False
    sintomas: tuple[str, ...] = ()
    volver_resumen: bool = False

    @classmethod
    def desde(cls, datos: DatosFormulario) -> "Estado":
        """Lee el estado de los parámetros recibidos; las tarjetas se renumeran desde 1."""
        indices = sorted(
            {int(m.group(2)) for clave in datos if (m := _CAMPO_TARJETA.match(clave))}
        )[:MAXIMO_TARJETAS]
        tarjetas = tuple(
            Tarjeta(
                _primero(datos, f"medicamento_{i}"),
                _primero(datos, f"dosis_{i}"),
                _primero(datos, f"frecuencia_{i}"),
            )
            for i in indices
        )
        alergias = _lista(datos, "alergias")
        condiciones = _lista(datos, "condiciones")
        tratamientos = _lista(datos, "tratamientos")
        return cls(
            tarjetas=tarjetas or (Tarjeta(),),
            dias=_primero(datos, "dias"),
            alergias=alergias,
            # «Ninguna» es excluyente: si además llegó alguna opción, gana la opción marcada.
            sin_alergias=bool(_primero(datos, "sin_alergias")) and not alergias,
            condiciones=condiciones,
            sin_condiciones=bool(_primero(datos, "sin_condiciones")) and not condiciones,
            tratamientos=tratamientos,
            sin_tratamientos=bool(_primero(datos, "sin_tratamientos")) and not tratamientos,
            sintomas=_lista(datos, "sintomas"),
            volver_resumen=_primero(datos, "volver") == VOLVER_RESUMEN,
        )

    # --- Campos y URL -------------------------------------------------------------------------

    def _campos_paso(self, paso: int) -> list[tuple[str, str]]:
        if paso == 1:
            campos: list[tuple[str, str]] = []
            for n, t in enumerate(self.tarjetas, start=1):
                campos += [
                    (f"medicamento_{n}", t.medicamento),
                    (f"dosis_{n}", t.dosis),
                    (f"frecuencia_{n}", t.frecuencia),
                ]
            return [*campos, ("dias", self.dias)]
        if paso == 2:
            return [
                *(("alergias", c) for c in self.alergias),
                *([("sin_alergias", "1")] if self.sin_alergias else []),
                *(("condiciones", c) for c in self.condiciones),
                *([("sin_condiciones", "1")] if self.sin_condiciones else []),
                *(("tratamientos", c) for c in self.tratamientos),
                *([("sin_tratamientos", "1")] if self.sin_tratamientos else []),
            ]
        if paso == 3:
            return [("sintomas", s) for s in self.sintomas]
        return []

    def campos(self, *excluir_pasos: int) -> list[tuple[str, str]]:
        """Pares (nombre, valor) de todo el estado salvo los pasos indicados (campos ocultos)."""
        return [
            campo
            for paso in range(1, TOTAL_PASOS)
            if paso not in excluir_pasos
            for campo in self._campos_paso(paso)
        ]

    def url(self, paso: int, volver_resumen: bool = False) -> str:
        """URL de un paso con todo el estado; con `volver_resumen`, el paso vuelve al resumen."""
        pares = self.campos()
        if volver_resumen:
            pares.append(("volver", VOLVER_RESUMEN))
        consulta = urlencode([(n, v) for n, v in pares if v != ""])
        return f"/consulta/paso/{paso}" + (f"?{consulta}" if consulta else "")

    # --- Acciones del paso 1 sin JavaScript ---------------------------------------------------

    def aplicar(self, accion: str, maximo: int) -> "Estado":
        """Aplica «agregar» o «quitar-N» a las tarjetas (respaldo sin JavaScript)."""
        if accion == "agregar" and len(self.tarjetas) < maximo:
            return replace(self, tarjetas=(*self.tarjetas, Tarjeta()))
        if accion.startswith("quitar-") and accion[7:].isdigit():
            indice = int(accion[7:])
            if 2 <= indice <= len(self.tarjetas):
                return replace(self, tarjetas=self.tarjetas[: indice - 1] + self.tarjetas[indice:])
        return self


# --- Navegación e indicador de progreso -------------------------------------------------------


def progreso(paso: int) -> dict[str, Any]:
    """Contexto del indicador: etiqueta «Paso N de 4 · nombre» y la situación de cada paso."""
    return {
        "etiqueta": f"Paso {paso} de {TOTAL_PASOS} · {NOMBRES_PASOS[paso - 1]}",
        "pasos": [
            {
                "numero": numero,
                "nombre": nombre,
                "situacion": (
                    "completado" if numero < paso else "actual" if numero == paso else "pendiente"
                ),
            }
            for numero, nombre in enumerate(NOMBRES_PASOS, start=1)
        ],
    }


def navegacion(paso: int, estado: Estado) -> dict[str, Any]:
    """Destinos y textos de los botones del pie del paso.

    Desde «Editar» del resumen (patrón «Check answers» de GOV.UK), el botón principal guarda y
    vuelve al resumen sin recorrer los pasos intermedios, y «Atrás» también vuelve al resumen.
    """
    if paso == PASO_RESUMEN:
        return {
            "accion": "/consulta",
            "metodo": "post",
            "principal": "Enviar consulta",
            "atras": PASO_RESUMEN - 1,
        }
    editando = estado.volver_resumen
    return {
        "accion": f"/consulta/paso/{PASO_RESUMEN if editando else paso + 1}",
        "metodo": "get",
        "principal": "Guardar y volver al resumen" if editando else "Siguiente",
        "atras": PASO_RESUMEN if editando else (paso - 1 if paso > 1 else None),
    }


def contexto_paso(paso: int, estado: Estado) -> dict[str, Any]:
    """Contexto común de consulta.html para cualquier paso."""
    return {
        "paso": paso,
        "total_pasos": TOTAL_PASOS,
        "nombre_paso": NOMBRES_PASOS[paso - 1],
        "titulo": TITULOS_PASOS[paso - 1],
        "progreso": progreso(paso),
        "navegacion": navegacion(paso, estado),
        "ocultos": estado.campos(paso),
        "volver_resumen": estado.volver_resumen and paso != PASO_RESUMEN,
        "estado": estado,
    }

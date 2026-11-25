# Motor de inferencia de cinco niveles

El motor razona sobre la consulta del formulario con CLIPS. Cada nivel es un `defmodule` y la pila
de foco los ejecuta en orden. Cada consulta se evalúa en un entorno CLIPS nuevo que se descarta al
terminar, así que no hay estado compartido entre consultas. El adaptador
(`src/infrastructure/inference/motor_clips.py`) implementa el puerto `MotorInferencia`; el dominio
y la aplicación no importan clipspy.

| Nivel | Módulo | Qué hace | Mensajes |
|---|---|---|---|
| 1 | `NIVEL-1` | Abstracción y cálculo: principio activo y familia de cada producto, dosis por toma y al día, dosis diaria **por principio activo**, conteos, umbral e intervalo aplicables, frecuencia insuficiente, falta de indicación | Ninguno: solo hechos |
| 2 | `NIVEL-2` | Reglas de la base con `nivel_motor = 2` (contraindicaciones, interacciones, propiedades) | `regla_mensaje` |
| 3 | `NIVEL-3` | Reglas con `nivel_motor = 3` (dosis, duplicación, frecuencia) | `regla_mensaje` |
| 4 | `NIVEL-4` | Reglas con `nivel_motor = 4` (duración, pertinencia) y la salvaguarda de cobertura por síntoma (regla del sistema) | `regla_mensaje`; FR-020 para la salvaguarda |
| 5 | `NIVEL-5` | Resolución: nivel final, orden de presentación y explicación | Solo el texto del sistema de combinación no cubierta |

## Criterios fijos

- **Gana siempre el valor más restrictivo.** En un techo de dosis gana el más bajo y en un
  intervalo mínimo, el más alto. El umbral de un principio activo es el `mg_max_automedicacion`
  más bajo entre la fila `GENERAL` y los contextos que activan las condiciones de la persona. La
  frecuencia se compara con el intervalo más largo entre el de la presentación y el del contexto.
- **Duplicación.** La dosis diaria se suma por principio activo, no por producto. Así, Paracetamol
  y Panadol se suman en un solo hecho y la duplicación se detecta sin una regla especial.
- **Sin síntomas no hay falta de indicación.** Si la persona no marca ningún síntoma, no se
  afirma que el medicamento no esté indicado.
- **Nivel final.** Es el más restrictivo de los hallazgos (DERIVAR > ADVERTIR > ORIENTAR). Si
  ninguna regla se dispara, el resultado es DERIVAR con el mensaje de combinación no cubierta.
- **Salvaguarda de cobertura por síntoma (FR-020).** Si un síntoma marcado no está indicado para
  NINGUNO de los medicamentos declarados, el nivel sube a ADVERTIR como mínimo y el síntoma se
  nombra con el texto de FR-020, que enumera los medicamentos. Hace falta además de N4-04, que
  solo mira si ningún síntoma está indicado para un producto: con «dolor de cabeza + calambres»
  y paracetamol, N4-04 no se dispara y los calambres quedarían en silencio. Va marcada como
  pendiente de aprobación médica. Si no se disparó ninguna regla, no se mezcla con el mensaje de
  combinación no cubierta.
- **Orden de los mensajes.** Primero el nivel más severo, luego la especificidad mayor y por
  último el código.

## Traducción de premisas (`traductor_premisas.py`)

- **Combinación.** Las premisas del mismo tipo se combinan con O y las de tipos distintos, con
  Y. Las alternativas de condición, tratamiento y síntoma van en `(exists (or ...))`, para que la
  regla se dispare una sola vez aunque coincidan varias.
- **Sujeto.** `MEDICAMENTO`, `PRINCIPIO_ACTIVO` y `FAMILIA` ligan el sujeto del hallazgo. Las
  premisas numéricas se comparan contra el hecho de ese mismo sujeto. Por ejemplo, la dosis diaria
  de N3-03 es la del paracetamol.
- **Umbral calculado.** `DOSIS_DIARIA` con `LIMITE_AUTOMEDICACION` se compara con el umbral que
  calculó el nivel 1, nunca con un número fijo.
- **Premisas sin traducción.** Una premisa sin traducción definida impide arrancar el motor; la
  regla no se ignora en silencio. Por ejemplo, `DOSIS_DIARIA` que mezcla umbral y valor fijo, o
  `FRECUENCIA` con un código distinto de `INTERVALO_MINIMO`.

## Huecos conocidos de cobertura

| Regla | Por qué no se alcanza hoy | Qué la haría alcanzable |
|---|---|---|
| N3-05 (dos o más productos de la familia `AINE_NO_SELECTIVO`) | Ibuprofeno es el único AINE del catálogo, y el formulario no permite declarar el mismo producto dos veces | Agregar a `medicamento` otro producto de la familia `AINE_NO_SELECTIVO` (por ejemplo, otro ibuprofeno de marca o un naproxeno), con su presentación |

La regla está bien traducida. La biblioteca de aceptación la prueba agregando un segundo AINE en
una transacción que se deshace (`tests/integration/aceptacion/casos_motor.yaml`). No es un error:
anticipa un catálogo con más AINE.

## Pruebas

- **Biblioteca de aceptación** (`tests/integration/aceptacion/`). Tiene un caso mínimo por cada
  una de las 33 reglas, con su nivel y el texto literal de `regla_mensaje`. Es la red de
  regresión: si cambia una regla validada por el médico, su caso falla.
- **Por pares** (`tests/integration/test_pares.py`, lenta). 80 consultas cubren los 3485 pares de
  valores de 30 factores: dos medicamentos con presentación y frecuencia, días, y cada condición,
  tratamiento y síntoma. Se comparan con un oráculo escrito desde esta semántica, sin usar el
  código del motor. La prueba exige además que aparezcan los tres niveles y que se ejerciten
  todas las reglas alcanzables (32 de 33; falta N3-05).
- **Niveles 1 y 5 y traducción** (`tests/unit/inference/`). Se prueban con CLIPS real y reglas de
  prueba, incluida la comprobación de que el `exists` dispara la regla una sola vez.

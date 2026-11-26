# MedExpert

Sistema experto basado en reglas para la **orientación preventiva sobre automedicación** en Perú.
Prototipo académico desarrollado como tesis de pregrado.

> **Prototipo académico: no reemplaza la consulta médica o farmacéutica.**
> Este aviso aparece en todas las pantallas de la aplicación.

## Qué es y qué no es

**Es** un sistema experto que recibe, en un formulario de cuatro pasos, lo que una persona piensa
tomar y su situación:

- los **medicamentos** (uno o varios), cada uno con su dosis por toma y su frecuencia, y los días
  de tratamiento;
- sus **alergias**, **condiciones** (embarazo, tercera edad, hipertensión, enfermedad renal…) y
  **tratamientos** de uso regular;
- sus **síntomas**.

Con eso devuelve:

- un **nivel de orientación**: *Orientar*, *Advertir* o *Derivar al médico*;
- los **mensajes aprobados** por un médico especialista, agrupados por medicamento;
- la **explicación del razonamiento**: qué reglas se aplicaron, a qué medicamento y por qué subió
  el nivel, con las cifras calculadas (por ejemplo, la dosis diaria y el umbral superado).

Razona con un **motor de inferencia de cinco niveles** en CLIPS, por encadenamiento hacia
adelante. La base de conocimiento tiene **34 reglas** validadas por un médico especialista,
guardadas en PostgreSQL junto con los productos, sus presentaciones, los límites de dosis y las
indicaciones.

**No es** un sistema de prescripción ni de diagnóstico:

- No recomienda dosis: compara lo que la persona declara con los límites validados.
- No inventa recomendaciones: todo mensaje sale de una regla aprobada o es uno de los dos textos
  del sistema de la especificación (FR-011 y FR-020).
- Solo conoce los productos, condiciones, tratamientos y síntomas que están en la base. Lo que no
  está en la base no aparece en el formulario.
- No reemplaza al médico ni al farmacéutico en ningún caso.

## Cómo razona

El detalle está en [docs/motor-cinco-niveles.md](docs/motor-cinco-niveles.md).

1. **Nivel 1, abstracción y cálculo.** No produce mensajes: calcula hechos.
   - Principio activo y familia de cada producto.
   - Dosis por toma y al día.
   - Dosis diaria **por principio activo**: Paracetamol y Panadol se suman, y así se detecta la
     duplicación.
   - Umbral e intervalo aplicables según las condiciones.
   - Frecuencia insuficiente y falta de indicación.
2. **Niveles 2, 3 y 4, reglas de la base.** Se generan desde `v_reglas_motor`. Las premisas del
   mismo tipo se combinan con O y las de tipos distintos, con Y. El nivel 4 incluye además dos
   **salvaguardas del sistema**, que nombran su objeto con un mensaje «pendiente de aprobación
   médica»: la de **cobertura** (FR-020), para un síntoma no indicado para ninguno de los
   medicamentos, eleva a *Advertir* (el medicamento sí se verificó); la de **verificación**, para
   un medicamento sin límites de dosis verificables, eleva a *Derivar* (no se pudo valorar su
   seguridad).
3. **Nivel 5, verificación y resolución.**
   - Primero, N5-01 (*Orientar*): se dispara solo si el conocimiento permitió verificar todos los
     medicamentos (máximo diario e intervalo mínimo) y no hay ningún hallazgo *Advertir* ni
     *Derivar*, ni la salvaguarda. *Orientar* significa «se verificó y pasó», nunca «no ocurrió
     nada».
   - El nivel final es el **más restrictivo** (*Derivar* > *Advertir* > *Orientar*).
   - Los mensajes se ordenan por severidad, luego por especificidad y luego por código.
   - **Si no se dispara ninguna regla**, ni siquiera N5-01, el resultado es *Derivar al médico*
     con el mensaje de combinación no cubierta y, después, el de la salvaguarda con los síntomas
     sin orientación.
   - La página muestra siempre **Lo que va a tomar** (cifras del nivel 1 y de `limite_dosis`) y,
     solo si el nivel final es *Orientar*, **Cómo tomarlo** (textos de `medicamento_informacion`).
4. **Registro.** Cada consulta se registra sin datos personales, con lo declarado, el nivel y las
   reglas disparadas en orden. Si el registro falla por un error técnico, el resultado se muestra
   igual; solo cambia una marca interna (`X-Consulta-Persistida`).

Criterio fijo: entre varios valores aplicables gana siempre el **más restrictivo**. En un techo
de dosis es el más bajo; en un intervalo mínimo, el más alto.

## Arquitectura

Arquitectura hexagonal (puertos y adaptadores). Las dependencias apuntan siempre hacia adentro:

```text
    ┌──────────────────────────────────────────────────────────────────┐
    │ api/  (FastAPI, Jinja2)                                          │
    │ formulario de cuatro pasos, página de resultado,                 │
    │ raíz de composición: create_app() y Depends                      │
    └──────────────────────────────────────────────────────────────────┘
                    │ usa
                    ▼
    ┌──────────────────────────────────────────────────────────────────┐
    │ application/                                                     │
    │   casos de uso: CargarCatalogo, CargarConocimiento,              │
    │                 AtenderConsulta (evalúa y registra)              │
    │   puertos: CatalogoRepository, ConocimientoRepository,           │
    │            RegistroConsultaRepository, MotorInferencia           │
    └──────────────────────────────────────────────────────────────────┘
                    │ usa
                    ▼
    ┌──────────────────────────────────────────────────────────────────┐
    │ domain/  (Python puro, sin librerías externas)                   │
    │   Catalogo, DatosConsulta, ConocimientoMotor, ReglaMotor,        │
    │   EvaluacionMotor (hallazgos, cifras, resolución), Nivel,        │
    │   mensajes del sistema                                           │
    └──────────────────────────────────────────────────────────────────┘
                    ▲
                    │ usa el dominio e implementa los puertos de application/
    ┌──────────────────────────────────────────────────────────────────┐
    │ infrastructure/                                                  │
    │   db/         repositorios de catálogo, conocimiento y registro  │
    │               (SQLModel)                                         │
    │   inference/  MotorClips, FabricaEntornoMotor, traductor de      │
    │               premisas (clipspy: un entorno limpio por consulta) │
    │   config.py, logging.py  (redacción de secretos)                 │
    └──────────────────────────────────────────────────────────────────┘
```

- `domain/` no importa nada fuera de la biblioteca estándar, y `application/` solo importa
  `domain/`. El contrato del motor (`MotorInferencia`) solo usa tipos del dominio.
- `clips` solo se importa en `infrastructure/inference/`, y SQLModel, SQLAlchemy y psycopg solo
  en `infrastructure/db/`.
- La prueba `tests/unit/test_arquitectura.py` hace fallar la suite si se rompe cualquiera de
  estas reglas.
- Patrones: Repository, Port/Adapter (con `MotorEnMemoria` para pruebas sin CLIPS), Factory
  (entornos CLIPS) y DTO.

La gobernanza del proyecto está en la constitución
([.specify/memory/constitution.md](.specify/memory/constitution.md)).

### API JSON retirada

Hasta la versión de una sola pantalla existía `POST /api/v1/consultas`, que recibía **un**
medicamento, sus síntomas y sus condiciones. Se retiró junto con todo su stack (el caso de uso
`EvaluarConsulta`, el adaptador CLIPS y el lector de reglas del esquema v1). Las razones:

- **No podía funcionar con el esquema v2.** Las reglas pasaron a tener premisas
  (`regla_premisa`), niveles del motor y umbrales de dosis. Ese stack solo sabía leer reglas
  «medicamento + síntomas + condiciones», y respondía 503 desde la migración.
- **Su contrato ya no describe una consulta.** Una consulta v2 necesita presentación,
  frecuencia, días y varios medicamentos.
- **Era código muerto con pruebas propias**, que daba una cobertura engañosa.

Añadir otra entrada sigue siendo posible **sin tocar el dominio**. Por ejemplo, una API JSON
nueva, una CLI o una integración con otro sistema. Bastaría un adaptador en `api/`, o en otra
capa externa, que construya un `DatosConsulta` y llame al caso de uso `AtenderConsulta`. El
motor, las reglas y el registro son los mismos que usa el formulario.

## Requisitos

- Python **3.12 o superior**. La versión de referencia es **3.13** (`.python-version`).
- Una base PostgreSQL con el esquema v2 y las reglas aprobadas (hoy alojada en Supabase).
- Para las pruebas de integración, aceptación y e2e: una **segunda** base, separada, solo para
  pruebas (ver [docs/base-de-pruebas.md](docs/base-de-pruebas.md)).

## Instalación

```bash
uv sync --extra dev                # o: python -m venv .venv && pip install -e ".[dev]"
playwright install chromium        # solo para las pruebas e2e
```

`uv.lock` fija las versiones exactas con las que corren las pruebas.

Copia `.env.example` a `.env` (nunca se versiona) y completa las variables:

| Variable | Obligatoria | Descripción |
|----------|-------------|-------------|
| `DATABASE_URL` | Sí | Base real. Formato `postgresql+psycopg://usuario:clave@host:5432/postgres` |
| `TEST_DATABASE_URL` | Solo para pruebas | Base **separada** de pruebas. Debe ser distinta de `DATABASE_URL`, o las pruebas abortan. **Nunca** se configura en producción |
| `SALVAGUARDA_PENDIENTE_APROBACION` | No (por defecto `true`) | Marca el mensaje de salvaguarda como "Pendiente de aprobación médica" |

**Sobre `SALVAGUARDA_PENDIENTE_APROBACION`**: solo puede ponerse en `false` cuando el médico
especialista haya aprobado el texto del mensaje de salvaguarda (FR-020). Ese cambio se hace en
un commit propio que deja constancia de la aprobación. Cualquier valor distinto de `true` o
`false` impide arrancar la aplicación.

## Ejecución

```bash
uvicorn api.main:create_app --factory --app-dir src --reload
```

| Ruta | Descripción |
|------|-------------|
| `GET /` | Portada |
| `GET /consulta/paso/{1..4}` | Formulario de cuatro pasos; el estado viaja en la URL |
| `POST /consulta` | Envío: evalúa con el motor, registra y muestra el resultado |
| `GET /salud` | 200 si el catálogo y el motor están cargados; 503 si no |

La aplicación lee el catálogo, el conocimiento y las reglas **al arrancar**, y traduce las reglas
a CLIPS en ese momento. Si una regla no se puede traducir o el conocimiento no se puede leer, no
hay motor: el envío responde "servicio no disponible" y lo reintenta en la siguiente petición.
Para que tome en cuenta una regla nueva o modificada, hay que reiniciarla. Si la base no
responde, cada intento de conexión se abandona a los 10 s.

> Ojo: con `DATABASE_URL` apuntando a la base real, cada consulta que hagas a mano queda
> registrada en ella. Para probar, apunta `DATABASE_URL` a la base de pruebas.

## Pruebas

Las suites de integración, aceptación y e2e se ejecutan **solo** contra `TEST_DATABASE_URL`.
Nunca leen ni escriben en la base real (FR-021).

| Tipo | Comando | Qué cubre |
|------|---------|-----------|
| Unitarias | `pytest tests/unit` | Dominio, casos de uso con dobles, niveles 1 y 5 y traducción de premisas con CLIPS real, rutas, configuración, logs y regla de dependencia. No necesita base de datos |
| Integración | `pytest -m "integration and not lento"` | Repositorios contra PostgreSQL real, registro atómico, versiones de regla, ausencia de datos personales y RLS |
| Aceptación | `pytest -m aceptacion` | Biblioteca de las **34 reglas** (un caso mínimo por regla, con su nivel y su texto literal), usos verificados, combinaciones no cubiertas, composición y salvaguarda. Es la suite de regresión |
| e2e | `pytest -m e2e` | Navegador real (Playwright): recorrido completo con registro en la base, «Editar» desde el resumen, validación, sin JavaScript, celular a 360 px y tiempo de respuesta menor de 2 s |
| Lentas | `pytest -m lento` | **Por pares**: 80 consultas que cubren los 3485 pares de valores de 30 factores, comparadas con un oráculo escrito desde la semántica de los cinco niveles; análisis de sensibilidad con seis motores rotos a propósito; recorrido de los usos correctos, que mide cuántos derivan sin regla; y 20 consultas simultáneas. Las cifras se imprimen en un resumen «Evidencia de validación» ([docs/motor-cinco-niveles.md](docs/motor-cinco-niveles.md#evidencia-de-validación-del-motor)) |
| Todo, rápido | `pytest -m "not lento"` | Todo menos las lentas |
| Todo, con cobertura | `pytest --cov=domain --cov=application --cov-report=term-missing --cov-fail-under=80` | Suite completa; exige al menos 80 % de cobertura en `domain` y `application` |

Calidad del código:

```bash
ruff format --check . && ruff check .
mypy                     # modo estricto sobre src/domain y src/application
```

## Despliegue en Render

Servicio web de Python:

| Ajuste | Valor |
|--------|-------|
| Build command | `pip install -r requirements.txt && pip install --no-deps .` |
| Start command | `uvicorn --factory api.main:create_app --host 0.0.0.0 --port $PORT` |
| Health check path | `/salud` |

- **Por qué el build tiene dos partes**: `requirements.txt` fija las versiones exactas, y
  `pip install --no-deps .` instala los paquetes de `src/` con sus plantillas y estilos. Con solo
  `requirements.txt` la aplicación no arranca (`ModuleNotFoundError: No module named 'api'`).
- **Variables de entorno en Render**:
  - `DATABASE_URL`: la base real.
  - `PYTHON_VERSION=3.13.13`: la versión exacta verificada; la constitución exige fijarla en el
    despliegue.
  - `SALVAGUARDA_PENDIENTE_APROBACION=true`: opcional, pero conviene dejarla explícita.
  - **No** se configura `TEST_DATABASE_URL`.
- **Si el catálogo o el motor no cargan**: `/salud` devuelve 503. Así Render detecta el
  despliegue como fallido, en lugar de publicar un servicio que solo muestra "no disponible".

## Limitaciones

Conviene tenerlas presentes al evaluar o presentar el sistema:

- **Los usos correctos se orientan con una sola regla, N5-01.** Hasta el 24/11/2026 la base no
  tenía reglas de orientación para un uso correcto, y 264 de los 270 usos correctos posibles con
  un solo medicamento terminaban en *Derivar al médico* sin regla. Con N5-01 son 0 de 270. Un
  medicamento sin límites de dosis verificables no se orienta: la salvaguarda de verificación lo
  deriva (con una razón concreta, no «sin regla») y lo nombra. Evidencia y detalle en
  [docs/motor-cinco-niveles.md](docs/motor-cinco-niveles.md#huecos-conocidos).
- **Un hueco conocido de cobertura: N3-05** (dos o más AINE). Ibuprofeno es el único AINE del
  catálogo y el formulario no permite repetir un producto, así que hoy no se alcanza. Se vuelve
  alcanzable cuando haya otro producto de la familia `AINE_NO_SELECTIVO` en la base.
- **Los textos de las salvaguardas están pendientes de aprobación médica.** Los de cobertura por
  síntoma y de verificación por medicamento los define el sistema, no una regla validada. Se
  muestran con el distintivo "Pendiente de aprobación médica" hasta que el médico los apruebe
  (Principio I de la constitución).
- **Sin interfaz para administrar reglas.** El sistema solo lee la base de conocimiento.
  Aprobar, versionar o rechazar reglas se hace directamente en la base, y cada cambio exige
  volver a ejecutar la suite de aceptación.
- **Lo declara la persona.** El sistema no pide la edad ni verifica diagnósticos: la persona marca
  "Tercera edad" o "Enfermedad renal". El resultado depende de que la información sea correcta.
- **Alcance reducido**: cuatro productos, interfaz solo en español, sin cuentas de usuario y sin
  historial de consultas visible para la persona.
- **Usabilidad sin medir todavía**: la prueba de usabilidad ya se realizó, pero la medición del
  objetivo de completar una consulta en menos de un minuto (SC-004) se hará con la ficha de
  observación en un proceso posterior ([docs/usabilidad-sc004.md](docs/usabilidad-sc004.md)).

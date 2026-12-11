# SIRUMBA — Motor de Recomendación de Abastecimiento

Solución determinística, auditable y de **solo lectura** en **Python 3.10+** para recomendar compras por producto y bodega/sede sobre el conjunto de datos sintético de SIRUMBA.

> **Alcance y restricciones:** el sistema **nunca** emite órdenes de compra ni modifica existencias, facturas, reservas ni archivos en `data/`. No utiliza IA/ML ni servicios externos, no depende de la fecha del reloj del sistema y opera 100 % sin conexión a internet.

---

## 1. Resumen del problema y alcance

La operación comprende **4 sedes comerciales** (Líbano, Rodadero, Garagoa y Av. del Río) y **1 bodega central de distribución** (Bodega 105). A partir de 90 días de historial de ventas normalizadas, existencias físicas y reservadas, niveles de inventario, condiciones comerciales de compra y órdenes pendientes, el motor responde para cada par `(producto, bodega)` autorizado:

- **Qué comprar y cuánto comprar** respetando mínimos y múltiplos comerciales.
- **Para qué bodega/sede**, relacionando bodegas con sedes estrictamente mediante `bodega.sede_id`.
- **Con qué prioridad** y **cuánta inversión estimada en COP** requiere (sin inventar costos nulos).
- **Por qué**, entregando una justificación en español claro, alertas explícitas y desglose numérico auditable.

### Parámetros base del escenario
- **Fuente única de datos:** `data/dataset.json` (validado criptográficamente contra `data/manifest_sha256.json`, evitando mezclar representaciones con `data/csv/`).
- **Fecha de corte explícita:** `2026-12-10` (`2026-12-10 23:59:59`, `America/Bogota`), tomada de `metadatos` o parámetro explícito validado (prohibido usar `date.today()` o `datetime.now()`).
- **Historial observado:** `2026-09-12` a `2026-12-10` inclusive (90 días calendario).
- **Horizonte de proyección configurable (`H`):** por defecto **14 días** (`2026-12-11` a `2026-12-24` inclusive), configurable entre `1` y `365` días.
- **Moneda y unidades:** `COP` (sin impuestos, fletes ni retenciones) y unidades base de producto.

---

## 2. Arquitectura en capas

El proyecto aplica una separación estricta de responsabilidades. **Regla clave:** `src/services/` es lógica de negocio 100 % pura en Python (no importa FastAPI, HTML ni lee archivos del disco); `src/api/` y `src/cli/` únicamente validan entradas, resuelven el contexto confiable del actor y delegan en `src/services/`.

```text
reto-abastecimiento/
├── data/                                    # Insumos sintéticos (solo lectura, intactos)
│   ├── README.md                            # Guía del escenario y reglas de datos
│   ├── docs/README.md                       # Diccionario de datos y relaciones
│   ├── dataset.json                         # Fuente única consumida por el sistema
│   ├── manifest_sha256.json                 # Huellas SHA-256 y tamaños para integridad
│   ├── metadatos.json                       # Fechas de corte y conteos esperados
│   └── csv/                                 # Representación CSV original (no duplicada)
├── src/
│   ├── domain/                              # Entidades inmutables, enums y excepciones
│   │   ├── enums.py                         # PrioridadAbastecimiento, CodigoAlerta, estados
│   │   ├── exceptions.py                    # Errores de integridad, validación y autorización
│   │   ├── models.py                        # Dataclasses de las 22 tablas y DatasetSIRUMBA
│   │   └── results.py                       # Modelos auditables de salida y desglose numérico
│   ├── data/                                # Carga, integridad SHA-256 y validación estructural
│   │   ├── integrity.py                     # Verificador SHA-256 y tamaño contra manifest
│   │   ├── loader.py                        # Cargador único de dataset.json + validador FK/sede_id
│   │   └── verify.py                        # Verificación por consola (SHA-256 + conteos)
│   ├── services/                            # Motor de negocio PURO (sin FastAPI ni I/O)
│   │   ├── permissions.py                   # Autorización por actor y alcance de sedes
│   │   ├── demand.py                        # Demanda estacional por día de la semana / historial corto
│   │   ├── inventory.py                     # Disponibilidad real e inconsistencias de stock
│   │   ├── transit.py                       # Tránsito confiable e incertidumbres de compras
│   │   └── replenishment.py                 # Orquestador, reglas comerciales, inversión y prioridad
│   ├── api/                                 # Capa REST segura con FastAPI (solo GET)
│   │   ├── app.py                           # Endpoints, X-Actor-Id, cabeceras HTTP y vista web
│   │   └── serializers.py                   # Serialización JSON y CSV UTF-8 con BOM
│   └── cli/                                 # Comando ejecutable por consola (`python -m src.cli`)
│       ├── __main__.py
│       └── main.py                          # Tabla en español, JSON y exportación CSV
├── web/                                     # Interfaz ejecutiva 100 % offline (cero CDNs)
│   ├── index.html
│   ├── styles.css
│   └── app.js                               # Filtros, modal "Ver por qué" y respaldo localStorage
├── tests/                                   # Suite automatizada pytest (53 pruebas)
│   ├── conftest.py
│   ├── test_integrity_and_loader.py
│   ├── test_permissions.py
│   ├── test_business_rules_and_edge_cases.py
│   └── test_api_and_cli.py
├── requirements.txt
├── PLAN_PROYECTO.md
└── README.md
```

---

## 3. Metodología de abastecimiento

### 3.1 Elegibilidad de catálogo
- Solo se evalúan productos con `activo == 1` y `controla_inventario == 1` (**28 productos elegibles** × 5 bodegas = **140 pares**).
- Los productos inactivos o sin control de inventario se excluyen del cálculo y se reportan en `productos_excluidos` con su motivo explícito para mantener trazabilidad.

### 3.2 Demanda estimada (horizonte configurable `H`)
- **Fuente única:** `ventas_diarias` con `fecha <= fecha_corte` (nunca se vuelve a sumar `venta_recibos`, ya que `ventas_diarias` incorpora conversiones de presentaciones y combos).
- **Exclusión de días no observados:** solo filas con `estado_dato == 'OBSERVADA'` entran al denominador. Los días `SIN_COBERTURA`, `PREVIO_ALTA` y `NO_APLICA` tienen unidades nulas y **se excluyen del denominador** (no equivalen a cero).
- **Sedes comerciales (`permite_ventas == 1`):**
  - **`>= 28` días `OBSERVADA`:** se calcula el promedio de `unidades_vendidas` por **día de la semana (lunes a domingo)** y se proyecta exactamente sobre cada fecha calendario del horizonte `[fecha_corte + 1, fecha_corte + H]` para capturar la estacionalidad de fines de semana.
  - **`1` a `27` días `OBSERVADA`:** promedio diario simple sobre los días observados multiplicado por `H`, emitiendo la alerta `HISTORIAL_CORTO`.
  - **`0` días `OBSERVADA`:** `demanda_estimada = None` + alerta `SIN_HISTORIAL` (no se inventa demanda).
- **Bodega de Distribución (`tipo_bodega == 'distribucion'` / `permite_ventas == 0`):** no tiene ventas directas (`NO_APLICA`), su inventario **nunca se suma** al de las tiendas y siempre emite la alerta informativa `BODEGA_DISTRIBUCION_SIN_VENTAS_DIRECTAS`.

### 3.3 Disponibilidad real
- Se consulta el par exacto `(producto_id, bodega_id)` en `producto_existencias`:
  - Sin registro -> `disponibilidad_real = None`, prioridad `REQUIERE_REVISION`, alerta `STOCK_DESCONOCIDO` (nunca asumir `0`).
  - `cantidad_reservada > cantidad` -> `disponibilidad_real = None`, prioridad `REQUIERE_REVISION`, alerta `INCONSISTENCIA_RESERVA_SUPERA_SALDO`.
  - Caso válido -> `disponibilidad_real = cantidad - cantidad_reservada` (incluyendo `cantidad == cantidad_reservada` -> `0` válido).

### 3.4 Tránsito confiable vs. incertidumbres (`compras_pendientes`)
- `saldo_pendiente = cantidad_ordenada - cantidad_recibida`.
- Si `saldo_pendiente <= 0` -> recepción ya completada e incorporada al corte (se ignora para evitar doble conteo y falsas alertas).
- **Tránsito confiable (suma a cobertura):** `estado == 'ENVIADA'`, `saldo_pendiente > 0` y `fecha_corte < fecha_entrega_estimada <= fecha_fin_horizonte`.
- **Incertidumbres (NO suman al tránsito confiable, pero emiten alerta y explicación):**
  - `ENVIADA` con `fecha_entrega_estimada <= fecha_corte` -> `ENTREGA_VENCIDA`.
  - `ENVIADA` con `fecha_entrega_estimada` nula -> `ENTREGA_SIN_FECHA`.
  - `ENVIADA` con `fecha_entrega_estimada > fecha_fin_horizonte` -> `ENTREGA_FUERA_HORIZONTE`.
  - `APROBADA` con `saldo_pendiente > 0` -> `ORDEN_APROBADA_NO_ENVIADA`.
- **Estados ignorados:** `BORRADOR`, `PENDIENTE_APROBACION`, `RECHAZADA` y `CANCELADA`.

### 3.5 Stock objetivo, restricciones comerciales e inversión
- **Sedes comerciales:**
  - `stock_seguridad = existencia_seguridad` si está configurada; si es nula, se aplica el respaldo `ceil(demanda_diaria_promedio * dias_reposicion)` y se emite `NIVEL_NO_CONFIGURADO`.
  - `necesidad_bruta = demanda_estimada + stock_seguridad - disponibilidad_real - transito_confiable`.
  - `necesidad_neta = max(0, ceil(necesidad_bruta))`.
- **Bodega de Distribución (105):**
  - Si `disponibilidad_real + transito_confiable < existencia_minima`, se repone hasta `min(existencia_minima + existencia_seguridad, existencia_maxima)` (tope máximo antes del ajuste comercial). En caso contrario, `necesidad_neta = 0`.
- **Restricciones de `condiciones_compra` (cuando `necesidad_neta > 0`):**
  - `base = max(necesidad_neta, cantidad_minima_compra)`
  - `cantidad_recomendada = ceil(base / multiplo_compra) * multiplo_compra`
  - Si `disponibilidad_real + transito_confiable + cantidad_recomendada > existencia_maxima` (cuando existe), se añade la alerta informativa `SUPERA_STOCK_MAXIMO_POR_MULTIPLO` sin romper el mínimo/múltiplo comercial.
- **Inversión estimada en COP:**
  - `cantidad_recomendada is None` -> `inversion_cop = None`.
  - `cantidad_recomendada == 0` -> `inversion_cop = 0`.
  - `cantidad_recomendada > 0` y `costo_unitario_cop is None` -> `inversion_cop = None` + alerta `COSTO_DESCONOCIDO` (nunca `0` ni estimado).
  - Caso normal -> `inversion_cop = cantidad_recomendada * costo_unitario_cop`.

### 3.6 Escala de prioridades (ordenada de mayor a menor urgencia)
1. **`REQUIERE_REVISION`:** stock desconocido, reserva mayor al saldo o sin historial/nivel mínimo utilizable.
2. **`CRITICA`:** compra > 0 y (`disponibilidad_real == 0` o `disponibilidad_real <= existencia_vital` o `dias_cobertura_actual < dias_reposicion`).
3. **`ALTA`:** compra > 0 y (`disponibilidad_real <= existencia_minima` o `dias_cobertura_actual < 50 % del horizonte`).
4. **`MEDIA`:** compra > 0 para cubrir la demanda del horizonte + seguridad sin riesgo inmediato.
5. **`BAJA`:** compra > 0 únicamente por ajuste de colchón de seguridad o múltiplo comercial cuando `disponibilidad_real + transito_confiable >= demanda_estimada`.
6. **`SIN_COMPRA`:** `cantidad_recomendada == 0`.

---

## 4. Decisiones ante escenarios excepcionales y casos borde del dataset

Resultados verificados automáticamente sobre el dataset real con horizonte por defecto de **14 días** (`usuario_id = 9001`: **140 pares evaluados**, **79 con compra**, inversión conocida **`$45,809,760 COP`** + **3 ítems con costo desconocido**; prioridades: `3 REQUIERE_REVISION`, `24 CRITICA`, `10 ALTA`, `38 MEDIA`, `7 BAJA`, `58 SIN_COMPRA`):

| Escenario / Caso borde real | Evidencia en `dataset.json` | Decisión del motor | Alerta / Resultado verificado |
|---|---|---|---|
| Reserva supera saldo físico | Producto 8 / Bodega 104 (6 físicos vs. 9 reservados) | No asume disponibilidad fiable; bloquea compra automática | `REQUIERE_REVISION` · `INCONSISTENCIA_RESERVA_SUPERA_SALDO` · cantidad e inversión `None` |
| Par sin registro de existencia | Producto 5 / Bodega 102 y Producto 26 / Bodega 103 | No asume cero; exige conteo físico previo | `REQUIERE_REVISION` · `STOCK_DESCONOCIDO` · cantidad e inversión `None` |
| Físico igual a reservado | Producto 12 / Bodega 103 (18 físicos, 18 reservados) | Disponibilidad real `0` válida + descuenta tránsito confiable (48 und.) | `CRITICA` · recomienda 48 und. (`$109,440 COP`) |
| Costo unitario nulo | Producto 7 (Tequila José Cuervo) en `condiciones_compra` | No inventa costo ni reporta `$0` al recomendar compra; `$0` solo si no se compra | Bod. 101/102/103: `inversion_cop = None` + `COSTO_DESCONOCIDO`; Bod. 104/105: `SIN_COMPRA`, `$0` |
| Niveles de inventario nulos | Producto 26 / Bodega 104 (vital/mín/seg/máx nulos, `dias_reposicion = 2`) | Calcula respaldo `ceil(demanda_diaria × 2) = 9 und.` | `NIVEL_NO_CONFIGURADO` · recomienda 12 und. (`BAJA`) |
| Días `SIN_COBERTURA` | Líbano (2 días: 88 obs.) y Garagoa (1 día: 89 obs.) | Excluidos del denominador (no promediados como cero) | Promedio diario real sobre 88 y 89 días observados |
| Producto reciente (`PREVIO_ALTA`) | Producto 30 (14 días `OBSERVADA` en tiendas 101–104) | Aplica promedio diario simple × `H` excluyendo `PREVIO_ALTA` y `SIN_COBERTURA` | `HISTORIAL_CORTO` en las 4 tiendas comerciales |
| Productos no elegibles | Producto 28 (`controla_inventario = 0`) y Producto 29 (`activo = 0`) | Excluidos de recomendaciones y listados en `productos_excluidos` | 2 productos excluidos con motivo explícito |
| Bodega de Distribución | Bodega 105 (tipo `distribucion`, `permite_ventas = 0`) | Evaluada aparte contra niveles; nunca suma stock a tiendas | `BODEGA_DISTRIBUCION_SIN_VENTAS_DIRECTAS` en los 28 pares; solo Prod. 18 recomienda compra (12 und., `ALTA`) |
| Recepción parcial en tránsito | OC #2 (Prod. 2 / Bod. 103: 60 ord., 48 rec.) y OC #17 det. 19 (Prod. 1 / Bod. 105: 240 ord., 48 rec.) | Suma únicamente `saldo_pendiente` (`12` y `192` und.) | Tránsito confiable exacto sin duplicar recepciones previas |
| Orden ya recibida 100 % | OC #8 (Prod. 13 / Bod. 104: 24/24, fecha `2026-12-09`) | Descartada por `saldo_pendiente == 0` | `0` tránsito y sin falsa alerta `ENTREGA_VENCIDA` |
| Incertidumbres de tránsito | OC #6 (vencida), OC #7 (sin fecha), OC #5 y #27 (27 y 30 dic.), OC #4 y #21 (`APROBADA`) | Excluidas del tránsito confiable en `H = 14` | Emiten `ENTREGA_VENCIDA`, `ENTREGA_SIN_FECHA`, `ENTREGA_FUERA_HORIZONTE` y `ORDEN_APROBADA_NO_ENVIADA`; en `H = 30`, OC #5 (24 und.) y OC #27 (36 und.) pasan a tránsito confiable |
| Estados no elegibles | OC #3/#28 (`CANCELADA`), OC #9 (`BORRADOR`), OC #10 (`PENDIENTE_APROBACION`), OC #11 (`RECHAZADA`) | Ignoradas sin sumar ni generar ruido en alertas | `0` tránsito confiable, `0` alertas falsas |

---

## 5. Seguridad, integridad y resiliencia offline

- **Verificación criptográfica SHA-256:** tanto la API al arrancar como el CLI y el validador [`src/data/integrity.py`](src/data/integrity.py) verifican el hash SHA-256 y tamaño exacto en bytes de `data/dataset.json` contra `data/manifest_sha256.json`. Cualquier alteración detiene la ejecución de inmediato.
- **Autorización por sede en el servidor:** cada solicitud de negocio exige la cabecera `X-Actor-Id` validada contra `usuarios_prueba` y `usuario_sede_permisos`.
  - Sin cabecera `X-Actor-Id` -> **HTTP `401`**.
  - Usuario inexistente, `permiso_consulta == 0` (ej. `9004`) o intento de consultar una `sede_id` fuera de su alcance (ej. `9002` solicitando `sede_id = 1`) -> **HTTP `403`**.
  - La asociación bodega-sede siempre se resuelve por `bodega.sede_id`, jamás por aritmética sobre identificadores.
- **Validación defensiva y solo lectura:** los parámetros de entrada (`horizonte_dias` entre `1` y `365`, `sede_id >= 1`, `prioridad` válida) se validan estrictamente devolviendo **HTTP `422`** ante datos inválidos. La API expone exclusivamente métodos `GET` (cualquier `POST/PUT/PATCH/DELETE` devuelve **HTTP `405`**).
- **Cabeceras HTTP de seguridad en todas las respuestas:**
  - `X-Content-Type-Options: nosniff`
  - `X-Frame-Options: DENY`
  - `Referrer-Policy: no-referrer`
  - `Permissions-Policy: camera=(), microphone=(), geolocation=(), payment=(), usb=()`
  - `Content-Security-Policy: default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:`
  - `Cache-Control: no-store` en rutas `/api/*`.
- **Operación 100 % offline:** la vista web (`web/index.html`, `web/styles.css`, `web/app.js`) tiene **cero dependencias externas** (sin CDNs, sin Google Fonts ni scripts remotos). Guarda automáticamente en `localStorage` el último resultado exitoso por usuario y horizonte con su marca de tiempo; si cae la red o el servidor, muestra el banner **"Modo sin conexión — mostrando último corte guardado"** permitiendo seguir filtrando, consultando el detalle **"Ver por qué"**, exportando a CSV UTF-8 con BOM e imprimiendo reportes.
- **Higiene de repositorio:** sin credenciales reales, sin conexiones externas y sin GitHub Actions.

---

## 6. Evolución propuesta para operación multi-sede en Santa Marta

En un escenario real con 4 sedes comerciales y una bodega central en Santa Marta expuestas a interrupciones de energía eléctrica o internet, la arquitectura diseñada permite evolucionar de forma incremental y segura:

1. **Continuidad local con respaldo eléctrico (UPS):** cada punto de venta opera con respaldo UPS en caja y un servicio local ligero que permite seguir emitiendo recibos y consultando el último plan de abastecimiento en caché aunque se pierda conectividad con el servidor central.
2. **Cola local de sincronización idempotente:** los recibos y movimientos generados durante una caída se almacenan en una cola persistente local con clave de idempotencia (`sede_id` + número de recibo / UUID + marca temporal local `America/Bogota`). Al restablecerse la red, los eventos se reenvían en orden sin duplicar ventas ni corromper saldos.
3. **Protección nativa de pronósticos con `SIN_COBERTURA`:** si una sede queda fuera de línea una jornada completa y aún no ha sincronizado sus recibos al corte, el registro diario queda marcado como `SIN_COBERTURA`. Este motor **ya excluye esos días del denominador** en `src/services/demand.py`, evitando confundir una caída de red o energía con un día de demanda cero que subestimaría las compras futuras.
4. **Siguiente paso funcional (traslados internos):** una vez consolidadas las existencias sincronizadas, se podrá agregar un módulo separado de optimización de traslados desde la Bodega de Distribución (105) hacia tiendas antes de recomendar compras a proveedor externo.

---

## 7. Ejecución paso a paso en Windows (PowerShell)

> **Prerrequisito:** Python 3.10 o superior instalado en Windows (verificado en este entorno con **Python 3.14.4**).

### 7.1 Crear entorno virtual e instalar dependencias
```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
```
*(Si el alias de Microsoft Store bloquea `python`, invoque directamente la ruta de su instalación o use `.\.venv\Scripts\python.exe` tras crear `.venv`.)*

### 7.2 Verificar integridad SHA-256 y carga de las 22 tablas
```powershell
.\.venv\Scripts\python.exe -X utf8 -m src.data.verify
```

### 7.3 Ejecutar el comando CLI

**Ejemplo 1 — Encargado de Rodadero (usuario `9002`, horizonte `14` días, salida en tabla):**
```powershell
.\.venv\Scripts\python.exe -X utf8 -m src.cli --usuario-id 9002 --horizonte 14
```

**Ejemplo 2 — Compras central (usuario `9001`, horizonte `30` días, solo ítems críticos con compra y exportación CSV):**
```powershell
.\.venv\Scripts\python.exe -X utf8 -m src.cli --usuario-id 9001 --horizonte 30 --prioridad CRITICA --solo-con-compra --exportar-csv reporte_criticos.csv
```

*(También soporta `--sede-id`, `--solo-alertas` y `--formato json`. Si se ejecuta con `--usuario-id 9004` o una sede no autorizada, retorna mensaje controlado en español y código de salida distinto de `0`.)*

### 7.4 Levantar la API REST y abrir la vista web offline
```powershell
.\.venv\Scripts\uvicorn.exe src.api.app:app --host 127.0.0.1 --port 8000
```

- **Vista web ejecutiva (100 % offline):** http://127.0.0.1:8000
- **Documentación interactiva OpenAPI:** http://127.0.0.1:8000/docs
- **Estado e integridad del servicio:** http://127.0.0.1:8000/health

#### Endpoints disponibles (solo `GET`)
| Endpoint | Cabecera requerida | Descripción |
|---|---|---|
| `GET /` | — | Sirve la vista web local (`web/index.html`) |
| `GET /health` | — | Estado del servicio, validación SHA-256, `fecha_corte` y conteos básicos |
| `GET /api/usuarios` | — | Catálogo de usuarios de prueba y sus sedes autorizadas |
| `GET /api/sedes` | `X-Actor-Id` | Sedes autorizadas para el actor con `color_identidad` y `color_texto` |
| `GET /api/recomendaciones` | `X-Actor-Id` | Plan completo (`horizonte_dias`, `sede_id`, `prioridad`, `solo_con_compra`, `solo_alertas`) |
| `GET /api/recomendaciones/csv` | `X-Actor-Id` | Descarga directa en CSV UTF-8 con BOM |

#### Usuarios de prueba incluidos
| `X-Actor-Id` | Perfil | Alcance esperado |
|---|---|---|
| `9001` | Compras central DEMO | 5 sedes (140 pares) |
| `9002` | Encargado Rodadero DEMO | Solo sede 2 — Rodadero (28 pares) |
| `9003` | Encargado Líbano Garagoa DEMO | Sedes 1 y 3 — Líbano y Garagoa (56 pares) |
| `9004` | Sin permiso DEMO | Bloqueado con **HTTP 403** (`permiso_consulta = 0`) |

### 7.5 Ejecutar la suite completa de pruebas automatizadas
```powershell
.\.venv\Scripts\pytest.exe -v
```
Debe reportar **53 pruebas aprobadas (`53 passed`)** cubriendo integridad SHA-256, solo lectura sobre `data/`, autorización por sede, reglas de negocio, casos borde, API FastAPI y CLI.

---

## 8. Documentación relacionada

- [Guía de datos de prueba del reto](data/README.md)
- [Diccionario de datos y modelo relacional SIRUMBA](data/docs/README.md)
- [Plan técnico del proyecto](PLAN_PROYECTO.md)

# SIRUMBA — Motor de Recomendación de Abastecimiento

Herramienta en **Python 3.10+** para calcular qué comprar, cuánto comprar, para qué bodega y con qué prioridad sobre el conjunto de datos sintético de SIRUMBA.

**Principios del alcance:**
- **Solo lectura y recomendación:** nunca genera órdenes de compra ni modifica existencias, facturas, reservas ni archivos en `data/`.
- **Determinístico y auditable:** sin IA/ML ni servicios externos; cada número puede rastrearse paso a paso.
- **Corte explícito:** usa `2026-12-10` (`2026-12-10 23:59:59`, `America/Bogota`) desde `metadatos` o parámetro validado; nunca lee la fecha del reloj del equipo.
- **Operación offline:** funciona sin internet en consola, API local y vista web.

---

## 1. Escenario y parámetros base

La operación abarca **4 tiendas comerciales** (Líbano, Rodadero, Garagoa y Av. del Río) y **1 bodega central de distribución** (Bodega 105).

- **Fuente única:** `data/dataset.json` (verificado con SHA-256 contra `data/manifest_sha256.json`, sin duplicar lectura con `data/csv/`).
- **Historial de ventas:** `2026-09-12` a `2026-12-10` inclusive (90 días calendario).
- **Horizonte configurable (`H`):** 14 días por defecto (`2026-12-11` a `2026-12-24` inclusive), configurable entre `1` y `365` días.
- **Moneda y unidades:** pesos colombianos (`COP`, sin impuestos, fletes ni retenciones) y unidades base de producto.

---

## 2. Arquitectura en capas

La lógica de negocio vive únicamente en `src/services/` (Python puro, sin FastAPI, HTML ni lectura de disco). Tanto `src/api/` como `src/cli/` se limitan a validar entradas, resolver el actor autorizado y presentar resultados.

```text
reto-abastecimiento/
├── data/                                    # Insumos sintéticos (solo lectura, sin cambios)
│   ├── README.md                            # Reglas del escenario y datos de prueba
│   ├── docs/README.md                       # Diccionario de datos y modelo relacional
│   ├── dataset.json                         # Fuente única leída por la aplicación
│   ├── manifest_sha256.json                 # Huellas SHA-256 y tamaños esperados
│   ├── metadatos.json                       # Fecha de corte y conteos por tabla
│   └── csv/                                 # Representación CSV original
├── src/
│   ├── domain/                              # Entidades inmutables, enums, etiquetas y excepciones
│   │   ├── enums.py                         # PrioridadAbastecimiento, CodigoAlerta y etiquetas legibles
│   │   ├── exceptions.py                    # Errores de integridad, validación y autorización
│   │   ├── models.py                        # Modelos de las 22 tablas y DatasetSIRUMBA
│   │   └── results.py                       # Estructuras de salida y desglose numérico
│   ├── data/                                # Carga única y verificación de integridad
│   │   ├── integrity.py                     # Verificación SHA-256 y bytes contra manifest
│   │   ├── loader.py                        # Validación de tipos, fechas, FKs y relación por sede_id
│   │   └── verify.py                        # Diagnóstico rápido por consola
│   ├── services/                            # Motor de negocio puro
│   │   ├── permissions.py                   # Resolución de actor y sedes permitidas
│   │   ├── demand.py                        # Demanda por día de la semana / historial corto
│   │   ├── inventory.py                     # Disponibilidad real y detección de inconsistencias
│   │   ├── transit.py                       # Tránsito confiable e incertidumbres de compras
│   │   └── replenishment.py                 # Orquestador, lotes comerciales, inversión y prioridad
│   ├── api/                                 # FastAPI (solo GET, cabeceras de seguridad y vista web)
│   │   ├── app.py
│   │   └── serializers.py
│   └── cli/                                 # Comando ejecutable (`python -m src.cli`)
│       ├── __main__.py
│       └── main.py
├── web/                                     # Interfaz web 100 % offline (cero CDNs)
│   ├── index.html
│   ├── styles.css
│   └── app.js
├── tests/                                   # Suite pytest (57 pruebas)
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

### Catálogo elegible
Solo se recomiendan productos con `activo == 1` y `controla_inventario == 1` (**28 productos** × 5 bodegas = **140 pares**). Los productos inactivos o sin control de inventario quedan fuera del cálculo y se muestran aparte con su motivo.

### Demanda estimada (horizonte `H`)
- Se calcula exclusivamente desde `ventas_diarias` hasta `fecha_corte` (sin volver a sumar `venta_recibos`).
- Solo cuentan los días `OBSERVADA`. Los días `SIN_COBERTURA`, `PREVIO_ALTA` y `NO_APLICA` se excluyen del denominador (no se tratan como cero).
- **Tiendas (`permite_ventas == 1`):**
  - Con `>= 28` días observados: promedio por **día de la semana (lunes a domingo)** proyectado día a día sobre `[fecha_corte + 1, fecha_corte + H]` para reflejar picos de fin de semana.
  - Con `1` a `27` días observados: promedio diario simple × `H` + alerta `HISTORIAL_CORTO` (*Pocas ventas registradas*).
  - Con `0` días observados: demanda `None` + alerta `SIN_HISTORIAL` (*Sin historial de ventas*).
- **Bodega central (`tipo_bodega == 'distribucion'`):** no proyecta ventas directas, no suma su saldo a las tiendas y emite `BODEGA_DISTRIBUCION_SIN_VENTAS_DIRECTAS` (*Bodega central (sin venta en tienda)*).

### Disponibilidad real
- Se consulta el par exacto `(producto_id, bodega_id)` en `producto_existencias`:
  - Sin fila -> `None` + `REQUIERE_REVISION` + `STOCK_DESCONOCIDO` (*Sin registro de inventario*).
  - `cantidad_reservada > cantidad` -> `None` + `REQUIERE_REVISION` + `INCONSISTENCIA_RESERVA_SUPERA_SALDO` (*Reserva mayor al stock físico*).
  - Caso normal -> `cantidad - cantidad_reservada` (si son iguales, la disponibilidad `0` es válida).

### Tránsito confiable e incertidumbres (`compras_pendientes`)
- `saldo_pendiente = cantidad_ordenada - cantidad_recibida`. Si es `<= 0`, la recepción ya está en el saldo del corte y se ignora.
- **Suma al tránsito confiable:** únicamente líneas `ENVIADA` con `saldo_pendiente > 0` y `fecha_corte < fecha_entrega_estimada <= fecha_fin_horizonte`.
- **No suman (se reportan como alerta):**
  - `ENVIADA` con fecha `<= fecha_corte` -> `ENTREGA_VENCIDA` (*Entrega atrasada (fecha pasada)*).
  - `ENVIADA` sin fecha -> `ENTREGA_SIN_FECHA` (*Pendiente sin fecha estimada*).
  - `ENVIADA` posterior al horizonte -> `ENTREGA_FUERA_HORIZONTE` (*Llega después del período*).
  - `APROBADA` con saldo > 0 -> `ORDEN_APROBADA_NO_ENVIADA` (*Aprobada (aún no enviada)*).
- **Ignoradas:** `BORRADOR`, `PENDIENTE_APROBACION`, `RECHAZADA` y `CANCELADA`.

### Cantidad recomendada, inversión y prioridades
- **Tiendas:** `stock_seguridad` toma `existencia_seguridad` si existe; si es nula, usa `ceil(demanda_diaria_promedio * dias_reposicion)` + `NIVEL_NO_CONFIGURADO`. Luego `necesidad_neta = max(0, ceil(demanda_estimada + stock_seguridad - disponibilidad_real - transito_confiable))`.
- **Bodega central (105):** si `disponibilidad_real + transito_confiable < existencia_minima`, repone hasta `min(existencia_minima + existencia_seguridad, existencia_maxima)` antes del ajuste comercial.
- **Lotes comerciales (`condiciones_compra`):** si `necesidad_neta > 0`, aplica `base = max(necesidad_neta, cantidad_minima_compra)` y redondea hacia arriba al `multiplo_compra`. Si al ajustar supera `existencia_maxima`, informa `SUPERA_STOCK_MAXIMO_POR_MULTIPLO` (*Excede tope por lote de compra*).
- **Inversión COP:** `None` si no hay cantidad; `0` si la cantidad es `0`; `None` + `COSTO_DESCONOCIDO` (*Sin costo unitario registrado*) si el costo es nulo y se recomienda comprar; `cantidad_recomendada * costo_unitario_cop` en el resto de casos.
- **Prioridades (orden de urgencia):** `REQUIERE_REVISION` > `CRITICA` > `ALTA` > `MEDIA` > `BAJA` > `SIN_COMPRA`.

---

## 4. Casos borde verificados en el dataset

Con horizonte de **14 días** y usuario `9001` (todas las sedes): **140 pares evaluados**, **79 con compra**, inversión conocida **`$45,809,760 COP`** + **3 ítems sin costo unitario** (`3` en revisión, `24` críticos, `10` altos, `38` medios, `7` bajos, `58` sin compra).

| Caso borde real | Ubicación en el dataset | Comportamiento verificado | Etiqueta visible (`código interno`) |
|---|---|---|---|
| Reserva supera saldo | Prod. 8 / Bod. 104 (`6` físicas, `9` reservadas) | Bloquea compra automática y pide revisión | Reserva mayor al stock físico (`INCONSISTENCIA_RESERVA_SUPERA_SALDO`) |
| Sin registro de stock | Prod. 5 / Bod. 102 y Prod. 26 / Bod. 103 | No asume cero; pasa a `REQUIERE_REVISION` | Sin registro de inventario (`STOCK_DESCONOCIDO`) |
| Saldo físico = reservado | Prod. 12 / Bod. 103 (`18` vs. `18`) | Disponibilidad `0` válida, descuenta 48 en tránsito -> compra `48` (`CRITICA`) | Sin alerta de inconsistencia |
| Costo unitario nulo | Prod. 7 (Tequila José Cuervo) | Inversión `None` en Bod. 101–103 (compran); `$0` en Bod. 104–105 (`SIN_COMPRA`) | Sin costo unitario registrado (`COSTO_DESCONOCIDO`) |
| Niveles de stock nulos | Prod. 26 / Bod. 104 (`dias_reposicion = 2`) | Calcula seguridad de respaldo (`9` und.) y recomienda `12` (`BAJA`) | Nivel de stock no configurado (`NIVEL_NO_CONFIGURADO`) |
| Días sin cobertura | Líbano (`88` obs.) y Garagoa (`89` obs.) | Excluye días `SIN_COBERTURA` del denominador | Promedio real sin sesgo a la baja |
| Producto reciente | Prod. 30 (`14` días `OBSERVADA` en tiendas) | Promedio simple × `H`, excluyendo `PREVIO_ALTA` y `SIN_COBERTURA` | Pocas ventas registradas (`HISTORIAL_CORTO`) |
| Catálogo no elegible | Prod. 28 (sin control) y Prod. 29 (inactivo) | Excluidos del plan y reportados en lista aparte | 2 productos fuera del cálculo |
| Bodega central | Bodega 105 (`distribucion`) | Evaluada aparte por niveles; solo Prod. 18 recomienda compra (`12`, `ALTA`) | Bodega central (sin venta en tienda) (`BODEGA_DISTRIBUCION_SIN_VENTAS_DIRECTAS`) |
| Entregas parciales | OC #2 (`60-48=12`) y OC #17 det. 19 (`240-48=192`) | Suma solo el saldo pendiente dentro del horizonte | Tránsito confiable exacto |
| Orden ya recibida | OC #8 (Prod. 13 / Bod. 104: `24/24`, `2026-12-09`) | Ignorada por saldo `0`; no genera falsa alerta de atraso | `0` en tránsito, sin alerta |
| Órdenes inciertas | OC #6 (vencida), #7 (sin fecha), #5 y #27 (27/30 dic.), #4 y #21 (`APROBADA`) | Excluidas en `H = 14`; con `H = 30`, OC #5 (`24`) y OC #27 (`36`) entran a tránsito | Entrega atrasada / Pendiente sin fecha / Llega después del período / Aprobada |
| Estados no elegibles | OC #3, #9, #10, #11, #28 (`CANCELADA`, `BORRADOR`, `PENDIENTE_APROBACION`, `RECHAZADA`) | Descartadas sin sumar ni emitir alertas | `0` en tránsito, sin ruido |

---

## 5. Seguridad, integridad y operación offline

- **Integridad SHA-256:** el verificador [`src/data/integrity.py`](src/data/integrity.py) valida hash y tamaño de `data/dataset.json` contra `data/manifest_sha256.json` antes de cargar datos. Si el archivo cambia, la ejecución se detiene.
- **Permisos validados en servidor:** la cabecera `X-Actor-Id` se contrasta contra `usuarios_prueba` y `usuario_sede_permisos` relacionando bodegas por `bodega.sede_id`. Sin cabecera devuelve **401**; usuario inexistente, sin permiso (`9004`) o sede fuera de alcance devuelve **403**.
- **Validación defensiva y solo lectura:** parámetros fuera de rango (`horizonte_dias` fuera de `1..365`, `sede_id < 1`, prioridad inválida) devuelven **422**. La API solo expone endpoints `GET` (cualquier escritura responde **405**).
- **Cabeceras HTTP de seguridad en todas las respuestas:** `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: no-referrer`, `Permissions-Policy` restrictivo, `Content-Security-Policy` local (`default-src 'self'`) y `Cache-Control: no-store` en `/api/*`. Swagger UI (`/docs`) y ReDoc (`/redoc`) se deshabilitan explícitamente (`docs_url=None`, `redoc_url=None`) porque dependen de CDNs externos; el contrato OpenAPI sigue disponible 100 % offline en `/openapi.json`.
- **Vista web 100 % offline:** cero enlaces a CDNs o fuentes externas. Cada consulta exitosa se guarda en `localStorage` por usuario y horizonte; si falla la red o el servidor, se muestra el banner **"Modo sin conexión — mostrando último corte guardado"** manteniendo operativos los filtros, el detalle **"Ver por qué"**, la exportación CSV e impresión.

---

## 6. Evolución propuesta para operación multi-sede en Santa Marta

Para operar las 4 sedes comerciales y la bodega central ante cortes de energía eléctrica o internet frecuentes:

1. **Continuidad local con UPS:** cada caja opera con respaldo eléctrico (UPS) y un nodo local ligero para seguir facturando y consultar el último plan de compra en caché sin depender de red.
2. **Cola local idempotente:** recibos y ajustes generados sin conexión se encolan en disco con clave de idempotencia (`sede_id` + número de recibo / UUID + marca horaria `America/Bogota`) y se sincronizan automáticamente al volver el enlace, sin duplicados.
3. **Protección de pronósticos con `SIN_COBERTURA`:** cuando una sede no logra sincronizar una jornada, ese día queda marcado como `SIN_COBERTURA`. El motor ya excluye estos días del denominador, evitando confundir un corte técnico con ventas en cero.
4. **Traslados internos en segunda etapa:** con inventario sincronizado entre sedes, se puede incorporar un módulo separado de distribución desde Bodega 105 hacia tiendas previo a la compra externa.

---

## 7. Guía de ejecución en Windows (PowerShell)

**Prerrequisito:** Python 3.10+ (validado con **Python 3.14.4**).

### 1) Entorno virtual y dependencias
```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
```

### 2) Verificar integridad SHA-256 y conteo de las 22 tablas
```powershell
.\.venv\Scripts\python.exe -X utf8 -m src.data.verify
```

### 3) Ejecutar el comando CLI
```powershell
# Ejemplo 1: Encargado de Rodadero (usuario 9002, 14 días, tabla en español)
.\.venv\Scripts\python.exe -X utf8 -m src.cli --usuario-id 9002 --horizonte 14

# Ejemplo 2: Compras central (usuario 9001, 30 días, solo críticos con compra y CSV)
.\.venv\Scripts\python.exe -X utf8 -m src.cli --usuario-id 9001 --horizonte 30 --prioridad CRITICA --solo-con-compra --exportar-csv reporte_criticos.csv
```
*(Admite además `--sede-id`, `--solo-alertas` y `--formato json`. Ante usuario sin permiso o sede no autorizada muestra un error claro y sale con código distinto de `0`.)*

### 4) Levantar la API REST y abrir la vista web
```powershell
.\.venv\Scripts\uvicorn.exe src.api.app:app --host 127.0.0.1 --port 8000
```
- **Vista web (100 % offline):** http://127.0.0.1:8000
- **Esquema OpenAPI (100 % offline):** http://127.0.0.1:8000/openapi.json *(Swagger UI externo deshabilitado para garantizar operación sin internet y CSP estricta)*
- **Salud e integridad:** http://127.0.0.1:8000/health

| Endpoint (`GET`) | Cabecera | Propósito |
|---|---|---|
| `/` | — | Vista web local (`web/index.html`) |
| `/health` | — | Estado, validación SHA-256, `fecha_corte` y conteos |
| `/openapi.json` | — | Esquema OpenAPI 100 % offline (sin Swagger UI/CDN externo) |
| `/api/usuarios` | — | Lista de usuarios de prueba y sedes permitidas |
| `/api/sedes` | `X-Actor-Id` | Sedes autorizadas con `color_identidad` y `color_texto` |
| `/api/recomendaciones` | `X-Actor-Id` | Plan filtrado (`horizonte_dias`, `sede_id`, `prioridad`, `solo_con_compra`, `solo_alertas`) |
| `/api/recomendaciones/csv` | `X-Actor-Id` | Descarga directa en CSV UTF-8 con BOM |

**Usuarios de prueba:** `9001` (5 sedes / 140 pares), `9002` (solo Rodadero / 28 pares), `9003` (Líbano y Garagoa / 56 pares), `9004` (bloqueado con HTTP `403`).

### 5) Ejecutar la suite de pruebas
```powershell
.\.venv\Scripts\pytest.exe -v
```
Ejecuta las **57 pruebas** de integridad SHA-256, solo lectura sobre `data/`, permisos por sede, reglas de negocio, casos borde, API y CLI.

---

## 8. Documentación relacionada

- [Guía de datos de prueba del reto](data/README.md)
- [Diccionario de datos y relaciones SIRUMBA](data/docs/README.md)
- [Plan técnico del proyecto](PLAN_PROYECTO.md)

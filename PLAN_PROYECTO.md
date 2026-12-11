# Plan Técnico — Motor de Recomendación de Abastecimiento (SIRUMBA)

## 1. Objetivo y Alcance
Construir una solución en **Python 3.10+** para recomendar compras por producto y bodega/sede para un horizonte configurable (14 días por defecto, desde `2026-12-11` hasta `2026-12-24` inclusive, tomando como corte explícito `2026-12-10 23:59:59 America/Bogota`).

### Restricciones obligatorias
- **Solo lectura y recomendación:** nunca generar órdenes de compra ni modificar inventarios ni archivos en `data/`.
- **Sin IA/ML ni servicios externos:** lógica determinística, auditable y 100 % explicable.
- **Sin fecha implícita del sistema:** nunca usar `date.today()` ni `datetime.now()` como fecha de corte; usar `metadatos.json` (`fecha_corte`) o parámetro explícito.
- **Sin inventar datos:** si un costo o stock es nulo/desconocido, reportarlo explícitamente como alerta.
- **Seguridad:** sin credenciales reales, sin conexiones externas, sin GitHub Actions.
- **Una sola representación de datos:** leer únicamente desde `data/dataset.json` y verificar integridad con `data/manifest_sha256.json`.

## 2. Arquitectura en Capas (Separación estricta)

    reto-abastecimiento/
    ├── data/                         # Solo lectura (insumos del reto)
    ├── src/
    │   ├── domain/                   # Modelos, dataclasses/schemas, enums de prioridad y alertas
    │   ├── data/                     # Cargador de dataset.json, validador SHA-256 y repositorios
    │   ├── services/                 # Motor de negocio PURO (demanda, stock, tránsito, compra, permisos)
    │   ├── api/                      # FastAPI (endpoints REST + servidor de vista web)
    │   └── cli/                      # Comando ejecutable por terminal
    ├── web/                          # HTML/CSS/JS limpio y sin frameworks pesados
    ├── tests/                        # Suite pytest (unitarios + integración + casos borde)
    ├── requirements.txt
    ├── .gitignore
    ├── PLAN_PROYECTO.md
    └── README.md

**Regla de arquitectura:** `src/services/` NO puede importar FastAPI, HTML ni leer archivos directamente; recibe estructuras del dominio ya validadas.

## 3. Reglas de Negocio y Metodología

### 3.1 Autorización por sede (Contexto confiable)
- Resolver el actor contra `usuarios_prueba` y `usuario_sede_permisos`.
- Si `permiso_consulta == 0` o el usuario no existe -> rechazar con error de autorización (HTTP 403 en API / mensaje controlado en CLI).
- Si el cliente solicita una `sede_id` fuera de las autorizadas para el actor -> rechazar con HTTP 403 (nunca confiar en parámetros enviados libremente por el cliente).
- Si no filtra sede -> retornar únicamente las sedes autorizadas para el actor.
- Relacionar bodegas con sedes siempre mediante `bodega.sede_id` (nunca inferir sedes por aritmética sobre el ID).

### 3.2 Productos elegibles
- Incluir solo productos con `activo == 1` y `controla_inventario == 1`.
- Excluir de recomendaciones de compra (pero registrar en un listado de excluidos para trazabilidad): productos inactivos (ej. id 29) y sin control de inventario (ej. id 28).

### 3.3 Demanda estimada (Horizonte configurable de H días)
- Fuente única de ventas: `ventas_diarias` (NO volver a sumar `venta_recibos`).
- Considerar únicamente filas con `estado_dato == 'OBSERVADA'`.
- Excluir del denominador los días `SIN_COBERTURA`, `PREVIO_ALTA` y `NO_APLICA` (son nulos, NO equivalen a cero).
- **Cálculo para sedes comerciales (`permite_ventas == 1`):**
  - Si existen al menos 28 días `OBSERVADA`: calcular el promedio de `unidades_vendidas` por **día de la semana (lunes a domingo)** y proyectar exactamente los días calendario del horizonte `[fecha_corte + 1 día, fecha_corte + H días]` para capturar estacionalidad de fines de semana.
  - Si existen entre 1 y 27 días `OBSERVADA` (ej. producto 30 con `PREVIO_ALTA`): calcular promedio simple diario sobre los días observados multiplicado por `H`, y emitir alerta `HISTORIAL_CORTO`.
  - Si existen 0 días `OBSERVADA`: demanda estimada `null` + alerta `SIN_HISTORIAL`.
- **Bodega de Distribución (`tipo_bodega == 'distribucion'` / `permite_ventas == 0`):**
  - No tiene ventas directas (`NO_APLICA`) y su inventario NO se suma automáticamente a las tiendas (traslados fuera del alcance inicial).
  - Evaluar por separado contra sus niveles configurados (`existencia_minima`, `existencia_seguridad`, `existencia_maxima`), emitiendo la alerta informativa `BODEGA_DISTRIBUCION_SIN_VENTAS_DIRECTAS`.

### 3.4 Disponibilidad real
- Buscar el registro exacto `(producto_id, bodega_id)` en `producto_existencias`.
- Si no existe fila -> `disponibilidad_real = None`, alerta `STOCK_DESCONOCIDO` (NO asumir 0).
- Si `cantidad_reservada > cantidad` -> `disponibilidad_real = None`, alerta `INCONSISTENCIA_RESERVA_SUPERA_SALDO` (disponibilidad no fiable).
- Caso normal -> `disponibilidad_real = cantidad - cantidad_reservada`.

### 3.5 Tránsito confiable e incertidumbres (`compras_pendientes`)
- Evaluar únicamente líneas con `estado == 'ENVIADA'`.
- `saldo_pendiente = cantidad_ordenada - cantidad_recibida`.
- Si `saldo_pendiente <= 0` -> ya recibida e incorporada en el corte (NO volver a sumar).
- **Tránsito confiable (se suma a la cobertura):** `estado == 'ENVIADA'`, `saldo_pendiente > 0` y `fecha_corte < fecha_entrega_estimada <= fecha_fin_horizonte`.
- **Incertidumbres (NO se suman como stock seguro, pero se reportan en alertas y justificación):**
  - `ENVIADA` con fecha vencida (`fecha_entrega_estimada <= fecha_corte`) -> `ENTREGA_VENCIDA`.
  - `ENVIADA` sin fecha (`fecha_entrega_estimada is None`) -> `ENTREGA_SIN_FECHA`.
  - `ENVIADA` posterior al horizonte (`fecha_entrega_estimada > fecha_fin_horizonte`) -> `ENTREGA_FUERA_HORIZONTE`.
  - Órdenes en estado `APROBADA` con saldo > 0 -> `ORDEN_APROBADA_NO_ENVIADA`.
  - Ignorar estados `BORRADOR`, `PENDIENTE_APROBACION`, `RECHAZADA`, `CANCELADA`.

### 3.6 Cantidad recomendada y restricciones comerciales
- Si `disponibilidad_real is None` (stock desconocido o reserva inconsistente) -> `cantidad_recomendada = None`, prioridad `REQUIERE_REVISION`.
- **Stock objetivo en sedes comerciales:**
  - `stock_seguridad`: usar `existencia_seguridad` de `inventario_existencia_niveles` si está configurada; si es nula, usar `ceil(demanda_diaria_promedio * dias_reposicion)` y emitir alerta `NIVEL_NO_CONFIGURADO`.
  - `necesidad_bruta = demanda_estimada + stock_seguridad - disponibilidad_real - transito_confiable`.
  - `necesidad_neta = max(0, ceil(necesidad_bruta))`.
- **Stock objetivo en Bodega de Distribución (105):**
  - Si `disponibilidad_real + transito_confiable < existencia_minima`: recomendar reponer hasta `existencia_minima + existencia_seguridad` (sin exceder `existencia_maxima` salvo por mínimo/múltiplo) y documentar explícitamente la regla aplicada.
- **Restricciones de `condiciones_compra` (si `necesidad_neta > 0`):**
  - Aplicar `cantidad_minima_compra` y redondear hacia arriba al `multiplo_compra`:
    - `base = max(necesidad_neta, cantidad_minima_compra)`
    - `cantidad_recomendada = ceil(base / multiplo_compra) * multiplo_compra`
  - Si `disponibilidad_real + transito_confiable + cantidad_recomendada > existencia_maxima` (cuando exista), agregar alerta informativa `SUPERA_STOCK_MAXIMO_POR_MULTIPLO` sin romper el mínimo/múltiplo comercial.

### 3.7 Inversión necesaria
- Si `cantidad_recomendada` es `None` -> `inversion_cop = None`.
- Si `cantidad_recomendada == 0` -> `inversion_cop = 0`.
- Si `cantidad_recomendada > 0` y `costo_unitario_cop` es nulo -> `inversion_cop = None` + alerta `COSTO_DESCONOCIDO` (NO poner 0 ni inventar cifras).
- En caso normal -> `inversion_cop = cantidad_recomendada * costo_unitario_cop`.

### 3.8 Prioridad de abastecimiento
1. `REQUIERE_REVISION`: stock desconocido o reserva > saldo.
2. `CRITICA`: `cantidad_recomendada > 0` y (`disponibilidad_real == 0` o `disponibilidad_real <= existencia_vital` o días de cobertura actuales < `dias_reposicion`).
3. `ALTA`: `cantidad_recomendada > 0` y (`disponibilidad_real <= existencia_minima` o cobertura < 50 % del horizonte).
4. `MEDIA`: `cantidad_recomendada > 0` para cubrir el horizonte + seguridad sin riesgo inmediato.
5. `BAJA`: `cantidad_recomendada > 0` únicamente por ajuste de colchón/múltiplo con cobertura suficiente para el horizonte.
6. `SIN_COMPRA`: `cantidad_recomendada == 0`.

### 3.9 Justificación trazable
Cada recomendación debe incluir:
- Resumen en texto claro en español explicando demanda, disponibilidad, tránsito, alertas y ajuste comercial.
- Objeto de desglose numérico con todos los insumos utilizados para auditoría.

## 4. Forma de Trabajo (Ejecución por Fases)
Trabajaremos estrictamente en fases secuenciales:
- **Fase 0 y 1:** Entorno, estructura de carpetas, `.gitignore`, validador SHA-256 y capa `src/domain` + `src/data`.
- **Fase 2:** Motor de negocio puro y permisos en `src/services`.
- **Fase 3:** Suite completa de pruebas en `tests/` con `pytest`.
- **Fase 4:** CLI (`src/cli`), API REST (`src/api`) y vista web (`web/`).
- **Fase 5:** `README.md` final y verificación integral.

NO avanzar a la siguiente fase sin validar y aprobar la fase actual.
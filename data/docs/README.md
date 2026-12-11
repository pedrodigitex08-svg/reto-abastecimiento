# Diccionario de datos | SIRUMBA - reto de abastecimiento

[Volver al README](../README.md)

## Convenciones

- `id`: identificador entero de prueba, no corresponde a IDs de producción.
- `*_id`: referencia entera a la entidad relacionada. Los IDs solo son únicos dentro de su tabla.
- Booleanos: `0` falso, `1` verdadero. Fechas: `YYYY-MM-DD`, fechas-hora locales `YYYY-MM-DD HH:MM:SS` (America/Bogota).
- CSV: celda vacía = NULL. JSON: `null`. Los importes COP se suministran como enteros; en SIRUMBA los modelos monetarios normalmente usan decimal:2. El inventario real admite cantidades decimales; el escenario utiliza unidades enteras de botellas, latas, paquetes o bolsas.
- Los datos no permiten reconstruir el kardex histórico: las ventas son un flujo observado y la existencia es una instantánea independiente. No derive el saldo actual restando nuevamente las ventas.

## A. Maestros

| Archivo CSV / clave JSON | Filas | Clave y relaciones | Campos |
|---|---:|---|---|
| `sedes` | 5 | id | codigo, nombre, color_identidad, color_texto, zona_horaria, activa |
| `bodegas` | 5 | id; sede_id -> sedes.id | codigo, nombre, tipo_bodega, controla_existencias, permite_ventas, activa |
| `grupos_inventario` | 10 | id | codigo, nombre, activo |
| `marcas` | 26 | id | nombre, activa |
| `productos` | 30 | id; grupo_inventario_id -> grupos_inventario.id; marca_id -> marcas.id | codigo, nombre, activo, controla_inventario, unidad_codigo, unidad_nombre, unidad_etiqueta, created_at |
| `terceros` | 6 | id | nombre, tipo_entidad; solo proyección de proveedores, sin NIT ni documentos |
| `proveedores` | 6 | id; tercero_id -> terceros.id | activo |

Los cinco `sedes.id` corresponden a Líbano (1), Rodadero (2), Garagoa (3), Av. del Río (4) y Bodega de Distribución (5). En este escenario hay una bodega por sede, con IDs 101 a 105. No deducir la sede por operaciones aritméticas sobre el ID en la aplicación: relacionar por `sede_id`.

## B. Abastecimiento: insumos principales

| Archivo | Filas | Clave / relación | Interpretación |
|---|---:|---|---|
| `producto_existencias` | 143 | id; par único producto_id, bodega_id | cantidad física, cantidad_reservada, stock_minimo, stock_maximo y updated_at del corte. Si falta la fila, stock desconocido. |
| `inventario_existencia_niveles` | 145 | id; producto_id, bodega_id | existencia_vital, existencia_minima, existencia_maxima, punto_reorden, existencia_seguridad, dias_reposicion, consumo_diario_promedio, activo. Campos nulos: no configurados o sin cálculo previo. |
| `condiciones_compra` | 30 | id; producto_id, proveedor_id | costo_unitario_cop, cantidad_minima_compra, multiplo_compra, dias_reposicion, moneda, fecha_costo, activo. Adaptación de prueba, una condición de compra principal por producto. |
| `compras_pendientes` | 41 | orden_detalle_id; orden_id -> ordenes_compra_operativas.id | producto_id, bodega_id, proveedor_id, estado, fecha_entrega_estimada, cantidad_ordenada, cantidad_recibida, costo_unitario_cop. Proyección conciliada de prueba; la recepción acumulada se refiere al corte. |

`stock_minimo`/`stock_maximo` coinciden con los niveles cuando están configurados. `dias_reposicion` del nivel describe la necesidad logística de esa bodega; el de la condición describe el proveedor de referencia. No se impone una fórmula de reposición. Los campos `punto_reorden` y `consumo_diario_promedio` se dejan nulos deliberadamente para evitar entregar un cálculo ya hecho.

## C. Ventas normalizadas y cobertura

| Archivo | Filas | Clave / relación | Campos |
|---|---:|---|---|
| `ventas_diarias` | 13.500 | fecha, bodega_id, producto_id | estado_dato, unidades_directas, unidades_presentaciones, unidades_combos, unidades_vendidas (total en unidades base). Adaptación de prueba. |
| `cobertura_ventas` | 450 | fecha, bodega_id | estado: OBSERVADA, SIN_COBERTURA, NO_APLICA. Adaptación de prueba. |

Cada combinación de 90 días, 5 bodegas y 30 productos tiene una fila en `ventas_diarias`. `PREVIO_ALTA` indica que el producto aún no estaba dado de alta, incluso si la bodega tiene cobertura. Se incluyen fines de semana, estacionalidad simulada y ventas en cantidades variadas. No se trata de demanda insatisfecha: cuando hay cero ventas observadas no es posible distinguir ausencia de demanda de un agotamiento histórico con estos datos solamente.

## D. Trazabilidad comercial opcional

| Archivo | Filas | Relaciones y campos |
|---|---:|---|
| `venta_recibos` | 10.678 | id, numero, sede_id, bodega_id, fecha_venta, estado, subtotal, descuento, impuestos, costo_domicilio, total |
| `venta_recibo_detalles` | 17.915 | id, venta_recibo_id, producto_id o producto_presentacion_id o combo_id, cantidad, precio_unitario, descuento, impuestos, total |
| `producto_presentaciones` | 12 | id, producto_id, codigo, nombre, cantidad_unidades, permite_venta, activo |
| `combos` | 4 | id, codigo, nombre, activo |
| `combo_detalles` | 9 | id, combo_id, producto_id, producto_presentacion_id (opcional), cantidad |
| `ordenes_compra_operativas` | 28 | id, numero, proveedor_id, bodega_id, estado, fecha_entrega_estimada, subtotal, total, created_at |
| `ordenes_compra_operativas_detalles` | 41 | id, orden_id, descripcion, cantidad, precio_unitario, total |

En cada detalle de venta hay exactamente una de las tres referencias de artículo. En un combo, si un componente tiene `producto_presentacion_id`, su cantidad se multiplica por `cantidad_unidades` de la presentación, y se cuenta una sola vez en el producto correspondiente. `ventas_diarias` ya ejecuta esa conversión para el candidato. Los recibos excluidos por estado permanecen en las tablas brutas, sin contribuir al agregado.

Las órdenes se basan en los estados reales del controlador: BORRADOR, PENDIENTE_APROBACION, APROBADA, RECHAZADA, ENVIADA y CANCELADA. El detalle operativo real no tiene una FK de producto ni cantidad recibida. Por ello `compras_pendientes` añade dichos datos de manera explícita, sin exigir coincidencias de texto ni simular un modelo de recepción inexistente. Las tablas de orden y su proyección conciliada representan las mismas líneas: no sumar ambas.

## E. Permisos simulados

| Archivo | Filas | Campos |
|---|---:|---|
| `usuarios_prueba` | 4 | id, nombre, permiso_consulta |
| `usuario_sede_permisos` | 8 | usuario_id, sede_id (par único) |

No son usuarios ni roles nativos de Laravel o SIRUMBA. Son identidades de prueba para verificar alcance; no contienen contraseñas ni tokens. Si el motor es un comando o servicio aislado, el evaluador suministra el contexto del actor de forma confiable.

## F. Modelo relacional simplificado

```mermaid
erDiagram
    SEDES ||--o{ BODEGAS : contiene
    GRUPOS_INVENTARIO ||--o{ PRODUCTOS : agrupa
    MARCAS ||--o{ PRODUCTOS : identifica
    BODEGAS ||--o{ PRODUCTO_EXISTENCIAS : almacena
    PRODUCTOS ||--o{ PRODUCTO_EXISTENCIAS : saldo
    PRODUCTOS ||--o{ INVENTARIO_EXISTENCIA_NIVELES : nivel
    BODEGAS ||--o{ INVENTARIO_EXISTENCIA_NIVELES : configura
    BODEGAS ||--o{ VENTAS_DIARIAS : vende
    PRODUCTOS ||--o{ VENTAS_DIARIAS : demanda
    TERCEROS ||--o| PROVEEDORES : identidad
    PROVEEDORES ||--o{ CONDICIONES_COMPRA : ofrece
    PRODUCTOS ||--o{ CONDICIONES_COMPRA : costo
    PROVEEDORES ||--o{ ORDENES_COMPRA_OPERATIVAS : recibe
    BODEGAS ||--o{ ORDENES_COMPRA_OPERATIVAS : destino
    ORDENES_COMPRA_OPERATIVAS ||--|{ ORDENES_COMPRA_OPERATIVAS_DETALLES : items
    ORDENES_COMPRA_OPERATIVAS_DETALLES ||--|| COMPRAS_PENDIENTES : concilia
    PRODUCTOS ||--o{ COMPRAS_PENDIENTES : abastece
```

## G. Correspondencia con el repositorio

Se consultó la rama `main` mediante lectura de archivos del repositorio, no una base de datos real. Las tablas proyectadas usan los nombres y campos observados; no reproducen todas las columnas, constraints ni migraciones.

- [Producto](https://github.com/GuilleLicores/sirumba/blob/main/app/Models/Catalogos/Producto.php), [GrupoInventario](https://github.com/GuilleLicores/sirumba/blob/main/app/Models/Catalogos/GrupoInventario.php), [Marca](https://github.com/GuilleLicores/sirumba/blob/main/app/Models/Catalogos/Marca.php).
- [Sede](https://github.com/GuilleLicores/sirumba/blob/main/app/Models/Organizacion/Sede.php), [Bodega](https://github.com/GuilleLicores/sirumba/blob/main/app/Models/Organizacion/Bodega.php), [TipoBodega](https://github.com/GuilleLicores/sirumba/blob/main/app/Enums/Organizacion/TipoBodega.php).
- [ProductoExistencia](https://github.com/GuilleLicores/sirumba/blob/main/app/Models/Inventario/ProductoExistencia.php), [InventarioExistenciaNivel](https://github.com/GuilleLicores/sirumba/blob/main/app/Models/Inventario/InventarioExistenciaNivel.php).
- [VentaRecibo](https://github.com/GuilleLicores/sirumba/blob/main/app/Models/Ventas/VentaRecibo.php), [VentaReciboDetalle](https://github.com/GuilleLicores/sirumba/blob/main/app/Models/Ventas/VentaReciboDetalle.php), [ProductoPresentacion](https://github.com/GuilleLicores/sirumba/blob/main/app/Models/Catalogos/ProductoPresentacion.php), [Combo](https://github.com/GuilleLicores/sirumba/blob/main/app/Models/Catalogos/Combo.php), [ComboDetalle](https://github.com/GuilleLicores/sirumba/blob/main/app/Models/Catalogos/ComboDetalle.php), [rotación de productos](https://github.com/GuilleLicores/sirumba/blob/main/docs/reportes/rotacion-productos/README.md).
- [Proveedor](https://github.com/GuilleLicores/sirumba/blob/main/app/Models/Terceros/Proveedor.php), [Tercero](https://github.com/GuilleLicores/sirumba/blob/main/app/Models/Terceros/Tercero.php), [OrdenCompraOperativa](https://github.com/GuilleLicores/sirumba/blob/main/app/Models/Compras/OrdenCompraOperativa.php), [OrdenCompraOperativaDetalle](https://github.com/GuilleLicores/sirumba/blob/main/app/Models/Compras/OrdenCompraOperativaDetalle.php), [controlador de órdenes](https://github.com/GuilleLicores/sirumba/blob/main/app/Http/Controllers/Compras/OrdenesCompraWebController.php).

Las seis estructuras `ventas_diarias`, `cobertura_ventas`, `condiciones_compra`, `compras_pendientes`, `usuarios_prueba` y `usuario_sede_permisos` son **contratos normalizados del reto**, no tablas nativas verificadas. No se modifica el repositorio de SIRUMBA.

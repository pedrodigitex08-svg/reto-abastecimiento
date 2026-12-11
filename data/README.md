# SIRUMBA \| Datos de prueba para el reto de abastecimiento

**Conjunto sintético. No contiene transacciones, identificadores, precios, proveedores ni inventarios extraídos de producción.** Los nombres y colores de las sedes reproducen la identidad funcional de SIRUMBA; los nombres comerciales del catálogo son ilustrativos, no un inventario confirmado de Guille Licores.

## 1\. Escenario

La empresa opera cuatro sedes comerciales y una bodega central de distribución. Debe decidir qué productos comprar, cuánto comprar, para qué bodega y con qué prioridad, utilizando información de ventas, reservas, inventario, compras y costos.

- Corte de existencias: **2026-12-10 23:59:59**, America/Bogota.  
- Historial: **2026-09-12 a 2026-12-10** inclusive, 90 días calendario.  
- Horizonte inicial sugerido: 14 días, desde 2026-12-11 hasta 2026-12-24 inclusive. Debe ser configurable; no utilizar la fecha actual del computador como corte implícito.  
- Moneda: COP. Cantidades: unidades base de producto, salvo las líneas de presentaciones y combos. Costos de compra por unidad base.  
- El ejercicio es de consulta y recomendación: no emite órdenes ni cambia saldos, facturas o reservas.

## 2\. Cómo utilizar los datos

El ZIP contiene dos representaciones equivalentes: `csv/` (un archivo por entidad, UTF-8 con BOM, separador coma, decimal con punto) y `dataset.json` (todas las entidades, bajo la clave `tablas`). Use una sola representación. `metadatos.json` contiene las fechas y conteos; `manifest_sha256.json` permite verificar integridad de los archivos.

**Ruta rápida recomendada para una prueba de tres horas:** leer `productos`, `sedes`, `bodegas`, `ventas_diarias`, `producto_existencias`, `inventario_existencia_niveles`, `condiciones_compra` y `compras_pendientes`. Los demás archivos son maestros, contexto de permisos y trazabilidad opcional.&nbsp;

Los archivos se pueden leer directamente en PHP, Python, JavaScript u otro lenguaje autorizado, o importar en una base local desechable. No son un volcado SQL ni seeders listos para insertar en SIRUMBA: son proyecciones de los modelos que omiten campos ajenos al ejercicio.

## 3\. Reglas de interpretación de los insumos

1. Una fila `OBSERVADA` con cero unidades significa que no hubo ventas culminadas registradas ese día; `SIN_COBERTURA`, `PREVIO_ALTA` y `NO_APLICA` tienen cantidades nulas y no equivalen a cero. La bodega de distribución no tiene ventas directas en este escenario. Su inventario no se suma automáticamente al de las tiendas; los traslados quedan fuera del alcance inicial.  
2. Una existencia registrada con cantidad cero es distinta de un par producto/bodega sin registro. `cantidad` es saldo físico y `cantidad_reservada` es la porción comprometida. Si la reserva supera el saldo, se trata de una inconsistencia de datos que debe reportarse, no de una disponibilidad fiable.  
3. Considere productos activos y que controlen inventario. Hay historial de productos que ya no están activos; no debe perderse el historial. No es obligatorio pronosticar productos sin historial suficiente.  
4. La fuente de ventas es exclusivamente recibos locales: cuentan COMPLETADA, PAGADO y ENTREGADO. Las ventas diarias ya incluyen conversiones de presentaciones y combos a unidades base. No sumar los recibos al agregado diario ni interpretar el importe de un combo como venta de cada componente. No hay facturas Siigo en el ejercicio.  
5. `compras_pendientes` contiene **todas** las líneas conciliadas de órdenes, incluyendo estados no elegibles y líneas ya recibidas. Para este escenario, solamente ENVIADA indica compromiso comunicado al proveedor. El saldo pendiente de una línea se determina con la cantidad ordenada y la recibida. Las recepciones hasta el corte ya están incorporadas en la instantánea de existencias; no volver a sumarlas. No tomar como segura una entrega vencida, sin fecha o prevista después del horizonte. Identificar esas incertidumbres. Las órdenes APROBADA todavía no se han enviado; otras etapas tampoco representan una entrada confirmada.  
6. `condiciones_compra` contiene el costo de referencia, compra mínima, múltiplo de pedido y plazo por proveedor. Si se recomienda comprar, la cantidad debe respetar las restricciones comerciales. Un costo nulo significa costo desconocido, no gratuito; no inventar cifras. Los importes son ficticios y se usan sin liquidación fiscal, fletes ni retenciones.  
7. El contexto del usuario autenticado se simula con `usuarios_prueba` y `usuario_sede_permisos`. Los permisos provienen de un contexto confiable de prueba; no confiar en un usuario o sede arbitrariamente enviado por el cliente. El resultado debe estar limitado a sedes autorizadas.

La metodología de proyección, la priorización, el tratamiento de la incertidumbre, las pruebas y el diseño del software corresponden al candidato. No se proporciona un algoritmo oficial de abastecimiento.

**Seguridad:** trabajar exclusivamente con estos datos ficticios. No introducir credenciales, datos reales, conexiones a producción ni GitHub Actions. Los cambios que eventualmente se integren al proyecto deben documentarse mediante README vinculado al README principal.
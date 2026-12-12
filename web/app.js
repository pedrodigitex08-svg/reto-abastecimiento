/* SIRUMBA — Cliente web 100 % offline con respaldo automático en localStorage */

"use strict";

const STORAGE_USERS_KEY = "sirumba_cache_usuarios_v1";
const STORAGE_HEALTH_KEY = "sirumba_cache_health_v1";
const STORAGE_LAST_CTX_KEY = "sirumba_last_context_v1";

const PRIORIDAD_LABELS = {
  REQUIERE_REVISION: "Requiere revisión",
  CRITICA: "Crítica",
  ALTA: "Alta",
  MEDIA: "Media",
  BAJA: "Baja",
  SIN_COMPRA: "Sin compra",
};

const METODO_DEMANDA_LABELS = {
  ESTACIONAL_DIA_SEMANA: "Estacionalidad por día de la semana",
  PROMEDIO_SIMPLE_CORTO: "Promedio diario simple (pocas ventas)",
  BODEGA_DISTRIBUCION_SIN_VENTAS: "Reposición por niveles (bodega central)",
  SIN_HISTORIAL: "Sin ventas registradas",
};

const ALERTA_LABELS = {
  STOCK_DESCONOCIDO: "Sin registro de inventario",
  ENTREGA_VENCIDA: "Entrega atrasada (fecha pasada)",
  SUPERA_STOCK_MAXIMO_POR_MULTIPLO: "Excede tope por lote de compra",
  INCONSISTENCIA_RESERVA_SUPERA_SALDO: "Reserva mayor al stock físico",
  COSTO_DESCONOCIDO: "Sin costo unitario registrado",
  ENTREGA_SIN_FECHA: "Pendiente sin fecha estimada",
  ENTREGA_FUERA_HORIZONTE: "Llega después del período",
  ORDEN_APROBADA_NO_ENVIADA: "Aprobada (aún no enviada)",
  HISTORIAL_CORTO: "Pocas ventas registradas",
  BODEGA_DISTRIBUCION_SIN_VENTAS_DIRECTAS: "Bodega central (sin venta en tienda)",
  NIVEL_NO_CONFIGURADO: "Nivel de stock no configurado",
  SIN_HISTORIAL: "Sin historial de ventas",
};

const CRITICAL_ALERTS = new Set([
  "STOCK_DESCONOCIDO",
  "INCONSISTENCIA_RESERVA_SUPERA_SALDO",
  "COSTO_DESCONOCIDO",
]);

const INFO_ALERTS = new Set([
  "BODEGA_DISTRIBUCION_SIN_VENTAS_DIRECTAS",
  "SUPERA_STOCK_MAXIMO_POR_MULTIPLO",
]);

const state = {
  usuarios: [],
  usuarioId: 9001,
  horizonteDias: 14,
  sedeId: null, // null = todas las sedes autorizadas
  prioridad: "",
  busqueda: "",
  soloConCompra: false,
  soloAlertas: false,
  offlineMode: false,
  lastSavedAt: null,
  currentPayload: null,
  visibleRows: [],
  authBlocked: false,
};

const dom = {};

function cacheKey(usuarioId, horizonteDias) {
  return `sirumba_cache_u${usuarioId}_h${horizonteDias}_v1`;
}

function escapeHtml(value) {
  return String(value ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#39;");
}

function formatCop(value) {
  if (value === null || value === undefined) {
    return "Sin costo";
  }
  return "$" + Number(value).toLocaleString("es-CO");
}

function formatNumber(value, decimals = 2) {
  if (value === null || value === undefined) {
    return "—";
  }
  return Number(value).toLocaleString("es-CO", {
    minimumFractionDigits: decimals,
    maximumFractionDigits: decimals,
  });
}

function formatTimestamp(isoString) {
  if (!isoString) return "";
  const dt = new Date(isoString);
  if (Number.isNaN(dt.getTime())) return isoString;
  return dt.toLocaleString("es-CO", {
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
  });
}

function safeStorageGet(key) {
  try {
    const raw = window.localStorage.getItem(key);
    return raw ? JSON.parse(raw) : null;
  } catch (_err) {
    return null;
  }
}

function safeStorageSet(key, value) {
  try {
    window.localStorage.setItem(key, JSON.stringify(value));
  } catch (_err) {
    // Ignora cuota llena o modo privado sin interrumpir la consulta
  }
}

function setConnectionStatus(isOffline, savedAt = null) {
  state.offlineMode = isOffline;
  state.lastSavedAt = savedAt;

  if (isOffline) {
    dom.badgeConexion.classList.remove("pill-online");
    dom.badgeConexion.classList.add("pill-offline");
    dom.textoConexion.textContent = "Modo sin conexión";
    dom.offlineBanner.classList.remove("hidden");
    dom.offlineBannerDetail.textContent = savedAt
      ? `Guardado el ${formatTimestamp(savedAt)}. Puedes seguir filtrando, consultando el detalle, exportando CSV e imprimiendo.`
      : "No hay conexión con el servidor ni copia local para esta selección.";
  } else {
    dom.badgeConexion.classList.remove("pill-offline");
    dom.badgeConexion.classList.add("pill-online");
    dom.textoConexion.textContent = "En línea";
    dom.offlineBanner.classList.add("hidden");
  }
}

function showErrorPanel(statusCode, title, message) {
  state.authBlocked = true;
  state.currentPayload = null;
  state.visibleRows = [];

  dom.errorCode.textContent = statusCode;
  dom.errorTitle.textContent = title;
  dom.errorMessage.textContent = message;
  dom.errorPanel.classList.remove("hidden");

  dom.kpiSection.classList.add("hidden");
  dom.tableSection.classList.add("hidden");
  dom.excludedSection.classList.add("hidden");
  dom.sedePills.innerHTML = "";
}

function hideErrorPanel() {
  state.authBlocked = false;
  dom.errorPanel.classList.add("hidden");
  dom.kpiSection.classList.remove("hidden");
  dom.tableSection.classList.remove("hidden");
  dom.excludedSection.classList.remove("hidden");
}

function updateHeaderMeta(healthData) {
  if (!healthData) return;
  if (healthData.fecha_corte) {
    dom.badgeCorte.innerHTML = `Corte: <strong>${escapeHtml(healthData.fecha_corte)}</strong>`;
  }
  if (healthData.integridad_sha256 && healthData.integridad_sha256.valido) {
    const sha = healthData.integridad_sha256.sha256 || "";
    dom.badgeSha.textContent = "SHA-256 verificado";
    dom.badgeSha.title = `dataset.json SHA-256: ${sha}`;
  }
}

function renderUsersSelect() {
  dom.selectUsuario.innerHTML = "";
  for (const user of state.usuarios) {
    const opt = document.createElement("option");
    opt.value = String(user.id);
    const sedesLabel = user.permiso_consulta
      ? user.sedes_autorizadas.map((s) => s.codigo).join(", ")
      : "Sin permiso";
    opt.textContent = `${user.id} — ${user.nombre} (${sedesLabel})`;
    if (user.id === state.usuarioId) {
      opt.selected = true;
    }
    dom.selectUsuario.appendChild(opt);
  }
}

function renderSedePills(sedes) {
  dom.sedePills.innerHTML = "";
  if (!sedes || sedes.length === 0) return;

  const allBtn = document.createElement("button");
  allBtn.type = "button";
  allBtn.className = "sede-pill sede-pill-all" + (state.sedeId === null ? " active" : "");
  allBtn.textContent = `Todas (${sedes.length})`;
  allBtn.addEventListener("click", () => {
    state.sedeId = null;
    applyFiltersAndRender();
  });
  dom.sedePills.appendChild(allBtn);

  for (const sede of sedes) {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "sede-pill" + (state.sedeId === sede.id ? " active" : "");
    btn.style.backgroundColor = sede.color_identidad;
    btn.style.color = sede.color_texto;
    btn.textContent = `${sede.codigo} · ${sede.nombre}`;
    btn.addEventListener("click", () => {
      state.sedeId = state.sedeId === sede.id ? null : sede.id;
      applyFiltersAndRender();
    });
    dom.sedePills.appendChild(btn);
  }
}

function syncHorizonButtons() {
  dom.inputHorizonte.value = String(state.horizonteDias);
  for (const btn of dom.quickHorizonButtons) {
    const h = Number(btn.dataset.horizon);
    btn.classList.toggle("active", h === state.horizonteDias);
  }
}

function computeFilteredRows() {
  if (!state.currentPayload) return [];
  const q = state.busqueda.trim().toLowerCase();

  return state.currentPayload.recomendaciones.filter((rec) => {
    if (state.sedeId !== null && rec.sede_id !== state.sedeId) {
      return false;
    }
    if (state.prioridad && rec.prioridad !== state.prioridad) {
      return false;
    }
    if (state.soloConCompra && !(rec.cantidad_recomendada > 0)) {
      return false;
    }
    if (state.soloAlertas && (!rec.alertas || rec.alertas.length === 0)) {
      return false;
    }
    if (q) {
      const haystack = [
        rec.producto_nombre,
        rec.producto_codigo,
        String(rec.producto_id),
        rec.marca,
        rec.grupo_inventario,
        rec.proveedor_nombre || "",
        rec.sede_nombre,
        rec.sede_codigo,
      ]
        .join(" ")
        .toLowerCase();
      if (!haystack.includes(q)) return false;
    }
    return true;
  });
}

function renderKpis(rows) {
  let inversionConocida = 0;
  let conCompra = 0;
  let criticos = 0;
  let revision = 0;
  let conAlertas = 0;
  let costoDesconocido = 0;

  for (const rec of rows) {
    if (rec.cantidad_recomendada > 0) {
      conCompra += 1;
      if (rec.inversion_cop !== null && rec.inversion_cop !== undefined) {
        inversionConocida += rec.inversion_cop;
      }
    }
    if (rec.prioridad === "CRITICA") criticos += 1;
    if (rec.prioridad === "REQUIERE_REVISION") revision += 1;
    if (rec.alertas && rec.alertas.length > 0) {
      conAlertas += 1;
      if (rec.alertas.some((a) => a.codigo === "COSTO_DESCONOCIDO")) {
        costoDesconocido += 1;
      }
    }
  }

  dom.kpiInversion.textContent = formatCop(inversionConocida);
  dom.kpiInversionSub.textContent =
    costoDesconocido > 0
      ? `Con costos registrados · + ${costoDesconocido} sin costo unitario`
      : "Todos los ítems a comprar tienen costo";

  dom.kpiComprar.textContent = String(conCompra);
  const totalEvaluados = state.currentPayload
    ? state.currentPayload.resumen.total_pares_evaluados
    : rows.length;
  dom.kpiComprarSub.textContent = `de ${rows.length} visibles (${totalEvaluados} en alcance)`;

  dom.kpiUrgentes.textContent = String(criticos + revision);
  dom.kpiUrgentesSub.textContent = `${criticos} críticos · ${revision} en revisión`;

  dom.kpiAlertas.textContent = String(conAlertas);
  dom.kpiAlertasSub.textContent = `${costoDesconocido} sin costo unitario registrado`;
}

function renderAlertsBadges(alertas) {
  if (!alertas || alertas.length === 0) {
    return '<span class="val-muted">—</span>';
  }
  const seen = new Set();
  const chips = [];
  for (const a of alertas) {
    if (seen.has(a.codigo)) continue;
    seen.add(a.codigo);
    let cls = "alert-chip";
    if (CRITICAL_ALERTS.has(a.codigo)) cls += " alert-chip-critical";
    else if (INFO_ALERTS.has(a.codigo)) cls += " alert-chip-info";
    const label = ALERTA_LABELS[a.codigo] || a.codigo;
    chips.push(
      `<span class="${cls}" title="${escapeHtml(a.mensaje)}">${escapeHtml(label)}</span>`
    );
  }
  return `<div class="alert-list">${chips.join("")}</div>`;
}

function renderTable(rows) {
  dom.tbodyRecomendaciones.innerHTML = "";
  const totalScope = state.currentPayload ? state.currentPayload.recomendaciones.length : 0;
  dom.tableMeta.textContent = `${rows.length} de ${totalScope} registros autorizados · Ordenados por urgencia`;

  if (rows.length === 0) {
    dom.tbodyRecomendaciones.innerHTML =
      '<tr><td colspan="10" class="empty-cell">No hay registros para los filtros activos.</td></tr>';
    return;
  }

  const fragment = document.createDocumentFragment();
  rows.forEach((rec, index) => {
    const tr = document.createElement("tr");

    const prioLabel = PRIORIDAD_LABELS[rec.prioridad] || rec.prioridad;
    const demText =
      rec.demanda_estimada !== null
        ? formatNumber(rec.demanda_estimada, 1)
        : '<span class="val-muted">Por niveles</span>';

    let dispHtml;
    if (rec.disponibilidad_real !== null) {
      dispHtml = `<strong>${escapeHtml(rec.disponibilidad_real)}</strong>`;
      if (rec.desglose.dias_cobertura_actual !== null) {
        dispHtml += `<span class="cell-sub">${formatNumber(rec.desglose.dias_cobertura_actual, 1)} d</span>`;
      }
    } else if (rec.desglose.cantidad_fisica !== null) {
      dispHtml = '<span class="val-unknown">Revisar saldo</span>';
    } else {
      dispHtml = '<span class="val-unknown">Sin registro</span>';
    }

    const cantHtml =
      rec.cantidad_recomendada !== null
        ? `<span class="${rec.cantidad_recomendada > 0 ? "qty-strong" : "val-muted"}">${escapeHtml(rec.cantidad_recomendada)} ${escapeHtml(rec.unidad_etiqueta)}</span>`
        : '<span class="val-unknown">Revisión</span>';

    let invHtml;
    if (rec.cantidad_recomendada === null) {
      invHtml = '<span class="val-muted">—</span>';
    } else if (rec.inversion_cop !== null) {
      invHtml = `<span class="${rec.inversion_cop > 0 ? "" : "val-muted"}">${escapeHtml(formatCop(rec.inversion_cop))}</span>`;
    } else {
      invHtml = '<span class="val-unknown">Sin costo</span>';
    }

    const tipoBodLabel = rec.tipo_bodega === "distribucion" ? "Central" : "Tienda";

    tr.innerHTML = `
      <td><span class="prio-badge prio-${escapeHtml(rec.prioridad)}">${escapeHtml(prioLabel)}</span></td>
      <td>
        <span class="sede-badge" style="background-color:${escapeHtml(rec.sede_color_identidad)};color:${escapeHtml(rec.sede_color_texto)};">
          ${escapeHtml(rec.sede_codigo)} · ${escapeHtml(rec.sede_nombre)}
        </span>
        <span class="cell-sub">Bod. ${escapeHtml(rec.bodega_id)} · ${tipoBodLabel}</span>
      </td>
      <td>
        <div class="prod-name">${escapeHtml(rec.producto_nombre)}</div>
        <span class="cell-sub">#${escapeHtml(rec.producto_id)} · ${escapeHtml(rec.producto_codigo)} · ${escapeHtml(rec.marca)} · ${escapeHtml(rec.proveedor_nombre || "Sin proveedor")}</span>
      </td>
      <td class="num">${demText}</td>
      <td class="num">${dispHtml}</td>
      <td class="num">${rec.transito_confiable > 0 ? escapeHtml(rec.transito_confiable) : '<span class="val-muted">0</span>'}</td>
      <td class="num">${cantHtml}</td>
      <td class="num">${invHtml}</td>
      <td>${renderAlertsBadges(rec.alertas)}</td>
      <td class="no-print">
        <button type="button" class="btn-detail" data-row-index="${index}">Ver por qué</button>
      </td>
    `;
    fragment.appendChild(tr);
  });

  dom.tbodyRecomendaciones.appendChild(fragment);
}

function renderExcludedProducts(excluidos) {
  dom.excludedCount.textContent = String(excluidos.length);
  dom.excludedList.innerHTML = "";
  if (!excluidos || excluidos.length === 0) {
    dom.excludedList.innerHTML = '<div class="excluded-item">No hay productos fuera del cálculo.</div>';
    return;
  }

  for (const ex of excluidos) {
    const div = document.createElement("div");
    div.className = "excluded-item";
    const estadoTxt = !ex.activo
      ? "Inactivo"
      : "Sin control de inventario";
    div.innerHTML = `
      <strong>#${escapeHtml(ex.producto_id)} · ${escapeHtml(ex.codigo)} — ${escapeHtml(ex.nombre)}</strong>
      <div class="cell-sub">${estadoTxt} · ${escapeHtml(ex.motivo)}</div>
    `;
    dom.excludedList.appendChild(div);
  }
}

function openDetailModal(rec) {
  const d = rec.desglose;
  const prioLabel = PRIORIDAD_LABELS[rec.prioridad] || rec.prioridad;
  const metodoLabel = METODO_DEMANDA_LABELS[d.metodo_demanda] || d.metodo_demanda;

  dom.modalBadges.innerHTML = `
    <span class="prio-badge prio-${escapeHtml(rec.prioridad)}">${escapeHtml(prioLabel)}</span>
    <span class="sede-badge" style="background-color:${escapeHtml(rec.sede_color_identidad)};color:${escapeHtml(rec.sede_color_texto)};">
      ${escapeHtml(rec.sede_codigo)} · ${escapeHtml(rec.sede_nombre)} (Bod. ${escapeHtml(rec.bodega_id)})
    </span>
  `;
  dom.modalTitle.textContent = `#${rec.producto_id} · ${rec.producto_nombre}`;
  dom.modalSubtitle.textContent = `${rec.producto_codigo} · ${rec.grupo_inventario} · ${rec.marca} · Proveedor: ${rec.proveedor_nombre || "Sin proveedor"}`;

  const alertasHtml =
    rec.alertas && rec.alertas.length > 0
      ? `<div class="modal-alerts">${rec.alertas
          .map(
            (a) =>
              `<div class="modal-alert-item"><strong>${escapeHtml(ALERTA_LABELS[a.codigo] || a.codigo)}:</strong> ${escapeHtml(a.mensaje)}</div>`
          )
          .join("")}</div>`
      : '<p class="cell-sub">Sin alertas registradas para este producto y bodega.</p>';

  dom.modalBody.innerHTML = `
    <div class="summary-box">
      <strong>Resumen:</strong> ${escapeHtml(rec.justificacion)}
    </div>

    <div class="detail-grid">
      <div class="detail-section">
        <h3>1. Demanda estimada (${escapeHtml(d.horizonte_dias)} días a cubrir)</h3>
        <dl class="kv-list">
          <dt>Criterio de cálculo</dt><dd>${escapeHtml(metodoLabel)}</dd>
          <dt>Período cubierto</dt><dd>${escapeHtml(d.fecha_inicio_horizonte)} a ${escapeHtml(d.fecha_fin_horizonte)}</dd>
          <dt>Días con venta observada</dt><dd>${escapeHtml(d.dias_observados)}</dd>
          <dt>Días excluidos (sin cob. / previo alta / N/A)</dt><dd>${escapeHtml(d.dias_excluidos_sin_cobertura)} / ${escapeHtml(d.dias_excluidos_previo_alta)} / ${escapeHtml(d.dias_excluidos_no_aplica)}</dd>
          <dt>Promedio diario</dt><dd>${d.demanda_diaria_promedio !== null ? formatNumber(d.demanda_diaria_promedio, 2) + " und/día" : "No aplica"}</dd>
          <dt>Demanda proyectada</dt><dd>${d.demanda_estimada !== null ? formatNumber(d.demanda_estimada, 2) + " und." : "No aplica"}</dd>
        </dl>
      </div>

      <div class="detail-section">
        <h3>2. Inventario al corte (${escapeHtml(d.fecha_corte)})</h3>
        <dl class="kv-list">
          <dt>Stock físico</dt><dd>${d.cantidad_fisica !== null ? escapeHtml(d.cantidad_fisica) + " und." : "Sin registro"}</dd>
          <dt>Stock reservado</dt><dd>${d.cantidad_reservada !== null ? escapeHtml(d.cantidad_reservada) + " und." : "Sin registro"}</dd>
          <dt>Disponible real</dt><dd>${d.disponibilidad_real !== null ? escapeHtml(d.disponibilidad_real) + " und." : "Requiere revisión"}</dd>
          <dt>Tránsito confiable</dt><dd>${escapeHtml(d.transito_confiable)} und.</dd>
          <dt>Disponible + tránsito</dt><dd>${d.disponibilidad_con_transito !== null ? escapeHtml(d.disponibilidad_con_transito) + " und." : "—"}</dd>
          <dt>Cobertura actual</dt><dd>${d.dias_cobertura_actual !== null ? formatNumber(d.dias_cobertura_actual, 1) + " días" : "No aplica"}</dd>
        </dl>
      </div>

      <div class="detail-section">
        <h3>3. Niveles y objetivo de inventario</h3>
        <dl class="kv-list">
          <dt>Nivel vital</dt><dd>${d.existencia_vital !== null ? escapeHtml(d.existencia_vital) : "Sin definir"}</dd>
          <dt>Nivel mínimo</dt><dd>${d.existencia_minima !== null ? escapeHtml(d.existencia_minima) : "Sin definir"}</dd>
          <dt>Seguridad configurada</dt><dd>${d.existencia_seguridad_configurada !== null ? escapeHtml(d.existencia_seguridad_configurada) : "Sin definir"}</dd>
          <dt>Seguridad aplicada</dt><dd>${d.stock_seguridad_aplicado !== null ? escapeHtml(d.stock_seguridad_aplicado) + " und." : "—"}</dd>
          <dt>Nivel máximo</dt><dd>${d.existencia_maxima !== null ? escapeHtml(d.existencia_maxima) : "Sin definir"}</dd>
          <dt>Plazo de reposición</dt><dd>${escapeHtml(d.dias_reposicion)} días</dd>
          <dt>Stock objetivo</dt><dd>${d.stock_objetivo !== null ? formatNumber(d.stock_objetivo, 2) + " und." : "—"}</dd>
        </dl>
      </div>

      <div class="detail-section">
        <h3>4. Ajuste comercial e inversión</h3>
        <dl class="kv-list">
          <dt>Faltante bruto</dt><dd>${d.necesidad_bruta !== null ? formatNumber(d.necesidad_bruta, 2) + " und." : "—"}</dd>
          <dt>Faltante neto redondeado</dt><dd>${d.necesidad_neta !== null ? escapeHtml(d.necesidad_neta) + " und." : "—"}</dd>
          <dt>Compra mínima / Lote</dt><dd>${escapeHtml(d.cantidad_minima_compra ?? "—")} / ${escapeHtml(d.multiplo_compra ?? "—")}</dd>
          <dt>Cantidad a comprar</dt><dd>${d.cantidad_recomendada !== null ? escapeHtml(d.cantidad_recomendada) + " " + escapeHtml(rec.unidad_etiqueta) : "Requiere revisión"}</dd>
          <dt>Stock estimado post-compra</dt><dd>${d.stock_proyectado_post_compra !== null ? escapeHtml(d.stock_proyectado_post_compra) + " und." : "—"}</dd>
          <dt>Costo unitario (COP)</dt><dd>${formatCop(d.costo_unitario_cop)}</dd>
          <dt>Inversión estimada (COP)</dt><dd>${formatCop(d.inversion_cop)}</dd>
        </dl>
      </div>
    </div>

    <div class="detail-section">
      <h3>5. Alertas e incertidumbres</h3>
      ${alertasHtml}
    </div>
  `;

  dom.detailModal.classList.remove("hidden");
  dom.btnCerrarModal.focus();
}

function closeDetailModal() {
  dom.detailModal.classList.add("hidden");
}

function applyFiltersAndRender() {
  if (!state.currentPayload) return;

  renderSedePills(state.currentPayload.sedes_consultadas);

  const meta = state.currentPayload.metadatos;
  dom.textoRangoHorizonte.textContent = `Ventana: ${meta.fecha_inicio_horizonte} a ${meta.fecha_fin_horizonte} (${meta.horizonte_dias} días)`;
  dom.badgeCorte.innerHTML = `Corte: <strong>${escapeHtml(meta.fecha_corte)}</strong>`;

  const rows = computeFilteredRows();
  state.visibleRows = rows;
  renderKpis(rows);
  renderTable(rows);
  renderExcludedProducts(state.currentPayload.productos_excluidos || []);
}

function buildLocalCsvContent(rows) {
  const headers = [
    "prioridad",
    "sede_id",
    "sede_codigo",
    "sede_nombre",
    "bodega_id",
    "bodega_codigo",
    "tipo_bodega",
    "producto_id",
    "producto_codigo",
    "producto_nombre",
    "demanda_estimada",
    "disponibilidad_real",
    "transito_confiable",
    "cantidad_recomendada",
    "costo_unitario_cop",
    "inversion_cop",
    "alertas",
    "justificacion",
  ];

  const csvCell = (val) => {
    const str = val === null || val === undefined ? "" : String(val);
    if (/[;"\n\r]/.test(str)) {
      return `"${str.replaceAll('"', '""')}"`;
    }
    return str;
  };

  const lines = [headers.join(";")];
  for (const r of rows) {
    const alertasTxt = (r.alertas || []).map((a) => a.codigo).join("; ");
    lines.push(
      [
        r.prioridad,
        r.sede_id,
        r.sede_codigo,
        r.sede_nombre,
        r.bodega_id,
        r.bodega_codigo,
        r.tipo_bodega,
        r.producto_id,
        r.producto_codigo,
        r.producto_nombre,
        r.demanda_estimada !== null ? r.demanda_estimada.toFixed(2) : "",
        r.disponibilidad_real,
        r.transito_confiable,
        r.cantidad_recomendada,
        r.costo_unitario_cop,
        r.inversion_cop,
        alertasTxt,
        r.justificacion,
      ]
        .map(csvCell)
        .join(";")
    );
  }
  return "\ufeff" + lines.join("\n");
}

function triggerDownloadBlob(content, filename) {
  const blob =
    content instanceof Blob
      ? content
      : new Blob([content], { type: "text/csv;charset=utf-8" });
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  document.body.appendChild(link);
  link.click();
  document.body.removeChild(link);
  URL.revokeObjectURL(url);
}

async function handleExportCsv() {
  if (state.authBlocked || !state.currentPayload) return;

  const sedeSuffix = state.sedeId !== null ? `_s${state.sedeId}` : "";
  const filename = `abastecimiento_sirumba_u${state.usuarioId}_h${state.horizonteDias}${sedeSuffix}.csv`;

  // Si hay búsqueda local activa o estamos sin conexión, exportamos las filas visibles
  if (state.offlineMode || state.busqueda.trim() !== "") {
    triggerDownloadBlob(buildLocalCsvContent(state.visibleRows), filename);
    return;
  }

  try {
    const params = new URLSearchParams({
      horizonte_dias: String(state.horizonteDias),
      formato_excel: "true",
    });
    if (state.sedeId !== null) params.set("sede_id", String(state.sedeId));
    if (state.prioridad) params.set("prioridad", state.prioridad);
    if (state.soloConCompra) params.set("solo_con_compra", "true");
    if (state.soloAlertas) params.set("solo_alertas", "true");

    const resp = await fetch(`/api/recomendaciones/csv?${params.toString()}`, {
      headers: { "X-Actor-Id": String(state.usuarioId) },
    });
    if (!resp.ok) {
      throw new Error(`HTTP ${resp.status}`);
    }
    const rawBuffer = await resp.arrayBuffer();
    const excelBlob = new Blob([rawBuffer], { type: "text/csv;charset=utf-8" });
    triggerDownloadBlob(excelBlob, filename);
  } catch (_err) {
    triggerDownloadBlob(buildLocalCsvContent(state.visibleRows), filename);
  }
}

async function loadRecommendations() {
  syncHorizonButtons();
  safeStorageSet(STORAGE_LAST_CTX_KEY, {
    usuarioId: state.usuarioId,
    horizonteDias: state.horizonteDias,
  });

  const url = `/api/recomendaciones?horizonte_dias=${encodeURIComponent(state.horizonteDias)}`;

  try {
    const resp = await fetch(url, {
      headers: { "X-Actor-Id": String(state.usuarioId) },
    });

    if (resp.status === 401 || resp.status === 403) {
      const errBody = await resp.json().catch(() => ({ detail: "Acceso denegado." }));
      setConnectionStatus(false);
      showErrorPanel(
        `HTTP ${resp.status}`,
        resp.status === 403 ? "Acceso restringido por permisos de sede" : "Usuario no identificado",
        errBody.detail || "El servidor rechazó la solicitud por falta de autorización."
      );
      return;
    }

    if (resp.status === 422) {
      const errBody = await resp.json().catch(() => ({ detail: "Parámetros inválidos." }));
      const msg =
        typeof errBody.detail === "string"
          ? errBody.detail
          : "Indique una cantidad entera de días a cubrir entre 1 y 365.";
      setConnectionStatus(false);
      showErrorPanel("HTTP 422", "Parámetro inválido", msg);
      return;
    }

    if (!resp.ok) {
      throw new Error(`Error del servidor (${resp.status})`);
    }

    const payload = await resp.json();
    const savedAt = new Date().toISOString();
    safeStorageSet(cacheKey(state.usuarioId, state.horizonteDias), {
      savedAt,
      payload,
    });

    hideErrorPanel();
    setConnectionStatus(false);
    state.currentPayload = payload;
    if (
      state.sedeId !== null &&
      !payload.sedes_consultadas.some((s) => s.id === state.sedeId)
    ) {
      state.sedeId = null;
    }
    applyFiltersAndRender();
  } catch (_networkErr) {
    const cached = safeStorageGet(cacheKey(state.usuarioId, state.horizonteDias));
    if (cached && cached.payload) {
      hideErrorPanel();
      setConnectionStatus(true, cached.savedAt);
      state.currentPayload = cached.payload;
      if (
        state.sedeId !== null &&
        !cached.payload.sedes_consultadas.some((s) => s.id === state.sedeId)
      ) {
        state.sedeId = null;
      }
      applyFiltersAndRender();
    } else {
      setConnectionStatus(true, null);
      showErrorPanel(
        "SIN CONEXIÓN",
        "Servidor no disponible y sin copia local",
        `No hay un respaldo guardado en este navegador para el usuario ${state.usuarioId} con ${state.horizonteDias} días a cubrir.`
      );
    }
  }
}

async function bootstrap() {
  dom.badgeCorte = document.getElementById("badge-corte");
  dom.badgeSha = document.getElementById("badge-sha");
  dom.badgeConexion = document.getElementById("badge-conexion");
  dom.textoConexion = document.getElementById("texto-conexion");
  dom.offlineBanner = document.getElementById("offline-banner");
  dom.offlineBannerDetail = document.getElementById("offline-banner-detail");
  dom.selectUsuario = document.getElementById("select-usuario");
  dom.inputHorizonte = document.getElementById("input-horizonte");
  dom.btnAplicarHorizonte = document.getElementById("btn-aplicar-horizonte");
  dom.quickHorizonButtons = Array.from(document.querySelectorAll("[data-horizon]"));
  dom.textoRangoHorizonte = document.getElementById("texto-rango-horizonte");
  dom.sedePills = document.getElementById("sede-pills");
  dom.selectPrioridad = document.getElementById("select-prioridad");
  dom.inputBuscar = document.getElementById("input-buscar");
  dom.toggleSoloCompra = document.getElementById("toggle-solo-compra");
  dom.toggleSoloAlertas = document.getElementById("toggle-solo-alertas");
  dom.btnExportarCsv = document.getElementById("btn-exportar-csv");
  dom.btnImprimir = document.getElementById("btn-imprimir");
  dom.errorPanel = document.getElementById("error-panel");
  dom.errorCode = document.getElementById("error-code");
  dom.errorTitle = document.getElementById("error-title");
  dom.errorMessage = document.getElementById("error-message");
  dom.kpiSection = document.getElementById("kpi-section");
  dom.kpiInversion = document.getElementById("kpi-inversion");
  dom.kpiInversionSub = document.getElementById("kpi-inversion-sub");
  dom.kpiComprar = document.getElementById("kpi-comprar");
  dom.kpiComprarSub = document.getElementById("kpi-comprar-sub");
  dom.kpiUrgentes = document.getElementById("kpi-urgentes");
  dom.kpiUrgentesSub = document.getElementById("kpi-urgentes-sub");
  dom.kpiAlertas = document.getElementById("kpi-alertas");
  dom.kpiAlertasSub = document.getElementById("kpi-alertas-sub");
  dom.tableSection = document.getElementById("table-section");
  dom.tableMeta = document.getElementById("table-meta");
  dom.tbodyRecomendaciones = document.getElementById("tbody-recomendaciones");
  dom.excludedSection = document.getElementById("excluded-section");
  dom.excludedCount = document.getElementById("excluded-count");
  dom.excludedList = document.getElementById("excluded-list");
  dom.detailModal = document.getElementById("detail-modal");
  dom.modalBadges = document.getElementById("modal-badges");
  dom.modalTitle = document.getElementById("modal-title");
  dom.modalSubtitle = document.getElementById("modal-subtitle");
  dom.modalBody = document.getElementById("modal-body");
  dom.btnCerrarModal = document.getElementById("btn-cerrar-modal");
  dom.btnCerrarModalFooter = document.getElementById("btn-cerrar-modal-footer");

  const lastCtx = safeStorageGet(STORAGE_LAST_CTX_KEY);
  if (lastCtx && Number.isInteger(lastCtx.usuarioId)) {
    state.usuarioId = lastCtx.usuarioId;
  }
  if (lastCtx && Number.isInteger(lastCtx.horizonteDias) && lastCtx.horizonteDias >= 1) {
    state.horizonteDias = lastCtx.horizonteDias;
  }

  try {
    const [healthResp, usersResp] = await Promise.all([
      fetch("/health"),
      fetch("/api/usuarios"),
    ]);
    if (healthResp.ok) {
      const healthData = await healthResp.json();
      safeStorageSet(STORAGE_HEALTH_KEY, healthData);
      updateHeaderMeta(healthData);
    }
    if (usersResp.ok) {
      const usersData = await usersResp.json();
      state.usuarios = usersData.usuarios || [];
      safeStorageSet(STORAGE_USERS_KEY, state.usuarios);
    }
  } catch (_err) {
    updateHeaderMeta(safeStorageGet(STORAGE_HEALTH_KEY));
    state.usuarios = safeStorageGet(STORAGE_USERS_KEY) || [
      { id: 9001, nombre: "Compras central DEMO", permiso_consulta: true, sedes_autorizadas: [] },
      { id: 9002, nombre: "Encargado Rodadero DEMO", permiso_consulta: true, sedes_autorizadas: [] },
      { id: 9003, nombre: "Encargado Libano Garagoa DEMO", permiso_consulta: true, sedes_autorizadas: [] },
      { id: 9004, nombre: "Sin permiso DEMO", permiso_consulta: false, sedes_autorizadas: [] },
    ];
  }

  renderUsersSelect();

  dom.selectUsuario.addEventListener("change", () => {
    state.usuarioId = Number(dom.selectUsuario.value);
    state.sedeId = null;
    loadRecommendations();
  });

  for (const btn of dom.quickHorizonButtons) {
    btn.addEventListener("click", () => {
      state.horizonteDias = Number(btn.dataset.horizon);
      loadRecommendations();
    });
  }

  dom.btnAplicarHorizonte.addEventListener("click", () => {
    const val = Number(dom.inputHorizonte.value);
    if (!Number.isInteger(val) || val < 1 || val > 365) {
      showErrorPanel(
        "VALIDACIÓN",
        "Días a cubrir fuera de rango",
        "Indique una cantidad entera de días a cubrir entre 1 y 365."
      );
      return;
    }
    state.horizonteDias = val;
    loadRecommendations();
  });

  dom.inputHorizonte.addEventListener("keydown", (evt) => {
    if (evt.key === "Enter") {
      dom.btnAplicarHorizonte.click();
    }
  });

  dom.selectPrioridad.addEventListener("change", () => {
    state.prioridad = dom.selectPrioridad.value;
    applyFiltersAndRender();
  });

  dom.inputBuscar.addEventListener("input", () => {
    state.busqueda = dom.inputBuscar.value;
    applyFiltersAndRender();
  });

  dom.toggleSoloCompra.addEventListener("change", () => {
    state.soloConCompra = dom.toggleSoloCompra.checked;
    applyFiltersAndRender();
  });

  dom.toggleSoloAlertas.addEventListener("change", () => {
    state.soloAlertas = dom.toggleSoloAlertas.checked;
    applyFiltersAndRender();
  });

  dom.btnExportarCsv.addEventListener("click", handleExportCsv);
  dom.btnImprimir.addEventListener("click", () => window.print());

  dom.tbodyRecomendaciones.addEventListener("click", (evt) => {
    const btn = evt.target.closest("button[data-row-index]");
    if (!btn) return;
    const idx = Number(btn.dataset.rowIndex);
    const rec = state.visibleRows[idx];
    if (rec) openDetailModal(rec);
  });

  dom.btnCerrarModal.addEventListener("click", closeDetailModal);
  dom.btnCerrarModalFooter.addEventListener("click", closeDetailModal);
  dom.detailModal.addEventListener("click", (evt) => {
    if (evt.target === dom.detailModal) closeDetailModal();
  });
  document.addEventListener("keydown", (evt) => {
    if (evt.key === "Escape" && !dom.detailModal.classList.contains("hidden")) {
      closeDetailModal();
    }
  });

  window.addEventListener("offline", () => {
    const cached = safeStorageGet(cacheKey(state.usuarioId, state.horizonteDias));
    setConnectionStatus(true, cached ? cached.savedAt : state.lastSavedAt);
  });

  window.addEventListener("online", () => {
    loadRecommendations();
  });

  await loadRecommendations();
}

document.addEventListener("DOMContentLoaded", bootstrap);

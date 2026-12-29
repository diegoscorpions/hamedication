class MedicationPanel extends HTMLElement {
  set hass(value) {
    this._hass = value;
    if (this.isConnected && !this._catalogRequested) this._loadCatalog();
  }

  connectedCallback() {
    if (!this.shadowRoot) {
      this.attachShadow({ mode: "open" });
      this.shadowRoot.innerHTML = `
        <style>
          :host { display: block; color: var(--primary-text-color, #222);
            background: var(--primary-background-color, #fafafa); min-height: 100vh;
            font-family: sans-serif; }
          main { max-width: 1100px; margin: auto; padding: 24px; }
          h1 { font-size: 24px; } h2 { font-size: 18px; }
          section { border: 1px solid var(--divider-color, #ddd); border-radius: 10px;
            padding: 16px; margin: 16px 0; }
          .fields { display: flex; gap: 16px; flex-wrap: wrap; align-items: end; }
          label { display: flex; flex-direction: column; gap: 6px; }
          input, select, button { font: inherit; padding: 8px; }
          button { cursor: pointer; } button:disabled { cursor: default; }
          #error { color: var(--error-color, #b00020); white-space: pre-wrap; }
          #status { min-height: 24px; }
          .table { overflow: auto; } table { width: 100%; border-collapse: collapse; }
          th, td { padding: 10px; text-align: left; border-bottom: 1px solid #ddd; }
          svg { width: 100%; height: auto; max-height: 240px; }
          .note { color: var(--secondary-text-color, #666); }
        </style>
        <main>
          <h1>Medicación y mediciones</h1>
          <p class="note">Registro personal, sin interpretación clínica. No sustituye atención médica.</p>
          <p id="error" role="alert"></p><p id="status" role="status"></p>
          <section>
            <h2>Historial</h2>
            <div class="fields">
              <label>Persona<select id="person"></select></label>
              <label>Medición<select id="measurement"></select></label>
              <label>Desde (zona horaria del navegador)<input id="start" type="datetime-local"></label>
              <label>Hasta (zona horaria del navegador)<input id="end" type="datetime-local"></label>
              <button id="refresh">Consultar</button>
            </div>
          </section>
          <section>
            <h2>Registrar medición</h2>
            <form id="record" class="fields">
              <label>Medición<select id="record-type" required></select></label>
              <label>Valor<input id="value" type="number" step="any" required></label>
              <label>Fecha y hora (opcional, zona del navegador)<input id="when" type="datetime-local"></label>
              <button id="save" type="submit">Guardar</button>
            </form>
          </section>
          <section>
            <h2>Gráfica</h2><p id="chart-label"></p><div id="chart"></div>
            <p class="note">La gráfica muestra únicamente los registros de la página visible.
              Selecciona una medición para no mezclar unidades ni intervalos.</p>
          </section>
          <section>
            <div class="table"><table>
              <thead><tr><th>Fecha y hora</th><th>Tipo</th><th>Valor</th><th>Unidad</th>
                <th>Intervalo (min)</th><th>Origen</th></tr></thead><tbody id="rows"></tbody>
            </table></div>
            <p id="count"></p>
            <button id="previous">Anterior</button> <button id="next">Siguiente</button>
          </section>
        </main>`;
      this._offset = 0;
      this._requestId = 0;
      this._el("person").addEventListener("change", () => {
        this._populateMeasurements();
        this._offset = 0;
        this._loadHistory();
      });
      this._el("measurement").addEventListener("change", () => {
        this._offset = 0;
        this._loadHistory();
      });
      this._el("refresh").addEventListener("click", () => {
        this._offset = 0;
        this._loadHistory();
      });
      this._el("previous").addEventListener("click", () => {
        this._offset = Math.max(0, this._offset - 100);
        this._loadHistory();
      });
      this._el("next").addEventListener("click", () => {
        this._offset += 100;
        this._loadHistory();
      });
      this._el("record").addEventListener("submit", (event) => {
        event.preventDefault();
        this._record();
      });
    }
    if (this._hass && !this._catalogRequested) this._loadCatalog();
  }

  _el(id) { return this.shadowRoot.getElementById(id); }
  _error(error) { this._el("error").textContent = error.message || String(error); }

  _option(select, value, label) {
    const option = document.createElement("option");
    option.value = value;
    option.textContent = label;
    select.append(option);
  }

  async _loadCatalog() {
    this._catalogRequested = true;
    try {
      this._catalog = await this._hass.callWS({ type: "control_medicacion/catalog" });
      const select = this._el("person");
      select.replaceChildren();
      for (const [id, name] of Object.entries(this._catalog.people)) this._option(select, id, name);
      this._populateMeasurements();
      await this._loadHistory();
    } catch (error) {
      this._catalogRequested = false;
      this._error(error);
    }
  }

  _populateMeasurements() {
    const filter = this._el("measurement");
    const record = this._el("record-type");
    filter.replaceChildren();
    record.replaceChildren();
    this._option(filter, "", "Todas");
    for (const item of this._catalog.measurements) {
      if (item.person_id !== this._el("person").value) continue;
      const interval = item.interval_minutes ? ` / ${item.interval_minutes} min` : "";
      const label = `${item.name} (${item.unit}${interval})`;
      this._option(filter, item.config_entry_id, label);
      this._option(record, item.config_entry_id, label);
    }
    this._el("save").disabled = !record.options.length;
  }

  _iso(id) {
    const value = this._el(id).value;
    return value ? new Date(value).toISOString() : undefined;
  }

  async _loadHistory() {
    const requestId = ++this._requestId;
    this._el("error").textContent = "";
    this._el("previous").disabled = true;
    this._el("next").disabled = true;
    this._el("rows").replaceChildren();
    this._el("chart").replaceChildren();
    this._el("chart-label").textContent = "";
    this._el("count").textContent = "";
    if (!this._el("person").value) {
      this._el("status").textContent = "Crea un perfil de persona desde la integración.";
      this._el("rows").replaceChildren();
      this._el("chart").replaceChildren();
      this._el("count").textContent = "";
      return;
    }
    this._el("status").textContent = "Consultando…";
    try {
      const message = {
        type: "control_medicacion/history", person_id: this._el("person").value,
        limit: 100, offset: this._offset,
      };
      const entryId = this._el("measurement").value;
      if (entryId) message.config_entry_id = entryId;
      const start = this._iso("start");
      const end = this._iso("end");
      if (start) message.start = start;
      if (end) message.end = end;
      const result = await this._hass.callWS(message);
      if (requestId !== this._requestId) return;
      this._renderRows(result.items);
      this._renderChart(result.items, entryId);
      this._el("count").textContent = result.total
        ? `${this._offset + 1}–${this._offset + result.items.length} de ${result.total}`
        : "Sin mediciones en este periodo.";
      this._el("previous").disabled = this._offset === 0;
      this._el("next").disabled = !result.has_more;
      this._el("status").textContent = "";
    } catch (error) {
      if (requestId !== this._requestId) return;
      this._el("rows").replaceChildren();
      this._el("chart").replaceChildren();
      this._el("count").textContent = "";
      this._el("status").textContent = "";
      this._error(error);
    }
  }

  _renderRows(items) {
    const rows = this._el("rows");
    rows.replaceChildren();
    for (const item of items) {
      const row = document.createElement("tr");
      for (const value of [
        new Date(item.measured_at).toLocaleString(), item.metric, item.value,
        item.unit, item.interval_minutes || "—", item.source,
      ]) {
        const cell = document.createElement("td");
        cell.textContent = String(value);
        row.append(cell);
      }
      rows.append(row);
    }
  }

  _renderChart(items, entryId) {
    const container = this._el("chart");
    container.replaceChildren();
    this._el("chart-label").textContent = "";
    if (!entryId || !items.length) {
      container.textContent = entryId ? "Sin datos." : "Selecciona una medición.";
      return;
    }
    const sorted = [...items].sort((a, b) => Date.parse(a.measured_at) - Date.parse(b.measured_at));
    const values = sorted.map((item) => item.value);
    const dates = sorted.map((item) => Date.parse(item.measured_at));
    const min = Math.min(...values), max = Math.max(...values);
    const first = dates[0], last = dates[dates.length - 1];
    const points = sorted.map((item, index) => [
      20 + (dates[index] - first) / (last - first || 1) * 760,
      200 - (item.value - min) / (max - min || 1) * 170,
    ]);
    const namespace = "http://www.w3.org/2000/svg";
    const svg = document.createElementNS(namespace, "svg");
    svg.setAttribute("viewBox", "0 0 800 220");
    svg.setAttribute("role", "img");
    svg.setAttribute("aria-label", `Mediciones entre ${min} y ${max} ${sorted[0].unit}`);
    const line = document.createElementNS(namespace, "polyline");
    line.setAttribute("points", points.map((point) => point.join(",")).join(" "));
    line.setAttribute("fill", "none");
    line.setAttribute("stroke", "var(--primary-color, #03a9f4)");
    line.setAttribute("stroke-width", "2");
    svg.append(line);
    for (const [index, point] of points.entries()) {
      const dot = document.createElementNS(namespace, "circle");
      dot.setAttribute("cx", String(point[0]));
      dot.setAttribute("cy", String(point[1]));
      dot.setAttribute("r", "4");
      dot.setAttribute("fill", "var(--primary-color, #03a9f4)");
      const title = document.createElementNS(namespace, "title");
      title.textContent = `${new Date(sorted[index].measured_at).toLocaleString()}: ${values[index]} ${sorted[index].unit}`;
      dot.append(title);
      svg.append(dot);
    }
    container.append(svg);
    this._el("chart-label").textContent =
      `${new Date(first).toLocaleString()} → ${new Date(last).toLocaleString()}; mínimo ${min}, máximo ${max} ${sorted[0].unit}`;
  }

  async _record() {
    this._el("error").textContent = "";
    this._el("save").disabled = true;
    try {
      const message = {
        type: "control_medicacion/record",
        config_entry_id: this._el("record-type").value,
        value: this._el("value").value,
      };
      const when = this._iso("when");
      if (when) message.measured_at = when;
      await this._hass.callWS(message);
      this._el("value").value = "";
      this._el("when").value = "";
      this._offset = 0;
      await this._loadHistory();
    } catch (error) {
      this._error(error);
    } finally {
      this._el("save").disabled = !this._el("record-type").options.length;
    }
  }
}

customElements.define("control-medicacion-panel", MedicationPanel);

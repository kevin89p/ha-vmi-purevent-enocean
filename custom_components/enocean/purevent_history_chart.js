// Lovelace cards for Purevent history and maintenance.
const tag = "purevent-history-chart";
const hour = 3600000;

function numberState(state, axis) {
  if (state == null || state === "") return null;
  const value = Number(state);
  return Number.isFinite(value) && (axis !== "airflow" || value >= 0) ? value : null;
}

function historyPoints(rows, axis) {
  return rows.map((row) => {
    const time = row.lu ?? row.lc;
    return {
      time: typeof time === "number" ? time * 1000 : Date.parse(time ?? row.last_updated ?? row.last_changed),
      value: numberState(row.s ?? row.state, axis),
    };
  }).filter(({ time }) => Number.isFinite(time));
}

function scaleFor(values, airflow) {
  const step = airflow ? 100 : 10;
  if (!values.length) return { min: 0, max: step, step };
  let low = airflow ? 0 : (values[0] ?? 0);
  let high = values[0];
  for (const value of values) {
    low = Math.min(low, value);
    high = Math.max(high, value);
  }
  if (airflow) return { min: 0, max: Math.max(step, Math.ceil(high / step) * step), step };
  const min = Math.floor(low / step) * step;
  const max = Math.ceil(high / step) * step;
  return { min: min === max ? min - step : min, max, step };
}

function axisTicks({ min, max, step }) {
  const intervals = (max - min) / step;
  const skip = Math.max(1, Math.ceil(intervals / 7));
  const labels = Array.from({ length: Math.ceil(intervals / skip) }, (_, index) =>
    min + index * skip * step,
  );
  return [...labels, max];
}

function traceHistory(ctx, points, x, y, right, { step = false, baseline } = {}) {
  let startX;
  let previous = null;
  const closeArea = (endX) => {
    if (baseline === undefined) return;
    ctx.lineTo(endX, baseline);
    ctx.lineTo(startX, baseline);
    ctx.closePath();
  };
  for (const { time, value } of points) {
    const px = x(time);
    if (previous !== null && (value === null || step)) ctx.lineTo(px, previous);
    if (value === null) {
      if (previous !== null) closeArea(px);
      previous = null;
      continue;
    }
    const py = y(value);
    if (previous === null) {
      ctx.moveTo(px, py);
      startX = px;
    } else {
      ctx.lineTo(px, py);
    }
    previous = py;
  }
  if (previous !== null) {
    ctx.lineTo(right, previous);
    closeArea(right);
  }
}

class PureventHistoryChart extends HTMLElement {
  constructor() {
    super();
    this.revision = 0;
    this.observer = new ResizeObserver(() => this.draw());
    this.attachShadow({ mode: "open" });
    this.shadowRoot.innerHTML = `
      <style>
        :host { display: block; min-width: 0; }
        ha-card { padding: 16px; }
        h2 { font-size: 1.16rem; font-weight: 580; line-height: 1.3; margin: 0 0 12px; }
        .metrics {
          display: grid; grid-template-columns: repeat(auto-fit, minmax(75px, 1fr));
          gap: 7px; margin-bottom: 10px;
        }
        .metric {
          display: grid; gap: 4px; place-content: start; padding: 7px 5px;
          background: transparent; color: var(--primary-text-color);
          border: 0; border-top: 2px solid var(--series-color); border-radius: 2px 2px 7px 7px;
          min-width: 0; text-align: start; cursor: pointer; font: inherit;
        }
        .metric[data-axis="airflow"] { border-top-style: dashed; }
        .metric[data-area] { background: color-mix(in srgb, var(--series-color) 12%, transparent); }
        .metric:hover { background: var(--secondary-background-color); }
        .metric[aria-pressed=false] { opacity: 0.47; }
        .metric-label { font-size: 0.75rem; line-height: 1.2; overflow-wrap: anywhere; }
        .reading { white-space: nowrap; color: var(--series-color); }
        .value { font-size: clamp(1.05rem, 3vw, 1.48rem); font-weight: 700; }
        .unit { font-size: 0.7rem; margin-inline-start: 2px; color: var(--secondary-text-color); }
        .plot { position: relative; }
        canvas { display: block; width: 100%; height: clamp(210px, 28vw, 290px); }
        :focus-visible { outline: 2px solid var(--primary-color); outline-offset: 3px; }
        .status { color: var(--secondary-text-color); margin: 8px 0 0; font-size: 0.8rem; }
        .tooltip {
          position: absolute; top: 20px; z-index: 1; pointer-events: none; padding: 8px 11px;
          display: grid; gap: 4px; border: 1px solid var(--divider-color);
          background: var(--card-background-color, var(--primary-background-color));
          color: var(--primary-text-color); box-shadow: 0 4px 14px #0003;
          border-radius: 8px; max-width: 65%; font-size: 0.75rem; line-height: 1.25;
        }
        .tooltip[hidden] { display: none; }
        .tooltip-row { display: flex; justify-content: space-between; gap: 8px; }
        .tooltip-value { white-space: nowrap; }
        @media (max-width: 420px) { ha-card { padding: 13px 10px; } }
      </style>
      <ha-card>
        <h2></h2>
        <div class="metrics"></div>
        <div class="plot">
          <canvas tabindex="0" role="img"></canvas>
          <div class="tooltip" role="status" hidden></div>
        </div>
        <p class="status" role="status" hidden></p>
      </ha-card>`;
    this.canvas = this.shadowRoot.querySelector("canvas");
    this.tooltip = this.shadowRoot.querySelector(".tooltip");
    this.status = this.shadowRoot.querySelector(".status");
    this.canvas.addEventListener("pointermove", (event) => {
      this.inspect(event.clientX - this.canvas.getBoundingClientRect().left);
    });
    this.canvas.addEventListener("pointerdown", (event) => {
      this.inspect(event.clientX - this.canvas.getBoundingClientRect().left);
    });
    this.canvas.addEventListener("pointerleave", (event) => {
      if (event.pointerType === "mouse") this.clearCursor();
    });
    this.canvas.addEventListener("pointercancel", () => this.clearCursor());
    this.canvas.addEventListener("blur", () => this.clearCursor());
    this.canvas.addEventListener("keydown", (event) => this.handleKey(event));
  }

  setConfig(config) {
    if (!Array.isArray(config.entities) || !config.entities.length) {
      throw new Error("Purevent history chart requires at least one entity.");
    }
    this.config = config;
    this.revision++;
    this.loading = false;
    this.history = undefined;
    this.window = undefined;
    this.cursor = undefined;
    const metrics = this.shadowRoot.querySelector(".metrics");
    metrics.replaceChildren();
    this.shadowRoot.querySelector("h2").textContent = config.title ?? "VMI Purevent";
    this.series = config.entities.map((settings) => {
      const button = document.createElement("button");
      const axis = settings.axis === "airflow" ? "airflow" : "temperature";
      const area = axis === "temperature" && settings.area === true;
      button.type = "button";
      button.className = "metric";
      button.dataset.axis = axis;
      button.toggleAttribute("data-area", area);
      button.setAttribute("aria-pressed", "true");
      button.style.setProperty("--series-color", settings.color);
      button.innerHTML = '<span class="reading"><span class="value">—</span><span class="unit"></span></span><span class="metric-label"></span>';
      button.querySelector(".metric-label").textContent = settings.name;
      button.addEventListener("click", () => {
        button.setAttribute("aria-pressed", String(button.getAttribute("aria-pressed") !== "true"));
        this.draw();
      });
      metrics.append(button);
      return { ...settings, button, axis, area };
    });
    this.updateReadings();
    if (this.isConnected) this.loadHistory();
  }

  set hass(hass) {
    const first = !this._hass;
    const themeChanged = this._hass?.selectedTheme !== hass.selectedTheme;
    const previous = this._hass;
    this._hass = hass;
    if (first || previous.language !== hass.language || previous.config?.time_zone !== hass.config?.time_zone) {
      this.numberFormat = new Intl.NumberFormat(hass.language, { maximumFractionDigits: 1 });
      const time = { hour: "2-digit", minute: "2-digit", timeZone: hass.config?.time_zone };
      this.timeFormat = new Intl.DateTimeFormat(hass.language, time);
      this.dateTimeFormat = new Intl.DateTimeFormat(hass.language, { ...time, day: "numeric", month: "short" });
      this.updateReadings();
    } else if (this.series?.some(({ entity }) => previous.states[entity] !== hass.states[entity])) {
      this.updateReadings();
    }
    if (this.isConnected && first) this.loadHistory();
    if (themeChanged) requestAnimationFrame(() => this.draw());
  }

  connectedCallback() {
    this.observer.observe(this.canvas);
    this.loadHistory();
    this.timer = window.setInterval(() => {
      if (!document.hidden) this.loadHistory();
    }, 120000);
  }

  disconnectedCallback() {
    this.revision++;
    this.loading = false;
    this.observer.disconnect();
    window.clearInterval(this.timer);
  }

  getCardSize() {
    return 7;
  }

  formatNumber(value) {
    return this.numberFormat.format(value);
  }

  formatTime(time, day = false) {
    return (day ? this.dateTimeFormat : this.timeFormat).format(time);
  }

  axisUnit(axis) {
    const measured = this.series.find((item) => item.axis === axis && item.unit);
    return measured?.unit ?? (axis === "airflow" ? "m³/h" : "°C");
  }

  updateReadings() {
    if (!this.series || !this._hass) return;
    const french = this._hass.language?.startsWith("fr");
    this.canvas.setAttribute("aria-label", french
      ? "Historique Purevent. Flèches gauche et droite pour parcourir les mesures."
      : "Purevent history. Use left and right arrows to inspect readings.");
    for (const series of this.series) {
      const state = this._hass.states[series.entity];
      series.unit = state?.attributes.unit_of_measurement ?? "";
      const value = numberState(state?.state, series.axis);
      series.button.querySelector(".value").textContent = value === null ? "—" : this.formatNumber(value);
      series.button.querySelector(".unit").textContent = series.unit;
    }
  }

  async loadHistory() {
    if (!this._hass || !this.config || this.loading) return;
    this.loading = true;
    if (!this.history) {
      this.showStatus(this._hass.language?.startsWith("fr") ? "Chargement de l’historique…" : "Loading history…");
    }
    const revision = this.revision;
    const start = Date.now() - hour * (this.config.hours_to_show ?? 24);
    try {
      const history = await this._hass.callWS({
        type: "history/history_during_period",
        entity_ids: this.series.map((series) => series.entity),
        start_time: new Date(start).toISOString(),
        minimal_response: true,
        no_attributes: true,
      });
      if (revision !== this.revision) return;
      this.history = Object.fromEntries(this.series.map(({ entity, axis }) => [
        entity, historyPoints(history[entity] ?? [], axis),
      ]));
      this.window = { start, end: Date.now() };
      this.draw();
      const hasData = Object.values(this.history).some((points) => points.some((point) => point.value !== null));
      this.showStatus(hasData ? "" : this._hass.language?.startsWith("fr")
        ? "Aucune mesure enregistrée sur cette période."
        : "No readings were recorded in this period.");
    } catch {
      if (revision === this.revision) {
        this.showStatus(this._hass.language?.startsWith("fr")
          ? "L’historique est temporairement indisponible."
          : "History is temporarily unavailable.");
      }
    } finally {
      if (revision === this.revision) this.loading = false;
    }
  }

  showStatus(message) {
    this.status.hidden = !message;
    this.status.textContent = message;
  }

  draw() {
    if (!this.history || !this.isConnected) return;
    const width = this.canvas.clientWidth;
    const height = this.canvas.clientHeight;
    if (width < 140 || height < 90) return;
    const ratio = Math.min(window.devicePixelRatio || 1, 3);
    this.canvas.width = Math.round(width * ratio);
    this.canvas.height = Math.round(height * ratio);
    const ctx = this.canvas.getContext("2d");
    ctx.scale(ratio, ratio);
    const style = getComputedStyle(this);
    const secondary = style.getPropertyValue("--secondary-text-color").trim() || "#777";
    const divider = style.getPropertyValue("--divider-color").trim() || "#8885";
    const visible = this.series.filter((series) => series.button.getAttribute("aria-pressed") === "true");
    const temperature = visible.filter((series) => series.axis === "temperature");
    const airflow = visible.filter((series) => series.axis === "airflow");
    const values = (series) => series.flatMap(({ entity }) =>
      this.history[entity].map(({ value }) => value).filter((value) => value !== null),
    );
    const scales = { temperature: scaleFor(values(temperature), false), airflow: scaleFor(values(airflow), true) };
    const left = temperature.length ? 39 : 8;
    const right = width - (airflow.length ? 41 : 8);
    const top = 23;
    const bottom = height - 23;
    const { start, end } = this.window;
    const duration = end - start;
    const x = (time) => left + (time - start) / duration * (right - left);
    const y = (value, axis) => {
      const { min, max } = scales[axis];
      return bottom - (value - min) / (max - min) * (bottom - top);
    };
    this.bounds = { left, right, width };

    ctx.font = "11px system-ui, sans-serif";
    ctx.fillStyle = secondary;
    ctx.strokeStyle = divider;
    for (const axis of ["temperature", "airflow"]) {
      const isTemperature = axis === "temperature";
      if (!(isTemperature ? temperature.length : airflow.length)) continue;
      const drawGrid = isTemperature || !temperature.length;
      ctx.setLineDash(drawGrid ? [3, 4] : []);
      ctx.textAlign = isTemperature ? "right" : "left";
      for (const tick of axisTicks(scales[axis])) {
        const tickY = y(tick, axis);
        ctx.beginPath();
        ctx.moveTo(drawGrid ? left : right, tickY);
        ctx.lineTo(drawGrid ? right : right + 3, tickY);
        ctx.stroke();
        ctx.fillText(this.formatNumber(tick), isTemperature ? left - 6 : right + 6, tickY + 4);
      }
    }
    if (temperature.length) {
      ctx.textAlign = "left";
      ctx.fillText(this.axisUnit("temperature"), left, 13);
    }
    if (airflow.length) {
      ctx.fillStyle = airflow[0].color;
      ctx.textAlign = "right";
      ctx.fillText(this.axisUnit("airflow"), right, 13);
    }
    ctx.fillStyle = secondary;
    const intervals = width < 410 ? 4 : 6;
    for (let i = 0; i <= intervals; i++) {
      const time = start + duration * i / intervals;
      ctx.textAlign = i === 0 ? "left" : i === intervals ? "right" : "center";
      ctx.fillText(this.formatTime(time), x(time), height - 4);
    }

    ctx.save();
    ctx.beginPath();
    ctx.rect(left, top - 1, right - left, bottom - top + 2);
    ctx.clip();
    ctx.lineJoin = "round";
    ctx.lineCap = "round";
    ctx.lineWidth = 2;
    for (const series of temperature) {
      if (!series.area) continue;
      ctx.save();
      ctx.globalAlpha = 0.22;
      ctx.fillStyle = series.color;
      ctx.beginPath();
      traceHistory(ctx, this.history[series.entity], x, (value) => y(value, series.axis), right, { baseline: bottom });
      ctx.fill();
      ctx.restore();
    }
    for (const series of visible) {
      const isAirflow = series.axis === "airflow";
      ctx.setLineDash(isAirflow ? [7, 7] : []);
      ctx.strokeStyle = series.color;
      ctx.beginPath();
      traceHistory(ctx, this.history[series.entity], x, (value) => y(value, series.axis), right, { step: isAirflow });
      ctx.stroke();
    }
    if (this.cursor !== undefined) {
      ctx.lineWidth = 1;
      ctx.strokeStyle = secondary;
      ctx.setLineDash([3, 3]);
      ctx.beginPath();
      ctx.moveTo(x(this.cursor), top);
      ctx.lineTo(x(this.cursor), bottom);
      ctx.stroke();
    }
    ctx.restore();
  }

  inspect(position) {
    if (!this.window || !this.bounds) return;
    const { left, right, width } = this.bounds;
    const fraction = Math.min(1, Math.max(0, (position - left) / (right - left)));
    this.cursor = this.window.start + fraction * (this.window.end - this.window.start);
    this.tooltip.textContent = this.formatTime(this.cursor, true);
    for (const series of this.series) {
      if (series.button.getAttribute("aria-pressed") !== "true") continue;
      const point = this.history[series.entity].findLast((sample) => sample.time <= this.cursor);
      const row = document.createElement("span");
      row.className = "tooltip-row";
      const label = document.createElement("span");
      label.textContent = series.name;
      const value = document.createElement("strong");
      value.className = "tooltip-value";
      value.textContent = point?.value == null ? "—" : `${this.formatNumber(point.value)} ${series.unit}`;
      row.append(label, value);
      this.tooltip.append(row);
    }
    this.tooltip.style.insetInlineStart = position > width / 2 ? "0" : "";
    this.tooltip.style.insetInlineEnd = position > width / 2 ? "" : "0";
    this.tooltip.hidden = false;
    this.draw();
  }

  clearCursor() {
    if (this.cursor === undefined) return;
    this.cursor = undefined;
    this.tooltip.hidden = true;
    this.draw();
  }

  handleKey(event) {
    if (event.key === "Escape") this.clearCursor();
    if (!this.bounds || !["ArrowLeft", "ArrowRight"].includes(event.key)) return;
    event.preventDefault();
    const { start, end } = this.window;
    const { left, right } = this.bounds;
    const fraction = this.cursor === undefined ? 0.5 : (this.cursor - start) / (end - start);
    const direction = event.key === "ArrowRight" ? 1 : -1;
    this.inspect(left + (right - left) * (fraction + direction / 48));
  }
}

if (!customElements.get(tag)) customElements.define(tag, PureventHistoryChart);

function filterLife(dirtState, weeksState, replacementDays) {
  const rawDirt = numberState(dirtState);
  const dirt = rawDirt !== null && rawDirt >= 0 && rawDirt <= 100 ? Math.round(rawDirt) : null;
  const rawWeeks = numberState(weeksState);
  const weeks = Number.isInteger(rawWeeks) && rawWeeks >= 0 && rawWeeks <= 255 ? rawWeeks : null;
  return {
    dirt,
    remaining: dirt !== null ? 100 - dirt : null,
    weeks,
    // The timer is reported in whole weeks. Use the middle day of the current week.
    days: weeks !== null ? Math.max(0, replacementDays - 7 * weeks - 3) : null,
  };
}

function filterStatus(remaining, days, french) {
  if (remaining === null && days === null) {
    return {
      level: "missing",
      color: "var(--secondary-text-color, #888)",
      label: french ? "Indisponible" : "Unavailable",
    };
  }
  const critical = remaining !== null ? remaining < 15 : days <= 30;
  if (critical) {
    return {
      level: "critical",
      color: "#e04f44",
      label: french ? "À remplacer bientôt" : "Replace soon",
    };
  }
  const warning = remaining !== null ? remaining < 40 : days <= 90;
  if (warning) {
    return {
      level: "warning",
      color: "#f0a21c",
      label: french ? "À prévoir" : "Plan replacement",
    };
  }
  return {
    level: "ok",
    color: "#3aa76d",
    label: french ? "Bon état" : "Good condition",
  };
}

class PureventFilterAutonomy extends HTMLElement {
  setConfig(config) {
    const replacementDays = config.replacement_days ?? 365;
    if ((!config.entity && !config.maintenance_weeks) ||
        !Number.isSafeInteger(replacementDays) || replacementDays < 1) {
      throw new Error("Configure a filter sensor and a positive renewal interval in days.");
    }
    this.config = { ...config, replacement_days: replacementDays };
    const root = this.shadowRoot ?? this.attachShadow({ mode: "open" });
    root.innerHTML = `
      <style>
        :host { display: block; height: 100%; min-width: 0; }
        ha-card {
          height: 100%; box-sizing: border-box; overflow: hidden;
          --status-color: var(--secondary-text-color, #888);
          --status-bg: color-mix(in srgb, var(--status-color) 16%, transparent);
        }
        .card-action {
          display: block; width: 100%; height: 100%; box-sizing: border-box;
          margin: 0; border: 0; background: none; color: inherit; font: inherit;
          text-align: start; cursor: pointer;
          border-radius: var(--ha-card-border-radius, 12px);
          transition: background-color 140ms ease;
        }
        .card-action:hover { background: color-mix(in srgb, var(--primary-text-color) 4%, transparent); }
        .card-action:focus-visible { outline: 2px solid var(--primary-color); outline-offset: -2px; }
        .icon-badge {
          width: 36px; height: 36px; border-radius: 50%; flex-shrink: 0;
          display: grid; place-items: center;
          background: var(--status-bg); color: var(--status-color);
        }
        .icon-badge ha-icon { --mdc-icon-size: 20px; display: flex; }
        .tabular { font-variant-numeric: tabular-nums; }

        /* Full card (Entretien) */
        .full .card-action { display: grid; gap: 12px; padding: clamp(14px, 4%, 20px); }
        .full-header { display: flex; align-items: center; justify-content: space-between; gap: 10px; min-width: 0; }
        .full-heading { display: flex; align-items: center; gap: 10px; min-width: 0; }
        .full-titles { min-width: 0; }
        .full-title { display: block; font-size: 0.95rem; font-weight: 600; line-height: 1.25; }
        .full-sub { display: block; font-size: 0.78rem; color: var(--secondary-text-color); line-height: 1.3; }
        .status-pill {
          flex-shrink: 0; padding: 3px 10px; border-radius: 999px;
          font-size: 0.75rem; font-weight: 600; line-height: 1.3; white-space: nowrap;
          background: var(--status-bg); color: var(--status-color);
        }
        .dial { width: min(100%, 248px); margin: 2px auto 0; }
        .dial svg { display: block; width: 100%; height: auto; overflow: visible; }
        .gauge-track { stroke: var(--divider-color, #8884); opacity: 0.55; }
        .gauge-zone { opacity: 0.28; }
        .gauge-active { stroke: var(--status-color); transition: stroke 200ms ease; }
        .gauge-halo { fill: var(--status-color); opacity: 0.22; }
        .gauge-dot {
          fill: var(--card-background-color, var(--primary-background-color, #fff));
          stroke: var(--status-color);
        }
        .gauge-value {
          font-size: 34px; font-weight: 700; fill: var(--status-color);
          font-variant-numeric: tabular-nums;
        }
        .gauge-caption { font-size: 12px; fill: var(--secondary-text-color); }
        .metrics {
          display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 6px;
          padding-top: 10px; border-top: 1px solid var(--divider-color, #8883);
          text-align: center;
        }
        .metric { min-width: 0; padding-inline: 4px; }
        .metric + .metric { border-inline-start: 1px solid var(--divider-color, #8883); }
        .metric-value {
          display: block; font-size: 0.92rem; font-weight: 650; line-height: 1.25;
          font-variant-numeric: tabular-nums;
        }
        .metric-label {
          display: block; font-size: 0.74rem; color: var(--secondary-text-color);
          line-height: 1.3; overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
        }
        .full .compact-body { display: none; }

        /* Compact card (Pilotage — aligned with HA tile cards) */
        .compact .card-action {
          display: flex; align-items: center; gap: 10px;
          min-height: 56px; padding: 10px 12px;
        }
        .compact .full-header, .compact .dial, .compact .metrics { display: none; }
        .compact-body { display: flex; align-items: center; gap: 10px; width: 100%; min-width: 0; }
        .compact-text { flex: 1; min-width: 0; display: grid; gap: 2px; }
        .compact-top { display: flex; align-items: baseline; justify-content: space-between; gap: 6px; }
        .compact-title {
          font-size: 14px; font-weight: 500; line-height: 20px;
          overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
        }
        .compact-pct {
          font-size: 12px; font-weight: 650; color: var(--status-color);
          font-variant-numeric: tabular-nums; white-space: nowrap;
        }
        .compact-sub {
          font-size: 12px; line-height: 16px; color: var(--secondary-text-color);
          overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
        }
        .compact-bar {
          margin-top: 3px; height: 4px; width: 100%; border-radius: 999px;
          background: color-mix(in srgb, var(--divider-color, #888) 45%, transparent);
          overflow: hidden;
        }
        .compact-bar-fill {
          height: 100%; border-radius: 999px; background: var(--status-color);
          transition: width 200ms ease, background-color 200ms ease;
        }
        [hidden] { display: none !important; }
      </style>
      <ha-card class="${config.compact ? "compact" : "full"}">
        <button type="button" class="card-action">
          <div class="full-header">
            <div class="full-heading">
              <span class="icon-badge"><ha-icon icon="mdi:air-filter" aria-hidden="true"></ha-icon></span>
              <span class="full-titles">
                <span class="full-title"></span>
                <span class="full-sub"></span>
              </span>
            </div>
            <span class="status-pill"></span>
          </div>
          <div class="dial">
            <svg viewBox="0 0 220 124" aria-hidden="true">
              <path class="gauge-track" d="M 22 108 A 88 88 0 0 1 198 108" fill="none" stroke-width="14" stroke-linecap="round" />
              <path class="gauge-zone" d="M 22 108 A 88 88 0 0 1 31.6 68.1" fill="none" stroke="#e04f44" stroke-width="12" stroke-linecap="round" />
              <path class="gauge-zone" d="M 35.8 60.5 A 88 88 0 0 1 82.8 24.3" fill="none" stroke="#f0a21c" stroke-width="12" stroke-linecap="round" />
              <path class="gauge-zone" d="M 91.5 21.9 A 88 88 0 0 1 198 108" fill="none" stroke="#3aa76d" stroke-width="12" stroke-linecap="round" />
              <path class="gauge-active" d="" fill="none" stroke-width="12" stroke-linecap="round" />
              <circle class="gauge-halo" cx="22" cy="108" r="12" hidden />
              <circle class="gauge-dot" cx="22" cy="108" r="6.5" stroke-width="3.5" hidden />
              <text class="gauge-value" x="110" y="92" text-anchor="middle">—</text>
              <text class="gauge-caption" x="110" y="111" text-anchor="middle"></text>
            </svg>
          </div>
          <div class="metrics">
            <div class="metric">
              <span class="metric-value metric-days">—</span>
              <span class="metric-label metric-date"></span>
            </div>
            <div class="metric">
              <span class="metric-value metric-weeks">—</span>
              <span class="metric-label metric-weeks-label"></span>
            </div>
            <div class="metric">
              <span class="metric-value metric-dirt">—</span>
              <span class="metric-label metric-dirt-label"></span>
            </div>
          </div>
          <div class="compact-body">
            <span class="icon-badge"><ha-icon icon="mdi:air-filter" aria-hidden="true"></ha-icon></span>
            <span class="compact-text">
              <span class="compact-top">
                <span class="compact-title"></span>
                <span class="compact-pct"></span>
              </span>
              <span class="compact-sub"></span>
              <span class="compact-bar"><span class="compact-bar-fill"></span></span>
            </span>
          </div>
        </button>
      </ha-card>`;
    this.card = root.querySelector("ha-card");
    this.actionButton = root.querySelector(".card-action");
    this.fullTitle = root.querySelector(".full-title");
    this.fullSub = root.querySelector(".full-sub");
    this.statusPill = root.querySelector(".status-pill");
    this.activeArc = root.querySelector(".gauge-active");
    this.markerHalo = root.querySelector(".gauge-halo");
    this.markerDot = root.querySelector(".gauge-dot");
    this.value = root.querySelector(".gauge-value");
    this.caption = root.querySelector(".gauge-caption");
    this.metricDays = root.querySelector(".metric-days");
    this.metricDate = root.querySelector(".metric-date");
    this.metricWeeks = root.querySelector(".metric-weeks");
    this.metricWeeksLabel = root.querySelector(".metric-weeks-label");
    this.metricDirt = root.querySelector(".metric-dirt");
    this.metricDirtLabel = root.querySelector(".metric-dirt-label");
    this.compactTitle = root.querySelector(".compact-title");
    this.compactPct = root.querySelector(".compact-pct");
    this.compactSub = root.querySelector(".compact-sub");
    this.compactBar = root.querySelector(".compact-bar");
    this.compactBarFill = root.querySelector(".compact-bar-fill");
    this.actionButton.addEventListener("click", () => {
      const entityId = this.config.entity || this.config.maintenance_weeks;
      if (!entityId) return;
      this.dispatchEvent(new CustomEvent("hass-more-info", {
        detail: { entityId }, bubbles: true, composed: true,
      }));
    });
    this.update();
  }

  set hass(hass) {
    this.homeAssistant = hass;
    this.update();
  }

  getCardSize() {
    return this.config?.compact ? 1 : 4;
  }

  update() {
    if (!this.config || !this.homeAssistant) return;
    const { states, language, config: haConfig } = this.homeAssistant;
    const { entity, maintenance_weeks, replacement_days } = this.config;
    const { dirt, remaining, weeks, days } = filterLife(
      states[entity]?.state,
      states[maintenance_weeks]?.state,
      replacement_days,
    );
    const french = Boolean(language?.startsWith("fr"));
    const status = filterStatus(remaining, days, french);
    const percent = remaining === null ? "—" : `${remaining}${french ? " " : ""}%`;

    this.card.style.setProperty("--status-color", status.color);
    this.fullTitle.textContent = french ? "Autonomie du filtre" : "Filter life";
    this.fullSub.textContent = french
      ? `Renouvellement · cycle ${replacement_days} j`
      : `Renewal · ${replacement_days}-day cycle`;
    this.statusPill.textContent = status.label;
    this.value.textContent = percent;
    this.caption.textContent = french ? "Filtre restant" : "Filter remaining";

    if (days === null) {
      this.metricDays.textContent = "—";
      this.metricDate.textContent = french ? "autonomie estimée" : "estimated left";
    } else {
      this.metricDays.textContent = french ? `${days} j` : `${days} d`;
      if (days === 0) {
        this.metricDate.textContent = french ? "Échéance atteinte" : "Due now";
      } else {
        const target = new Date(Date.now() + days * 86400000);
        const dateFormat = new Intl.DateTimeFormat(language || (french ? "fr" : "en"), {
          day: "numeric", month: "short", timeZone: haConfig?.time_zone,
        });
        this.metricDate.textContent = `~${dateFormat.format(target)}`;
      }
    }

    this.metricWeeks.textContent = weeks === null ? "—" : french ? `${weeks} sem.` : `${weeks} wk`;
    this.metricWeeksLabel.textContent = french ? "depuis entretien" : "since service";
    this.metricDirt.textContent = dirt === null ? "—" : `${dirt}${french ? " " : ""}%`;
    this.metricDirtLabel.textContent = french ? "encrassement" : "clogging";

    this.compactTitle.textContent = french ? "Filtre" : "Filter";
    this.compactPct.textContent = percent;
    if (days !== null) {
      const daysLabel = french ? `${days} j estimés` : `${days} d est.`;
      this.compactSub.textContent = `${daysLabel} · ${status.label}`;
    } else {
      this.compactSub.textContent = status.label;
    }
    this.compactBar.hidden = remaining === null;
    if (remaining !== null) {
      this.compactBarFill.style.width = `${Math.max(remaining, 3)}%`;
    }

    const showMarker = remaining !== null;
    this.markerHalo.hidden = !showMarker;
    this.markerDot.hidden = !showMarker;
    if (!showMarker) {
      this.activeArc.setAttribute("d", "");
      return;
    }
    const cx = 110;
    const cy = 108;
    const r = 88;
    const angle = Math.PI * remaining / 100;
    const x = cx - r * Math.cos(angle);
    const y = cy - r * Math.sin(angle);
    this.activeArc.setAttribute(
      "d",
      remaining <= 0 ? "" : `M ${cx - r} ${cy} A ${r} ${r} 0 0 1 ${x.toFixed(2)} ${y.toFixed(2)}`,
    );
    this.markerHalo.setAttribute("cx", x.toFixed(2));
    this.markerHalo.setAttribute("cy", y.toFixed(2));
    this.markerDot.setAttribute("cx", x.toFixed(2));
    this.markerDot.setAttribute("cy", y.toFixed(2));
  }
}

if (!customElements.get("purevent-filter-autonomy")) {
  customElements.define("purevent-filter-autonomy", PureventFilterAutonomy);
}

const serviceYearDays = 365;
// The unit reports a day count. Divide a standard year into 12 whole-day intervals.
const serviceMonthStarts = Array.from({ length: 12 }, (_, month) => Math.round(month * serviceYearDays / 12));

function formatServiceDuration(state, french) {
  const total = Math.floor(numberState(state) ?? NaN);
  if (!Number.isSafeInteger(total) || total < 0) return "—";
  if (total === 0) return french ? "0 jour" : "0 days";
  const years = Math.floor(total / serviceYearDays);
  const yearRemainder = total % serviceYearDays;
  const months = serviceMonthStarts.findLastIndex((start) => start <= yearRemainder);
  const days = yearRemainder - serviceMonthStarts[months];
  const parts = [];
  if (years > 0) {
    parts.push(french
      ? `${years} ${years >= 2 ? "ans" : "an"}`
      : `${years} ${years === 1 ? "year" : "years"}`);
  }
  if (months > 0) {
    parts.push(french
      ? `${months} mois`
      : `${months} ${months === 1 ? "month" : "months"}`);
  }
  if (days > 0) {
    parts.push(french
      ? `${days} ${days >= 2 ? "jours" : "jour"}`
      : `${days} ${days === 1 ? "day" : "days"}`);
  }
  if (parts.length <= 1) return parts[0];
  const conj = french ? " et " : " and ";
  if (parts.length === 2) return `${parts[0]}${conj}${parts[1]}`;
  return `${parts[0]}, ${parts[1]}${conj}${parts[2]}`;
}

class PureventServiceAge extends HTMLElement {
  setConfig(config) {
    if (!config.entity) throw new Error("Configure the Purevent operating days sensor.");
    this.entity = config.entity;
    const root = this.shadowRoot ?? this.attachShadow({ mode: "open" });
    root.innerHTML = `
      <style>
        :host { display: block; height: 100%; min-width: 0; }
        ha-card { height: 100%; box-sizing: border-box; overflow: hidden; }
        button {
          display: flex; width: 100%; height: 100%; box-sizing: border-box; min-height: 56px;
          align-items: center; gap: 10px; padding: 10px 12px;
          text-align: start; font: inherit; color: inherit; background: none;
          border: 0; border-radius: var(--ha-card-border-radius, 12px); cursor: pointer;
          transition: background-color 140ms ease;
        }
        button:hover { background: color-mix(in srgb, var(--primary-text-color) 4%, transparent); }
        button:focus-visible { outline: 2px solid var(--primary-color); outline-offset: -2px; }
        .icon-badge {
          width: 36px; height: 36px; border-radius: 50%; flex-shrink: 0;
          display: grid; place-items: center;
          background: color-mix(in srgb, var(--purevent-teal, #39ae94) 18%, transparent);
          color: var(--purevent-teal, #39ae94);
        }
        ha-icon { --mdc-icon-size: 20px; display: flex; }
        .text { min-width: 0; flex: 1; display: grid; gap: 2px; }
        .label, .duration {
          display: block; overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
        }
        .label { font-size: 14px; font-weight: 500; line-height: 20px; }
        .duration {
          color: var(--secondary-text-color); font-size: 12px; line-height: 16px;
          font-variant-numeric: tabular-nums;
        }
      </style>
      <ha-card>
        <button type="button">
          <span class="icon-badge"><ha-icon icon="mdi:calendar-clock" aria-hidden="true"></ha-icon></span>
          <span class="text"><span class="label"></span><span class="duration"></span></span>
        </button>
      </ha-card>`;
    this.label = root.querySelector(".label");
    this.duration = root.querySelector(".duration");
    this.button = root.querySelector("button");
    this.button.addEventListener("click", () => {
      this.dispatchEvent(new CustomEvent("hass-more-info", {
        detail: { entityId: this.entity }, bubbles: true, composed: true,
      }));
    });
    this.update();
  }

  set hass(hass) {
    this.homeAssistant = hass;
    this.update();
  }

  getCardSize() {
    return 1;
  }

  update() {
    if (!this.entity || !this.homeAssistant) return;
    const { states, language } = this.homeAssistant;
    const french = Boolean(language?.startsWith("fr"));
    const formatted = formatServiceDuration(states[this.entity]?.state, french);
    this.label.textContent = french ? "En service depuis" : "In service for";
    this.duration.textContent = formatted;
    this.duration.title = formatted;
  }
}

if (!customElements.get("purevent-service-age")) {
  customElements.define("purevent-service-age", PureventServiceAge);
}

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
  const dirt = numberState(dirtState);
  const weeks = numberState(weeksState);
  return {
    remaining: dirt !== null && dirt >= 0 && dirt <= 100 ? Math.round(100 - dirt) : null,
    // The timer is reported in whole weeks. Use the middle day of the current week.
    days: Number.isInteger(weeks) && weeks >= 0 && weeks <= 255
      ? Math.max(0, replacementDays - 7 * weeks - 3)
      : null,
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
        ha-card { display: grid; box-sizing: border-box; gap: 12px; text-align: center;
          padding: clamp(16px, 5%, 26px); }
        h3, p { margin: 0; }
        h3 { font-size: 1.15rem; line-height: 1.25; }
        .days { color: var(--secondary-text-color); font-size: 1rem; }
        .dial { position: relative; width: min(100%, 260px); aspect-ratio: 2 / 1;
          margin: 8px auto 0; }
        .arc { position: absolute; width: 100%; aspect-ratio: 1; border-radius: 50%;
          background: conic-gradient(from 270deg, #d34338 0deg 27deg, #f3a515 27deg 72deg,
            #469b47 72deg 180deg, transparent 180deg);
          clip-path: inset(0 0 50%);
          mask: radial-gradient(circle closest-side, transparent 73%, #000 74%); }
        .dial.missing .arc { background: var(--divider-color, #8885); }
        .marker { position: absolute; width: 12px; height: 12px; box-sizing: border-box;
          border: 2px solid #182439; background: white; border-radius: 50%;
          transform: translate(-50%, -50%); }
        .value { position: absolute; inset: auto 0 1%; font-size: clamp(1.7rem, 8cqi, 3.2rem);
          font-variant-numeric: tabular-nums; line-height: 1; }
        .caption { color: var(--secondary-text-color); }
        ha-icon, .compact-value { display: none; }
        .compact { height: 100%; min-height: 50px; padding: 6px 10px; text-align: start;
          grid-template-columns: auto minmax(0, 1fr); column-gap: 8px; align-items: center; }
        .compact ha-icon { display: block; color: var(--primary-color); --mdc-icon-size: 20px; }
        .compact h3 { font-size: .9rem; }
        .compact .summary { display: flex; flex-wrap: wrap; column-gap: .35em; }
        .compact .days, .compact .compact-value { display: block; font-size: .75rem;
          line-height: 1.25; color: var(--secondary-text-color); }
        .compact .compact-value::before { content: '· '; }
        .compact .dial, .compact .caption { display: none; }
        .full { container-type: inline-size; }
        .full .summary { margin-top: 8px; }
      </style>
      <ha-card class="${config.compact ? "compact" : "full"}">
        <ha-icon icon="mdi:air-filter" aria-hidden="true"></ha-icon>
        <div>
          <h3></h3>
          <p class="summary"><span class="days"></span><span class="compact-value"></span></p>
        </div>
        <div class="dial">
          <div class="arc" aria-hidden="true"></div><span class="marker" aria-hidden="true" hidden></span>
          <span class="value"></span>
        </div>
        <p class="caption"></p>
      </ha-card>`;
    this.titleNode = root.querySelector("h3");
    this.days = root.querySelector(".days");
    this.dial = root.querySelector(".dial");
    this.marker = root.querySelector(".marker");
    this.value = root.querySelector(".value");
    this.compactValue = root.querySelector(".compact-value");
    this.caption = root.querySelector(".caption");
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
    const { states, language } = this.homeAssistant;
    const { entity, maintenance_weeks, replacement_days } = this.config;
    const { remaining, days } = filterLife(states[entity]?.state, states[maintenance_weeks]?.state, replacement_days);
    const french = language?.startsWith("fr");
    const caption = french ? "Filtre restant" : "Filter remaining";
    const percent = remaining === null ? "—" : `${remaining}${french ? " " : ""}%`;
    this.titleNode.textContent = french ? "Autonomie du filtre" : "Filter life";
    this.days.textContent = days === null ? "—" : french
      ? `${days} ${days === 1 ? "jour estimé" : "jours estimés"}`
      : `${days} ${days === 1 ? "day" : "days"} estimated`;
    this.value.textContent = percent;
    this.compactValue.textContent = `${percent} ${french ? "restant" : "remaining"}`;
    this.caption.textContent = caption;
    this.dial.classList.toggle("missing", remaining === null);
    this.marker.hidden = remaining === null;
    if (remaining === null) return;
    const angle = Math.PI * remaining / 100;
    this.marker.style.left = `${50 - 43.5 * Math.cos(angle)}%`;
    this.marker.style.top = `${100 - 87 * Math.sin(angle)}%`;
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
  const years = Math.floor(total / serviceYearDays);
  const yearRemainder = total % serviceYearDays;
  const months = serviceMonthStarts.findLastIndex((start) => start <= yearRemainder);
  const days = yearRemainder - serviceMonthStarts[months];
  if (french) {
    return `${years} ${years >= 2 ? "ans" : "an"} ${months} mois et ${days} ${days >= 2 ? "jours" : "jour"}`;
  }
  return `${years} ${years === 1 ? "year" : "years"} ${months} ${months === 1 ? "month" : "months"} and ${days} ${days === 1 ? "day" : "days"}`;
}

class PureventServiceAge extends HTMLElement {
  setConfig(config) {
    if (!config.entity) throw new Error("Configure the Purevent operating days sensor.");
    this.entity = config.entity;
    const root = this.shadowRoot ?? this.attachShadow({ mode: "open" });
    root.innerHTML = `
      <style>
        button { display: grid; width: 100%; box-sizing: border-box; min-height: 54px;
          grid-template-columns: auto minmax(0, 1fr); align-items: center; gap: 9px;
          padding: 7px 10px; text-align: start; font: inherit; color: inherit; background: none;
          border: 0; border-radius: var(--ha-card-border-radius, 12px); cursor: pointer; }
        button:hover { background: var(--secondary-background-color, #8881); }
        button:focus-visible { outline: 2px solid var(--primary-color); outline-offset: -2px; }
        ha-icon { color: var(--primary-color); --mdc-icon-size: 20px; }
        .label, .duration { display: block; }
        .label { font-size: .9rem; font-weight: 600; line-height: 1.25; }
        .duration { color: var(--secondary-text-color); font-size: .8rem; line-height: 1.3;
          font-variant-numeric: tabular-nums; }
      </style>
      <ha-card>
        <button type="button">
          <ha-icon icon="mdi:calendar-clock" aria-hidden="true"></ha-icon>
          <span><span class="label"></span><span class="duration"></span></span>
        </button>
      </ha-card>`;
    this.label = root.querySelector(".label");
    this.duration = root.querySelector(".duration");
    root.querySelector("button").addEventListener("click", () => {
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
    const french = language?.startsWith("fr");
    this.label.textContent = french ? "En service depuis" : "In service for";
    this.duration.textContent = formatServiceDuration(states[this.entity]?.state, french);
  }
}

if (!customElements.get("purevent-service-age")) {
  customElements.define("purevent-service-age", PureventServiceAge);
}

// Install an editable dashboard through the same WebSocket commands as Home Assistant.
const panelName = "purevent-dashboard-setup";
const dashboardPath = "vmi-purevent";
const dashboardTitle = "VMI Purevent";
const messages = {
  fr: {
    title: "Tableau de bord Purevent",
    intro: "Choisissez le caisson et, si vous en avez un, son Assistant. Home Assistant ajoutera le tableau de bord à la barre latérale.",
    unit: "Caisson Purevent",
    assistant: "Assistant VMI",
    noAssistant: "Sans Assistant",
    power: "Capteur de chauffe estimée (facultatif)",
    noPower: "Tracer la modulation en %",
    powerHelp: "Sélectionnez uniquement le capteur en watts configuré pour estimer la puissance de cette VMI.",
    filterInterval: "Durée de renouvellement du filtre (jours)",
    filterHelp: "Reprenez la durée configurée sur la VMI. Pour 12 mois, gardez 365 jours.",
    create: "Créer le tableau de bord",
    update: "Mettre à jour le tableau existant",
    updating: "Mise à jour du tableau de bord…",
    updated: "Le tableau de bord a été mis à jour.",
    open: "Ouvrir le tableau de bord",
    loading: "Recherche des appareils…",
    saving: "Création du tableau de bord…",
    empty: "Associez d’abord une VMI Purevent à l’intégration, puis rechargez cette page.",
    created: "Le tableau de bord a été créé.",
    existing: "Ce caisson a déjà un tableau de bord Purevent. Vous pouvez l’ouvrir ou remplacer sa configuration par la dernière version.",
    error: "L’opération a échoué. Vérifiez la connexion à Home Assistant et réessayez.",
    manage: "Paramètres des tableaux de bord",
  },
  en: {
    title: "Purevent dashboard",
    intro: "Choose your unit and its Assistant sensor if you have one. Home Assistant will add the dashboard to the sidebar.",
    unit: "Purevent unit",
    assistant: "VMI Assistant",
    noAssistant: "No Assistant",
    power: "Estimated heating sensor (optional)",
    noPower: "Plot modulation in %",
    powerHelp: "Only select a watts sensor configured to estimate the heating power of this unit.",
    filterInterval: "Filter replacement interval (days)",
    filterHelp: "Use the interval configured on the unit. For 12 months, keep 365 days.",
    create: "Create dashboard",
    update: "Update existing dashboard",
    updating: "Updating the dashboard…",
    updated: "The dashboard was updated.",
    open: "Open dashboard",
    loading: "Looking for devices…",
    saving: "Creating the dashboard…",
    empty: "Pair a Purevent unit with the integration first, then reload this page.",
    created: "The dashboard was created.",
    existing: "This unit already has a Purevent dashboard. You can open it or replace its configuration with the latest layout.",
    error: "The operation failed. Check your connection to Home Assistant and try again.",
    manage: "Dashboard settings",
  },
};

class PureventDashboardSetup extends HTMLElement {
  set hass(hass) {
    this.homeAssistant = hass;
    if (!this.shadowRoot) {
      this.french = Boolean(hass.language?.startsWith("fr"));
      this.strings = messages[this.french ? "fr" : "en"];
      this.pendingUpdate = null;
      this.render();
      this.loadDevices();
    }
  }

  render() {
    const root = this.attachShadow({ mode: "open" });
    const t = this.strings;
    root.innerHTML = `
      <style>
        :host { display: block; color: var(--primary-text-color); }
        main { max-width: 39rem; margin: auto; padding: clamp(20px, 6vw, 72px) 20px; }
        header { padding: clamp(24px, 5vw, 40px); border-radius: 24px; color: #f0f9ff;
          background: linear-gradient(125deg, #10243e, #1d3659 53%, #38285d); }
        header ha-icon { color: #8cddf4; --mdc-icon-size: 30px; }
        h1 { font-size: clamp(25px, 4vw, 34px); line-height: 1.15; margin: 15px 0 12px; }
        p { line-height: 1.55; margin: 0; }
        header p { color: #d3e2f5; }
        form { display: grid; gap: 16px; margin: 16px 0; padding: 22px;
          background: var(--card-background-color); border: 1px solid var(--divider-color);
          border-radius: 20px; }
        label { display: grid; gap: 6px; font-weight: 600; }
        small { font-weight: 400; color: var(--secondary-text-color); }
        select, input { box-sizing: border-box; max-width: 100%; padding: 10px 12px;
          min-height: 44px; border: 1px solid var(--divider-color); border-radius: 10px;
          background: var(--primary-background-color); color: inherit; font: inherit; }
        button, #dashboard { min-height: 44px; width: fit-content; box-sizing: border-box;
          padding: 10px 16px; border: 0; border-radius: 10px; font: inherit; font-weight: 650;
          background: #136686; color: #fff; cursor: pointer; }
        button.secondary {
          background: transparent; color: var(--primary-color);
          border: 1px solid var(--primary-color);
        }
        button:disabled { opacity: .56; cursor: default; }
        a { color: var(--primary-color); }
        .actions { display: flex; flex-wrap: wrap; gap: 10px; align-items: center; margin-block: 12px; }
        #dashboard { display: inline-flex; align-items: center; text-decoration: none; }
        #manage { display: block; width: fit-content; margin-block: 12px; }
        [hidden] { display: none !important; }
      </style>
      <main>
        <header><ha-icon icon="mdi:hvac"></ha-icon><h1>${t.title}</h1><p>${t.intro}</p></header>
        <form hidden>
          <label>${t.unit}<select name="caisson"></select></label>
          <label hidden>${t.assistant}<select name="assistant"></select></label>
          <label hidden>${t.power}<select name="power"></select><small>${t.powerHelp}</small></label>
          <label>${t.filterInterval}<input name="filter_interval" type="number" min="1" step="1" value="365" required><small>${t.filterHelp}</small></label>
          <button type="submit">${t.create}</button>
        </form>
        <p id="status" role="status">${t.loading}</p>
        <div class="actions">
          <a id="dashboard" hidden>${t.open}</a>
          <button id="update" class="secondary" type="button" hidden>${t.update}</button>
        </div>
        <a id="manage" href="/config/lovelace/dashboards" hidden>${t.manage}</a>
      </main>`;
    this.form = root.querySelector("form");
    this.status = root.querySelector("#status");
    this.dashboard = root.querySelector("#dashboard");
    this.updateButton = root.querySelector("#update");
    this.manage = root.querySelector("#manage");
    this.form.addEventListener("submit", (event) => {
      event.preventDefault();
      this.install();
    });
    this.updateButton.addEventListener("click", () => {
      this.applyUpdate();
    });
  }

  async loadDevices() {
    try {
      const { caissons, assistants, filter_replacement_days } = await this.homeAssistant.callWS({
        type: "enocean/purevent_dashboard",
      });
      if (!caissons.length) {
        this.status.textContent = this.strings.empty;
        return;
      }
      if (Number.isInteger(filter_replacement_days) && filter_replacement_days >= 1) {
        this.form.elements.filter_interval.value = String(filter_replacement_days);
      }
      const unit = this.form.elements.caisson;
      const indoor = this.form.elements.assistant;
      const power = this.form.elements.power;
      caissons.forEach(({ name, id }) => unit.add(new Option(name, id)));
      indoor.add(new Option(this.strings.noAssistant, ""));
      assistants.forEach(({ name, id }) => indoor.add(new Option(name, id)));
      indoor.parentElement.hidden = !assistants.length;
      if (assistants.length === 1 && caissons.length === 1) indoor.selectedIndex = 1;
      const isVmiPower = (state) => /vmi|purevent|chauff/i.test(
        `${state.entity_id} ${state.attributes.friendly_name ?? ""}`,
      );
      const powerSensors = Object.values(this.homeAssistant.states)
        .filter((state) => state.entity_id.startsWith("sensor.") && state.attributes.unit_of_measurement === "W")
        .sort((a, b) => {
          const rank = Number(isVmiPower(b)) - Number(isVmiPower(a));
          if (rank !== 0) return rank;
          return (a.attributes.friendly_name ?? a.entity_id).localeCompare(
            b.attributes.friendly_name ?? b.entity_id,
          );
        });
      power.add(new Option(this.strings.noPower, ""));
      for (const { entity_id, attributes } of powerSensors) {
        power.add(new Option(attributes.friendly_name ?? entity_id, entity_id));
      }
      power.parentElement.hidden = !powerSensors.length;
      this.form.hidden = false;
      this.status.textContent = "";
    } catch {
      this.status.textContent = this.strings.error;
    }
  }

  async install() {
    const button = this.form.querySelector("button[type=submit]");
    if (button.disabled) return;
    button.disabled = true;
    this.pendingUpdate = null;
    this.dashboard.hidden = true;
    this.updateButton.hidden = true;
    this.manage.hidden = true;
    this.status.textContent = this.strings.saving;
    try {
      const hass = this.homeAssistant;
      const assistant = this.form.elements.assistant.value;
      const estimatedPower = this.form.elements.power.value;
      const { config, anchors } = await hass.callWS({
        type: "enocean/purevent_dashboard",
        caisson: this.form.elements.caisson.value,
        ...(assistant ? { assistant } : {}),
        ...(estimatedPower ? { estimated_power: estimatedPower } : {}),
        filter_replacement_days: this.form.elements.filter_interval.valueAsNumber,
        french: this.french,
      });
      const outcome = await installDashboard(hass, config, anchors);
      this.status.textContent = this.strings[outcome.existing ? "existing" : "created"];
      this.dashboard.href = `/${outcome.path}`;
      this.dashboard.hidden = false;
      if (outcome.existing) {
        this.pendingUpdate = {
          url_path: outcome.path,
          config: preserveDashboardAppearance(config, outcome.savedConfig),
        };
        this.updateButton.hidden = false;
      }
    } catch {
      this.status.textContent = this.strings.error;
    } finally {
      this.manage.hidden = false;
      button.disabled = false;
    }
  }

  async applyUpdate() {
    if (!this.pendingUpdate || this.updateButton.disabled) return;
    const { url_path, config } = this.pendingUpdate;
    this.updateButton.disabled = true;
    this.status.textContent = this.strings.updating;
    try {
      await this.homeAssistant.callWS({
        type: "lovelace/config/save",
        url_path,
        config,
      });
      this.pendingUpdate = null;
      this.updateButton.hidden = true;
      this.status.textContent = this.strings.updated;
    } catch {
      this.status.textContent = this.strings.error;
    } finally {
      this.updateButton.disabled = false;
    }
  }
}

async function installDashboard(hass, config, anchors) {
  const dashboards = await hass.callWS({ type: "lovelace/dashboards/list" });
  const existing = dashboards.filter(
    (item) => item.mode === "storage" && /^vmi-purevent(?:-\d+)?$/.test(item.url_path),
  );
  for (const { url_path } of existing) {
    try {
      const saved = await hass.callWS({ type: "lovelace/config", url_path });
      const savedConfig = JSON.stringify(saved);
      if (anchors.some((entity) => savedConfig.includes(JSON.stringify(entity)))) {
        return { path: url_path, existing: true, savedConfig: saved };
      }
    } catch (error) {
      if (error?.code !== "config_not_found" && error?.code !== "unauthorized") throw error;
    }
  }

  let url_path = dashboardPath;
  for (let suffix = 2; dashboards.some((item) => item.url_path === url_path) || hass.panels?.[url_path]; suffix++) {
    url_path = `${dashboardPath}-${suffix}`;
  }
  const item = await hass.callWS({
    type: "lovelace/dashboards/create",
    url_path,
    title: dashboardTitle,
    icon: "mdi:hvac",
    mode: "storage",
    show_in_sidebar: false,
  });
  try {
    await hass.callWS({ type: "lovelace/config/save", url_path, config });
  } catch (error) {
    // This item was just created by this request and has never been shown in the sidebar.
    await hass.callWS({ type: "lovelace/dashboards/delete", dashboard_id: item.id }).catch(() => {});
    throw error;
  }
  await hass.callWS({
    type: "lovelace/dashboards/update",
    dashboard_id: item.id,
    show_in_sidebar: true,
  });
  return { path: url_path, existing: false };
}

function preserveDashboardAppearance(nextConfig, savedConfig) {
  if (!savedConfig || typeof savedConfig !== "object") return nextConfig;
  const merged = { ...nextConfig };
  for (const key of ["theme", "background"]) {
    if (savedConfig[key] !== undefined && merged[key] === undefined) {
      merged[key] = savedConfig[key];
    }
  }
  const savedViews = Array.isArray(savedConfig.views) ? savedConfig.views : [];
  if (Array.isArray(nextConfig.views) && savedViews.length) {
    const byPath = new Map(savedViews.filter((v) => v?.path).map((v) => [v.path, v]));
    merged.views = nextConfig.views.map((view, index) => {
      const previous = (view?.path && byPath.get(view.path)) || savedViews[index];
      if (!previous || typeof previous !== "object") return view;
      const updated = { ...view };
      for (const key of ["theme", "background"]) {
        if (previous[key] !== undefined && updated[key] === undefined) {
          updated[key] = previous[key];
        }
      }
      return updated;
    });
  }
  return merged;
}

customElements.define(panelName, PureventDashboardSetup);

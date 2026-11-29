"use strict";
async function browse(engine) {
  const key = engine + "Path";
  const picked = await panel.pickPath({
    mode: "folder",
    title: t("path"),
    defaultPath: context.config.Info?.[key] || undefined,
  });
  if (picked.path) {
    await request("POST", "/check-path", { engine, path: picked.path });
    await commit("Info", key, picked.path);
    if (data.engines[engine] === "missing") {
      const result = await request("POST", "/install-engine", { engine, automatic: true });
      if (result.message) statusLine.textContent = result.message;
    }
  }
}
function renderInstallation() {
  const info = context.config.Info || {};
  root.replaceChildren(
    label(
      t("name"),
      control("input", { value: info.Name ?? "" }, (n) => commit("Info", "Name", n.value)),
    ),
  );
  for (const engine of ["M7A", "SRA"]) {
    const path = info[engine + "Path"];
    const version = data.capabilities.adapters.find((a) => a.engine === engine)?.version;
    const settings = el(
      "div",
      { className: "row" },
      el("input", { readOnly: true, value: path || "", ariaLabel: t("path") }),
      button(t("browse"), () => browse(engine)),
      button(t("clear"), () => commit("Info", engine + "Path", ""), { disabled: !path }),
    );
    root.append(el("h3", { textContent: engine === "M7A" ? t("m7a") : "SRA" }), settings);
    if (data.engines[engine] !== "enabled") {
      root.append(
        button(t("install"), async () => {
          if (!(await panel.confirm({ message: t("install") + " " + engine + "?" })).confirmed)
            return;
          const result = await request("POST", "/install-engine", { engine });
          statusLine.textContent = result.message || t("ready");
        }),
      );
      continue;
    }
    if (!path) continue;
    if (engine === "SRA" && !data.cloud && data.profiles) {
      const p = data.profiles,
        options = [
          ["", t("auto") + " (" + p.auto_id + ")"],
          ...p.profiles.map((item) => [item.id, item.id]),
        ];
      if (info.SRAProfile && !options.some(([v]) => v === info.SRAProfile))
        options.push([info.SRAProfile, info.SRAProfile]);
      root.append(
        label(
          t("profile"),
          select(options, info.SRAProfile, (v) => commit("Info", "SRAProfile", v)),
        ),
      );
      const note = hint(p.fallback_reason || p.unavailable_reason);
      if (note) root.append(note);
    }
    root.append(
      el(
        "div",
        { className: "toolbar" },
        version && hint(version),
        ...["check", "apply"].map((action) =>
          button(t(action), async () => {
            const reply = await request("POST", "/update", { engine, action });
            const result = reply.data;
            statusLine.textContent = [
              result.current_version,
              result.latest_version,
              result.message ||
                t(result.updated ? "updated" : result.update_available ? "available" : "current"),
            ]
              .filter(Boolean)
              .join(" · ");
          }),
        ),
      ),
    );
  }
  const note = hint(data.capabilities.warnings.join("\n") || data.capabilities.unavailable_reason);
  if (note) root.append(note);
}
void mount(
  "name path browse clear m7a install ready auto profile check apply updated available current retry",
  () => request("GET", "/installation"),
  renderInstallation,
);

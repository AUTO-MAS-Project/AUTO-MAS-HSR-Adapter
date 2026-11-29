"use strict";
let selected = "";
async function confirmed(message, action) {
  if ((await panel.confirm({ message })).confirmed) await action();
}
async function readAccount() {
  const result = await request("GET", "/account");
  const engine = result.managed?.task_mapping?.Daily;
  if (engine) {
    try {
      result.stages = await request("GET", "/stages?engine=" + encodeURIComponent(engine));
    } catch (e) {
      result.stagesError = e.message;
    }
  }
  return result;
}
function renderPlan() {
  const snapshot = data.managed;
  const tasks = snapshot.tasks;
  const task = tasks.find((item) => item.key === selected) || tasks[0];
  if (!task) return hint(snapshot.warnings.join("\n") || t("noModules"));
  selected = task.key;
  const engine = snapshot.task_mapping[task.key];
  const send = (action, params = {}) =>
    request("POST", "/plan", { action, owner: data.mode, module: selected, engine, ...params });
  const nav = el("nav", {});
  for (const item of tasks) {
    const active = item.key === selected;
    const row = el("button", {
      type: "button",
      onclick: () => {
        selected = item.key;
        renderAccount();
      },
      textContent: item.name + " · " + (snapshot.task_mapping[item.key] || ""),
    });
    row.setAttribute("aria-pressed", String(active));
    nav.append(row);
  }
  const form = task.forms?.[engine];
  const section = el(
    "section",
    {},
    toggle(task.name, !!data.plan.TaskSwitch[task.key], (value) => send("toggle", { value })),
  );
  if (!data.cloud)
    section.append(
      label(
        t("engine"),
        select(
          task.engines.map((e) => [e, e]),
          engine,
          (e) => send("mapping", { engine: e }),
        ),
      ),
    );
  if (task.key === "Daily")
    section.append(stageForm(data.plan, engine, data.stages, send, form?.fields || []));
  section.append(fieldsForm(form, send));
  return el(
    "div",
    {},
    hint(snapshot.warnings.join("\n")),
    el("div", { className: "tools" }, nav, section),
  );
}
function renderAccount() {
  const caps = data.capabilities,
    opts = ["shared", "independent", "native"];
  root.replaceChildren(
    label(
      t("source"),
      select(
        opts.map((k) => [k, t(k)]),
        data.mode,
        (mode) => request("POST", "/source", { mode }),
      ),
    ),
  );
  for (const warning of caps.warnings || []) root.append(hint(warning));
  if (caps.unavailable_reason) root.append(hint(caps.unavailable_reason));
  if (data.cloud)
    root.append(
      el(
        "div",
        { className: "toolbar" },
        button(t("login"), async () => {
          const reply = await request("POST", "/cloud-login", {});
          statusLine.textContent = reply.message || reply.data?.message || "";
        }),
        hint(
          data.lastLogin
            ? new Date(data.lastLogin).toLocaleString(context.locale)
            : t("notSignedIn"),
        ),
      ),
    );
  if (data.mode === "native") {
    const available = caps.effective_engines.filter((e) => !data.cloud || e === "M7A");
    const keys = [...new Set([...available, ...["SRA", "M7A"].filter((e) => data.control[e])])];
    for (const engine of keys)
      root.append(
        toggle(engine === "M7A" ? t("m7a") : "SRA", data.control[engine], (val) =>
          commit("Control", engine, val),
        ),
      );
    if (data.cloud && data.control.SRA) root.append(hint(t("noCloudSra")));
    return;
  }
  root.append(renderPlan());
  const area = el("section", {}, el("h3", { textContent: t("progress") }));
  for (const [kind, caption] of [
    ["EchoOfWar", "echo"],
    ["Weekly", "weekly"],
  ]) {
    const done =
      data.progress[kind + "LastResetWeek"] === data.week &&
      data.progress[kind + "CompletedThisWeek"];
    const date = data.progress[kind + "LastCompletionDate"]?.slice(0, 10);
    area.append(
      el(
        "div",
        { className: "toolbar" },
        t(caption),
        done ? t("done") : t("pending"),
        hint(date && date > "2000-01-01" ? date : null),
        button(t("mark"), () => request("POST", "/progress", { kind, completed: true }), {
          disabled: done,
        }),
        button(t("resetProgress"), () => request("POST", "/progress", { kind, completed: false })),
      ),
    );
  }
  root.append(area);
}
void mount(
  "retry source shared independent native login notSignedIn noCloudSra noModules m7a engine stage pickListed channel echo weekday CalyxGolden CalyxCrimson Relic Ornament Monday Tuesday Wednesday Thursday Friday Saturday Sunday otherStage buildSra buildM7a number resetField drop resetModule instance character team friend remove add progress weekly done pending mark resetProgress teamGroup support activity replenish reroll misc",
  readAccount,
  renderAccount,
);

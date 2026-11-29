"use strict";
const channels = {
  CalyxGolden: ["calyx_golden", "拟造花萼（金）"],
  CalyxCrimson: ["calyx_crimson", "拟造花萼（赤）"],
  Relic: ["caver_of_corrosion", "侵蚀隧洞"],
  Ornament: ["ornament_extraction", "饰品提取"],
};
function readStore(raw) {
  const obj = typeof raw === "string" ? JSON.parse(raw) : raw;
  if (!obj || typeof obj !== "object") return {};
  if (obj.byEngine) return { ...obj.byEngine };
  if (obj.engine === "M7A" || obj.engine === "SRA") return { [obj.engine]: obj };
  const byEngine = {};
  for (const [channel, entry] of Object.entries(obj.stages || {})) {
    if (!entry || !["M7A", "SRA"].includes(entry.engine)) continue;
    const owner = (byEngine[entry.engine] ||= { engine: entry.engine, stages: {} });
    owner.stages[channel] = entry;
  }
  return byEngine;
}
function stagePicker(stage, engine, key, category, send) {
  const store = readStore(stage[key]),
    channel = stage.Channel;
  const owned = store[engine];
  const selected = key === "ScriptStage" ? owned?.stages?.[channel] : owned;
  const options = category?.options || [];
  const choices = options.map((o) => [o.value, o.detail ? o.label + " | " + o.detail : o.label]);
  const list = el("datalist", { id: key + "-options" });
  for (const [, name] of choices) list.append(el("option", { value: name }));
  const input = control("input", {
    value: choices.find(([value]) => value === selected?.value)?.[1] || "",
    disabled: !options.length,
  }, async (node) => {
      const index = choices.findIndex(([, name]) => name === node.value);
      if (node.value && index === -1) throw new Error(t("pickListed"));
      const item = options[index];
      const payload = item && {
        engine,
        category: item.categoryKey,
        categoryLabel: item.categoryLabel,
        value: item.value,
        label: item.label,
        detail: item.detail ?? "",
        ...(item.m7a && { m7a: item.m7a }),
        ...(item.sra && { sra: item.sra }),
      };
      if (key === "ScriptStage") {
        const stages = { ...(owned?.stages || {}) };
        if (payload) stages[channel] = payload;
        else delete stages[channel];
        if (Object.keys(stages).length) store[engine] = { engine, stages };
        else delete store[engine];
      } else if (payload) store[engine] = payload;
      else delete store[engine];
      await send("stage", {
        key,
        value: Object.keys(store).length ? { version: 2, byEngine: store } : {},
        previous: stage[key],
      });
  });
  input.setAttribute("list", list.id);
  input.setAttribute("aria-label", t(key === "ScriptStage" ? "stage" : "echo"));
  return el("span", {}, input, list);
}
function stageForm(plan, engine, stages, send, fields) {
  const stage = plan.Stage,
    cats = stages?.categories || [],
    channel = stage.Channel;
  const options = Object.keys(channels).map((key) => [key, t(key)]);
  const main = cats.find((c) => channels[channel]?.includes(c.categoryKey));
  const eow = cats.find((c) => ["echo_of_war", "历战余响"].includes(c.categoryKey));
  const weekdays = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"];
  const store = readStore(stage.ScriptStage);
  const target = fields.find(
    (f) =>
      f.key === (engine === "SRA" ? "useBuildTarget" : "build_target_enable") && f.value === true,
  );
  return el(
    "section",
    {},
    el("h3", { textContent: t("stage") }),
    hint(data.stagesError),
    hint(!store[engine] && [store, readStore(stage.ScriptEchoOfWar)].some((items) => Object.keys(items).some((e) => e !== engine)) ? t("otherStage") : null),
    label(
      t("channel"),
      select(options, channel, (value) =>
        send("stage", { key: "Channel", value, previous: channel }),
      ),
    ),
    label(t("stage"), stagePicker(stage, engine, "ScriptStage", main, send)),
    hint(
      target
        ? t(engine === "SRA" ? "buildSra" : "buildM7a").replace("{label}", target.label)
        : null,
    ),
    label(t("echo"), stagePicker(stage, engine, "ScriptEchoOfWar", eow, send)),
    label(
      t("weekday"),
      select(
        weekdays.map((day) => [day, t(day)]),
        plan.TaskOpt.EchoOfWarWeekday,
        (value) => send("weekday", { value }),
      ),
    ),
  );
}

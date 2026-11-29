"use strict";
function listField(f, save) {
  const teams = f.key === "instance_teams";
  const rows = f.value
    .filter((item) => teams ? item && typeof item === "object" && !Array.isArray(item) : Array.isArray(item))
    .map((item) => teams ? { ...item } : [String(item[0] ?? ""), String(item[1] ?? "")]);
  const list = el("div", {});
  function draw() {
    list.replaceChildren();
    for (const [i, row] of rows.entries()) {
      const a = el("input", {
        value: (teams ? row.instance_name : row[0]) ?? "",
        placeholder: t(teams ? "instance" : "character"),
      });
      const b = el("input", {
        type: teams ? "number" : "text",
        value: (teams ? row.team_number : row[1]) ?? "",
        min: "1",
        placeholder: t(teams ? "team" : "friend"),
      });
      const write = async () => {
        const clean = rows.filter((r) =>
          teams ? r.instance_name && String(r.team_number || "").trim() : r[0]?.trim(),
        );
        if (JSON.stringify(clean) !== JSON.stringify(f.value)) await perform(() => save(clean));
      };
      a.onchange = () => {
        if (teams) row.instance_name = a.value.trim();
        else row[0] = a.value.trim();
        void write();
      };
      b.onchange = () => {
        if (teams && !b.checkValidity()) { b.reportValidity(); return; }
        if (teams) row.team_number = b.value.trim();
        else row[1] = b.value.trim();
        void write();
      };
      const remove = el("button", {
        type: "button",
        textContent: t("remove"),
        onclick: () => {
          rows.splice(i, 1);
          draw();
          void write();
        },
      });
      list.append(el("div", { className: "row" }, a, b, remove));
    }
    list.append(
      el("button", {
        type: "button",
        textContent: t("add"),
        onclick: () => {
          rows.push(teams ? { instance_name: "", team_number: "1" } : ["", ""]);
          draw();
        },
      }),
    );
  }
  draw();
  return list;
}
function fieldForm(f, send) {
  const save = (value) => send("option", { key: f.key, value });
  let node;
  if (f.type === "boolean") node = toggle(f.label, f.value, save);
  else if (f.type === "select")
    node = label(
      f.label,
      select(
        (f.options || []).map((o) => [o.value, o.label]),
        f.value,
        save,
      ),
    );
  else if (["instance_teams", "borrow_friends"].includes(f.key) && Array.isArray(f.value))
    node = el("div", {}, f.label, listField(f, save));
  else if (f.type === "json")
    node = label(
      f.label,
      control("textarea", { value: JSON.stringify(f.value, null, 2) }, (n) =>
        save(JSON.parse(n.value)),
      ),
    );
  else if (f.type === "number" || f.type === "integer") {
    const number = control(
      "input",
      { type: "number", value: f.value ?? "", step: f.type === "integer" ? "1" : "any" },
      (n) => {
        if (n.value !== "" && n.checkValidity()) return save(n.valueAsNumber);
        throw new Error(t("number"));
      },
    );
    if (f.minimum != null) number.min = f.minimum;
    if (f.maximum != null) number.max = f.maximum;
    node = label(f.label, number);
  } else
    node = label(
      f.label,
      control("input", { value: f.value ?? "" }, (n) => save(n.value)),
    );
  const wrap = el(
    "fieldset",
    { disabled: !!f.readonly, className: "field", title: f.description || "" },
    node,
  );
  if (f.overridden && f.native_value !== undefined)
    wrap.append(
      button(t("resetField"), () => send("drop", { keys: [f.key] }), {
        title: t("native") + " · " + JSON.stringify(f.native_value),
      }),
    );
  return wrap;
}
const expanded = new Set();
function fieldsForm(form, send) {
  const block = el("div", {});
  if (!form) return block;
  for (const text of form.warnings || []) block.append(hint(text));
  const dropped = form.dropped_overrides || [];
  if (dropped.length)
    block.append(
      hint(dropped.map((d) => d.message || d.key).join("\n")),
      button(t("drop"), () =>
        confirmed(t("drop"), () => send("drop", { keys: dropped.map((d) => d.key) })),
      ),
    );
  const groups = new Map();
  for (const f of form.fields) {
    const condition = f.visible_when,
      parent = condition && form.fields.find((x) => x.key === condition.key);
    if (parent && !condition.values.some((v) => JSON.stringify(v) === JSON.stringify(parent.value)))
      continue;
    const group = f.group || "common";
    if (!groups.has(group)) groups.set(group, []);
    groups.get(group).push(fieldForm(f, send));
  }
  for (const [key, items] of groups) {
    if (key === "common") block.append(...items);
    else
      block.append(
        el(
          "details",
          {
            open: expanded.has(selected + "." + key),
            ontoggle(event) {
              const id = selected + "." + key;
              if (event.currentTarget.open) expanded.add(id);
              else expanded.delete(id);
            },
          },
          el("summary", { textContent: t(key === "team" ? "teamGroup" : key) }),
          ...items,
        ),
      );
  }
  if (form.fields.some((f) => f.overridden) || dropped.length)
    block.append(button(t("resetModule"), () => confirmed(t("resetModule"), () => send("reset"))));
  return block;
}

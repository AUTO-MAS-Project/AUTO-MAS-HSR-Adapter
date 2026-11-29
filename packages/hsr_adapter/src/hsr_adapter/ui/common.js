"use strict";
const panel = connectPanel();
const root = document.getElementById("panel");
const statusLine = document.getElementById("status");
let context,
  data,
  dictionary = {},
  stateRevision = 0,
  saving = false,
  loading = false;
function t(key) {
  return dictionary["panel." + key] ?? key;
}
function el(tag, props, ...children) {
  const node = document.createElement(tag);
  Object.assign(node, props);
  node.append(...children.filter((child) => child != null));
  return node;
}
function label(title, control) {
  if (control.matches("input,select,textarea")) control.setAttribute("aria-label", title);
  return el("label", { className: "field" }, title, control);
}
function hint(value) {
  return value ? el("p", { className: "hint", textContent: value }) : null;
}
function button(title, action, options = {}) {
  return el("button", {
    type: "button",
    textContent: title,
    onclick: () => void perform(action),
    ...options,
  });
}
function control(tag, props, change) {
  const node = el(tag, props);
  node.onchange = () => void perform(() => change(node));
  return node;
}
function select(items, value, save, empty = false) {
  const node = control("select", {}, (input) => save(items[Number(input.value)]?.[0] ?? ""));
  if (empty) node.append(el("option", { value: "", textContent: "—" }));
  items.forEach(([v, name], i) =>
    node.append(el("option", { value: String(i), textContent: name })),
  );
  const index = items.findIndex(([v]) => JSON.stringify(v) === JSON.stringify(value));
  node.value = index < 0 ? "" : String(index);
  if (empty)
    node.onchange = () =>
      void perform(() => save(node.value === "" ? "" : items[Number(node.value)][0]));
  return node;
}
function toggle(title, checked, save) {
  return el(
    "label",
    { className: "choice" },
    control("input", { type: "checkbox", checked }, (node) => save(node.checked)),
    title,
  );
}
function sync() {
  root.disabled = saving || loading || !context || context.locked || context.busy;
}
async function request(method, path, body) {
  const response = await panel.request(method, path, body);
  if (!response.ok || (response.data?.code && response.data.code !== 200)) {
    throw new Error(
      response.data?.message ||
        (typeof response.data?.detail === "string"
          ? response.data.detail
          : "HTTP " + response.status),
    );
  }
  return response.data;
}
async function commit(group, field, value) {
  const reply = await panel.saveConfig([{ group, field, value }]);
  if (!reply.ok) throw new Error(reply.message || reply.code);
}
let reader, renderer;
async function refresh() {
  const generation = ++stateRevision;
  loading = true;
  sync();
  try {
    const next = await reader();
    if (generation === stateRevision) {
      data = next;
      renderer();
    }
  } catch (e) {
    if (generation === stateRevision)
      statusLine.replaceChildren(e.message, " ", button(t("retry"), refresh));
  } finally {
    if (generation === stateRevision) {
      loading = false;
      sync();
    }
  }
}
async function perform(action) {
  if (saving || loading || context.locked || context.busy) return;
  saving = true;
  sync();
  statusLine.replaceChildren();
  try {
    await action();
  } catch (e) {
    statusLine.textContent = e.message;
  } finally {
    saving = false;
    await refresh();
    sync();
  }
}
async function mount(keys, read, render) {
  reader = read;
  renderer = render;
  context = await panel.getContext();
  async function translate() {
    const words = await panel.translate(keys.split(" ").map((key) => "panel." + key));
    dictionary = words.messages;
  }
  await translate();
  panel.onStateChange(async (next) => {
    const translated = next.locale !== context.locale || next.i18nRevision !== context.i18nRevision;
    Object.assign(context, next);
    sync();
    if (translated) {
      await translate();
      await refresh();
    }
  });
  panel.onConfigReloaded(async (next) => {
    Object.assign(context, next);
    if (!saving) await refresh();
  });
  await refresh();
}

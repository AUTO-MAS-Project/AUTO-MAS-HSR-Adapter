var __AUTO_MAS_PLUGIN_MODULE__ = (function () {
  const { vue, antd, ui } = globalThis.__AUTO_MAS_HOST__
  const { defineComponent, h, ref, reactive, computed, watch, onMounted } = vue
  const TextArea = antd.Textarea || antd.Input.TextArea

  const CHANNELS = {
    CalyxGolden: ['calyx_golden', '拟造花萼（金）'],
    CalyxCrimson: ['calyx_crimson', '拟造花萼（赤）'],
    Relic: ['caver_of_corrosion', '侵蚀隧洞'],
    Ornament: ['ornament_extraction', '饰品提取'],
  }

  const WEEKDAYS = [
    'Monday',
    'Tuesday',
    'Wednesday',
    'Thursday',
    'Friday',
    'Saturday',
    'Sunday',
  ]

  function readStore(raw) {
    const obj = typeof raw === 'string' ? JSON.parse(raw) : raw
    if (!obj || typeof obj !== 'object') return {}
    if (obj.byEngine) return { ...obj.byEngine }
    if (obj.engine === 'M7A' || obj.engine === 'SRA') return { [obj.engine]: obj }
    const byEngine = {}
    for (const [channel, entry] of Object.entries(obj.stages || {})) {
      if (!entry || !['M7A', 'SRA'].includes(entry.engine)) continue
      const owner = (byEngine[entry.engine] ||= { engine: entry.engine, stages: {} })
      owner.stages[channel] = entry
    }
    return byEngine
  }

  return defineComponent({
    name: 'HsrAccountPanel',
    props: {
      panel: { type: Object, required: true },
    },
    setup(props) {
      const panel = props.panel
      const data = ref(null)
      const selected = ref('')
      const loading = ref(false)
      const saving = ref(false)
      const statusText = ref('')
      const loadError = ref('')
      const expandedGroups = reactive({})
      const localListDrafts = reactive({})
      const localTextDrafts = reactive({})
      let stateRevision = 0

      const disabled = computed(
        () => saving.value || loading.value || panel.locked.value || panel.busy.value
      )

      function t(key, params) {
        return panel.t('panel.' + key, params)
      }

      async function request(method, path, body) {
        const response = await panel.request(method, path, body)
        if (!response.ok || (response.data?.code && response.data.code !== 200)) {
          throw new Error(
            response.data?.message ||
              (typeof response.data?.detail === 'string'
                ? response.data.detail
                : 'HTTP ' + response.status)
          )
        }
        return response.data
      }

      async function commit(group, field, value) {
        const reply = await panel.saveConfig([{ group, field, value }])
        if (!reply.ok) throw new Error(reply.message || reply.code)
      }

      async function readAccount() {
        const result = await request('GET', '/account')
        const engine = result.managed?.task_mapping?.Daily
        if (engine) {
          try {
            result.stages = await request('GET', '/stages?engine=' + encodeURIComponent(engine))
          } catch (error) {
            result.stagesError = error.message
          }
        }
        return result
      }

      async function refresh() {
        const generation = ++stateRevision
        loading.value = true
        loadError.value = ''
        try {
          const next = await readAccount()
          if (generation === stateRevision) {
            data.value = next
            for (const key of Object.keys(localListDrafts)) delete localListDrafts[key]
            for (const key of Object.keys(localTextDrafts)) delete localTextDrafts[key]
          }
        } catch (error) {
          if (generation === stateRevision) loadError.value = error.message
        } finally {
          if (generation === stateRevision) loading.value = false
        }
      }

      async function perform(action) {
        if (disabled.value) return
        saving.value = true
        statusText.value = ''
        loadError.value = ''
        try {
          await action()
        } catch (error) {
          statusText.value = error.message
        } finally {
          saving.value = false
          await refresh()
        }
      }

      async function confirmed(message, action) {
        if ((await panel.confirm({ message })).confirmed) await action()
      }

      watch(
        () => panel.configRevision.value,
        () => {
          if (!saving.value) void refresh()
        }
      )

      watch(
        () => panel.locale.value,
        () => {
          void refresh()
        }
      )

      onMounted(() => {
        void refresh()
      })

      function renderStagePicker(stage, engine, key, category, send) {
        const store = readStore(stage[key])
        const channel = stage.Channel
        const owned = store[engine]
        const picked = key === 'ScriptStage' ? owned?.stages?.[channel] : owned
        const options = category?.options || []
        const choices = options.map(o => ({
          value: o.value,
          label: o.detail ? `${o.label} | ${o.detail}` : o.label,
        }))

        return h(antd.Select, {
          size: 'large',
          showSearch: true,
          allowClear: true,
          disabled: disabled.value || !options.length,
          value: options.find(item => item.value === picked?.value)?.value,
          placeholder: t('skip'),
          options: choices,
          optionFilterProp: 'label',
          'aria-label': t(key === 'ScriptStage' ? 'stage' : 'echo'),
          onChange: val => {
            const item = options.find(o => o.value === val)
            const payload =
              item && {
                engine,
                category: item.categoryKey,
                categoryLabel: item.categoryLabel,
                value: item.value,
                label: item.label,
                detail: item.detail ?? '',
                ...(item.m7a && { m7a: item.m7a }),
                ...(item.sra && { sra: item.sra }),
              }
            const nextStore = readStore(stage[key])
            if (key === 'ScriptStage') {
              const stages = { ...(nextStore[engine]?.stages || {}) }
              if (payload) stages[channel] = payload
              else delete stages[channel]
              if (Object.keys(stages).length) nextStore[engine] = { engine, stages }
              else delete nextStore[engine]
            } else if (payload) {
              nextStore[engine] = payload
            } else {
              delete nextStore[engine]
            }
            void perform(() =>
              send('stage', {
                key,
                value: Object.keys(nextStore).length ? { version: 2, byEngine: nextStore } : {},
                previous: stage[key],
              })
            )
          },
        })
      }

      function HSRStageConfig(snapshot, plan, engine, send, fields) {
        const stage = plan.Stage
        const cats = snapshot.stages?.categories || []
        const channel = stage.Channel
        const channelOptions = Object.keys(CHANNELS).map(k => ({ value: k, label: t(k) }))
        const main = cats.find(c => CHANNELS[channel]?.includes(c.categoryKey))
        const eow = cats.find(c => ['echo_of_war', '历战余响'].includes(c.categoryKey))
        const store = readStore(stage.ScriptStage)
        const hasOtherEngineStage =
          !store[engine] &&
          [store, readStore(stage.ScriptEchoOfWar)].some(items =>
            Object.keys(items).some(e => e !== engine)
          )
        const target = fields.find(
          f =>
            f.key === (engine === 'SRA' ? 'useBuildTarget' : 'build_target_enable') &&
            f.value === true
        )

        return h(
          ui.SectionCard,
          { variant: 'sub', title: t('stage') },
          {
            default: () => [
              snapshot.stagesError
                ? h(antd.Alert, {
                    type: 'warning',
                    showIcon: true,
                    message: snapshot.stagesError,
                    class: 'hsr-alert',
                  })
                : null,
              hasOtherEngineStage
                ? h(antd.Alert, {
                    type: 'warning',
                    showIcon: true,
                    message: t('otherStage'),
                    class: 'hsr-alert',
                  })
                : null,
              h(
                antd.Row,
                { gutter: 24 },
                {
                  default: () => [
                    h(
                      antd.Col,
                      { xs: 24, md: 12 },
                      {
                        default: () =>
                          h(
                            antd.FormItem,
                            { label: t('channel') },
                            {
                              default: () =>
                                h(antd.Select, {
                                  size: 'large',
                                  value: channel,
                                  disabled: disabled.value,
                                  options: channelOptions,
                                  onChange: value =>
                                    void perform(() =>
                                      send('stage', { key: 'Channel', value, previous: channel })
                                    ),
                                }),
                            }
                          ),
                      }
                    ),
                    h(
                      antd.Col,
                      { xs: 24, md: 12 },
                      {
                        default: () =>
                          h(
                            antd.FormItem,
                            {
                              label: t('stage'),
                              extra: target
                                ? t(engine === 'SRA' ? 'buildSra' : 'buildM7a').replace(
                                    '{label}',
                                    target.label
                                  )
                                : undefined,
                            },
                            {
                              default: () =>
                                renderStagePicker(stage, engine, 'ScriptStage', main, send),
                            }
                          ),
                      }
                    ),
                    h(
                      antd.Col,
                      { xs: 24, md: 12 },
                      {
                        default: () =>
                          h(
                            antd.FormItem,
                            { label: t('echo') },
                            {
                              default: () =>
                                renderStagePicker(stage, engine, 'ScriptEchoOfWar', eow, send),
                            }
                          ),
                      }
                    ),
                    h(
                      antd.Col,
                      { xs: 24, md: 12 },
                      {
                        default: () =>
                          h(
                            antd.FormItem,
                            { label: t('weekday') },
                            {
                              default: () =>
                                h(antd.Select, {
                                  size: 'large',
                                  value: plan.TaskOpt.EchoOfWarWeekday,
                                  disabled: disabled.value,
                                  options: WEEKDAYS.map(day => ({ value: day, label: t(day) })),
                                  onChange: value =>
                                    void perform(() => send('weekday', { value })),
                                }),
                            }
                          ),
                      }
                    ),
                  ],
                }
              ),
            ],
          }
        )
      }

      function renderListField(f, save) {
        const teams = f.key === 'instance_teams'
        const draftKey = `${selected.value}.${f.key}`
        if (!localListDrafts[draftKey]) {
          localListDrafts[draftKey] = f.value
            .filter(item =>
              teams ? item && typeof item === 'object' && !Array.isArray(item) : Array.isArray(item)
            )
            .map(item => (teams ? { ...item } : [String(item[0] ?? ''), String(item[1] ?? '')]))
        }
        const rows = localListDrafts[draftKey]

        const write = () => {
          const clean = rows.filter(r =>
            teams ? r.instance_name && String(r.team_number || '').trim() : r[0]?.trim()
          )
          if (JSON.stringify(clean) !== JSON.stringify(f.value)) {
            void perform(() => save(clean))
          }
        }

        return h('div', { class: 'hsr-list-field' }, [
          ...rows.map((row, idx) =>
            h('div', { key: idx, class: 'hsr-row' }, [
              h(antd.Input, {
                size: 'large',
                class: 'hsr-list-input',
                disabled: disabled.value || Boolean(f.readonly),
                value: (teams ? row.instance_name : row[0]) ?? '',
                placeholder: t(teams ? 'instance' : 'character'),
                'onUpdate:value': val => {
                  if (teams) row.instance_name = val
                  else row[0] = val
                },
                onBlur: () => {
                  if (teams) row.instance_name = String(row.instance_name ?? '').trim()
                  else row[0] = String(row[0] ?? '').trim()
                  write()
                },
              }),
              teams
                ? h(antd.InputNumber, {
                    size: 'large',
                    min: 1,
                    class: 'hsr-team-input',
                    disabled: disabled.value || Boolean(f.readonly),
                    value: row.team_number === '' ? null : Number(row.team_number),
                    placeholder: t('team'),
                    onChange: val => {
                      row.team_number = val == null ? '' : String(val)
                      write()
                    },
                  })
                : h(antd.Input, {
                    size: 'large',
                    class: 'hsr-list-input',
                    disabled: disabled.value || Boolean(f.readonly),
                    value: row[1] ?? '',
                    placeholder: t('friend'),
                    'onUpdate:value': val => {
                      row[1] = val
                    },
                    onBlur: () => {
                      row[1] = String(row[1] ?? '').trim()
                      write()
                    },
                  }),
              h(
                antd.Button,
                {
                  size: 'large',
                  disabled: disabled.value || Boolean(f.readonly),
                  onClick: () => {
                    rows.splice(idx, 1)
                    write()
                  },
                },
                { default: () => t('remove') }
              ),
            ])
          ),
          h(
            antd.Button,
            {
              size: 'large',
              disabled: disabled.value || Boolean(f.readonly),
              onClick: () => {
                rows.push(teams ? { instance_name: '', team_number: '1' } : ['', ''])
              },
            },
            { default: () => t('add') }
          ),
        ])
      }

      function renderFieldItem(f, send) {
        const save = value => send('option', { key: f.key, value })
        const isDisabled = disabled.value || Boolean(f.readonly)
        const draftKey = `${selected.value}.${f.key}`
        let controlNode

        if (f.type === 'boolean') {
          controlNode = h(ui.SwitchTile, {
            title: f.label,
            description: f.description || undefined,
            checked: Boolean(f.value),
            disabled: isDisabled,
            onChange: checked => void perform(() => save(checked)),
          })
        } else if (f.type === 'select') {
          const items = (f.options || []).map(o => ({ value: o.value, label: o.label }))
          const currentIndex = items.findIndex(
            o => JSON.stringify(o.value) === JSON.stringify(f.value)
          )
          controlNode = h(
            antd.FormItem,
            { label: f.label, extra: f.description || undefined },
            {
              default: () =>
                h(antd.Select, {
                  size: 'large',
                  disabled: isDisabled,
                  value: currentIndex >= 0 ? currentIndex : undefined,
                  options: items.map((item, idx) => ({ value: idx, label: item.label })),
                  onChange: idx => {
                    if (items[idx]) void perform(() => save(items[idx].value))
                  },
                }),
            }
          )
        } else if (['instance_teams', 'borrow_friends'].includes(f.key) && Array.isArray(f.value)) {
          controlNode = h(
            antd.FormItem,
            { label: f.label, extra: f.description || undefined },
            { default: () => renderListField(f, save) }
          )
        } else if (f.type === 'json') {
          if (!(draftKey in localTextDrafts)) {
            localTextDrafts[draftKey] = JSON.stringify(f.value, null, 2)
          }
          controlNode = h(
            antd.FormItem,
            { label: f.label, extra: f.description || undefined },
            {
              default: () =>
                h(TextArea, {
                  rows: 4,
                  disabled: isDisabled,
                  value: localTextDrafts[draftKey],
                  'onUpdate:value': val => {
                    localTextDrafts[draftKey] = val
                  },
                  onBlur: () =>
                    void perform(() => save(JSON.parse(localTextDrafts[draftKey]))),
                }),
            }
          )
        } else if (f.type === 'number' || f.type === 'integer') {
          controlNode = h(
            antd.FormItem,
            { label: f.label, extra: f.description || undefined },
            {
              default: () =>
                h(antd.InputNumber, {
                  size: 'large',
                  class: 'hsr-full-width',
                  disabled: isDisabled,
                  min: f.minimum != null ? f.minimum : undefined,
                  max: f.maximum != null ? f.maximum : undefined,
                  step: f.type === 'integer' ? 1 : 0.1,
                  precision: f.type === 'integer' ? 0 : undefined,
                  value: f.value ?? null,
                  onChange: val => {
                    if (val === null || val === undefined || val === '' || Number.isNaN(val)) {
                      statusText.value = t('number')
                      return
                    }
                    void perform(() => save(Number(val)))
                  },
                }),
            }
          )
        } else {
          if (!(draftKey in localTextDrafts)) localTextDrafts[draftKey] = f.value ?? ''
          controlNode = h(
            antd.FormItem,
            { label: f.label, extra: f.description || undefined },
            {
              default: () =>
                h(antd.Input, {
                  size: 'large',
                  disabled: isDisabled,
                  value: localTextDrafts[draftKey],
                  'onUpdate:value': val => {
                    localTextDrafts[draftKey] = val
                  },
                  onBlur: () => {
                    if (localTextDrafts[draftKey] !== (f.value ?? '')) {
                      void perform(() => save(localTextDrafts[draftKey]))
                    }
                  },
                  onPressEnter: () => {
                    if (localTextDrafts[draftKey] !== (f.value ?? '')) {
                      void perform(() => save(localTextDrafts[draftKey]))
                    }
                  },
                }),
            }
          )
        }

        const resetBtn =
          f.overridden && f.native_value !== undefined
            ? h(
                antd.Tooltip,
                { title: `${t('native')} · ${JSON.stringify(f.native_value)}` },
                {
                  default: () =>
                    h(
                      antd.Button,
                      {
                        size: 'small',
                        class: 'hsr-reset-btn',
                        disabled: isDisabled,
                        onClick: () => void perform(() => send('drop', { keys: [f.key] })),
                      },
                      { default: () => t('resetField') }
                    ),
                }
              )
            : null

        return h('div', { key: f.key, class: 'hsr-field-wrap' }, [controlNode, resetBtn])
      }

      function renderFieldsForm(form, engine, send) {
        if (!form) return null
        const dropped = form.dropped_overrides || []
        const groups = new Map()
        for (const f of form.fields || []) {
          const condition = f.visible_when
          const parent = condition && form.fields.find(x => x.key === condition.key)
          if (
            parent &&
            !condition.values.some(v => JSON.stringify(v) === JSON.stringify(parent.value))
          ) {
            continue
          }
          const group = f.group || 'common'
          if (!groups.has(group)) groups.set(group, [])
          groups.get(group).push(f)
        }

        const children = []
        for (const text of form.warnings || []) {
          children.push(
            h(antd.Alert, {
              type: 'warning',
              showIcon: true,
              message: text,
              class: 'hsr-alert',
            })
          )
        }
        if (dropped.length) {
          children.push(
            h(
              antd.Alert,
              {
                type: 'warning',
                showIcon: true,
                message: dropped.map(d => d.message || d.key).join('\n'),
                class: 'hsr-alert',
              },
              {
                action: () =>
                  h(
                    antd.Button,
                    {
                      size: 'small',
                      disabled: disabled.value,
                      onClick: () =>
                        void perform(() =>
                          confirmed(t('drop'), () =>
                            send('drop', { keys: dropped.map(d => d.key) })
                          )
                        ),
                    },
                    { default: () => t('drop') }
                  ),
              }
            )
          )
        }

        for (const [groupKey, items] of groups.entries()) {
          const rendered = items.map(f => renderFieldItem(f, send))
          if (groupKey === 'common') {
            children.push(h('div', { key: groupKey, class: 'hsr-common-fields' }, rendered))
          } else {
            const stateKey = `${selected.value}.${groupKey}`
            const collapsed = !expandedGroups[stateKey]
            children.push(
              h(
                ui.SectionCard,
                {
                  key: groupKey,
                  variant: 'sub',
                  collapsible: true,
                  collapsed,
                  'onUpdate:collapsed': nextCollapsed => {
                    expandedGroups[stateKey] = !nextCollapsed
                  },
                  title: t(groupKey === 'team' ? 'teamGroup' : groupKey),
                },
                { default: () => rendered }
              )
            )
          }
        }

        if ((form.fields || []).some(f => f.overridden) || dropped.length) {
          children.push(
            h('div', { class: 'hsr-toolbar' }, [
              h(
                antd.Button,
                {
                  danger: true,
                  size: 'large',
                  disabled: disabled.value,
                  onClick: () =>
                    void perform(() =>
                      confirmed(t('resetModule', { engine }), () => send('reset'))
                    ),
                },
                { default: () => t('resetModule', { engine }) }
              ),
            ])
          )
        }

        return h('div', { class: 'hsr-fields-block' }, children)
      }

      function renderPlan(snapshot) {
        const managed = snapshot.managed
        const tasks = managed.tasks || []
        const task = tasks.find(item => item.key === selected.value) || tasks[0]
        if (!task) {
          return h(antd.Alert, {
            type: 'info',
            showIcon: true,
            message: (managed.warnings || []).join('\n') || t('noModules'),
          })
        }
        selected.value = task.key
        const engine = managed.task_mapping[task.key]
        const send = (action, params = {}) =>
          request('POST', '/plan', {
            action,
            owner: snapshot.mode,
            module: selected.value,
            engine,
            ...params,
          })
        const form = task.forms?.[engine]

        return h('div', { class: 'hsr-plan-wrap' }, [
          managed.warnings?.length
            ? h(antd.Alert, {
                type: 'warning',
                showIcon: true,
                message: managed.warnings.join('\n'),
                class: 'hsr-alert',
              })
            : null,
          h('div', { class: 'hsr-tools' }, [
            h(
              'nav',
              { class: 'hsr-nav' },
              tasks.map(item => {
                const active = item.key === selected.value
                return h(
                  'button',
                  {
                    key: item.key,
                    type: 'button',
                    class: ['hsr-nav-btn', active ? 'hsr-nav-btn--active' : null],
                    'aria-pressed': String(active),
                    onClick: () => {
                      selected.value = item.key
                    },
                  },
                  `${item.name} · ${managed.task_mapping[item.key] || ''}`
                )
              })
            ),
            h(
              antd.Form,
              { layout: 'vertical', class: 'hsr-detail', disabled: disabled.value },
              {
                default: () => [
                  h('div', { class: 'hsr-field-wrap' }, [
                    h(ui.SwitchTile, {
                      title: task.name,
                      checked: Boolean(snapshot.plan.TaskSwitch[task.key]),
                      disabled: disabled.value,
                      onChange: value => void perform(() => send('toggle', { value })),
                    }),
                  ]),
                  !snapshot.cloud
                    ? h(
                        antd.FormItem,
                        { label: t('engine') },
                        {
                          default: () =>
                            h(antd.Select, {
                              size: 'large',
                              value: engine,
                              disabled: disabled.value,
                              options: (task.engines || []).map(e => ({ value: e, label: e })),
                              onChange: e => void perform(() => send('mapping', { engine: e })),
                            }),
                        }
                      )
                    : null,
                  task.key === 'Daily'
                    ? HSRStageConfig(snapshot, snapshot.plan, engine, send, form?.fields || [])
                    : null,
                  renderFieldsForm(form, engine, send),
                ],
              }
            ),
          ]),
        ])
      }

      return () => {
        const snapshot = data.value
        const caps = snapshot?.capabilities || {}
        const sourceOptions = ['shared', 'independent', 'native'].map(k => ({
          value: k,
          label: t(k),
        }))

        return h('div', { class: 'hsr-panel' }, [
          loadError.value
            ? h(
                antd.Alert,
                {
                  type: 'error',
                  showIcon: true,
                  message: loadError.value,
                  class: 'hsr-alert',
                },
                {
                  action: () =>
                    h(
                      antd.Button,
                      { size: 'small', onClick: () => void refresh() },
                      { default: () => t('retry') }
                    ),
                }
              )
            : null,
          statusText.value
            ? h(antd.Alert, {
                type: 'info',
                showIcon: true,
                message: statusText.value,
                class: 'hsr-alert',
                role: 'status',
              })
            : null,
          snapshot
            ? [
                h(
                  ui.SectionCard,
                  { variant: 'plain', title: t('source') },
                  {
                    default: () => [
                      h(
                        antd.Form,
                        { layout: 'vertical', disabled: disabled.value },
                        {
                          default: () =>
                            h(
                              antd.Row,
                              { gutter: 24 },
                              {
                                default: () =>
                                  h(
                                    antd.Col,
                                    { xs: 24, md: 12 },
                                    {
                                      default: () =>
                                        h(
                                          antd.FormItem,
                                          { label: t('source') },
                                          {
                                            default: () =>
                                              h(antd.Select, {
                                                size: 'large',
                                                value: snapshot.mode,
                                                disabled: disabled.value,
                                                options: sourceOptions,
                                                onChange: mode =>
                                                  void perform(() =>
                                                    request('POST', '/source', { mode })
                                                  ),
                                              }),
                                          }
                                        ),
                                    }
                                  ),
                              }
                            ),
                        }
                      ),
                      ...(caps.warnings || []).map((w, idx) =>
                        h(antd.Alert, {
                          key: idx,
                          type: 'warning',
                          showIcon: true,
                          message: w,
                          class: 'hsr-alert',
                        })
                      ),
                      caps.unavailable_reason
                        ? h(antd.Alert, {
                            type: 'warning',
                            showIcon: true,
                            message: caps.unavailable_reason,
                            class: 'hsr-alert',
                          })
                        : null,
                      snapshot.cloud
                        ? h('div', { class: 'hsr-toolbar' }, [
                            h(
                              antd.Button,
                              {
                                type: 'primary',
                                size: 'large',
                                disabled: disabled.value,
                                onClick: () =>
                                  void perform(async () => {
                                    const reply = await request('POST', '/cloud-login', {})
                                    statusText.value = reply.message || reply.data?.message || ''
                                  }),
                              },
                              { default: () => t('login') }
                            ),
                            h(
                              'span',
                              { class: 'hsr-hint' },
                              snapshot.lastLogin
                                ? new Date(snapshot.lastLogin).toLocaleString(panel.locale.value)
                                : t('notSignedIn')
                            ),
                          ])
                        : null,
                      snapshot.mode === 'native'
                        ? (() => {
                            const available = caps.effective_engines || []
                            const keys = Array.from(
                              new Set([
                                ...available,
                                ...['SRA', 'M7A'].filter(e => snapshot.control[e]),
                              ])
                            )
                            return [
                              h(
                                antd.Row,
                                { gutter: [16, 12], class: 'hsr-native-engines' },
                                {
                                  default: () =>
                                    keys.map(engine =>
                                      h(
                                        antd.Col,
                                        { key: engine, xs: 24, sm: 12 },
                                        {
                                          default: () =>
                                            h(ui.SwitchTile, {
                                              title: engine === 'M7A' ? t('m7a') : 'SRA',
                                              checked: Boolean(snapshot.control[engine]),
                                              disabled: disabled.value,
                                              onChange: val =>
                                                void perform(() => commit('Control', engine, val)),
                                            }),
                                        }
                                      )
                                    ),
                                }
                              ),
                              snapshot.cloud && snapshot.control.SRA
                                ? h(antd.Alert, {
                                    type: 'warning',
                                    showIcon: true,
                                    message: t('noCloudSra'),
                                    class: 'hsr-alert',
                                  })
                                : null,
                            ]
                          })()
                        : null,
                    ],
                  }
                ),
                snapshot.mode !== 'native'
                  ? [
                      h(
                        ui.SectionCard,
                        { variant: 'plain', title: t('engine') },
                        { default: () => renderPlan(snapshot) }
                      ),
                      h(
                        ui.SectionCard,
                        { variant: 'plain', title: t('progress') },
                        {
                          default: () =>
                            [
                              ['EchoOfWar', 'echo'],
                              ['Weekly', 'weekly'],
                            ].map(([kind, caption]) => {
                              const done =
                                snapshot.progress[kind + 'LastResetWeek'] === snapshot.week &&
                                snapshot.progress[kind + 'CompletedThisWeek']
                              const date = snapshot.progress[kind + 'LastCompletionDate']?.slice(
                                0,
                                10
                              )
                              const validDate = date && date > '2000-01-01' ? date : ''

                              return h('div', { key: kind, class: 'hsr-progress-row' }, [
                                h('div', { class: 'hsr-progress-meta' }, [
                                  h('strong', null, t(caption)),
                                  h(
                                    ui.StatusChip,
                                    { tone: done ? 'success' : 'neutral', dot: true },
                                    { default: () => (done ? t('done') : t('pending')) }
                                  ),
                                  validDate
                                    ? h('span', { class: 'hsr-hint' }, validDate)
                                    : null,
                                ]),
                                h('div', { class: 'hsr-toolbar' }, [
                                  h(
                                    antd.Button,
                                    {
                                      disabled: disabled.value || done,
                                      onClick: () =>
                                        void perform(() =>
                                          request('POST', '/progress', { kind, completed: true })
                                        ),
                                    },
                                    { default: () => t('mark') }
                                  ),
                                  h(
                                    antd.Button,
                                    {
                                      disabled: disabled.value,
                                      onClick: () =>
                                        void perform(() =>
                                          request('POST', '/progress', { kind, completed: false })
                                        ),
                                    },
                                    { default: () => t('resetProgress') }
                                  ),
                                ]),
                              ])
                            }),
                        }
                      ),
                    ]
                  : null,
              ]
            : null,
        ])
      }
    },
  })
})()

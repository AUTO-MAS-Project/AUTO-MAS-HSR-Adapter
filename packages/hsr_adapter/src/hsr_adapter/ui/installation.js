var __AUTO_MAS_PLUGIN_MODULE__ = (function () {
  const { vue, antd, ui } = globalThis.__AUTO_MAS_HOST__
  const { defineComponent, h, ref, computed, watch, onMounted } = vue

  return defineComponent({
    name: 'HsrInstallationPanel',
    props: {
      panel: { type: Object, required: true },
    },
    setup(props) {
      const panel = props.panel
      const data = ref(null)
      const nameDraft = ref('')
      const loading = ref(false)
      const saving = ref(false)
      const statusText = ref('')
      const loadError = ref('')
      let stateRevision = 0

      const infoValues = computed(() => panel.values.value.Info || {})
      const disabled = computed(
        () => saving.value || loading.value || panel.locked.value || panel.busy.value
      )

      function t(key, params) {
        return panel.t('panel.' + key, params)
      }

      watch(
        () => infoValues.value.Name,
        value => {
          nameDraft.value = value ?? ''
        },
        { immediate: true }
      )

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

      async function refresh() {
        const generation = ++stateRevision
        loading.value = true
        loadError.value = ''
        try {
          const next = await request('GET', '/installation')
          if (generation === stateRevision) data.value = next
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

      async function browse(engine) {
        const key = engine + 'Path'
        const picked = await panel.pickPath({
          mode: 'folder',
          title: t('path'),
          defaultPath: infoValues.value[key] || undefined,
        })
        if (picked.path) {
          await request('POST', '/check-path', { engine, path: picked.path })
          await commit('Info', key, picked.path)
          if (data.value?.engines?.[engine] === 'missing') {
            const result = await request('POST', '/install-engine', { engine, automatic: true })
            if (result.message) statusText.value = result.message
          }
        }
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

      return () => {
        const info = infoValues.value
        const snapshot = data.value
        const warnings = snapshot?.capabilities?.warnings || []
        const unavailable = snapshot?.capabilities?.unavailable_reason || ''
        const noteText = warnings.join('\n') || unavailable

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
          h(
            ui.SectionCard,
            { variant: 'plain', title: t('name') },
            {
              default: () =>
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
                                    { label: t('name') },
                                    {
                                      default: () =>
                                        h(antd.Input, {
                                          size: 'large',
                                          value: nameDraft.value,
                                          disabled: disabled.value,
                                          'onUpdate:value': v => {
                                            nameDraft.value = v
                                          },
                                          onBlur: () => {
                                            if (nameDraft.value !== (info.Name ?? '')) {
                                              void perform(() =>
                                                commit('Info', 'Name', nameDraft.value)
                                              )
                                            }
                                          },
                                          onPressEnter: () => {
                                            if (nameDraft.value !== (info.Name ?? '')) {
                                              void perform(() =>
                                                commit('Info', 'Name', nameDraft.value)
                                              )
                                            }
                                          },
                                        }),
                                    }
                                  ),
                              }
                            ),
                        }
                      ),
                  }
                ),
            }
          ),
          snapshot
            ? ['M7A', 'SRA'].map(engine => {
                const path = info[engine + 'Path'] || ''
                const version = snapshot.capabilities.adapters.find(
                  a => a.engine === engine
                )?.version
                const enabled = snapshot.engines[engine] === 'enabled'
                const sraProfiles =
                  engine === 'SRA' && !snapshot.cloud && snapshot.profiles
                    ? snapshot.profiles
                    : null
                const profileOptions = sraProfiles
                  ? (() => {
                      const opts = [
                        { value: '', label: `${t('auto')} (${sraProfiles.auto_id})` },
                        ...sraProfiles.profiles.map(item => ({ value: item.id, label: item.id })),
                      ]
                      if (info.SRAProfile && !opts.some(o => o.value === info.SRAProfile)) {
                        opts.push({ value: info.SRAProfile, label: info.SRAProfile })
                      }
                      return opts
                    })()
                  : []

                return h(
                  ui.SectionCard,
                  {
                    key: engine,
                    variant: 'plain',
                    title: engine === 'M7A' ? t('m7a') : 'SRA',
                  },
                  {
                    actions: () =>
                      version
                        ? h(antd.Tag, null, { default: () => version })
                        : null,
                    default: () => [
                      h('div', { class: 'hsr-row' }, [
                        h(antd.Input, {
                          size: 'large',
                          class: 'hsr-path-input',
                          readonly: true,
                          value: path,
                          'aria-label': t('path'),
                        }),
                        h(
                          antd.Button,
                          {
                            size: 'large',
                            disabled: disabled.value,
                            onClick: () => void perform(() => browse(engine)),
                          },
                          { default: () => t('browse') }
                        ),
                        h(
                          antd.Button,
                          {
                            size: 'large',
                            disabled: disabled.value || !path,
                            onClick: () =>
                              void perform(() => commit('Info', engine + 'Path', '')),
                          },
                          { default: () => t('clear') }
                        ),
                      ]),
                      !enabled
                        ? h('div', { class: 'hsr-toolbar' }, [
                            h(
                              antd.Button,
                              {
                                type: 'primary',
                                size: 'large',
                                disabled: disabled.value,
                                onClick: () =>
                                  void perform(async () => {
                                    const confirmed = await panel.confirm({
                                      message: t('install') + ' ' + engine + '?',
                                    })
                                    if (!confirmed.confirmed) return
                                    const result = await request('POST', '/install-engine', {
                                      engine,
                                    })
                                    statusText.value = result.message || t('ready')
                                  }),
                              },
                              { default: () => t('install') }
                            ),
                          ])
                        : path
                          ? [
                              sraProfiles
                                ? h(
                                    antd.Form,
                                    { layout: 'vertical', class: 'hsr-subform' },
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
                                                      {
                                                        label: t('profile'),
                                                        extra:
                                                          sraProfiles.fallback_reason ||
                                                          sraProfiles.unavailable_reason ||
                                                          undefined,
                                                      },
                                                      {
                                                        default: () =>
                                                          h(antd.Select, {
                                                            size: 'large',
                                                            value: info.SRAProfile ?? '',
                                                            disabled: disabled.value,
                                                            options: profileOptions,
                                                            onChange: val =>
                                                              void perform(() =>
                                                                commit('Info', 'SRAProfile', val)
                                                              ),
                                                          }),
                                                      }
                                                    ),
                                                }
                                              ),
                                          }
                                        ),
                                    }
                                  )
                                : null,
                              h('div', { class: 'hsr-toolbar' }, [
                                ...['check', 'apply'].map(action =>
                                  h(
                                    antd.Button,
                                    {
                                      key: action,
                                      size: 'large',
                                      disabled: disabled.value,
                                      onClick: () =>
                                        void perform(async () => {
                                          const reply = await request('POST', '/update', {
                                            engine,
                                            action,
                                          })
                                          const result = reply.data
                                          statusText.value = [
                                            result.current_version,
                                            result.latest_version,
                                            result.message ||
                                              t(
                                                result.updated
                                                  ? 'updated'
                                                  : result.update_available
                                                    ? 'available'
                                                    : 'current'
                                              ),
                                          ]
                                            .filter(Boolean)
                                            .join(' · ')
                                        }),
                                    },
                                    { default: () => t(action) }
                                  )
                                ),
                              ]),
                            ]
                          : null,
                    ],
                  }
                )
              })
            : null,
          noteText
            ? h(antd.Alert, {
                type: 'warning',
                showIcon: true,
                message: noteText,
                class: 'hsr-alert',
              })
            : null,
        ])
      }
    },
  })
})()

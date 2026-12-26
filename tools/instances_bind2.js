function bindInstancesEvents() {
  $('btnNewInstance').addEventListener('click', () => openInstanceModal(null));
  const grid = $('instancesGrid');

  grid.addEventListener('click', async (e) => {
    const card = e.target.closest('.inst-card');
    if (!card) return;
    const iid = card.dataset.inst;
    const inst = getInstance(iid);
    if (!inst) return;
    const action = e.target.closest('[data-action]');
    if (action) {
      e.stopPropagation();
      const a = action.dataset.action;
      if (a === 'stop') confirmStop(inst);
      else if (a === 'edit') openInstanceModal(inst);
      else if (a === 'duplicate') duplicateInstance(inst);
      else if (a === 'delete') confirmDeleteInstance(inst);
      else if (a === 'open') openInstanceView(iid, 'mods');
      else if (a === 'play') {
        if (S.launching.has(iid)) return;
        await activateInstance(iid, { goHome: true });
        playInstance(iid);
      }
      return;
    }
    openInstanceView(iid, 'mods');
  });

  grid.addEventListener('keydown', (e) => {
    if (e.key !== 'Enter' && e.key !== ' ') return;
    const card = e.target.closest('.inst-card');
    if (!card || e.target.closest('button')) return;
    e.preventDefault();
    openInstanceView(card.dataset.inst, 'mods');
  });

  const view = $('instancesView');
  if (!view) return;

  view.addEventListener('click', async (e) => {
    const v = S.instanceView;
    if (!v) return;
    const inst = getInstance(v.id);
    if (!inst) return;

    const tabBtn = e.target.closest('[data-iv-tab]');
    if (tabBtn) {
      v.tab = tabBtn.dataset.ivTab;
      renderInstances();
      return;
    }
    const act = e.target.closest('[data-iv-action]');
    if (act) {
      const action = act.dataset.ivAction;
      const tab = act.dataset.kind || v.tab || 'mods';
      if (action === 'back') {
        S.instanceView = null;
        renderInstances();
      } else if (action === 'refresh') {
        loadInstanceView(true, tab);
      } else if (action === 'edit') {
        openInstanceModal(inst);
      } else if (action === 'log') {
        openLogModal();
      } else if (action === 'folder') {
        try { await callApi('open_folder', inst.id, tab); }
        catch (err) { toast(err.message || String(err), 'error', 5000); }
      } else if (action === 'catalog') {
        S.catalog.type = KIND_TO_TYPE[tab] || 'mod';
        S.catalog.source = 'modrinth';
        navigate('catalog');
      } else if (action === 'stop') {
        confirmStop(inst);
      } else if (action === 'play') {
        if (!S.launching.has(inst.id)) playInstance(inst.id);
      }
      return;
    }

    const rowAct = e.target.closest('[data-c-action]');
    if (rowAct && rowAct.dataset.cAction !== 'toggle') {
      const row = rowAct.closest('.content-row');
      if (!row) return;
      const items = (v.data && v.data.groups && v.data.groups[v.tab || 'mods']) || [];
      const item = items.find((x) => x.filename === row.dataset.filename && x.kind === row.dataset.kind);
      if (!item) return;
      if (rowAct.dataset.cAction === 'delete') deleteViewContent(item);
      else if (rowAct.dataset.cAction === 'open' && item.url) openUrl(item.url);
    }
  });

  view.addEventListener('change', (e) => {
    const input = e.target.closest('.inst-view-list input[data-c-action="toggle"]');
    if (!input) return;
    const row = input.closest('.content-row');
    if (!row) return;
    toggleViewContent(row, input);
  });
}

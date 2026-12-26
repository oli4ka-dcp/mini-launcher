function bindInstancesEvents() {
  $('btnNewInstance').addEventListener('click', () => openInstanceModal(null));
  const grid = $('instancesGrid');

  grid.addEventListener('click', async (e) => {
    const card = e.target.closest('.inst-card');
    if (!card) return;
    const iid = card.dataset.inst;
    const inst = getInstance(iid);
    if (!inst) return;

    const panel = e.target.closest('.inst-content');
    if (panel) {
      const st = S.instContent[iid] || { data: null, tab: 'mods', loading: false, error: null };
      const tabBtn = e.target.closest('[data-ic-tab]');
      if (tabBtn) {
        st.tab = tabBtn.dataset.icTab;
        S.instContent[iid] = st;
        renderInstances();
        return;
      }
      const act = e.target.closest('[data-ic-action]');
      if (act) {
        const action = act.dataset.icAction;
        const tab = act.dataset.kind || st.tab || 'mods';
        if (action === 'refresh') loadInstContent(iid, true, tab);
        else if (action === 'folder') {
          try { await callApi('open_folder', iid, tab); }
          catch (err) { toast(err.message || String(err), 'error', 5000); }
        } else if (action === 'catalog') {
          await activateInstance(iid, { goHome: false });
          S.catalog.type = KIND_TO_TYPE[tab] || 'mod';
          S.catalog.source = 'modrinth';
          navigate('catalog');
        }
        return;
      }
      const rowAct = e.target.closest('[data-c-action]');
      if (rowAct && rowAct.dataset.cAction !== 'toggle') {
        const row = rowAct.closest('.content-row');
        if (!row) return;
        const items = (st.data && st.data.groups && st.data.groups[st.tab || 'mods']) || [];
        const item = items.find((x) => x.filename === row.dataset.filename && x.kind === row.dataset.kind);
        if (!item) return;
        if (rowAct.dataset.cAction === 'delete') deleteInstContent(iid, item);
        else if (rowAct.dataset.cAction === 'open' && item.url) openUrl(item.url);
      }
      return;
    }

    const action = e.target.closest('[data-action]');
    if (action) {
      e.stopPropagation();
      const a = action.dataset.action;
      if (a === 'stop') confirmStop(inst);
      else if (a === 'edit') openInstanceModal(inst);
      else if (a === 'duplicate') duplicateInstance(inst);
      else if (a === 'delete') confirmDeleteInstance(inst);
      else if (a === 'content') {
        if (S.expandedInst === iid) {
          S.expandedInst = null;
          renderInstances();
        } else {
          openInstanceContent(iid);
        }
      } else if (a === 'play') {
        if (S.running[iid]) { navigate('home'); return; }
        if (S.launching.has(iid)) return;
        await activateInstance(iid, { goHome: true });
        playInstance(iid);
      }
      return;
    }
    await activateInstance(iid, { goHome: true });
  });

  grid.addEventListener('change', (e) => {
    const input = e.target.closest('.inst-content input[data-c-action="toggle"]');
    if (!input) return;
    const panel = input.closest('.inst-content');
    const row = input.closest('.content-row');
    if (!panel || !row) return;
    toggleInstContent(panel.dataset.instContent, row, input);
  });

  grid.addEventListener('keydown', (e) => {
    if (e.key !== 'Enter' && e.key !== ' ') return;
    const card = e.target.closest('.inst-card');
    if (!card || e.target.closest('button') || e.target.closest('.inst-content')) return;
    e.preventDefault();
    activateInstance(card.dataset.inst, { goHome: true });
  });
}

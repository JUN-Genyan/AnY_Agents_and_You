// Entry point mounting AnY Engineering Space inside main#mainCard (A1-R1 hardened).
import {
  commitArch,
  editArch,
  fetchGraph,
  fetchNodeDetail,
  fetchReverse,
  fetchWorkspaces,
  makeRequestId,
  saveArchView,
  triggerScan,
} from './api.js';
import { createArchCanvas } from './canvas.js';
import { createArchInspector } from './inspector.js';
import { createArchMobileView } from './mobile.js';
import { createArchStore } from './store.js';

const ROLE_OPTIONS = [
  ['source', '源码'],
  ['test', '测试'],
  ['doc', '文档'],
  ['design', '设计'],
  ['config', '配置'],
  ['script', '脚本'],
];

function esc(value) {
  return String(value ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
}

function promptText(message, defaultValue = '') {
  if (typeof window.uiPrompt === 'function') {
    return window.uiPrompt(message, { title: '工程空间', defaultValue });
  }
  return Promise.resolve(window.prompt(message, defaultValue));
}

function confirmText(message, title = '确认操作') {
  if (typeof window.uiConfirm === 'function') {
    return window.uiConfirm(message, { title });
  }
  return Promise.resolve(window.confirm(message));
}

function alertText(message, title = '工程空间') {
  if (typeof window.uiAlert === 'function') {
    return window.uiAlert(message, { title });
  }
  window.alert(message);
  return Promise.resolve();
}

function initArchSpace() {
  const mainCard = document.getElementById('mainCard');
  if (!mainCard) return;

  const section = document.createElement('section');
  section.id = 'archSpace';
  section.hidden = true;
  section.setAttribute('aria-label', 'AnY 工程空间');
  section.innerHTML =
    '<header class="arch-topbar">'
    + '  <div class="arch-title-group">'
    + '    <button type="button" class="arch-btn" id="archBackChat" title="返回会话">← 返回会话</button>'
    + '    <h2 id="archProjectTitle">工程空间</h2>'
    + '    <select id="archWsSelect" class="arch-ws-select" aria-label="选择工作目录"></select>'
    + '  </div>'
    + '  <div class="arch-modes" role="group" aria-label="工程空间模式">'
    + '    <button type="button" data-arch-mode="arch" class="is-on">架构</button>'
    + '    <button type="button" data-arch-mode="build">施工</button>'
    + '    <button type="button" data-arch-mode="run">运行</button>'
    + '  </div>'
    + '  <input id="archSearch" class="arch-search-input" type="search" placeholder="过滤当前层级节点…" aria-label="过滤节点">'
    + '  <div class="arch-actions">'
    + '    <button type="button" class="arch-btn" id="archNewNode">+ 新建模块</button>'
    + '    <button type="button" class="arch-btn" id="archGroupBtn" disabled>组合所选</button>'
    + '    <button type="button" class="arch-btn" id="archUndoBtn" title="撤销 (Ctrl+Z)" disabled>撤销</button>'
    + '    <button type="button" class="arch-btn" id="archRedoBtn" title="重做 (Ctrl+Y)" disabled>重做</button>'
    + '    <button type="button" class="arch-btn" id="archRescanBtn">增量扫描</button>'
    + '    <button type="button" class="arch-btn is-primary" id="archCommitBtn" title="将确认的架构声明无损写入 .any/arch.json">落盘 .any</button>'
    + '  </div>'
    + '</header>'
    + '<div id="archBanner" class="arch-status-banner" hidden><span id="archBannerText"></span><button type="button" class="arch-btn" id="archBannerClose">关闭</button></div>'
    + '<div class="arch-subbar">'
    + '  <nav id="archBreadcrumbs" class="arch-breadcrumbs" aria-label="层级路径"></nav>'
    + '  <div id="archRoles" class="arch-roles" aria-label="文件角色过滤"></div>'
    + '</div>'
    + '<div class="arch-body">'
    + '  <div class="arch-stage-wrap" id="archStageWrap">'
    + '    <div class="arch-stage" id="archStage">'
    + '      <svg class="arch-edges-svg" id="archEdgesSvg"></svg>'
    + '      <div class="arch-nodes-layer" id="archNodesLayer"></div>'
    + '    </div>'
    + '    <div class="arch-hub-bar" id="archHubBar"></div>'
    + '    <div class="arch-zoom-bar">'
    + '      <button type="button" id="archZoomOut" title="缩小">−</button>'
    + '      <button type="button" id="archZoomReset" title="重置视图">1:1</button>'
    + '      <button type="button" id="archZoomIn" title="放大">＋</button>'
    + '    </div>'
    + '  </div>'
    + '  <aside class="arch-inspector" id="archInspector" aria-label="节点检视"></aside>'
    + '  <div class="arch-mobile-list" id="archMobileList" aria-label="移动端工程卡片列表"></div>'
    + '</div>';
  mainCard.appendChild(section);

  const store = createArchStore();
  let viewSaveTimer = 0;

  const els = {
    title: section.querySelector('#archProjectTitle'),
    wsSelect: section.querySelector('#archWsSelect'),
    search: section.querySelector('#archSearch'),
    newNode: section.querySelector('#archNewNode'),
    groupBtn: section.querySelector('#archGroupBtn'),
    undoBtn: section.querySelector('#archUndoBtn'),
    redoBtn: section.querySelector('#archRedoBtn'),
    rescanBtn: section.querySelector('#archRescanBtn'),
    commitBtn: section.querySelector('#archCommitBtn'),
    banner: section.querySelector('#archBanner'),
    bannerText: section.querySelector('#archBannerText'),
    bannerClose: section.querySelector('#archBannerClose'),
    breadcrumbs: section.querySelector('#archBreadcrumbs'),
    roles: section.querySelector('#archRoles'),
    stageWrap: section.querySelector('#archStageWrap'),
    stage: section.querySelector('#archStage'),
    svg: section.querySelector('#archEdgesSvg'),
    nodesLayer: section.querySelector('#archNodesLayer'),
    hubBar: section.querySelector('#archHubBar'),
    inspector: section.querySelector('#archInspector'),
    mobileList: section.querySelector('#archMobileList'),
  };

  function versionEnvelope(actionName) {
    const g = store.state.graph;
    return {
      project: store.state.projectId,
      workdir: store.state.workdir,
      workspace_id: g?.workspace_id || '',
      workspace_epoch: g?.workspace_epoch ?? 1,
      base_revision: g?.revision ?? 1,
      request_id: makeRequestId(actionName || 'edit'),
    };
  }

  async function handleWriteError(err) {
    if (err && err.status === 409) {
      store.update({ banner: `并发版本冲突：${err.message}，已为你刷新最新工程状态。` });
      await reloadGraph(false);
      return;
    }
    await alertText(err?.message || '操作失败');
  }

  function scheduleViewSave(patch) {
    if (!store.state.projectId) return;
    clearTimeout(viewSaveTimer);
    viewSaveTimer = setTimeout(() => {
      saveArchView({
        project: store.state.projectId,
        workdir: store.state.workdir,
        ...patch,
      }).catch(() => {});
    }, 260);
  }

  async function reloadGraph(keepSelection = false) {
    if (!store.state.projectId) return;
    store.update({ loading: true, error: '' });
    try {
      const graph = await fetchGraph({
        project: store.state.projectId,
        workdir: store.state.workdir,
        parent: store.state.parentId || '',
        mode: store.state.mode,
        roles: store.state.visibleRoles,
        q: store.state.query,
      });
      const expanded = new Set(graph.view?.expanded_hubs || []);
      const patch = {
        loading: false,
        graph,
        workdir: graph.workdir || store.state.workdir,
        expandedHubs: expanded,
        viewport: graph.view?.viewport || { x: 0, y: 0, scale: 1.0 },
      };
      if (!keepSelection) {
        patch.selectedIds = new Set();
        patch.detail = null;
        patch.reverseFocusId = null;
        patch.reverseData = null;
      }
      store.update(patch);
    } catch (err) {
      store.update({ loading: false, error: err.message, banner: err.message });
    }
  }

  async function openProjectSpace(projectId) {
    document.body.classList.remove('nav-open');
    document.body.classList.add('arch-space-open');
    section.hidden = false;
    store.update({ open: true, projectId, parentId: null, query: '', banner: '', connectFromId: null });
    try {
      const wsRes = await fetchWorkspaces();
      const projects = wsRes.projects || [];
      const proj = projects.find(p => p.project_id === projectId) || projects[0];
      const workdir = proj?.workspaces?.[0]?.path || proj?.workdir || '';
      store.update({ projects, projectId: proj?.project_id || projectId, workdir });
      await reloadGraph(false);
    } catch (err) {
      store.update({ banner: err.message });
    }
  }

  function closeSpace() {
    document.body.classList.remove('arch-space-open');
    section.hidden = true;
    store.update({ open: false, connectFromId: null });
    document.querySelectorAll('.project-arch-btn.is-active').forEach(el => el.classList.remove('is-active'));
  }

  async function runUndo() {
    if (!(store.state.graph?.undo_depth > 0)) return;
    try {
      const res = await editArch({ ...versionEnvelope('undo'), action: 'undo' });
      store.update({ banner: res.restored_label ? `已撤销：${res.restored_label}` : '已撤销上一步操作' });
      await reloadGraph(false);
    } catch (err) {
      await handleWriteError(err);
    }
  }

  async function runRedo() {
    if (!(store.state.graph?.redo_depth > 0)) return;
    try {
      const res = await editArch({ ...versionEnvelope('redo'), action: 'redo' });
      store.update({ banner: res.restored_label ? `已重做：${res.restored_label}` : '已重做操作' });
      await reloadGraph(false);
    } catch (err) {
      await handleWriteError(err);
    }
  }

  const actions = {
    async selectNode(nodeId, multi) {
      const next = new Set(multi ? store.state.selectedIds : []);
      if (multi && next.has(nodeId)) next.delete(nodeId);
      else next.add(nodeId);
      store.update({ selectedIds: next });
      if (next.size === 1) {
        const single = [...next][0];
        try {
          const detail = await fetchNodeDetail({
            project: store.state.projectId,
            workdir: store.state.workdir,
            id: single,
          });
          store.update({ detail });
        } catch (_e) {
          store.update({ detail: null });
        }
      } else {
        store.update({ detail: null });
      }
    },
    setSelection(nodeIds) {
      const next = new Set(nodeIds || []);
      store.update({ selectedIds: next, detail: null });
    },
    clearSelection() {
      store.update({ selectedIds: new Set(), detail: null });
    },
    async drillInto(nodeId) {
      store.update({ parentId: nodeId || null, reverseFocusId: null, reverseData: null, connectFromId: null });
      await reloadGraph(false);
    },
    async toggleReverse(nodeId) {
      if (store.state.reverseFocusId === nodeId) {
        store.update({ reverseFocusId: null, reverseData: null, banner: '' });
        return;
      }
      try {
        const reverseData = await fetchReverse({
          project: store.state.projectId,
          workdir: store.state.workdir,
          id: nodeId,
        });
        const detail = await fetchNodeDetail({
          project: store.state.projectId,
          workdir: store.state.workdir,
          id: nodeId,
        });
        store.update({
          reverseFocusId: nodeId,
          reverseData,
          detail,
          selectedIds: new Set([nodeId]),
          banner: `横向反向透视：${reverseData.focus.title}（被 ${reverseData.incoming_count} 处依赖，依赖 ${reverseData.outgoing_count} 处）`,
        });
      } catch (err) {
        store.update({ banner: err.message });
      }
    },
    toggleHub(hubId) {
      const next = new Set(store.state.expandedHubs);
      if (next.has(hubId)) next.delete(hubId);
      else next.add(hubId);
      store.update({ expandedHubs: next });
      scheduleViewSave({ expanded_hubs: [...next] });
    },
    saveNodePosition(nodeId, pos) {
      const currentPinned = new Set(store.state.graph?.nodes?.filter(n => n.pinned).map(n => n.id) || []);
      currentPinned.add(nodeId);
      const target = (store.state.graph?.nodes || []).find(n => n.id === nodeId);
      if (target) {
        target.position = { x: pos.x, y: pos.y };
        target.pinned = true;
      }
      // Flush immediately so reload right after drag always restores the new coordinate
      saveArchView({
        project: store.state.projectId,
        workdir: store.state.workdir,
        positions: { [nodeId]: pos },
        pinned: [...currentPinned],
      }).catch(() => {});
    },
    saveViewport(vp) {
      scheduleViewSave({ viewport: vp });
    },
    startConnect(nodeId) {
      store.update({ connectFromId: nodeId, banner: '连线模式：点击画布上的目标节点完成架构连线（按 Esc 取消）' });
    },
    async finishConnect(source, target) {
      store.update({ connectFromId: null, banner: '' });
      try {
        await editArch({
          ...versionEnvelope('connect'),
          action: 'connect',
          source,
          target,
          kind: 'planned',
        });
        await reloadGraph(true);
      } catch (err) {
        await handleWriteError(err);
      }
    },
    async disconnectEdge(edgeId) {
      try {
        await editArch({ ...versionEnvelope('disconnect'), action: 'disconnect', edge_id: edgeId });
        await reloadGraph(true);
      } catch (err) {
        await handleWriteError(err);
      }
    },
    async reconnectEdge(edgeId, candidateId, side) {
      const patch = side === 'source' ? { source: candidateId } : { target: candidateId };
      try {
        await editArch({
          ...versionEnvelope('reconnect'),
          action: 'reconnect_edge',
          edge_id: edgeId,
          ...patch,
        });
        store.update({ banner: '已重连声明边' });
        await reloadGraph(true);
      } catch (err) {
        await handleWriteError(err);
      }
    },
    async groupSelected() {
      const ids = [...store.state.selectedIds];
      if (ids.length < 2) return;
      const title = await promptText('输入新组合模块名称（原所有子节点 node_id 将保持不变）：', '新模块组');
      if (!title || !title.trim()) return;
      try {
        await editArch({
          ...versionEnvelope('group'),
          action: 'group',
          node_ids: ids,
          title: title.trim(),
          parent_id: store.state.parentId,
        });
        await reloadGraph(false);
      } catch (err) {
        await handleWriteError(err);
      }
    },
    async splitNode(nodeId) {
      try {
        const detail = await fetchNodeDetail({
          project: store.state.projectId,
          workdir: store.state.workdir,
          id: nodeId,
        });
        const children = detail.children || [];
        if (children.length < 2) {
          await alertText('该模块至少需要 2 个子节点才能执行子集拆分。');
          return;
        }
        if (typeof window.showModal === 'function' && typeof window.hideModal === 'function') {
          const rows = children.map((ch, idx) =>
            `<label style="display:flex;align-items:center;gap:8px;padding:4px 0"><input type="checkbox" data-split-child="${esc(ch.id)}"${idx === 0 ? ' checked' : ''}><span>${esc(ch.title)} <small style="opacity:.65">(${esc(ch.kind)})</small></span></label>`
          ).join('');
          window.showModal(
            `<h3>子集拆分 · ${esc(detail.node.title)}</h3>`
            + `<p class="hint">勾选要拆出到新模块的子节点（原有 node_id 与文件写入归属将同步迁移）。</p>`
            + `<label>新模块名称<input id="archSplitTitle" maxlength="80" value="${esc(detail.node.title)} · 拆出"></label>`
            + `<div style="max-height:220px;overflow:auto;margin:8px 0">${rows}</div>`
            + `<div class="btns"><button type="button" id="archSplitCancel">取消</button><button type="button" id="archSplitOk" class="pri">确认拆分</button></div>`
          );
          document.getElementById('archSplitCancel').onclick = () => window.hideModal();
          document.getElementById('archSplitOk').onclick = async () => {
            const moveIds = [...document.querySelectorAll('[data-split-child]:checked')].map(el => el.dataset.splitChild);
            const newTitle = (document.getElementById('archSplitTitle')?.value || '').trim();
            if (!moveIds.length || moveIds.length === children.length) {
              await alertText('请选择部分子节点（不能全选或为空）。');
              return;
            }
            window.hideModal();
            try {
              await editArch({
                ...versionEnvelope('split'),
                action: 'split',
                id: nodeId,
                move_ids: moveIds,
                new_title: newTitle || `${detail.node.title} · 拆出`,
              });
              await reloadGraph(false);
            } catch (err) {
              await handleWriteError(err);
            }
          };
          return;
        }
        const raw = await promptText(`输入要拆出的子节点名称或索引（共 ${children.length} 项，默认第 1 项）：`, children[0].title);
        if (!raw) return;
        const picked = children.find(c => c.title === raw.trim() || c.id === raw.trim()) || children[0];
        await editArch({
          ...versionEnvelope('split'),
          action: 'split',
          id: nodeId,
          move_ids: [picked.id],
          new_title: `${detail.node.title} · 拆出`,
        });
        await reloadGraph(false);
      } catch (err) {
        await handleWriteError(err);
      }
    },
    async ungroupNode(nodeId) {
      try {
        const detail = await fetchNodeDetail({
          project: store.state.projectId,
          workdir: store.state.workdir,
          id: nodeId,
        });
        const affected = (detail.direct_declared_edges || []).length;
        const msg = affected > 0
          ? `确认拆散容器「${detail.node.title}」？\n\n该容器当前有 ${affected} 条直接声明连线：存在唯一代理端口映射的将自动恢复到内部子节点，其余将保留为「待重连声明边」（不会静默丢失，且可 Ctrl+Z 完整撤销）。`
          : `确认拆散容器「${detail.node.title}」？所有子节点将保留原 node_id 并提升到上一层。`;
        if (!await confirmText(msg, '确认拆散容器')) return;
        const res = await editArch({
          ...versionEnvelope('ungroup'),
          action: 'ungroup',
          id: nodeId,
        });
        const peCount = (res.pending_edges || []).length;
        const rwCount = (res.rewired_edges || []).length;
        if (peCount || rwCount) {
          store.update({ banner: `已拆散「${detail.node.title}」：自动恢复 ${rwCount} 条连线，保留 ${peCount} 条待重连声明边。` });
        }
        await reloadGraph(false);
      } catch (err) {
        await handleWriteError(err);
      }
    },
    async renameNode(nodeId) {
      const cur = store.state.detail?.node?.title || '';
      const title = await promptText('输入新节点名称：', cur);
      if (!title || !title.trim()) return;
      try {
        await editArch({
          ...versionEnvelope('rename'),
          action: 'update_node',
          id: nodeId,
          title: title.trim(),
        });
        await reloadGraph(true);
        await actions.selectNode(nodeId, false);
      } catch (err) {
        await handleWriteError(err);
      }
    },
    async deleteNode(nodeId) {
      try {
        await editArch({
          ...versionEnvelope('delete'),
          action: 'delete_node',
          id: nodeId,
        });
        await reloadGraph(false);
      } catch (err) {
        await handleWriteError(err);
      }
    },
  };

  const canvas = createArchCanvas({
    stageWrap: els.stageWrap,
    stage: els.stage,
    svgEl: els.svg,
    nodesLayer: els.nodesLayer,
    hubBar: els.hubBar,
    actions,
  });
  const inspector = createArchInspector(els.inspector, actions);
  const mobileView = createArchMobileView(els.mobileList, actions);

  store.subscribe(state => {
    const graph = state.graph;
    const proj = state.projects.find(p => p.project_id === state.projectId);
    els.title.textContent = (proj?.name || graph?.project?.name || '工程空间') + ' · 工程空间';

    const workspaces = proj?.workspaces || [];
    if (workspaces.length) {
      els.wsSelect.hidden = false;
      els.wsSelect.innerHTML = workspaces.map(w =>
        `<option value="${esc(w.path)}"${w.path === state.workdir ? ' selected' : ''}>${esc((w.branch ? w.branch + ' · ' : '') + w.path)}</option>`
      ).join('');
    } else {
      els.wsSelect.hidden = true;
    }

    section.querySelectorAll('[data-arch-mode]').forEach(btn => {
      btn.classList.toggle('is-on', btn.dataset.archMode === state.mode);
    });

    const canEdit = graph?.permissions?.can_edit !== false;
    const canCommit = graph?.permissions?.can_commit === true;
    els.newNode.disabled = !canEdit;
    els.groupBtn.disabled = !canEdit || state.selectedIds.size < 2;
    els.undoBtn.disabled = !canEdit || !(graph?.undo_depth > 0);
    els.redoBtn.disabled = !canEdit || !(graph?.redo_depth > 0);
    els.rescanBtn.disabled = !canEdit || state.loading;
    els.commitBtn.disabled = !canCommit;

    if (state.banner) {
      els.banner.hidden = false;
      els.bannerText.textContent = state.banner;
    } else if (state.mode !== 'arch') {
      els.banner.hidden = false;
      els.bannerText.textContent = state.mode === 'build'
        ? '施工模式：当前共享同一拓扑坐标（Phase A2 将在此叠加实时 Agent 驻扎、文件锁租约与施工追踪）。'
        : '运行模式：当前共享同一拓扑坐标（Phase A2/C 将在此叠加真实中断链路、文件护栏追踪与原生图运行时）。';
    } else {
      els.banner.hidden = true;
    }

    const crumbs = [{ id: '', title: '顶层架构' }, ...(graph?.breadcrumbs || [])];
    els.breadcrumbs.innerHTML = crumbs.map((c, idx) =>
      (idx > 0 ? '<span style="opacity:.45">/</span>' : '')
      + `<button type="button" class="arch-crumb${idx === crumbs.length - 1 ? ' is-current' : ''}" data-crumb-id="${esc(c.id)}">${esc(c.title)}</button>`
    ).join('');

    const roleSet = new Set(state.visibleRoles);
    const counts = graph?.summary?.role_counts || {};
    els.roles.innerHTML = ROLE_OPTIONS.map(([key, label]) =>
      `<button type="button" class="arch-role-chip${roleSet.has(key) ? ' is-on' : ''}" data-role-key="${key}">${label}${counts[key] ? ` (${counts[key]})` : ''}</button>`
    ).join('');

    canvas.render(state);
    inspector.render(state);
    mobileView.render(state);

    document.querySelectorAll('.project-arch-btn').forEach(btn => {
      btn.classList.toggle('is-active', state.open && btn.dataset.projectArch === state.projectId);
    });
  });

  // Toolbar bindings
  section.querySelector('#archBackChat').onclick = closeSpace;
  els.bannerClose.onclick = () => store.update({ banner: '', reverseFocusId: null, reverseData: null, connectFromId: null });
  els.wsSelect.onchange = async () => {
    store.update({ workdir: els.wsSelect.value, parentId: null });
    await reloadGraph(false);
  };
  section.querySelectorAll('[data-arch-mode]').forEach(btn => {
    btn.onclick = () => {
      const mode = btn.dataset.archMode;
      store.update({ mode });
      scheduleViewSave({ mode });
    };
  });
  let searchTimer = 0;
  els.search.oninput = () => {
    clearTimeout(searchTimer);
    searchTimer = setTimeout(() => {
      store.update({ query: els.search.value.trim() });
      reloadGraph(false);
    }, 180);
  };
  els.breadcrumbs.onclick = e => {
    const btn = e.target.closest('[data-crumb-id]');
    if (btn) actions.drillInto(btn.dataset.crumbId || null);
  };
  els.roles.onclick = e => {
    const btn = e.target.closest('[data-role-key]');
    if (!btn) return;
    const key = btn.dataset.roleKey;
    const next = new Set(store.state.visibleRoles);
    if (next.has(key) && next.size > 1) next.delete(key);
    else next.add(key);
    const arr = [...next];
    store.update({ visibleRoles: arr });
    scheduleViewSave({ visible_roles: arr });
    reloadGraph(false);
  };
  els.newNode.onclick = async () => {
    const title = await promptText('输入新模块或子系统名称（支持空白工程先画布后代码）：', '');
    if (!title || !title.trim()) return;
    try {
      const res = await editArch({
        ...versionEnvelope('create'),
        action: 'create_node',
        title: title.trim(),
        kind: store.state.parentId ? 'module' : 'domain',
        parent_id: store.state.parentId,
        structure_state: 'planned',
        impl_state: 'missing',
      });
      await reloadGraph(false);
      if (res.node?.id) await actions.selectNode(res.node.id, false);
    } catch (err) {
      await handleWriteError(err);
    }
  };
  els.groupBtn.onclick = () => actions.groupSelected();
  els.undoBtn.onclick = runUndo;
  els.redoBtn.onclick = runRedo;
  els.rescanBtn.onclick = async () => {
    store.update({ loading: true, banner: '正在离线扫描工作区…' });
    try {
      const res = await triggerScan({
        project: store.state.projectId,
        workdir: store.state.workdir,
        force: false,
      });
      store.update({ banner: `扫描完成：${res.summary?.total_files ?? 0} 个文件，耗时 ${res.summary?.scan_ms ?? 0}ms` });
      await reloadGraph(false);
    } catch (err) {
      store.update({ loading: false, banner: err.message });
    }
  };
  els.commitBtn.onclick = async () => {
    try {
      const res = await commitArch(versionEnvelope('commit'));
      store.update({ banner: `已提交落盘到 ${res.arch_file}（${res.module_count} 个模块，${res.edge_count} 条声明连线，保留 ${res.rules_count ?? 0} 条规则）` });
      await reloadGraph(true);
    } catch (err) {
      await handleWriteError(err);
    }
  };

  section.querySelector('#archZoomIn').onclick = () => {
    const scale = Math.min(2.2, Number((store.state.viewport.scale * 1.15).toFixed(2)));
    const viewport = { ...store.state.viewport, scale };
    store.update({ viewport });
    scheduleViewSave({ viewport });
  };
  section.querySelector('#archZoomOut').onclick = () => {
    const scale = Math.max(0.35, Number((store.state.viewport.scale * 0.87).toFixed(2)));
    const viewport = { ...store.state.viewport, scale };
    store.update({ viewport });
    scheduleViewSave({ viewport });
  };
  section.querySelector('#archZoomReset').onclick = () => {
    const viewport = { x: 0, y: 0, scale: 1.0 };
    store.update({ viewport });
    scheduleViewSave({ viewport });
  };

  document.addEventListener('keydown', e => {
    if (!store.state.open) return;
    const tag = (e.target?.tagName || '').toLowerCase();
    if (tag === 'input' || tag === 'textarea' || tag === 'select') return;
    if (e.key === 'Escape' && store.state.connectFromId) {
      store.update({ connectFromId: null, banner: '' });
      return;
    }
    if ((e.ctrlKey || e.metaKey) && !e.altKey) {
      const k = e.key.toLowerCase();
      if (k === 'z' && !e.shiftKey) {
        e.preventDefault();
        runUndo();
      } else if (k === 'y' || (k === 'z' && e.shiftKey)) {
        e.preventDefault();
        runRedo();
      }
    }
  });

  const roomList = document.getElementById('roomList');
  if (roomList) {
    roomList.addEventListener('click', e => {
      const archBtn = e.target.closest('[data-project-arch]');
      if (archBtn) {
        e.preventDefault();
        e.stopPropagation();
        openProjectSpace(archBtn.dataset.projectArch);
        return;
      }
      const roomLink = e.target.closest('a[data-id]');
      if (roomLink && store.state.open) {
        closeSpace();
      }
    });
  }

  window.anyArchSpace = { open: openProjectSpace, close: closeSpace, store, undo: runUndo, redo: runRedo };
}

if (typeof document !== 'undefined') {
  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', initArchSpace, { once: true });
  } else {
    initArchSpace();
  }
}

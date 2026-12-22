// Interactive HTML-node + SVG-edge canvas with stable DOM node identity (Map<node_id, HTMLElement>).
import { renderEdgesSvg } from './edges.js';

const KIND_LABELS = {
  domain: '域',
  module: '模块',
  file: '文件',
  group: '组合',
  external: '外部',
};

const IMPL_LABELS = {
  missing: '未实现',
  scaffold: '骨架',
  developing: '开发中',
  implemented: '已实现',
};

const STRUCT_LABELS = {
  planned: '规划中',
  declared: '已声明',
  deprecated: '已废弃',
};

function esc(value) {
  return String(value ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
}

export function createArchCanvas({ stageWrap, stage, svgEl, nodesLayer, hubBar, actions }) {
  // Stable DOM element identity keyed by node_id so selection/inspector updates NEVER detach live cards.
  const nodeEls = new Map();
  let emptyEl = null;
  let marqueeEl = null;

  let dragState = null;
  let panState = null;
  let marqueeState = null;
  let currentNodes = [];
  let currentGraph = null;
  let currentState = null;

  function applyTransform(vp) {
    stage.style.transform = `translate(${vp.x}px, ${vp.y}px) scale(${vp.scale})`;
  }

  function createNodeCard(node) {
    const card = document.createElement('article');
    card.className = 'arch-node';
    card.dataset.nodeId = node.id;

    const head = document.createElement('div');
    head.className = 'arch-node-head';
    const kindSpan = document.createElement('span');
    kindSpan.className = 'arch-node-kind';
    const titleSpan = document.createElement('span');
    titleSpan.className = 'arch-node-title';
    head.append(kindSpan, titleSpan);

    const summaryDiv = document.createElement('div');
    summaryDiv.className = 'arch-node-summary';

    const statesDiv = document.createElement('div');
    statesDiv.className = 'arch-node-states';

    const foot = document.createElement('div');
    foot.className = 'arch-node-foot';
    const footStats = document.createElement('span');
    footStats.className = 'arch-node-stats';
    const footActions = document.createElement('span');
    footActions.className = 'arch-node-foot-actions';

    const drillBtn = document.createElement('button');
    drillBtn.type = 'button';
    drillBtn.className = 'arch-node-mini-btn';
    drillBtn.textContent = '下钻';

    const revBtn = document.createElement('button');
    revBtn.type = 'button';
    revBtn.className = 'arch-node-mini-btn';
    revBtn.textContent = '透视';

    footActions.append(drillBtn, document.createTextNode(' '), revBtn);
    foot.append(footStats, footActions);
    card.append(head, summaryDiv, statesDiv, foot);

    card._refs = { kindSpan, titleSpan, summaryDiv, statesDiv, footStats, drillBtn, revBtn };
    return card;
  }

  function patchNodeCard(card, node, { selected, reverseId, reverseVisiblePeers, isDraggingThis }) {
    const refs = card._refs;
    const pos = node.position || { x: 48, y: 48 };
    if (!isDraggingThis) {
      const leftPx = `${pos.x}px`;
      const topPx = `${pos.y}px`;
      if (card.style.left !== leftPx) card.style.left = leftPx;
      if (card.style.top !== topPx) card.style.top = topPx;
    }

    card.classList.toggle('is-selected', selected);
    card.classList.toggle('is-planned', node.structure_state === 'planned');
    card.classList.toggle('is-hub', Boolean(node.is_shared_hub));
    card.classList.toggle('is-reverse-focus', Boolean(reverseId && node.id === reverseId));
    card.classList.toggle('is-dimmed', Boolean(reverseId && node.id !== reverseId && !reverseVisiblePeers.has(node.id)));

    const kindText = KIND_LABELS[node.kind] || node.kind;
    if (refs.kindSpan.textContent !== kindText) refs.kindSpan.textContent = kindText;
    if (refs.titleSpan.textContent !== node.title) {
      refs.titleSpan.textContent = node.title;
      refs.titleSpan.title = node.title;
    }

    const sumText = node.summary || (node.paths?.[0] || '未绑定文件');
    if (refs.summaryDiv.textContent !== sumText) {
      refs.summaryDiv.textContent = sumText;
      refs.summaryDiv.title = node.summary || sumText;
    }

    const stateSig = `${node.structure_state}|${node.impl_state}|${node.is_shared_hub ? 1 : 0}|${node.execution_mode || ''}`;
    if (card._stateSig !== stateSig) {
      card._stateSig = stateSig;
      refs.statesDiv.innerHTML =
        `<span class="arch-pill st-${esc(node.structure_state)}">${esc(STRUCT_LABELS[node.structure_state] || node.structure_state)}</span>`
        + `<span class="arch-pill st-${esc(node.impl_state)}">${esc(IMPL_LABELS[node.impl_state] || node.impl_state)}</span>`
        + (node.is_shared_hub ? '<span class="arch-pill st-hub">公共 Hub</span>' : '')
        + (node.execution_mode && node.execution_mode !== 'legacy' ? `<span class="arch-pill">${esc(node.execution_mode)}</span>` : '');
    }

    const subCount = node.child_count ? `${node.child_count} 项` : (node.metrics?.lines ? `${node.metrics.lines} 行` : '空白槽位');
    const degText = `入 ${node.visible_in_degree || 0} · 出 ${node.visible_out_degree || 0}`;
    const statsText = `${subCount} · ${degText}`;
    if (refs.footStats.textContent !== statsText) refs.footStats.textContent = statsText;

    refs.drillBtn.hidden = !node.can_drill;
    refs.drillBtn.dataset.nodeDrill = node.id;
    refs.revBtn.dataset.nodeReverse = node.id;
  }

  function render(state) {
    currentState = state;
    const graph = state.graph;
    currentGraph = graph;

    if (!graph) {
      for (const el of nodeEls.values()) el.remove();
      nodeEls.clear();
      if (emptyEl) { emptyEl.remove(); emptyEl = null; }
      svgEl.innerHTML = '';
      hubBar.innerHTML = '';
      return;
    }

    currentNodes = graph.nodes || [];
    applyTransform(state.viewport);

    const reverseId = state.reverseFocusId;
    const reverseVisiblePeers = new Set();
    if (reverseId) {
      reverseVisiblePeers.add(reverseId);
      for (const e of graph.edges || []) {
        if (e.source === reverseId) reverseVisiblePeers.add(e.target);
        if (e.target === reverseId) reverseVisiblePeers.add(e.source);
      }
    }

    const liveIds = new Set(currentNodes.map(n => n.id));
    for (const [id, el] of nodeEls.entries()) {
      if (!liveIds.has(id)) {
        el.remove();
        nodeEls.delete(id);
      }
    }

    if (!currentNodes.length) {
      if (!emptyEl) {
        emptyEl = document.createElement('div');
        emptyEl.className = 'arch-empty-hint';
        emptyEl.textContent = '当前层级暂无节点。点击上方「+ 新建模块」从空白画布开始构想，或切换文件角色筛选。';
        nodesLayer.appendChild(emptyEl);
      }
    } else {
      if (emptyEl) { emptyEl.remove(); emptyEl = null; }
      for (const node of currentNodes) {
        let card = nodeEls.get(node.id);
        if (!card) {
          card = createNodeCard(node);
          nodeEls.set(node.id, card);
          nodesLayer.appendChild(card);
        }
        patchNodeCard(card, node, {
          selected: state.selectedIds.has(node.id),
          reverseId,
          reverseVisiblePeers,
          isDraggingThis: Boolean(dragState && dragState.id === node.id && dragState.moved),
        });
      }
    }

    renderEdgesSvg(svgEl, {
      nodes: currentNodes,
      edges: graph.edges || [],
      expandedHubs: state.expandedHubs,
      reverseFocusId: state.reverseFocusId,
      reverseData: state.reverseData,
    });

    const hubs = graph.shared_hubs || [];
    const hubHtml = hubs.map(h => {
      const on = state.expandedHubs.has(h.id);
      return `<button type="button" class="arch-hub-chip${on ? ' is-on' : ''}" data-hub-toggle="${esc(h.id)}" title="展开/收起公共能力连线（不删真实依赖）">公共能力：${esc(h.title)} (${h.in_degree})</button>`;
    }).join('');
    if (hubBar.innerHTML !== hubHtml) hubBar.innerHTML = hubHtml;
  }

  function finishDrag(commit) {
    if (!dragState) return;
    const finished = dragState;
    dragState = null;
    if (finished.captured && finished.card.isConnected) {
      try {
        if (finished.card.hasPointerCapture?.(finished.pointerId)) {
          finished.card.releasePointerCapture(finished.pointerId);
        }
      } catch (_e) {}
    }
    if (commit && finished.moved) {
      actions.saveNodePosition(finished.id, finished.node.position);
    }
  }

  function finishMarquee(commit) {
    if (!marqueeState) return;
    const m = marqueeState;
    marqueeState = null;
    if (marqueeEl) {
      marqueeEl.remove();
      marqueeEl = null;
    }
    if (!commit || !currentNodes.length) return;
    const left = Math.min(m.startX, m.curX);
    const right = Math.max(m.startX, m.curX);
    const top = Math.min(m.startY, m.curY);
    const bottom = Math.max(m.startY, m.curY);
    if (right - left < 6 && bottom - top < 6) return;

    const picked = [];
    for (const node of currentNodes) {
      const el = nodeEls.get(node.id);
      if (!el) continue;
      const r = el.getBoundingClientRect();
      if (r.right >= left && r.left <= right && r.bottom >= top && r.top <= bottom) {
        picked.push(node.id);
      }
    }
    if (picked.length && typeof actions.setSelection === 'function') {
      actions.setSelection(picked);
    }
  }

  // Node pointerdown: keep DOM identity stable, defer pointer capture until actual drag movement (>4px)
  nodesLayer.addEventListener('pointerdown', e => {
    const btn = e.target.closest('button');
    if (btn) return;
    const card = e.target.closest('.arch-node');
    if (!card || e.button !== 0) return;
    e.stopPropagation();

    const id = card.dataset.nodeId;
    const node = currentNodes.find(n => n.id === id);
    if (!node) return;

    if (currentState?.connectFromId && currentState.connectFromId !== id) {
      actions.finishConnect(currentState.connectFromId, id);
      return;
    }

    actions.selectNode(id, e.shiftKey || e.ctrlKey || e.metaKey);

    const scale = currentState?.viewport?.scale || 1;
    dragState = {
      id,
      card,
      node,
      pointerId: e.pointerId,
      startX: e.clientX,
      startY: e.clientY,
      origX: node.position?.x || 0,
      origY: node.position?.y || 0,
      scale,
      moved: false,
      captured: false,
    };
  });

  window.addEventListener('pointermove', e => {
    if (dragState && e.pointerId === dragState.pointerId) {
      const dx = (e.clientX - dragState.startX) / dragState.scale;
      const dy = (e.clientY - dragState.startY) / dragState.scale;
      if (!dragState.moved && Math.hypot(dx, dy) > 4) {
        dragState.moved = true;
        if (dragState.card.isConnected && !dragState.captured) {
          try {
            dragState.card.setPointerCapture?.(dragState.pointerId);
            dragState.captured = true;
          } catch (_err) {
            dragState.captured = false;
          }
        }
      }
      if (!dragState.moved) return;
      const nx = Math.round(dragState.origX + dx);
      const ny = Math.round(dragState.origY + dy);
      dragState.node.position = { x: nx, y: ny };
      dragState.card.style.left = `${nx}px`;
      dragState.card.style.top = `${ny}px`;
      if (currentGraph && currentState) {
        renderEdgesSvg(svgEl, {
          nodes: currentNodes,
          edges: currentGraph.edges || [],
          expandedHubs: currentState.expandedHubs,
          reverseFocusId: currentState.reverseFocusId,
          reverseData: currentState.reverseData,
        });
      }
      return;
    }

    if (marqueeState && e.pointerId === marqueeState.pointerId) {
      marqueeState.curX = e.clientX;
      marqueeState.curY = e.clientY;
      if (marqueeEl) {
        const rect = stageWrap.getBoundingClientRect();
        const x1 = Math.min(marqueeState.startX, marqueeState.curX) - rect.left;
        const y1 = Math.min(marqueeState.startY, marqueeState.curY) - rect.top;
        const w = Math.abs(marqueeState.curX - marqueeState.startX);
        const h = Math.abs(marqueeState.curY - marqueeState.startY);
        marqueeEl.style.left = `${x1}px`;
        marqueeEl.style.top = `${y1}px`;
        marqueeEl.style.width = `${w}px`;
        marqueeEl.style.height = `${h}px`;
      }
      return;
    }

    if (panState && currentState) {
      const next = {
        ...currentState.viewport,
        x: Math.round(panState.origX + (e.clientX - panState.startX)),
        y: Math.round(panState.origY + (e.clientY - panState.startY)),
      };
      currentState.viewport = next;
      applyTransform(next);
    }
  });

  window.addEventListener('pointerup', e => {
    if (dragState && e.pointerId === dragState.pointerId) {
      finishDrag(true);
      return;
    }
    if (marqueeState && e.pointerId === marqueeState.pointerId) {
      finishMarquee(true);
      return;
    }
    if (panState && currentState) {
      panState = null;
      stageWrap.classList.remove('is-panning');
      actions.saveViewport(currentState.viewport);
    }
  });

  window.addEventListener('pointercancel', () => {
    finishDrag(false);
    finishMarquee(false);
    if (panState) {
      panState = null;
      stageWrap.classList.remove('is-panning');
    }
  });

  nodesLayer.addEventListener('lostpointercapture', () => {
    finishDrag(true);
  });

  nodesLayer.addEventListener('click', e => {
    const drillBtn = e.target.closest('[data-node-drill]');
    if (drillBtn) {
      e.stopPropagation();
      actions.drillInto(drillBtn.dataset.nodeDrill);
      return;
    }
    const revBtn = e.target.closest('[data-node-reverse]');
    if (revBtn) {
      e.stopPropagation();
      actions.toggleReverse(revBtn.dataset.nodeReverse);
    }
  });

  nodesLayer.addEventListener('dblclick', e => {
    if (e.target.closest('button')) return;
    const card = e.target.closest('.arch-node');
    if (!card) return;
    const node = currentNodes.find(n => n.id === card.dataset.nodeId);
    if (node && node.can_drill) {
      finishDrag(false);
      actions.drillInto(node.id);
    }
  });

  hubBar.addEventListener('click', e => {
    const btn = e.target.closest('[data-hub-toggle]');
    if (btn) actions.toggleHub(btn.dataset.hubToggle);
  });

  // Canvas panning or Shift+drag marquee box-selection
  stageWrap.addEventListener('pointerdown', e => {
    if (e.target.closest('.arch-node, .arch-hub-bar, .arch-zoom-bar') || e.button !== 0) return;
    if (e.shiftKey) {
      marqueeState = { pointerId: e.pointerId, startX: e.clientX, startY: e.clientY, curX: e.clientX, curY: e.clientY };
      marqueeEl = document.createElement('div');
      marqueeEl.className = 'arch-marquee';
      stageWrap.appendChild(marqueeEl);
      return;
    }
    panState = {
      startX: e.clientX,
      startY: e.clientY,
      origX: currentState?.viewport?.x || 0,
      origY: currentState?.viewport?.y || 0,
    };
    stageWrap.classList.add('is-panning');
  });

  stageWrap.addEventListener('wheel', e => {
    if (!currentState) return;
    e.preventDefault();
    const factor = e.deltaY < 0 ? 1.08 : 0.92;
    const scale = Math.max(0.35, Math.min(2.2, Number((currentState.viewport.scale * factor).toFixed(2))));
    const next = { ...currentState.viewport, scale };
    currentState.viewport = next;
    applyTransform(next);
    actions.saveViewport(next);
  }, { passive: false });

  return { render };
}

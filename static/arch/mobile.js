// Mobile card-list fallback view for narrow screens (aligned with desktop operations).

function esc(value) {
  return String(value ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
}

export function createArchMobileView(container, actions) {
  function render(state) {
    if (!container) return;
    const graph = state.graph;
    if (!graph) {
      container.innerHTML = '';
      return;
    }
    const canEdit = graph.permissions?.can_edit !== false;
    const nodes = graph.nodes || [];
    if (!nodes.length) {
      container.innerHTML = '<div class="arch-mobile-card"><p style="margin:0;font-size:13px">当前层级暂无节点。点击上方「+ 新建模块」开始构想。</p></div>';
      return;
    }
    container.innerHTML = nodes.map(n =>
      `<article class="arch-mobile-card">`
      + `<div class="arch-node-head"><span class="arch-node-kind">${esc(n.kind)}</span><strong class="arch-node-title">${esc(n.title)}</strong></div>`
      + `<div class="arch-node-summary">${esc(n.summary || n.paths?.[0] || '')}</div>`
      + `<div class="arch-node-states">`
      + `<span class="arch-pill st-${esc(n.structure_state)}">${esc(n.structure_state)}</span>`
      + `<span class="arch-pill st-${esc(n.impl_state)}">${esc(n.impl_state)}</span>`
      + (n.is_shared_hub ? '<span class="arch-pill st-hub">公共 Hub</span>' : '')
      + `</div>`
      + `<div class="arch-node-foot"><span>入 ${n.visible_in_degree || 0} · 出 ${n.visible_out_degree || 0}</span><span style="display:flex;gap:4px;flex-wrap:wrap">`
      + (n.can_drill ? `<button type="button" class="arch-node-mini-btn" data-m-drill="${esc(n.id)}">下钻 (${n.child_count || 0})</button>` : '')
      + `<button type="button" class="arch-node-mini-btn" data-m-rev="${esc(n.id)}">透视</button>`
      + (canEdit && (n.child_count || 0) >= 2 ? `<button type="button" class="arch-node-mini-btn" data-m-split="${esc(n.id)}">拆分</button>` : '')
      + (canEdit && (n.child_count || 0) >= 1 ? `<button type="button" class="arch-node-mini-btn" data-m-ungroup="${esc(n.id)}">拆散</button>` : '')
      + `</span></div>`
      + `</article>`
    ).join('');
  }

  container.addEventListener('click', e => {
    const drill = e.target.closest('[data-m-drill]');
    if (drill) return actions.drillInto(drill.dataset.mDrill);
    const rev = e.target.closest('[data-m-rev]');
    if (rev) return actions.toggleReverse(rev.dataset.mRev);
    const split = e.target.closest('[data-m-split]');
    if (split) return actions.splitNode(split.dataset.mSplit);
    const ungrp = e.target.closest('[data-m-ungroup]');
    if (ungrp) return actions.ungroupNode(ungrp.dataset.mUngroup);
  });

  return { render };
}

// Right-side inspector panel for node four-dimensional state, proxy ports, pending edges, symbols, and edits.

function esc(value) {
  return String(value ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
}

export function createArchInspector(container, actions) {
  function renderPendingEdges(pendingEdges, canEdit) {
    if (!pendingEdges || !pendingEdges.length) return '';
    const rows = pendingEdges.slice(0, 12).map(pe => {
      const candidates = (pe.candidate_node_ids || []).slice(0, 4).map(cid =>
        `<button type="button" class="arch-node-mini-btn" data-ins-reconnect="${esc(pe.id)}" data-ins-cand="${esc(cid)}" data-ins-side="${esc(pe.side || 'target')}">接到 ${esc(cid.slice(0, 14))}</button>`
      ).join(' ');
      return `<li style="flex-direction:column;align-items:stretch;gap:4px">`
        + `<div><strong>待重连</strong> · 原容器「${esc(pe.original_container_title || pe.original_container_id)}」(${esc(pe.kind)})</div>`
        + (canEdit ? `<div style="display:flex;flex-wrap:wrap;gap:4px">${candidates}<button type="button" class="arch-node-mini-btn" data-ins-drop-pe="${esc(pe.id)}">移除</button></div>` : '')
        + `</li>`;
    }).join('');
    return `<div class="arch-ins-section"><h4>待重连声明边 (${pendingEdges.length})</h4><ul class="arch-ins-list">${rows}</ul></div>`;
  }

  function render(state) {
    if (!container) return;
    const graph = state.graph;
    if (!graph) {
      container.innerHTML = '<p style="font-size:12.5px;color:var(--muted,#64748b)">选择一个项目以打开工程空间。</p>';
      return;
    }
    const canEdit = graph.permissions?.can_edit !== false;
    const pendingEdges = graph.pending_edges || [];

    const selected = [...state.selectedIds];
    if (selected.length > 1) {
      container.innerHTML =
        `<h3>已框选 ${selected.length} 个节点</h3>`
        + `<p style="font-size:12px;color:var(--muted,#64748b)">可将选中节点组合为一个模块容器，原有所有子节点的 <code>node_id</code> 将严格保持不变，并自动生成跨边界代理端口。</p>`
        + `<div class="arch-ins-actions">`
        + `<button type="button" class="arch-btn is-primary" data-ins-group="1">组合为模块</button>`
        + `<button type="button" class="arch-btn" data-ins-clear-sel="1">取消选择</button>`
        + `</div>`
        + renderPendingEdges(pendingEdges, canEdit);
      return;
    }

    const detail = state.detail;
    if (!detail || !detail.node) {
      const sum = graph.summary || {};
      const roles = sum.role_counts || {};
      const roleLines = Object.entries(roles).map(([k, v]) => `<li><span>${esc(k)}</span><strong>${v}</strong></li>`).join('');
      const conflicts = graph.conflicts || [];
      const conflictHtml = conflicts.length
        ? `<div class="arch-ins-section"><h4>三方合并冲突 (${conflicts.length})</h4><ul class="arch-ins-list">${conflicts.map(c => `<li><span>${esc(c.message || c.title)}</span></li>`).join('')}</ul></div>`
        : '';
      container.innerHTML =
        `<h3>工程概览</h3>`
        + `<div class="arch-ins-grid">`
        + `<div class="arch-ins-kv"><span>规模分级</span><strong>${esc(graph.scale_tier)}</strong></div>`
        + `<div class="arch-ins-kv"><span>文件总数</span><strong>${sum.total_files ?? 0}</strong></div>`
        + `<div class="arch-ins-kv"><span>未跟踪在研</span><strong>${sum.untracked_files ?? 0}</strong></div>`
        + `<div class="arch-ins-kv"><span>公共 Hub</span><strong>${sum.shared_hub_count ?? 0}</strong></div>`
        + `<div class="arch-ins-kv"><span>Epoch / 版本</span><strong>E${graph.workspace_epoch} · R${graph.revision}</strong></div>`
        + `<div class="arch-ins-kv"><span>Layer 1 声明</span><strong>${sum.has_layer1 ? '已落盘' : '仅草案'}</strong></div>`
        + `</div>`
        + renderPendingEdges(pendingEdges, canEdit)
        + conflictHtml
        + `<div class="arch-ins-section"><h4>文件角色分布</h4><ul class="arch-ins-list">${roleLines || '<li>暂无文件</li>'}</ul></div>`
        + `<div class="arch-ins-section"><h4>快捷提示</h4><p style="margin:0;font-size:12px;color:var(--muted,#64748b)">• 双击域/模块卡片即可下钻<br>• Shift + 点击多选后可一键组合<br>• Ctrl+Z 撤销 / Ctrl+Y 重做<br>• 拖拽节点仅保存你的 Layer 4 个人视图，不脏 Git</p></div>`;
      return;
    }

    const node = detail.node;
    const rev = detail.reverse || { incoming: [], outgoing: [], impacted_domains: [] };
    const syms = node.symbols || [];
    const paths = node.paths || [];
    const ports = node.ports || [];
    const childCount = detail.children?.length || 0;

    const incomingHtml = (rev.incoming || []).slice(0, 24).map(r =>
      `<li><button type="button" data-ins-focus="${esc(r.node_id)}" title="${esc(r.paths?.[0] || '')}">${esc(r.title)}</button><span>${esc(r.domain)} · ${r.weight}</span></li>`
    ).join('') || '<li>无外部调用者</li>';

    const outgoingHtml = (rev.outgoing || []).slice(0, 24).map(r =>
      `<li><button type="button" data-ins-focus="${esc(r.node_id)}" title="${esc(r.paths?.[0] || '')}">${esc(r.title)}</button><span>${esc(r.domain)} · ${r.weight}</span></li>`
    ).join('') || '<li>无外部依赖</li>';

    const symHtml = syms.slice(0, 24).map(s =>
      `<li><span>${esc(s.kind)} <strong>${esc(s.name)}</strong></span><span>L${s.line || 0}</span></li>`
    ).join('');

    const pathHtml = paths.slice(0, 12).map(p => `<li><span title="${esc(p)}">${esc(p)}</span></li>`).join('');
    const portHtml = ports.slice(0, 16).map(p =>
      `<li><span>${esc(p.direction)} · <strong>${esc(p.name)}</strong></span><span>${p.proxy_of ? '代理' : esc(p.kind || '')}</span></li>`
    ).join('');

    container.innerHTML =
      `<h3>${esc(node.title)}</h3>`
      + `<div style="font-size:11.5px;color:var(--muted,#64748b)">ID: <code>${esc(node.id)}</code> · 类型: ${esc(node.kind)}</div>`
      + `<div class="arch-ins-grid">`
      + `<div class="arch-ins-kv"><span>结构状态</span><strong>${esc(node.structure_state)}</strong></div>`
      + `<div class="arch-ins-kv"><span>实现状态</span><strong>${esc(node.impl_state)}</strong></div>`
      + `<div class="arch-ins-kv"><span>运行状态</span><strong>${esc(node.runtime_state)}</strong></div>`
      + `<div class="arch-ins-kv"><span>运行方式</span><strong>${esc(node.execution_mode)}</strong></div>`
      + `</div>`
      + `<div class="arch-ins-actions">`
      + ((childCount || ['domain', 'module', 'group'].includes(node.kind)) ? `<button type="button" class="arch-btn" data-ins-drill="${esc(node.id)}">下钻 (${childCount})</button>` : '')
      + `<button type="button" class="arch-btn${state.reverseFocusId === node.id ? ' is-active' : ''}" data-ins-reverse="${esc(node.id)}">反向透视</button>`
      + (canEdit ? `<button type="button" class="arch-btn" data-ins-connect="${esc(node.id)}">发起连线</button>` : '')
      + (canEdit && childCount >= 2 ? `<button type="button" class="arch-btn" data-ins-split="${esc(node.id)}">子集拆分</button>` : '')
      + (canEdit && childCount ? `<button type="button" class="arch-btn" data-ins-ungroup="${esc(node.id)}">拆散容器</button>` : '')
      + (canEdit ? `<button type="button" class="arch-btn" data-ins-rename="${esc(node.id)}">改名</button>` : '')
      + (canEdit ? `<button type="button" class="arch-btn" data-ins-delete="${esc(node.id)}">移除</button>` : '')
      + `</div>`
      + (portHtml ? `<div class="arch-ins-section"><h4>端口与代理接口 (${ports.length})</h4><ul class="arch-ins-list">${portHtml}</ul></div>` : '')
      + renderPendingEdges(pendingEdges, canEdit)
      + `<div class="arch-ins-section"><h4>横向反向透视 · 被谁依赖 (${rev.incoming_count || 0})</h4><ul class="arch-ins-list">${incomingHtml}</ul></div>`
      + `<div class="arch-ins-section"><h4>依赖了谁 (${rev.outgoing_count || 0})</h4><ul class="arch-ins-list">${outgoingHtml}</ul></div>`
      + (pathHtml ? `<div class="arch-ins-section"><h4>写入归属路径 (${paths.length})</h4><ul class="arch-ins-list">${pathHtml}</ul></div>` : '')
      + (symHtml ? `<div class="arch-ins-section"><h4>L3 导出符号 (${syms.length})</h4><ul class="arch-ins-list">${symHtml}</ul></div>` : '');
  }

  container.addEventListener('click', e => {
    const btn = e.target.closest('button');
    if (!btn) return;
    if (btn.dataset.insGroup) actions.groupSelected();
    else if (btn.dataset.insClearSel) actions.clearSelection();
    else if (btn.dataset.insDrill) actions.drillInto(btn.dataset.insDrill);
    else if (btn.dataset.insReverse) actions.toggleReverse(btn.dataset.insReverse);
    else if (btn.dataset.insConnect) actions.startConnect(btn.dataset.insConnect);
    else if (btn.dataset.insSplit) actions.splitNode(btn.dataset.insSplit);
    else if (btn.dataset.insUngroup) actions.ungroupNode(btn.dataset.insUngroup);
    else if (btn.dataset.insRename) actions.renameNode(btn.dataset.insRename);
    else if (btn.dataset.insDelete) actions.deleteNode(btn.dataset.insDelete);
    else if (btn.dataset.insFocus) actions.selectNode(btn.dataset.insFocus, false);
    else if (btn.dataset.insReconnect) actions.reconnectEdge(btn.dataset.insReconnect, btn.dataset.insCand, btn.dataset.insSide);
    else if (btn.dataset.insDropPe) actions.disconnectEdge(btn.dataset.insDropPe);
  });

  return { render };
}

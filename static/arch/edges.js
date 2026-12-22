// SVG edge renderer with source/rule styling and shared-hub collapse/expand.

const NODE_W = 236;
const NODE_H = 108;

export function renderEdgesSvg(svgEl, { nodes, edges, expandedHubs, reverseFocusId, reverseData }) {
  if (!svgEl) return;
  const nodeMap = new Map(nodes.map(n => [n.id, n]));

  let maxX = 1200;
  let maxY = 800;
  for (const n of nodes) {
    const pos = n.position || { x: 48, y: 48 };
    maxX = Math.max(maxX, pos.x + NODE_W + 240);
    maxY = Math.max(maxY, pos.y + NODE_H + 240);
  }
  svgEl.setAttribute('width', String(maxX));
  svgEl.setAttribute('height', String(maxY));
  svgEl.setAttribute('viewBox', `0 0 ${maxX} ${maxY}`);

  const reversePeers = new Set();
  if (reverseFocusId && reverseData) {
    reversePeers.add(reverseFocusId);
    (reverseData.incoming || []).forEach(r => reversePeers.add(r.node_id));
    (reverseData.outgoing || []).forEach(r => reversePeers.add(r.node_id));
  }

  const parts = [
    '<defs>',
    '<marker id="archArrow" viewBox="0 0 10 10" refX="8.5" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse"><path d="M 0 1.5 L 9 5 L 0 8.5 z" fill="currentColor" opacity="0.72"/></marker>',
    '</defs>',
  ];

  for (const edge of edges) {
    const src = nodeMap.get(edge.source);
    const dst = nodeMap.get(edge.target);
    if (!src || !dst) continue;

    // Shared-hub edges stay collapsed unless the hub is explicitly expanded or in reverse focus
    const isSharedEdge = Boolean(dst.is_shared_hub || edge.kind === 'shared');
    const hubExpanded = expandedHubs.has(dst.id) || expandedHubs.has(src.id);
    const inReverse = Boolean(reverseFocusId && (edge.source === reverseFocusId || edge.target === reverseFocusId));
    if (isSharedEdge && !hubExpanded && !inReverse && edge.source_kind !== 'declared') {
      continue;
    }

    const sp = src.position || { x: 48, y: 48 };
    const dp = dst.position || { x: 320, y: 48 };
    const sx = sp.x + NODE_W / 2;
    const sy = sp.y + NODE_H / 2;
    const dx = dp.x + NODE_W / 2;
    const dy = dp.y + NODE_H / 2;

    // Anchor on nearest horizontal or vertical side
    let x1 = sx;
    let y1 = sy;
    let x2 = dx;
    let y2 = dy;
    if (Math.abs(dx - sx) >= Math.abs(dy - sy)) {
      x1 = dx >= sx ? sp.x + NODE_W : sp.x;
      x2 = dx >= sx ? dp.x : dp.x + NODE_W;
    } else {
      y1 = dy >= sy ? sp.y + NODE_H : sp.y;
      y2 = dy >= sy ? dp.y : dp.y + NODE_H;
    }

    const mx = (x1 + x2) / 2;
    const my = (y1 + y2) / 2;
    const cx1 = Math.abs(x2 - x1) >= Math.abs(y2 - y1) ? mx : x1;
    const cy1 = Math.abs(x2 - x1) >= Math.abs(y2 - y1) ? y1 : my;
    const cx2 = Math.abs(x2 - x1) >= Math.abs(y2 - y1) ? mx : x2;
    const cy2 = Math.abs(x2 - x1) >= Math.abs(y2 - y1) ? y2 : my;

    const classes = [
      'arch-edge-path',
      'src-' + (edge.source_kind || 'static'),
      'rule-' + (edge.rule_status || 'unknown'),
    ];
    if (isSharedEdge) classes.push('is-shared');
    if (reverseFocusId) {
      if (inReverse) classes.push('is-highlighted');
      else classes.push('is-dimmed');
    }

    const d = `M ${x1.toFixed(1)} ${y1.toFixed(1)} C ${cx1.toFixed(1)} ${cy1.toFixed(1)}, ${cx2.toFixed(1)} ${cy2.toFixed(1)}, ${x2.toFixed(1)} ${y2.toFixed(1)}`;
    parts.push(`<path class="${classes.join(' ')}" d="${d}" marker-end="url(#archArrow)"/>`);

    if (edge.weight > 1 || edge.label || edge.source_kind === 'declared') {
      const txt = edge.label ? `${edge.label}${edge.weight > 1 ? ` (${edge.weight})` : ''}` : (edge.weight > 1 ? String(edge.weight) : '规划');
      parts.push(`<text class="arch-edge-label" x="${mx.toFixed(1)}" y="${(my - 4).toFixed(1)}" text-anchor="middle">${escapeXml(txt.slice(0, 28))}</text>`);
    }
  }

  svgEl.innerHTML = parts.join('');
}

function escapeXml(str) {
  return String(str).replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
}

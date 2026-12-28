document.documentElement.classList.add('has-js');

const i18n = window.AnYI18n || {
  isEn: () => false,
  getLang: () => 'zh-CN',
  onChange: () => () => {},
};
const isEn = () => i18n.isEn();

const motionPreference = window.matchMedia('(prefers-reduced-motion: reduce)');

const topbar = document.querySelector('.topbar');
if (topbar) {
  const canvas = document.createElement('canvas');
  canvas.className = 'signal-rain';
  canvas.setAttribute('aria-hidden', 'true');
  document.body.prepend(canvas);

  const toggle = document.createElement('button');
  toggle.type = 'button';
  toggle.className = 'signal-motion-toggle';
  toggle.setAttribute('aria-label', isEn() ? 'Background motion' : '背景动效');
  toggle.innerHTML = '<svg viewBox="0 0 16 16" aria-hidden="true"><path class="signal-pause" d="M4 3h2.5v10H4zm5.5 0H12v10H9.5z"/><path class="signal-play" d="M5 2.5 13 8l-8 5.5Z"/></svg>';
  topbar.after(toggle);

  const aiStrings = [
    '0xA7F2E4', '01101001', '::MCP->AI', '∀x∈λ(ctx)', 'SHA256:09',
    '{diff:0x3E}', 'fn(agent)', '0x7F8B1C', '10110100', '0xE4A832',
  ];
  const humanPhrasesByLang = {
    'zh-CN': [
      '先讨论再动手', '为什么这么改', '我来确认', '换个思路',
      '对齐目标', '一起看看', '等等看这里', '按步撤回',
    ],
    en: [
      'Discuss first', 'Why this diff', 'Let me check', 'Try another angle',
      'Align goals', 'Review together', 'Hold on here', 'Undo safely',
    ],
  };
  const getHumanPhrases = () => humanPhrasesByLang[isEn() ? 'en' : 'zh-CN'];
  const ctx = canvas.getContext('2d');
  let drops = [];
  let clusters = [];
  let width = 0;
  let height = 0;
  let dpr = 1;
  let rafId = 0;
  let lastTick = 0;
  let paused = false;

  try { paused = sessionStorage.getItem('any-signal-paused') === 'yes'; } catch {}

  function pickClusters() {
    const clusterCount = width < 640 ? 2 : 3;
    clusters = Array.from({ length: clusterCount }, () => (0.1 + Math.random() * 0.8) * width);
  }

  function pickDropX(startY, prewarm, excludeIndex) {
    const pad = 18;
    const usable = Math.max(40, width - pad * 2);
    const spread = width < 640 ? 64 : 120;
    let chosen = pad + Math.random() * usable;

    for (let attempt = 0; attempt < 5; attempt++) {
      let candidate;
      if (clusters.length && Math.random() < 0.56) {
        const center = clusters[Math.floor(Math.random() * clusters.length)];
        candidate = center + (Math.random() + Math.random() - 1) * spread;
      } else {
        candidate = pad + Math.random() * usable;
      }
      candidate = Math.max(pad, Math.min(width - pad, candidate));
      const crowded = drops.some((other, idx) => {
        if (idx === excludeIndex || !other) return false;
        if (Math.abs(other.x - candidate) >= 20) return false;
        return prewarm ? Math.abs(other.y - startY) < 130 : other.y < 150;
      });
      chosen = candidate;
      if (!crowded) break;
    }
    return chosen;
  }

  function createDrop(index, prewarm) {
    const isHuman = Math.random() < 0.25;
    const step = isHuman ? (20 + Math.random() * 4) : (16 + Math.random() * 5);
    const humanPhrases = getHumanPhrases();
    const source = isHuman
      ? humanPhrases[Math.floor(Math.random() * humanPhrases.length)]
      : aiStrings[Math.floor(Math.random() * aiStrings.length)];
    const trail = isHuman ? 5 + Math.floor(Math.random() * 6) : 6 + Math.floor(Math.random() * 11);
    const paceRoll = Math.random();
    const baseSpeed = paceRoll < 0.36
      ? (20 + Math.random() * 22)
      : (paceRoll < 0.78 ? (46 + Math.random() * 44) : (102 + Math.random() * 72));
    const depth = 0.42 + Math.random() * 0.58;
    const speed = (isHuman ? Math.min(baseSpeed, 112) : baseSpeed) * (0.72 + depth * 0.36);
    const span = height + trail * step + 260;
    const startY = prewarm
      ? Math.random() * span - trail * step * 0.45
      : -(Math.random() * 420 + 30);
    const chars = Array.from({ length: trail + 1 }, (_, r) => source[r % source.length]);
    return {
      x: pickDropX(startY, prewarm, index),
      y: startY,
      step,
      trail,
      speed,
      depth,
      isHuman,
      chars,
    };
  }

  function layoutDrops() {
    width = window.innerWidth;
    height = window.innerHeight;
    dpr = Math.min(window.devicePixelRatio || 1, 2);
    canvas.width = Math.max(1, Math.floor(width * dpr));
    canvas.height = Math.max(1, Math.floor(height * dpr));
    if (ctx) ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    pickClusters();
    const dropCount = Math.max(7, Math.round(width / (width < 640 ? 54 : 62)));
    drops = [];
    for (let i = 0; i < dropCount; i++) {
      drops.push(createDrop(i, true));
    }
  }

  function drawFrame(dtSeconds) {
    if (!ctx) return;
    ctx.clearRect(0, 0, width, height);
    ctx.textAlign = 'center';
    ctx.textBaseline = 'top';
    const dimFactor = motionPreference.matches ? 0.42 : 1;

    for (let i = 0; i < drops.length; i++) {
      const d = drops[i];
      if (dtSeconds > 0) {
        d.y += d.speed * dtSeconds;
        if (d.y - d.trail * d.step > height + 36) {
          drops[i] = createDrop(i, false);
          continue;
        }
      }

      ctx.font = d.isHuman
        ? `500 ${Math.round(11 + d.depth * 2)}px "Segoe UI","PingFang SC","Microsoft YaHei",sans-serif`
        : `600 ${Math.round(12 + d.depth * 2)}px "Cascadia Code",ui-monospace,Consolas,monospace`;

      for (let t = 0; t <= d.trail; t++) {
        const py = d.y - t * d.step;
        if (py < -d.step || py > height + d.step) continue;
        const ch = d.chars[(d.trail - t) % d.chars.length];
        const progress = 1 - t / (d.trail + 1);
        const alpha = Math.pow(progress, 1.55) * (d.isHuman ? 0.42 : 0.96) * d.depth * dimFactor;
        if (alpha < 0.02) continue;

        if (t === 0) {
          ctx.shadowBlur = d.isHuman ? 7 : 15;
          ctx.shadowColor = d.isHuman ? 'rgba(183, 208, 220, 0.65)' : 'rgba(244, 207, 108, 0.85)';
          ctx.fillStyle = d.isHuman
            ? `rgba(230, 240, 248, ${Math.min(0.88, alpha + 0.14)})`
            : `rgba(255, 238, 176, ${Math.min(1, alpha + 0.16)})`;
        } else {
          ctx.shadowBlur = 0;
          if (d.isHuman) {
            ctx.fillStyle = `rgba(168, 198, 222, ${alpha.toFixed(3)})`;
          } else if (t <= 3) {
            ctx.fillStyle = `rgba(250, 214, 116, ${alpha.toFixed(3)})`;
          } else {
            ctx.fillStyle = `rgba(232, 175, 58, ${(alpha * 0.95).toFixed(3)})`;
          }
        }
        ctx.fillText(ch, d.x, py);
      }
      ctx.shadowBlur = 0;
    }
  }

  function step(now) {
    if (paused || motionPreference.matches) {
      rafId = 0;
      return;
    }
    const dt = lastTick ? Math.min(0.06, (now - lastTick) / 1000) : 0.016;
    lastTick = now;
    if (!document.hidden) drawFrame(dt);
    rafId = window.requestAnimationFrame(step);
  }

  function syncField() {
    document.documentElement.toggleAttribute('data-motion-paused', paused);
    toggle.setAttribute('aria-pressed', String(!paused));
    toggle.setAttribute('aria-label', isEn() ? 'Background motion' : '背景动效');
    toggle.title = isEn()
      ? (paused ? 'Play background motion' : 'Pause background motion')
      : (paused ? '播放页面动效' : '暂停页面动效');
    if (paused || motionPreference.matches) {
      if (rafId) {
        window.cancelAnimationFrame(rafId);
        rafId = 0;
      }
      lastTick = 0;
      drawFrame(0);
    } else if (!rafId) {
      lastTick = 0;
      rafId = window.requestAnimationFrame(step);
    }
  }

  layoutDrops();
  drawFrame(0);
  syncField();

  window.addEventListener('resize', () => {
    layoutDrops();
    drawFrame(0);
  });
  motionPreference.addEventListener('change', syncField);
  toggle.addEventListener('click', () => {
    paused = !paused;
    try { sessionStorage.setItem('any-signal-paused', paused ? 'yes' : 'no'); } catch {}
    syncField();
  });
  i18n.onChange(() => {
    layoutDrops();
    drawFrame(0);
    syncField();
  });
}
const stage = document.querySelector('[data-stage]');
if (stage) {
  const scenariosByLang = {
    'zh-CN': {
      discuss: {
        mode: 'tree',
        sources: ['你', '小林', '阿哲'],
        targets: [{ name: 'Harness 1' }, { name: 'Harness 2' }, { name: 'Harness 3' }],
        caption: '几个人一起提问，几位 Agent 在同一场会话里接上彼此的思路。',
        active: [],
        prompt: '@Harness 3 帮忙补充跨设备测试。',
        messages: [
          ['你', '发起讨论', '一起看下登录流程：Harness 1 梳理入口，Harness 2 看哪里能简化。先讨论。'],
          ['小林', '补充背景', '移动端登录走的还是旧入口，也得一起算进去。'],
          ['Harness 1', '流程梳理', '登录和设备连接各有一套检查，我把入口整理到了看板。'],
          ['Harness 2', '方案建议', '可以先把共用校验抽出来，让登录和设备连接各自调用。'],
        ],
      },
      debate: {
        mode: 'debate',
        sources: ['你'],
        targets: [{ name: 'Harness 1' }, { name: 'Harness 2' }, { name: 'Harness 3' }],
        caption: '议题抛给几位 Agent，来回交锋几轮，再把共识收拢给你。',
        active: [],
        prompt: '/debate 选择议题与参与者',
        messages: [
          ['你', '论道议题', '手机和电脑同时在线时，草稿该怎么保存？'],
          ['Harness 1', '第 1 轮', '把草稿按设备保存，每台设备都可以继续上次的编辑。'],
          ['Harness 2', '第 2 轮', '同意。还要验证切回原设备时，能找回刚才粘贴的图片。'],
          ['Harness 3', '第 3 轮', '补一条：两台设备同时编辑时，合并要按时间戳防冲突。'],
          ['Harness 1', '共识', '草稿按设备保存，图片恢复和合并防冲突都加进回归检查。'],
        ],
      },
      work: {
        mode: 'fanout',
        sources: ['你'],
        targets: [
          { name: 'Harness 1', role: '后端', isLiaison: false },
          { name: 'Harness 2', role: '前端', isLiaison: false },
          { name: 'Harness 3', role: '对接', isLiaison: true },
        ],
        caption: '按各自擅长分头干活，对接用户的把需求带回来，最后一步由你确认。',
        active: [],
        prompt: '确认后继续…',
        messages: [
          ['你', '发任务', '分头检查：Harness 1 测安装包启动，Harness 2 核对官网下载，Harness 3 整理内测反馈。'],
          ['Harness 1', '后端核查', '已装好并启动，可以创建会话，也能正常退出。'],
          ['Harness 2', '前端核对', '安装版和便携版都能下载，校验值一致。'],
          ['Harness 3', '对接用户', '内测反馈整理成 3 条需求，已排进下周迭代。'],
          ['系统', '等待确认', 'Harness 1 请求替换官网首页的工作台截图。', 'approval'],
        ],
      },
    },
    en: {
      discuss: {
        mode: 'tree',
        sources: ['You', 'Maya', 'Sam'],
        targets: [{ name: 'Harness 1' }, { name: 'Harness 2' }, { name: 'Harness 3' }],
        caption: 'Teammates ask together while multiple agents build on each other in one shared room.',
        active: [],
        prompt: '@Harness 3 please add cross-device test coverage.',
        messages: [
          ['You', 'Discussion', 'Let’s review the sign-in flow: Harness 1 maps entry points, Harness 2 checks what we can simplify. Discuss first.'],
          ['Maya', 'Context', 'Mobile sign-in still routes through the legacy entry — let’s include that too.'],
          ['Harness 1', 'Flow map', 'Sign-in and device pairing each run separate checks. I added the entry map to the board.'],
          ['Harness 2', 'Proposal', 'Let’s extract the shared validator so sign-in and device pairing both reuse it.'],
        ],
      },
      debate: {
        mode: 'debate',
        sources: ['You'],
        targets: [{ name: 'Harness 1' }, { name: 'Harness 2' }, { name: 'Harness 3' }],
        caption: 'Hand a topic to multiple agents for structured rounds of critique, then receive the consensus.',
        active: [],
        prompt: '/debate choose topic & participants',
        messages: [
          ['You', 'Debate topic', 'When phone and desktop are both online, how should drafts be saved?'],
          ['Harness 1', 'Round 1', 'Store drafts per device so each device resumes its own in-progress edit cleanly.'],
          ['Harness 2', 'Round 2', 'Agreed. Also verify switching back restores pasted images on that device.'],
          ['Harness 3', 'Round 3', 'One more safeguard: if two devices edit at once, merge by timestamp to avoid overwrites.'],
          ['Harness 1', 'Consensus', 'Save drafts per device, and add image recovery plus timestamp merge checks to regression tests.'],
        ],
      },
      work: {
        mode: 'fanout',
        sources: ['You'],
        targets: [
          { name: 'Harness 1', role: 'Backend', isLiaison: false },
          { name: 'Harness 2', role: 'Frontend', isLiaison: false },
          { name: 'Harness 3', role: 'Liaison', isLiaison: true },
        ],
        caption: 'Specialists work in parallel, the liaison brings back user needs, and you approve the final step.',
        active: [],
        prompt: 'Waiting for your confirmation…',
        messages: [
          ['You', 'Assign work', 'Split checks: Harness 1 tests installer startup, Harness 2 verifies website downloads, Harness 3 summarizes beta feedback.'],
          ['Harness 1', 'Backend check', 'Installed and launched cleanly; creating rooms and exiting both pass.'],
          ['Harness 2', 'Frontend check', 'Installer and portable builds both download with matching checksums.'],
          ['Harness 3', 'User liaison', 'Grouped beta feedback into 3 items and queued them for next week’s sprint.'],
          ['System', 'Approval needed', 'Harness 1 requests replacing the homepage workspace screenshot.', 'approval'],
        ],
      },
    },
  };
  const getScenarios = () => scenariosByLang[isEn() ? 'en' : 'zh-CN'];

  const scenariosButtons = [...stage.querySelectorAll('[data-scenario]')];
  const viewButtons = [...stage.querySelectorAll('[data-stage-view]')];
  const caps = [...stage.querySelectorAll('[data-agent-cap]')];
  const feed = stage.querySelector('[data-stage-feed]');
  const prompt = stage.querySelector('[data-stage-prompt]');
  const poster = stage.closest('[data-poster]');
  const caption = stage.querySelector('[data-poster-caption]');
  const signalTargets = stage.querySelector('[data-signal-targets]');
  const signalSources = stage.querySelector('[data-signal-sources]');
  const signalSvg = stage.querySelector('[data-signal-svg]');
  const signalWireGroup = stage.querySelector('[data-signal-wires]');
  const signalJunctionGroup = stage.querySelector('[data-signal-junctions]');
  const signalGradient = document.getElementById('signal-gradient');
  const signalBeads = [...stage.querySelectorAll('[data-signal-bead]')];
  let signalAssignments = [];
  const SVGNS = 'http://www.w3.org/2000/svg';

  function secLine(x0, y0, x1, y1) {
    return { type: 'L', pts: [x0, y0, x1, y1] };
  }
  function secCurve(x0, y0, c1x, c1y, c2x, c2y, x1, y1) {
    return { type: 'C', pts: [x0, y0, c1x, c1y, c2x, c2y, x1, y1] };
  }
  // horizontal-in, horizontal-out cubic between two endpoints
  function bend(x0, y0, x1, y1, bias = 0.52) {
    const cx = x0 + (x1 - x0) * bias;
    return secCurve(x0, y0, cx, y0, cx, y1, x1, y1);
  }
  function composePath(pieces) {
    const parts = [];
    for (const piece of pieces) {
      let p = piece.sec.pts;
      if (piece.rev) {
        p = piece.sec.type === 'C'
          ? [p[6], p[7], p[4], p[5], p[2], p[3], p[0], p[1]]
          : [p[2], p[3], p[0], p[1]];
      }
      if (!parts.length) parts.push(`M ${p[0]} ${p[1]}`);
      parts.push(`${piece.sec.type} ${p.slice(2).join(' ')}`);
    }
    return parts.join(' ');
  }
  function fwd(...secs) {
    return secs.map((sec) => ({ sec, rev: false }));
  }
  function wireEl(d, cls) {
    const el = document.createElementNS(SVGNS, 'path');
    el.setAttribute('class', cls);
    el.setAttribute('d', d);
    return el;
  }
  function junctionEl(x, y) {
    const el = document.createElementNS(SVGNS, 'circle');
    el.setAttribute('class', 'signal-junction');
    el.setAttribute('cx', x);
    el.setAttribute('cy', y);
    el.setAttribute('r', 2.2);
    return el;
  }

  const round1 = (v) => Math.round(v * 10) / 10;
  const randBetween = (a, b) => a + Math.random() * (b - a);
  const pickRandom = (arr) => arr[Math.floor(Math.random() * arr.length)];
  function shuffled(arr) {
    const copy = [...arr];
    for (let i = copy.length - 1; i > 0; i--) {
      const j = Math.floor(Math.random() * (i + 1));
      [copy[i], copy[j]] = [copy[j], copy[i]];
    }
    return copy;
  }
  // a fresh arc for every trip: endpoints stay pinned to the real nodes,
  // interior control points drift so no two flights share the same curve
  function composeRandomPath(pieces, amount = 4.5) {
    const parts = [];
    const jitter = () => Math.random() * 2 - 1;
    for (const piece of pieces) {
      let p = piece.sec.pts;
      if (piece.rev) {
        p = piece.sec.type === 'C'
          ? [p[6], p[7], p[4], p[5], p[2], p[3], p[0], p[1]]
          : [p[2], p[3], p[0], p[1]];
      }
      const x0 = p[0], y0 = p[1];
      const x1 = p[p.length - 2], y1 = p[p.length - 1];
      if (!parts.length) parts.push(`M ${round1(x0)} ${round1(y0)}`);
      const len = Math.hypot(x1 - x0, y1 - y0) || 1;
      const amp = Math.min(amount, len * 0.08);
      let c1x, c1y, c2x, c2y;
      if (piece.sec.type === 'C') {
        c1x = p[2] + jitter() * amp; c1y = p[3] + jitter() * amp;
        c2x = p[4] + jitter() * amp; c2y = p[5] + jitter() * amp;
      } else {
        const dx = x1 - x0, dy = y1 - y0;
        const nx = -dy / len, ny = dx / len;
        const bow1 = jitter() * amp, bow2 = jitter() * amp;
        c1x = x0 + dx / 3 + nx * bow1; c1y = y0 + dy / 3 + ny * bow1;
        c2x = x0 + dx * 2 / 3 + nx * bow2; c2y = y0 + dy * 2 / 3 + ny * bow2;
      }
      parts.push(`C ${round1(c1x)} ${round1(c1y)} ${round1(c2x)} ${round1(c2y)} ${round1(x1)} ${round1(y1)}`);
    }
    return parts.join(' ');
  }

  let signalGeometry = null;

  function buildSignalPaths() {
    if (!signalSvg) return;
    const svgRect = signalSvg.getBoundingClientRect();
    if (svgRect.width < 8 || svgRect.height < 8) return;
    const w = Math.round(svgRect.width);
    const h = Math.round(svgRect.height);
    signalSvg.setAttribute('viewBox', `0 0 ${w} ${h}`);
    signalGradient?.setAttribute('x2', String(w));

    const scenarios = getScenarios();
    const scene = scenarios[stage.dataset.scenarioMode] || scenarios.work;
    const sources = [...signalSources.querySelectorAll('.signal-node')].map((node) => {
      const rect = node.getBoundingClientRect();
      return { x: rect.right - svgRect.left + 1, y: rect.top + rect.height / 2 - svgRect.top };
    });
    const targets = [...signalTargets.querySelectorAll('.signal-node')].map((node) => {
      const rect = node.getBoundingClientRect();
      return { x: rect.left - svgRect.left - 1, y: rect.top + rect.height / 2 - svgRect.top };
    });
    if (!sources.length || !targets.length) return;

    const wires = [];
    const junctions = [];

    if (scene.mode === 'tree') {
      // many voices merge into one trunk, then branch out like a tree to every agent
      const hubX = Math.max(26, w * 0.08);
      const hubY = sources.reduce((sum, src) => sum + src.y, 0) / sources.length;
      const forkX = w * 0.3;
      const limbX = w * 0.6;
      const roots = sources.map((src) => bend(src.x, src.y, hubX, hubY, 0.5));
      const trunk = secLine(hubX, hubY, forkX, hubY);
      const half = Math.ceil(targets.length / 2);
      const groups = [targets.slice(0, half), targets.slice(half)].filter((g) => g.length);
      const limbs = [];
      const leaves = [];
      for (const group of groups) {
        let limbY = group.reduce((sum, t) => sum + t.y, 0) / group.length;
        if (group.length === 1) {
          // a lone leaf should still arc gently instead of running flat
          limbY += hubY < group[0].y ? -9 : 9;
        }
        const limb = bend(forkX, hubY, limbX, limbY, 0.5);
        limbs.push({ sec: limb, group, limbY });
        junctions.push([limbX, limbY]);
        for (const target of group) {
          leaves.push({ sec: bend(limbX, limbY, target.x, target.y), target, limb });
        }
      }
      junctions.push([hubX, hubY], [forkX, hubY]);

      for (const root of roots) wires.push(wireEl(composePath(fwd(root)), 'signal-line signal-root'));
      wires.push(wireEl(composePath(fwd(trunk)), 'signal-trunk'));
      for (const limb of limbs) wires.push(wireEl(composePath(fwd(limb.sec)), 'signal-line'));
      for (const leaf of leaves) wires.push(wireEl(composePath(fwd(leaf.sec)), 'signal-line'));

      signalGeometry = {
        mode: 'tree',
        roots,
        trunk,
        leaves: leaves.map((leaf) => ({ leafSec: leaf.sec, limbSec: leaf.limb, target: leaf.target })),
      };
    } else {
      // shared trunk from the (single) user, then a fork per target
      const src = sources[0];
      const jx = Math.max(34, Math.min(w * 0.26, 110));
      const trunk = secLine(src.x, src.y, jx, src.y);
      const branches = targets.map((target) => ({
        sec: bend(jx, src.y, target.x, target.y),
        target,
      }));
      junctions.push([jx, src.y]);
      wires.push(wireEl(composePath(fwd(trunk)), 'signal-trunk'));
      for (const branch of branches) wires.push(wireEl(composePath(fwd(branch.sec)), 'signal-line'));

      if (scene.mode === 'debate') {
        // endpoints are staggered, so the rail zigzags seat to seat instead of
        // running as one straight vertical line
        const railSecs = [];
        for (let i = 0; i < targets.length - 1; i++) {
          railSecs.push(secLine(targets[i].x, targets[i].y, targets[i + 1].x, targets[i + 1].y));
        }
        wires.push(wireEl(composePath(fwd(...railSecs)), 'signal-connector'));
        for (const target of targets) junctions.push([target.x, target.y]);

        signalGeometry = {
          mode: 'debate',
          trunk,
          branches,
          railSecs,
          targets,
          midIndex: Math.floor((targets.length - 1) / 2),
        };
      } else {
        signalGeometry = {
          mode: 'fanout',
          trunk,
          branches,
          liaisons: targets.map((target, index) => Boolean(scene.targets[index]?.isLiaison)),
        };
      }
    }

    signalWireGroup.replaceChildren(...wires);
    signalJunctionGroup.replaceChildren(...junctions.map(([x, y]) => junctionEl(Math.round(x * 10) / 10, Math.round(y * 10) / 10)));
    signalAssignments = composeSignalAssignments();
  }

  // every pulse re-casts the traffic: which voices speak, which agents answer,
  // how many beads fly, when they leave and how fast - never the same twice
  function composeSignalAssignments() {
    const geo = signalGeometry;
    if (!geo) return [];
    const assignments = [];
    const beadCount = signalBeads.length;

    if (geo.mode === 'tree') {
      const leaves = shuffled(geo.leaves);
      const maxCount = Math.min(beadCount, leaves.length);
      const lo = Math.ceil(maxCount / 2);
      const count = lo + Math.floor(Math.random() * (maxCount - lo + 1));
      for (let i = 0; i < count; i++) {
        const leaf = leaves[i];
        const root = pickRandom(geo.roots);
        const out = [
          { sec: root, rev: false }, { sec: geo.trunk, rev: false },
          { sec: leaf.limbSec, rev: false }, { sec: leaf.leafSec, rev: false },
        ];
        // sometimes an agent answers back instead
        const returning = Math.random() < 0.22;
        const pieces = returning ? out.map((p) => ({ sec: p.sec, rev: true })).reverse() : out;
        assignments.push({
          bead: i,
          path: composeRandomPath(pieces),
          delay: randBetween(0, 650),
          dur: randBetween(1250, 1950) * (returning ? 1.15 : 1),
        });
      }
    } else if (geo.mode === 'debate') {
      // the idea enters at a random end of the rail, serpentines a random
      // number of passes, then voices converge and the consensus rides home
      const lastIdx = geo.targets.length - 1;
      const enterIdx = Math.random() < 0.5 ? 0 : lastIdx;
      const passes = 2 + Math.floor(Math.random() * 3);
      const pieces = [...fwd(geo.trunk, geo.branches[enterIdx].sec)];
      let sweepDown = enterIdx === 0;
      for (let k = 0; k < passes; k++) {
        pieces.push(...(sweepDown
          ? fwd(...geo.railSecs)
          : [...geo.railSecs].reverse().map((sec) => ({ sec, rev: true }))));
        sweepDown = !sweepDown;
      }
      const dur = Math.round(randBetween(850, 1100) + passes * randBetween(550, 750));
      assignments.push({ bead: 0, path: composeRandomPath(pieces), delay: 0, dur });

      const volleyEnd = dur;
      const gatherTop = geo.railSecs[0];
      const gatherBottom = geo.railSecs[geo.railSecs.length - 1];
      assignments.push({
        bead: 1,
        path: composeRandomPath(fwd(gatherTop)),
        delay: volleyEnd + randBetween(0, 120),
        dur: randBetween(470, 640),
      });
      assignments.push({
        bead: 2,
        path: composeRandomPath([{ sec: gatherBottom, rev: true }]),
        delay: volleyEnd + randBetween(60, 220),
        dur: randBetween(470, 640),
      });
      const midBranch = geo.branches[geo.midIndex];
      assignments.push({
        bead: 3,
        path: composeRandomPath([{ sec: midBranch.sec, rev: true }, { sec: geo.trunk, rev: true }]),
        delay: volleyEnd + randBetween(520, 760),
        dur: randBetween(950, 1400),
      });
    } else {
      // fanout: division of labor - specialists in random order, the liaison reports back
      const items = shuffled(geo.branches.map((branch, index) => ({ branch, isLiaison: geo.liaisons[index] })));
      let beadIndex = 0;
      for (const item of items) {
        if (beadIndex >= beadCount) break;
        // occasionally a specialist sits out a round
        if (!item.isLiaison && Math.random() < 0.15) continue;
        const returning = item.isLiaison;
        const pieces = returning
          ? [...fwd(geo.trunk, item.branch.sec), { sec: item.branch.sec, rev: true }, { sec: geo.trunk, rev: true }]
          : fwd(geo.trunk, item.branch.sec);
        assignments.push({
          bead: beadIndex++,
          path: composeRandomPath(pieces),
          delay: randBetween(0, 520),
          dur: returning ? randBetween(1800, 2400) : randBetween(900, 1250),
        });
      }
    }
    return assignments;
  }

  const replay = stage.querySelector('[data-stage-replay]');
  const light = stage.querySelector('.stage-light');
  let transitions = [];
  const colors = new Map(caps.map((chip) => [
    chip.textContent.trim(), chip.style.getPropertyValue('--dot'),
  ]));
  colors.set('Harness 1', '#ba6044');
  colors.set('Harness 2', '#168066');
  colors.set('Harness 3', '#3468cf');

  function renderMessage([name, status, text, kind]) {
    const row = document.createElement('div');
    row.className = (kind === 'approval' || name === '系统' || name === 'System')
      ? 'msg-row approval'
      : colors.has(name) ? 'msg-row ai' : 'msg-row human';
    if (colors.has(name)) row.style.setProperty('--agent-color', colors.get(name));

    const header = document.createElement('header');
    const speaker = document.createElement('b');
    const meta = document.createElement('span');
    const message = document.createElement('p');
    speaker.textContent = name;
    meta.textContent = status;
    message.textContent = text;
    header.append(speaker);
    if (row.classList.contains('ai')) {
      const badge = document.createElement('span');
      badge.className = 'speaker-kind';
      badge.textContent = 'AI';
      header.append(badge);
    }
    header.append(meta);
    row.append(header, message);
    return row;
  }

  function renderScenario(key) {
    const scenarios = getScenarios();
    const { active, messages, prompt: nextPrompt, caption: nextCaption, targets, sources } = scenarios[key];
    stage.dataset.scenarioMode = key;
    poster.dataset.scene = key;
    for (const button of scenariosButtons) {
      button.setAttribute('aria-pressed', String(button.dataset.scenario === key));
    }
    feed.replaceChildren(...messages.map(renderMessage));
    prompt.textContent = nextPrompt;
    caption.textContent = nextCaption;
    signalSources.replaceChildren(...sources.map((name) => {
      const node = document.createElement('span');
      node.className = 'signal-node';
      node.textContent = name;
      return node;
    }));
    signalTargets.replaceChildren(...targets.map((target) => {
      const node = document.createElement('span');
      node.className = 'signal-node';
      if (colors.has(target.name)) node.style.setProperty('--dot', colors.get(target.name));
      const label = document.createElement('span');
      label.textContent = target.name;
      node.append(label);
      if (target.role) {
        const role = document.createElement('small');
        role.textContent = target.role;
        node.append(role);
      }
      return node;
    }));
    buildSignalPaths();
  }

  function clearMotion() {
    for (const animation of transitions) animation.cancel();
    transitions = [];
  }

  let signalBusyUntil = 0;
  function playSignal() {
    if (motionPreference.matches || !stage.animate ||
        document.documentElement.hasAttribute('data-motion-paused') || !signalGeometry) return;
    signalAssignments = composeSignalAssignments();
    if (!signalAssignments.length) return;
    signalBusyUntil = performance.now() + Math.max(...signalAssignments.map((a) => a.delay + a.dur));
    for (const assignment of signalAssignments) {
      const bead = signalBeads[assignment.bead];
      const travel = bead?.querySelector('animateMotion');
      if (!bead || !travel?.beginElement) continue;
      travel.setAttribute('path', assignment.path);
      travel.setAttribute('dur', `${assignment.dur}ms`);
      bead.setAttribute('r', round1(randBetween(2.4, 3.5)));
      window.setTimeout(() => {
        try { travel.beginElement(); } catch {}
      }, assignment.delay);
      transitions.push(bead.animate(
        [{ opacity: 0 }, { opacity: 1, offset: .08 }, { opacity: 1, offset: .86 }, { opacity: 0 }],
        { duration: assignment.dur, delay: assignment.delay },
      ));
    }
  }

  function playCut() {
    clearMotion();
    if (motionPreference.matches || !feed.animate) return;
    const easing = 'cubic-bezier(.22,1,.36,1)';
    playSignal();
    transitions.push(
      light.animate(
        [{ opacity: .12 }, { opacity: .84, offset: .5 }, { opacity: .48 }],
        { duration: 900, easing },
      ),
    );
    // a soft bloom on each pill as the beads arrive, rather than one hard flash
    for (const [index, node] of [...signalTargets.children].entries()) {
      transitions.push(node.animate(
        [
          { boxShadow: '0 0 0 0 transparent' },
          { boxShadow: '0 0 14px 2px currentColor', offset: .4 },
          { boxShadow: '0 0 0 0 transparent' },
        ],
        { duration: 760, delay: 640 + index * 110, easing },
      ));
    }
    for (const [index, row] of [...feed.children].entries()) {
      transitions.push(row.animate(
        [{ opacity: .18, transform: 'translateY(9px)' }, { opacity: 1, transform: 'translateY(0)' }],
        { delay: 180 + index * 220, duration: 380, easing, fill: 'backwards' },
      ));
    }
  }

  const syncMotion = () => {
    clearMotion();
    replay.hidden = motionPreference.matches || !feed.animate;
  };
  motionPreference.addEventListener('change', syncMotion);
  replay.addEventListener('click', playCut);
  syncMotion();
  for (const button of scenariosButtons) {
    button.addEventListener('click', () => {
      if (button.getAttribute('aria-pressed') === 'true') return;
      renderScenario(button.dataset.scenario);
      playCut();
    });
  }
  for (const button of viewButtons) {
    button.addEventListener('click', () => {
      if (button.getAttribute('aria-pressed') === 'true') return;
      stage.dataset.view = button.dataset.stageView;
      for (const view of viewButtons) {
        view.setAttribute('aria-pressed', String(view === button));
      }
      playCut();
      if (!motionPreference.matches && feed.animate) {
        transitions.push(feed.animate(
          [{ opacity: .4, transform: 'translateX(8px)' }, { opacity: 1, transform: 'translateX(0)' }],
          { duration: 340, easing: 'cubic-bezier(.2,.75,.25,1)' },
        ));
      }
    });
  }
  renderScenario('work');
  i18n.onChange(() => {
    renderScenario(stage.dataset.scenarioMode || 'work');
  });
  if ('ResizeObserver' in window && signalSvg) {
    new ResizeObserver(() => buildSignalPaths()).observe(signalSvg);
  } else {
    window.addEventListener('resize', buildSignalPaths);
  }
  window.addEventListener('load', buildSignalPaths);
  playCut();
  const scenePace = { debate: 6400, discuss: 3800, work: 3600 };
  let pulseTimer = 0;
  function schedulePulse() {
    window.clearTimeout(pulseTimer);
    const pace = (scenePace[poster.dataset.scene] || 3600) * randBetween(0.8, 1.25);
    pulseTimer = window.setTimeout(() => {
      if (!document.hidden && performance.now() >= signalBusyUntil) {
        transitions = transitions.filter((animation) => animation.playState === 'running');
        playSignal();
      }
      schedulePulse();
    }, pace);
  }
  schedulePulse();
  window.addEventListener('beforeunload', () => window.clearTimeout(pulseTimer), { once: true });
}

const nestedGroups = [...document.querySelectorAll('[data-nested-group]')];
function activateNestedTab(targetId, updateHash = false) {
  for (const group of nestedGroups) {
    const tabs = [...group.querySelectorAll('[data-nested-tab]')];
    const panels = [...group.querySelectorAll('[data-nested-panel]')];
    if (!tabs.some((t) => t.dataset.nestedTab === targetId)) continue;
    for (const t of tabs) {
      t.setAttribute('aria-selected', String(t.dataset.nestedTab === targetId));
    }
    for (const p of panels) {
      p.hidden = p.dataset.nestedPanel !== targetId;
    }
    if (updateHash) {
      history.replaceState(null, '', '#' + targetId);
    }
    return group;
  }
  return null;
}

if (nestedGroups.length) {
  for (const group of nestedGroups) {
    for (const tab of group.querySelectorAll('[data-nested-tab]')) {
      tab.addEventListener('click', () => {
        activateNestedTab(tab.dataset.nestedTab, true);
      });
    }
  }

  for (const jumper of document.querySelectorAll('[data-jump-tab]')) {
    jumper.addEventListener('click', (e) => {
      const targetId = jumper.dataset.jumpTab;
      const group = activateNestedTab(targetId, true);
      if (group) {
        e.preventDefault();
        group.scrollIntoView({ behavior: motionPreference.matches ? 'auto' : 'smooth', block: 'start' });
      }
    });
  }

  function syncNestedFromHash() {
    const hashId = window.location.hash.slice(1);
    if (hashId) activateNestedTab(hashId, false);
  }
  syncNestedFromHash();
  window.addEventListener('hashchange', syncNestedFromHash);
}

const dlSelector = document.querySelector('[data-download-selector]');
if (dlSelector) {
  const tiles = [...dlSelector.querySelectorAll('[data-platform-tile]')];
  const panels = [...dlSelector.querySelectorAll('[data-platform-panel]')];
  const options = new Set(tiles.map(tile => tile.dataset.platformTile));

  function selectDownloadPlatform(platform, updateHash = false) {
    const target = options.has(platform) ? platform : 'windows';
    for (const tile of tiles) {
      const current = tile.dataset.platformTile === target;
      tile.setAttribute('aria-selected', String(current));
      tile.tabIndex = current ? 0 : -1;
    }
    for (const panel of panels) {
      panel.hidden = panel.dataset.platformPanel !== target;
    }
    if (updateHash) {
      history.replaceState(null, '', '#' + target);
    }
  }

  for (const [index, tile] of tiles.entries()) {
    tile.addEventListener('click', () => {
      selectDownloadPlatform(tile.dataset.platformTile, true);
    });
    tile.addEventListener('keydown', (event) => {
      const destinations = {
        ArrowUp: (index + tiles.length - 1) % tiles.length,
        ArrowLeft: (index + tiles.length - 1) % tiles.length,
        ArrowDown: (index + 1) % tiles.length,
        ArrowRight: (index + 1) % tiles.length,
        Home: 0,
        End: tiles.length - 1,
      };
      const destination = tiles[destinations[event.key]];
      if (!destination) return;
      event.preventDefault();
      selectDownloadPlatform(destination.dataset.platformTile, true);
      destination.focus();
    });
  }

  function syncDownloadFromEnv() {
    const hash = window.location.hash.slice(1);
    if (options.has(hash)) {
      selectDownloadPlatform(hash, false);
      return;
    }
    const ua = navigator.userAgentData?.platform || navigator.userAgent || '';
    if (/Mac/i.test(ua)) selectDownloadPlatform('macos', false);
    else if (/Linux/i.test(ua) && !/Android/i.test(ua)) selectDownloadPlatform('cli', false);
    else selectDownloadPlatform('windows', false);
  }
  syncDownloadFromEnv();
  window.addEventListener('hashchange', syncDownloadFromEnv);
}

async function copyTextWithFeedback(text, selectEl, statusEl, okText, fallbackText) {
  try {
    await navigator.clipboard.writeText(text);
    if (statusEl) statusEl.textContent = okText;
  } catch {
    const selection = window.getSelection();
    const range = document.createRange();
    range.selectNodeContents(selectEl);
    selection?.removeAllRanges();
    selection?.addRange(range);
    if (statusEl) statusEl.textContent = fallbackText;
  }
}

const mcpSetup = document.querySelector('[data-mcp-setup]');
if (mcpSetup) {
  const prompt = mcpSetup.querySelector('[data-mcp-prompt]');
  const status = mcpSetup.querySelector('[data-mcp-status]');
  const copy = mcpSetup.querySelector('[data-copy-mcp]');
  const modes = mcpSetup.querySelectorAll('[data-mcp-mode]');
  const panels = mcpSetup.querySelectorAll('[data-mcp-panel]');

  function selectMode(mode) {
    for (const button of modes) button.setAttribute('aria-pressed', String(button.dataset.mcpMode === mode));
    for (const panel of panels) panel.hidden = panel.dataset.mcpPanel !== mode;
    status.textContent = '';
  }

  mcpSetup.querySelector('[data-mcp-controls]').hidden = false;
  copy.hidden = false;
  for (const button of modes) button.addEventListener('click', () => selectMode(button.dataset.mcpMode));
  copy.addEventListener('click', () => copyTextWithFeedback(
    prompt.textContent,
    prompt,
    status,
    isEn() ? 'Prompt copied.' : '提示词已复制。',
    isEn() ? 'Prompt selected — copy manually.' : '提示词已选中，可手动复制。'
  ));
  selectMode('agent');
}

const installer = document.querySelector('[data-installer]');
if (installer) {
  const command = installer.querySelector('[data-command]');
  const status = document.querySelector('[data-copy-status]');
  const platformButtons = [...installer.querySelectorAll('[data-platform]')];
  const posixCommand = command.textContent;
  const commands = {
    posix: posixCommand,
    windows: command.dataset.windowsCommand || posixCommand,
    cmd: command.dataset.cmdCommand || posixCommand,
  };

  function selectCliOs(platform) {
    const target = Object.prototype.hasOwnProperty.call(commands, platform) ? platform : 'posix';
    command.textContent = commands[target];
    for (const button of platformButtons) {
      button.setAttribute('aria-pressed', String(button.dataset.platform === target));
    }
    if (status) status.textContent = '';
  }

  const device = navigator.userAgentData?.platform || navigator.userAgent || '';
  selectCliOs(/Windows/i.test(device) ? 'windows' : 'posix');
  for (const button of platformButtons) {
    button.addEventListener('click', () => selectCliOs(button.dataset.platform));
  }
  installer.querySelector('[data-copy]').addEventListener('click', () => {
    copyTextWithFeedback(
      command.textContent,
      command,
      status,
      isEn() ? 'Copied.' : '已复制。',
      isEn() ? 'Command selected — copy manually.' : '命令已选中，可手动复制。'
    );
  });
}

const wechatBanner = document.querySelector('[data-wechat-banner]');
if (wechatBanner) {
  const ua = navigator.userAgent || '';
  if (/MicroMessenger|Android|iPhone|iPad|Mobile/i.test(ua)) {
    wechatBanner.hidden = false;
  }
  const shareUrlEl = wechatBanner.querySelector('[data-share-url]');
  const copyShareBtn = wechatBanner.querySelector('[data-copy-share]');
  if (shareUrlEl && window.location.protocol.startsWith('http')) {
    shareUrlEl.textContent = window.location.href.split('#')[0];
  }
  copyShareBtn?.addEventListener('click', () => {
    copyTextWithFeedback(
      shareUrlEl?.textContent || window.location.href,
      shareUrlEl,
      copyShareBtn,
      isEn() ? 'Link copied' : '已复制链接',
      isEn() ? 'Long-press the link to copy' : '请长按链接手动复制',
    );
  });
}

const guideDialog = document.querySelector('[data-install-guide]');
if (guideDialog) {
  const guideTitle = guideDialog.querySelector('[data-guide-title]');
  const guideBodies = [...guideDialog.querySelectorAll('[data-guide-body]')];
  const guideSupportLink = guideDialog.querySelector('[data-guide-support-link]');

  let activeGuidePlatform = 'windows';
  function updateGuideTitle(platform) {
    if (!guideTitle) return;
    guideTitle.textContent = isEn()
      ? (platform === 'macos' ? 'macOS download started' : 'Microsoft Store installer download started')
      : (platform === 'macos' ? 'macOS 下载已开始' : 'Microsoft Store 安装引导已开始');
  }
  function openGuide(platform) {
    activeGuidePlatform = platform;
    for (const body of guideBodies) {
      body.hidden = body.dataset.guideBody !== platform;
    }
    updateGuideTitle(platform);
    if (guideSupportLink) {
      guideSupportLink.href = platform === 'macos' ? 'support.html#install-mac' : 'support.html#install-win';
    }
    if (typeof guideDialog.showModal === 'function') {
      if (!guideDialog.open) guideDialog.showModal();
    } else {
      guideDialog.setAttribute('open', '');
    }
  }
  i18n.onChange(() => {
    if (guideDialog.open) updateGuideTitle(activeGuidePlatform);
  });

  for (const trigger of document.querySelectorAll('[data-guide-trigger]')) {
    trigger.addEventListener('click', () => {
      openGuide(trigger.dataset.guideTrigger);
    });
  }
  for (const closeBtn of guideDialog.querySelectorAll('[data-guide-close]')) {
    closeBtn.addEventListener('click', () => {
      if (typeof guideDialog.close === 'function') guideDialog.close();
      else guideDialog.removeAttribute('open');
    });
  }
  guideDialog.addEventListener('click', (event) => {
    if (event.target === guideDialog && typeof guideDialog.close === 'function') {
      guideDialog.close();
    }
  });
}

const windowsSetupLink = document.querySelector('[data-dl-target="win-setup"]');
const siteVersionLabels = document.querySelectorAll('[data-site-version]');
let fetchedSiteVersion = '';
function renderSiteVersion() {
  if (!fetchedSiteVersion) return;
  const text = isEn()
    ? `Version ${fetchedSiteVersion} · MIT Open Source`
    : `当前版本 ${fetchedSiteVersion} · MIT 开源`;
  for (const label of siteVersionLabels) label.textContent = text;
}
if ((windowsSetupLink && !dlSelector) || siteVersionLabels.length) {
  fetch('update.json', { cache: 'no-store' })
    .then((response) => (response.ok ? response.json() : null))
    .then((update) => {
      if (update?.url && windowsSetupLink && !dlSelector) windowsSetupLink.href = update.url;
      if (update?.version) {
        fetchedSiteVersion = update.version;
        renderSiteVersion();
      }
    })
    .catch(() => {});
  i18n.onChange(renderSiteVersion);
}
if (dlSelector) {
  fetch('downloads/manifest.json', { cache: 'no-store' })
    .then((resp) => (resp.ok ? resp.json() : null))
    .then((manifest) => {
      if (!manifest) return;
      const portableBtn = document.querySelector('[data-dl-target="win-portable"]');
      const armBtn = document.querySelector('[data-dl-target="mac-arm64"]');
      const intelBtn = document.querySelector('[data-dl-target="mac-x86_64"]');
      const pyBtn = document.querySelector('[data-dl-target="mac-python"]');
      if (windowsSetupLink && manifest.windows?.setup?.url) windowsSetupLink.href = manifest.windows.setup.url;
      if (portableBtn && manifest.windows?.portable?.url) portableBtn.href = manifest.windows.portable.url;
      if (armBtn && manifest.macos?.arm64?.url) armBtn.href = manifest.macos.arm64.url;
      if (intelBtn && manifest.macos?.x86_64?.url) intelBtn.href = manifest.macos.x86_64.url;
      if (pyBtn && manifest.macos?.python?.url) pyBtn.href = manifest.macos.python.url;
    })
    .catch(() => {});
}

const docSearch = document.querySelector('[data-doc-search]');
if (docSearch) {
  const searchStatus = document.querySelector('[data-doc-search-status]');
  const sections = [...document.querySelectorAll('.doc-section')];

  docSearch.addEventListener('input', () => {
    const q = docSearch.value.trim().toLowerCase();
    if (!q) {
      for (const sec of sections) sec.hidden = false;
      for (const blk of document.querySelectorAll('[data-doc-block]')) blk.hidden = false;
      for (const row of document.querySelectorAll('[data-doc-row]')) row.hidden = false;
      if (searchStatus) searchStatus.textContent = '';
      return;
    }

    let matchedCount = 0;
    for (const sec of sections) {
      const blocks = [...sec.querySelectorAll('[data-doc-block]')];
      let anyBlockHit = false;
      for (const blk of blocks) {
        const rows = [...blk.querySelectorAll('[data-doc-row]')];
        if (rows.length) {
          let rowHit = false;
          for (const row of rows) {
            const hit = (row.textContent || '').toLowerCase().includes(q);
            row.hidden = !hit;
            if (hit) rowHit = true;
          }
          const headingText = ((blk.querySelector('h3,summary')?.textContent || '') + ' ' + (blk.dataset.keywords || '')).toLowerCase();
          const blockMatched = rowHit || headingText.includes(q);
          if (blockMatched && !rowHit) {
            for (const row of rows) row.hidden = false;
          }
          blk.hidden = !blockMatched;
          if (blockMatched) anyBlockHit = true;
        } else {
          const blkText = ((blk.textContent || '') + ' ' + (blk.dataset.keywords || '')).toLowerCase();
          const blockMatched = blkText.includes(q);
          blk.hidden = !blockMatched;
          if (blockMatched) anyBlockHit = true;
        }
      }

      const secHeaderText = ((sec.querySelector('h2')?.textContent || '') + ' ' + (sec.dataset.keywords || '')).toLowerCase();
      const matched = anyBlockHit || (blocks.length ? secHeaderText.includes(q) : ((sec.textContent || '') + ' ' + (sec.dataset.keywords || '')).toLowerCase().includes(q));
      if (matched && blocks.length && !anyBlockHit) {
        for (const blk of blocks) {
          blk.hidden = false;
          for (const row of blk.querySelectorAll('[data-doc-row]')) row.hidden = false;
        }
      }
      sec.hidden = !matched;
      if (matched) matchedCount += 1;
    }
    if (searchStatus) {
      searchStatus.textContent = isEn()
        ? (matchedCount ? `Found ${matchedCount} matching section${matchedCount === 1 ? '' : 's'}` : 'No matching sections — try another keyword')
        : (matchedCount ? `找到 ${matchedCount} 个相关章节` : '没有匹配的章节，请换个关键词试试');
    }
  });
  i18n.onChange(() => {
    if (docSearch.value.trim()) docSearch.dispatchEvent(new Event('input'));
  });
}

for (const copyBtn of document.querySelectorAll('[data-copy-code]')) {
  let resetTimer = null;
  i18n.onChange(() => {
    delete copyBtn.dataset.origLabel;
  });
  copyBtn.addEventListener('click', () => {
    const block = copyBtn.closest('.cli-code-block');
    const codeEl = block?.querySelector('pre code');
    if (!codeEl) return;
    const orig = (copyBtn.dataset.origLabel ||= copyBtn.textContent);
    if (resetTimer) clearTimeout(resetTimer);
    copyTextWithFeedback(
      codeEl.textContent,
      codeEl,
      copyBtn,
      isEn() ? 'Copied' : '已复制',
      isEn() ? 'Selected' : '已选中',
    ).finally(() => {
      resetTimer = setTimeout(() => {
        copyBtn.textContent = isEn() ? 'Copy' : orig;
        resetTimer = null;
      }, 1800);
    });
  });
}

const docNavLinks = [...document.querySelectorAll('[data-doc-nav] > a')];
if (docNavLinks.length && 'IntersectionObserver' in window) {
  const secTargets = docNavLinks
    .map((a) => document.querySelector(a.getAttribute('href')))
    .filter(Boolean);
  const navObserver = new IntersectionObserver(
    (entries) => {
      for (const entry of entries) {
        if (!entry.isIntersecting) continue;
        const id = '#' + entry.target.id;
        for (const link of docNavLinks) {
          link.classList.toggle('is-active', link.getAttribute('href') === id);
        }
      }
    },
    { rootMargin: '-20% 0px -65% 0px' }
  );
  for (const sec of secTargets) navObserver.observe(sec);
}

(() => {
  if (motionPreference.matches) return;

  const revealTargets = [...document.querySelectorAll('.quick-start, .nested-shell, .doc-card, .platform-panels')];
  if (revealTargets.length && 'IntersectionObserver' in window) {
    const revObserver = new IntersectionObserver(
      (entries, observer) => {
        for (const entry of entries) {
          if (!entry.isIntersecting) continue;
          entry.target.classList.add('is-visible');
          observer.unobserve(entry.target);
        }
      },
      { threshold: 0.08, rootMargin: '0px 0px -30px 0px' }
    );
    for (const el of revealTargets) {
      const rect = el.getBoundingClientRect();
      if (rect.top < window.innerHeight * 0.92) continue;
      el.classList.add('reveal-on-scroll');
      revObserver.observe(el);
    }
  }

})();

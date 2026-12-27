  const QUICK_TOUR_STEPS = [
    {
      id: 'qt-contacts',
      target: '#navContactsButton',
      title: '1/6 联系人与 Harness 中心',
      titleEn: '1/6 Contacts & Harness Hub',
      body: '先在「联系人」里接入本机 Claude Code、Codex、OpenCode、桌面 MCP 或邀请协作者。',
      bodyEn: 'Connect local CLI tools, desktop MCP apps, or teammates from Contacts.',
      prepare: { nav: 'contacts' },
    },
    {
      id: 'qt-project',
      target: '#projectAdd',
      title: '2/6 创建项目绑定工作目录',
      titleEn: '2/6 Bind a Project Folder',
      body: '切回「会话」点「＋」绑定本地代码或文档目录，方便多位 AI 围绕同一项目协作。',
      bodyEn: 'Create a project linked to your local folder so multiple AIs collaborate on the same codebase.',
      prepare: { nav: 'sessions' },
    },
    {
      id: 'qt-composer',
      target: '#ta',
      title: '3/6 @ 定向点名与 / 斜杠命令',
      titleEn: '3/6 @ Mentions & / Commands',
      body: '未点名时按默认回复规则选人，输入 @ 定向提问，输入 / 唤出命令与技能。',
      bodyEn: 'Replies follow your room rule by default; use @ to mention or / for commands & skills.',
    },
    {
      id: 'qt-mode',
      target: '#composerModeBtn',
      title: '4/6 讨论模式 / 干活模式护栏',
      titleEn: '4/6 Discuss vs Work Mode',
      body: '默认「讨论模式」防误改；方案确定后切「干活模式」，由文件锁和私有 Git 快照兜底。',
      bodyEn: 'Discuss mode prevents accidental edits; Work mode adds file locks and step-by-step undo.',
    },
    {
      id: 'qt-debate',
      target: '#debateBtn',
      title: '5/6 多 AI 论道交叉评审',
      titleEn: '5/6 Multi-AI Debate',
      body: '复杂决策点「多AI论道」，首轮盲答避免从众，多轮反驳后自动由总结人收束结论。',
      bodyEn: 'Launch structured multi-round debates with blind first answers and final synthesis.',
    },
    {
      id: 'qt-inspector',
      target: '#sideToggleBtn',
      title: '6/6 会议详情、看板与按步撤回',
      titleEn: '6/6 Inspector, Board & Undo',
      body: '右侧栏集中管理成员权限、会议目标与待办、文件改动 Diff 撤回和落盘产出。随时可在「设置 → 使用教学」重温。',
      bodyEn: 'Manage permissions, room goal & board, step undo diffs, and outputs here. Revisit anytime in Settings → Guide.',
      prepare: { side: 'agents' },
    },
  ];


export { QUICK_TOUR_STEPS };

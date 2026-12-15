#!/usr/bin/env python3
"""Build unified Round 7 overview & stress-test board (T1 vs T2)."""
from __future__ import annotations

import os
import sys

DIR = os.path.dirname(os.path.abspath(__file__))
R5_DIR = os.path.abspath(os.path.join(DIR, "..", "round5-penrose-gloss"))
R6_DIR = os.path.abspath(os.path.join(DIR, "..", "round6-penrose-glass"))
sys.path.insert(0, R6_DIR)

from build_round6_boards import BASE_CSS, load_inline_svg, load_wordmark  # noqa: E402

P1_PATH = os.path.join(R5_DIR, "p1-penrose-extruded.svg")
S1_PATH = os.path.join(R6_DIR, "s1-penrose-weave-glass.svg")

VARIANTS = [
    {
        "code": "T1",
        "file": "t1-penrose-silverglass.svg",
        "name": "纯净平面彭罗斯 A × 矿石镀银玻璃",
        "en": "Clean Pure-A Penrose × Mineral Silvered Glass",
        "struct": "A 上扩至 Y=44（+22px），14.5px 细斜边 + 17px 自然加宽横柱（零穿透），3D 液态黑铬 Y",
        "glass": "5.5px 天然矿石镀银玻璃倒角 + 双斜反光带 + 浅灰银镜透影",
        "note": "A 保持纯正三角平面折面，在 16–32px 小尺寸下线条最利落、折面反差最干脆，日常 UI 与 Dock 首选。",
    },
    {
        "code": "T2",
        "file": "t2-penrose-sapphireglass.svg",
        "name": "微立体金墙 A × 阶梯黑铬 Y × 蓝晶玻璃",
        "en": "3D-Extruded Pure-A × Stepped Y × Sapphire Crystal",
        "struct": "同尺寸上扩纯正 A 增加 4×3px 18K 金侧壁挤出 + 18px 横柱；Y 双臂增加平行阶梯镜面反光",
        "glass": "6.8px 蓝宝石晶体双倒角边框 + 高亮冷银镜底板 + 深透视重影",
        "note": "金属件与镀银镜牌均带真实三维厚度与冷暖双色反光，桌面端启动页、图标大图及高分屏质感拉满。",
    },
]

BOARD_CSS = """
.evo{
  display:flex;align-items:center;justify-content:space-between;gap:16px;
  background:#FFFFFF;border:1.5px solid #DCE6E0;border-radius:16px;padding:12px 22px;margin-bottom:20px;
}
.evo-step{display:flex;align-items:center;gap:14px;flex:1;min-width:0}
.evo-ico{width:64px;height:64px;border-radius:14px;background:#F2F7F4;border:1px solid #DCE6E0;display:flex;align-items:center;justify-content:center;flex-shrink:0}
.evo-ico svg{width:54px;height:54px;display:block}
.evo-step b{display:block;font-size:13.5px;color:#18302B;margin-bottom:2px}
.evo-step span{display:block;font-size:12px;color:#526B65;line-height:1.35}
.evo-arr{font-size:20px;font-weight:700;color:#8CA39C;flex-shrink:0}
.grid{display:grid;grid-template-columns:repeat(2,1fr);gap:24px;margin-bottom:20px}
.card{background:#FFFFFF;border:1.5px solid #DCE6E0;border-radius:20px;padding:20px 22px;display:flex;flex-direction:column;gap:14px}
.card-top{display:flex;align-items:center;justify-content:space-between}
.title-wrap{display:flex;align-items:center;gap:12px}
.badge{font-size:13px;font-weight:800;padding:4px 11px;border-radius:8px;background:#18302B;color:#FAF9F5;letter-spacing:0.04em}
.card-top h2{font-size:19px;font-weight:750;color:#18302B}
.en{font-size:12px;color:#526B65;display:block;margin-top:2px}
.stages{display:grid;grid-template-columns:1fr 1fr;gap:14px}
.stage{border-radius:14px;height:230px;display:flex;flex-direction:column;align-items:center;justify-content:center;position:relative;border:1px solid #DCE6E0}
.stage.light{background:#F2F7F4}
.stage.dark{background:#142328;border-color:#233940}
.stage .hero-svg{width:178px;height:178px;display:block}
.stage .cap{position:absolute;left:12px;top:10px;font-size:11px;font-weight:650;letter-spacing:0.04em;opacity:0.75}
.stage.light .cap{color:#18302B}
.stage.dark .cap{color:#F3F2E7}
.lockups{display:grid;grid-template-columns:1fr 1fr;gap:12px}
.lk{border-radius:12px;padding:10px 14px;display:flex;align-items:center;justify-content:space-between;border:1px solid #DCE6E0}
.lk.light{background:#F2F7F4;color:#18302B}
.lk.dark{background:#142328;border-color:#233940;color:#F3F2E7}
.lk-brand{display:flex;align-items:center;gap:9px}
.lk-brand .sm-svg{width:28px;height:28px;display:block}
.lk-brand .wm-svg{height:20px;width:auto;display:block}
.lk-tag{font-size:11px;opacity:0.7;font-weight:600}
.scales{display:flex;align-items:center;justify-content:space-between;background:#F7FAF8;border:1px solid #E3ECE7;border-radius:12px;padding:10px 16px}
.sc-group{display:flex;align-items:center;gap:18px}
.sc-item{display:flex;align-items:center;gap:7px;font-size:11.5px;color:#526B65;font-weight:600}
.sc-64{width:64px;height:64px;display:block}
.sc-32{width:32px;height:32px;display:block}
.sc-16{width:16px;height:16px;display:block}
.axes{display:flex;flex-direction:column;gap:6px;font-size:12.5px;color:#2E4640;line-height:1.45}
.ax b{display:inline-block;padding:1px 7px;border-radius:5px;background:#EBF2EE;color:#18302B;margin-right:7px;font-size:11.5px}
.note{font-size:12.5px;color:#415A53;line-height:1.45;padding-top:8px;border-top:1px dashed #DCE6E0}
.stress{
  display:grid;grid-template-columns:1.2fr 0.9fr 1.1fr;gap:18px;
}
.st-box{background:#FFFFFF;border:1.5px solid #DCE6E0;border-radius:16px;padding:14px 18px;display:flex;flex-direction:column;gap:10px}
.st-box h3{font-size:13.5px;font-weight:750;color:#18302B}
.dock{background:linear-gradient(135deg,#132126 0%,#1E323A 100%);border-radius:14px;padding:12px 18px;display:flex;align-items:center;justify-content:space-around}
.dock-item{display:flex;flex-direction:column;align-items:center;gap:5px;color:#DCE7EA;font-size:11.5px;font-weight:600}
.dock-item svg{width:48px;height:48px;display:block}
.gray-row{display:flex;align-items:center;justify-content:space-around;background:#F2F7F4;border-radius:12px;padding:10px 14px}
.gray-item{display:flex;align-items:center;gap:10px;font-size:12px;font-weight:650;color:#18302B;filter:grayscale(100%) contrast(1.05)}
.gray-item svg{width:54px;height:54px;display:block}
.tab-row{display:flex;flex-direction:column;gap:8px;justify-content:center}
.tab-pill{background:#EAEEF1;border:1px solid #D0D9DF;border-radius:8px;padding:6px 12px;display:flex;align-items:center;gap:8px;font-size:12px;color:#1E2A30;font-weight:600}
.tab-pill svg{width:16px;height:16px;display:block;flex-shrink:0}
"""


def build_board() -> str:
    evo_items = [
        ("Round 5 · P1", "旧紧缩 A 基准 · 内嵌较低", P1_PATH, "r5p1"),
        ("Round 6 · S1", "试探四穿插 · 横柱外穿出被否决", S1_PATH, "r6s1"),
        ("Round 7 · T1", "A 上扩零穿透 + 矿石镀银玻璃", os.path.join(DIR, "t1-penrose-silverglass.svg"), "r7t1"),
        ("Round 7 · T2", "微立体金墙 A + 阶梯 Y + 蓝晶玻璃", os.path.join(DIR, "t2-penrose-sapphireglass.svg"), "r7t2"),
    ]
    evo_parts = []
    for idx, (lbl, desc, path, pfx) in enumerate(evo_items):
        if idx > 0:
            evo_parts.append('<div class="evo-arr">→</div>')
        evo_parts.append(
            f'<div class="evo-step">'
            f'<div class="evo-ico">{load_inline_svg(path, pfx)}</div>'
            f'<div><b>{lbl}</b><span>{desc}</span></div>'
            f'</div>'
        )
    evo_html = "".join(evo_parts)

    cards_html = []
    for _i, v in enumerate(VARIANTS):
        svg_path = os.path.join(DIR, v["file"])
        c = v["code"].lower()
        cards_html.append(f"""
        <article class="card">
          <div class="card-top">
            <div class="title-wrap">
              <span class="badge">{v["code"]}</span>
              <div>
                <h2>{v["name"]}</h2>
                <span class="en">{v["en"]}</span>
              </div>
            </div>
          </div>
          <div class="stages">
            <div class="stage light">
              <span class="cap">浅色工作台 #F2F7F4</span>
              {load_inline_svg(svg_path, f"{c}-lt", "hero-svg")}
            </div>
            <div class="stage dark">
              <span class="cap">深色工作台 #142328</span>
              {load_inline_svg(svg_path, f"{c}-dk", "hero-svg")}
            </div>
          </div>
          <div class="lockups">
            <div class="lk light">
              <div class="lk-brand">
                {load_inline_svg(svg_path, f"{c}-lkl", "sm-svg")}
                {load_wordmark("#18302B", f"{c}-wml")}
              </div>
              <span class="lk-tag">Sidebar 28px</span>
            </div>
            <div class="lk dark">
              <div class="lk-brand">
                {load_inline_svg(svg_path, f"{c}-lkd", "sm-svg")}
                {load_wordmark("#F3F2E7", f"{c}-wmd")}
              </div>
              <span class="lk-tag">Dark 28px</span>
            </div>
          </div>
          <div class="scales">
            <div class="sc-group">
              <div class="sc-item">{load_inline_svg(svg_path, f"{c}-s64", "sc-64")}<span>64px</span></div>
              <div class="sc-item">{load_inline_svg(svg_path, f"{c}-s32", "sc-32")}<span>32px</span></div>
              <div class="sc-item">{load_inline_svg(svg_path, f"{c}-s16", "sc-16")}<span>16px</span></div>
            </div>
            <span class="lk-tag">多尺寸缩略校验</span>
          </div>
          <div class="axes">
            <div class="ax"><b>构型</b>{v["struct"]}</div>
            <div class="ax"><b>玻璃牌</b>{v["glass"]}</div>
          </div>
          <div class="note">{v["note"]}</div>
        </article>""")

    t1_path = os.path.join(DIR, "t1-penrose-silverglass.svg")
    t2_path = os.path.join(DIR, "t2-penrose-sapphireglass.svg")

    html = (
        """<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8"/>
<title>AnY Logo Round 7 - Clean Expanded Penrose A</title>
<style>
"""
        + BASE_CSS
        + BOARD_CSS
        + """
</style>
</head>
<body>
<main class="page">
  <header class="hdr">
    <div>
      <h1>AnY 客户端 Logo 第七轮 · 纯净上扩彭罗斯 A + 零穿透自然宽横柱 + 镀银玻璃牌</h1>
      <p>完全移除第六轮穿出 A 斜边的多余翼段，改为把 A 整体大幅向上扩大、减细斜边并加粗横柱，使横柱在纯正 A 内部自然拓宽</p>
    </div>
    <div class="hdr-meta">
      <span class="pill">60° 几何互锁</span>
      <span class="pill">零穿透纯正 A</span>
      <span class="pill">概念定稿二选一</span>
    </div>
  </header>
  <section class="evo">"""
        + evo_html
        + """</section>
  <section class="grid">"""
        + "".join(cards_html)
        + f"""</section>
  <section class="stress">
    <div class="st-box">
      <h3>桌面 Dock 实景预览（48px）</h3>
      <div class="dock">
        <div class="dock-item">{load_inline_svg(t1_path, "dk-t1")}<span>T1 矿石银玻</span></div>
        <div class="dock-item">{load_inline_svg(t2_path, "dk-t2")}<span>T2 蓝晶双棱</span></div>
      </div>
    </div>
    <div class="st-box">
      <h3>去色明度层次验证（Greyscale 54px）</h3>
      <div class="gray-row">
        <div class="gray-item">{load_inline_svg(t1_path, "gr-t1")}<span>T1 去色</span></div>
        <div class="gray-item">{load_inline_svg(t2_path, "gr-t2")}<span>T2 去色</span></div>
      </div>
    </div>
    <div class="st-box">
      <h3>浏览器 16×16 标签页缩略验证</h3>
      <div class="tab-row">
        <div class="tab-pill">{load_inline_svg(t1_path, "tb-t1")}<span>T1 · Cojam / AnY 工作台 (16px)</span></div>
        <div class="tab-pill">{load_inline_svg(t2_path, "tb-t2")}<span>T2 · Cojam / AnY 工作台 (16px)</span></div>
      </div>
    </div>
  </section>
</main>
</body>
</html>"""
    )
    out = os.path.join(DIR, "board-round7-overview.html")
    with open(out, "w", encoding="utf-8") as fh:
        fh.write(html)
    print("Wrote", out)
    return out


if __name__ == "__main__":
    build_board()

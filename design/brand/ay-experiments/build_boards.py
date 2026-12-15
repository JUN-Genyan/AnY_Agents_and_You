#!/usr/bin/env python3
"""Build self-contained HTML comparison & stress-test boards for the AnY logo experiments."""
from __future__ import annotations

import os
import re

DIR = os.path.dirname(os.path.abspath(__file__))
WORDMARK_PATH = os.path.abspath(os.path.join(DIR, "..", "..", "..", "static", "wordmark.svg"))

EXPERIMENTS = [
    {
        "code": "A",
        "file": "01-interlocked-ceramic.svg",
        "name": "交织釉陶",
        "en": "Interlocked Ceramic",
        "persp": "左A压Y · 右Y压A 穿插",
        "mat": "哑光釉陶 · 微高光倒角",
        "color": "深青玉 × 陶土朱红",
        "swatches": ["#268F86", "#E25E3D", "#52C4B9"],
        "note": "保留正交视角，通过左右交叉的上下互锁与定向接触影建立真实物理前后关系。",
    },
    {
        "code": "B",
        "file": "02-layered-glass.svg",
        "name": "叠透棱镜",
        "en": "Layered Glass",
        "persp": "双平面 Z 轴前后叠压",
        "mat": "半透彩色玻璃 · 边缘折射",
        "color": "晴空青 × 琥珀橙 → 靛紫交叠",
        "swatches": ["#2799B3", "#EE6136", "#4B5994"],
        "note": "精确裁剪交叉菱形并赋予减色混合靛紫与内部折射边，体现双系统透明叠合。",
    },
    {
        "code": "C",
        "file": "03-extruded-relief.svg",
        "name": "建筑浮雕",
        "en": "Extruded Relief",
        "persp": "2.5D 统一斜向挤出",
        "mat": "纯平三阶受光面（无渐变）",
        "color": "森林翠 × 焦糖铜",
        "swatches": ["#2B917E", "#ED8244", "#14453D"],
        "note": "A 向前景整体抬升并投射硬边几何影，上下双三角负空间镂空维持完全通透。",
    },
    {
        "code": "D",
        "file": "04-chiseled-metal.svg",
        "name": "精工切棱",
        "en": "Chiseled Titanium",
        "persp": "零轮廓偏移 · 内中脊折面",
        "mat": "CNC 切削钛银 × 烤漆珐琅",
        "color": "冷调钛银 × 焰红珐琅",
        "swatches": ["#C5D3DE", "#425462", "#E64427"],
        "note": "完全锁定外轮廓几何，靠精准中脊折面与冷暖材质反差拉开专业工具级精密感。",
    },
    {
        "code": "E",
        "file": "05-perspective-satin.svg",
        "name": "仰视丝缎",
        "en": "Low-Angle Satin",
        "persp": "单点微仰视 + A 前景浮起",
        "mat": "软丝缎微渐变 · 顶缘高光",
        "color": "深海钴青 × 落日杏橙",
        "swatches": ["#2B8CA8", "#F26842", "#95E6F6"],
        "note": "Y 底座收稳、双臂向上张开形成舞台透视，A 浮于前景投下双层软阴影，现代桌面感最强。",
    },
    {
        "code": "F",
        "file": "06-papercut-craft.svg",
        "name": "折纸留白",
        "en": "Papercut Craft",
        "persp": "真实镂空断缝 + 折痕暗面",
        "mat": "四色平涂版画（100分审计）",
        "color": "松石青 × 亮朱橙",
        "swatches": ["#257567", "#F46038", "#174D44"],
        "note": "以 5px 真实负空间切缝替代描边，兼顾单色剪影独立辨识度与 16px 极小尺寸清晰度。",
    },
]


def load_inline_svg(path: str, prefix: str, css_class: str = "") -> str:
    raw = open(path, encoding="utf-8").read().strip()
    raw = re.sub(r"<\?xml[^>]*\?>|<!DOCTYPE[^>]*>", "", raw, flags=re.I)
    raw = re.sub(r'\bid="([^"]+)"', lambda m: f'id="{prefix}-{m.group(1)}"', raw)
    raw = re.sub(r"url\(#([^)]+)\)", lambda m: f"url(#{prefix}-{m.group(1)})", raw)
    raw = re.sub(r'(xlink:href|href)="#([^"]+)"', lambda m: f'{m.group(1)}="#{prefix}-{m.group(2)}"', raw)
    if css_class:
        raw = re.sub(r"<svg\b", f'<svg class="{css_class}"', raw, count=1)
    return raw


def load_wordmark(color: str, prefix: str) -> str:
    raw = open(WORDMARK_PATH, encoding="utf-8").read().strip()
    raw = raw.replace("#18302B", color)
    raw = re.sub(r'\bid="([^"]+)"', lambda m: f'id="{prefix}-{m.group(1)}"', raw)
    raw = re.sub(r"<svg\b", '<svg class="wm-svg"', raw, count=1)
    return raw


BASE_CSS = """
*{box-sizing:border-box;margin:0;padding:0}
body{
  background:#FAF9F5;
  color:#18302B;
  font-family:"PingFang SC","Microsoft YaHei UI","Segoe UI",system-ui,sans-serif;
  -webkit-font-smoothing:antialiased;
}
.page{width:1800px;padding:42px 52px 46px}
.hdr{display:flex;align-items:flex-end;justify-content:space-between;padding-bottom:22px;border-bottom:1.5px solid #DCE6E0;margin-bottom:26px}
.hdr h1{font-size:32px;font-weight:750;letter-spacing:-0.02em;color:#18302B}
.hdr p{margin-top:6px;font-size:15px;color:#526B65}
.hdr-meta{display:flex;gap:10px;align-items:center}
.pill{font-size:12.5px;font-weight:600;padding:6px 12px;border-radius:999px;background:#EDF4F0;border:1px solid #DCE6E0;color:#18302B}
"""


def build_overview() -> str:
    base_svg = os.path.join(DIR, "00-current-baseline.svg")
    cards_html = []
    for i, exp in enumerate(EXPERIMENTS):
        svg_path = os.path.join(DIR, exp["file"])
        swatches = "".join(f'<span class="sw" style="background:{c}" title="{c}"></span>' for c in exp["swatches"])
        cards_html.append(f"""
        <article class="card">
          <div class="card-top">
            <div class="title-wrap">
              <span class="badge">{exp["code"]}</span>
              <div>
                <h2>{exp["name"]} <span class="en">{exp["en"]}</span></h2>
              </div>
            </div>
            <div class="swatches">{swatches}</div>
          </div>
          <div class="axes">
            <span class="ax"><b>透视</b>{exp["persp"]}</span>
            <span class="ax"><b>材质</b>{exp["mat"]}</span>
            <span class="ax"><b>配色</b>{exp["color"]}</span>
          </div>
          <div class="stage-row">
            <div class="stage light">
              <span class="st-lbl">浅色侧栏 #F2F7F4</span>
              {load_inline_svg(svg_path, f"ov-l-{i}", "mark-lg")}
            </div>
            <div class="stage dark">
              <span class="st-lbl">深色侧栏 #142328</span>
              {load_inline_svg(svg_path, f"ov-d-{i}", "mark-md")}
            </div>
          </div>
          <div class="mid-row">
            <div class="lockups">
              <div class="lk light">
                {load_inline_svg(svg_path, f"lk-l-{i}", "mark-28")}
                {load_wordmark("#18302B", f"wm-l-{i}")}
              </div>
              <div class="lk dark">
                {load_inline_svg(svg_path, f"lk-d-{i}", "mark-28")}
                {load_wordmark("#F3F2E7", f"wm-d-{i}")}
              </div>
            </div>
            <div class="scales">
              <div class="sc">{load_inline_svg(svg_path, f"sc64-{i}", "mark-64")}<span>64px</span></div>
              <div class="sc">{load_inline_svg(svg_path, f"sc32-{i}", "mark-32")}<span>32px</span></div>
              <div class="sc">{load_inline_svg(svg_path, f"sc16-{i}", "mark-16")}<span>16px</span></div>
            </div>
          </div>
          <p class="note">{exp["note"]}</p>
        </article>
        """)

    html = """<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<title>AnY 客户端标志深化试验</title>
<style>
""" + BASE_CSS + """
.baseline{
  display:flex;align-items:center;justify-content:space-between;gap:24px;
  background:#FFFFFF;border:1.5px solid #DCE6E0;border-radius:16px;padding:16px 24px;margin-bottom:24px;
}
.base-left{display:flex;align-items:center;gap:18px}
.base-tag{font-size:12px;font-weight:700;padding:4px 10px;border-radius:6px;background:#E2EEE9;color:#18302B;letter-spacing:.03em}
.base-title{font-size:16px;font-weight:700;color:#18302B}
.base-diag{font-size:13.5px;color:#526B65;margin-top:3px}
.base-samples{display:flex;align-items:center;gap:14px}
.base-box{width:88px;height:88px;border-radius:12px;display:grid;place-items:center;border:1px solid #DCE6E0}
.base-box.light{background:#F2F7F4}
.base-box.dark{background:#142328;border-color:#284148}
.base-box svg{width:64px;height:64px}
.grid{display:grid;grid-template-columns:repeat(3,1fr);gap:24px}
.card{
  background:#FFFFFF;border:1.5px solid #DCE6E0;border-radius:18px;padding:20px 22px;
  display:flex;flex-direction:column;gap:14px;box-shadow:0 2px 10px rgba(24,48,43,.04);
}
.card-top{display:flex;align-items:center;justify-content:space-between;gap:10px}
.title-wrap{display:flex;align-items:center;gap:10px}
.badge{
  width:30px;height:30px;border-radius:9px;background:#18302B;color:#FAF9F5;
  display:grid;place-items:center;font-weight:750;font-size:14px;flex:none;
}
.card h2{font-size:18px;font-weight:700;color:#18302B;line-height:1.2}
.card h2 .en{font-size:12.5px;font-weight:500;color:#758C86;margin-left:6px}
.swatches{display:flex;gap:5px}
.sw{width:13px;height:13px;border-radius:50%;border:1px solid rgba(0,0,0,.1)}
.axes{display:flex;flex-wrap:wrap;gap:6px;min-height:54px;align-content:flex-start}
.ax{font-size:11.5px;color:#39524C;background:#F2F7F4;border:1px solid #DCE6E0;border-radius:6px;padding:3px 8px}
.ax b{color:#18302B;margin-right:5px;font-weight:650}
.stage-row{display:grid;grid-template-columns:1.55fr 1fr;gap:12px}
.stage{position:relative;border-radius:13px;height:224px;display:grid;place-items:center;border:1px solid #DCE6E0}
.stage.light{background:#F2F7F4}
.stage.dark{background:#142328;border-color:#284148}
.st-lbl{position:absolute;top:9px;left:11px;font-size:10.5px;font-weight:600;opacity:.65}
.stage.light .st-lbl{color:#526B65}
.stage.dark .st-lbl{color:#9BB6B4}
.mark-lg{width:176px;height:176px}
.mark-md{width:116px;height:116px}
.mid-row{display:flex;align-items:center;justify-content:space-between;gap:12px;padding:10px 0 6px;border-top:1px solid #EDF4F0;border-bottom:1px solid #EDF4F0}
.lockups{display:flex;flex-direction:column;gap:7px}
.lk{display:flex;align-items:center;gap:9px;padding:6px 11px;border-radius:9px;border:1px solid #DCE6E0}
.lk.light{background:#F2F7F4}
.lk.dark{background:#142328;border-color:#284148}
.mark-28{width:28px;height:28px;flex:none}
.wm-svg{width:54px;height:auto;display:block}
.scales{display:flex;align-items:flex-end;gap:14px}
.sc{display:flex;flex-direction:column;align-items:center;gap:5px}
.sc span{font-size:10.5px;color:#758C86;font-family:ui-monospace,Consolas,monospace}
.mark-64{width:64px;height:64px}
.mark-32{width:32px;height:32px}
.mark-16{width:16px;height:16px}
.note{font-size:13px;line-height:1.5;color:#526B65;min-height:39px}
</style>
</head>
<body>""" + f"""
<div class="page">
  <header class="hdr">
    <div>
      <h1>AnY 客户端标志深化试验</h1>
      <p>保留「Y 托 A / ∀」位置与构成关系 · 在透视空间、材质质感与色彩系统三轴展开 6 组探索（非最终锁稿，供选型与混搭）</p>
    </div>
    <div class="hdr-meta">
      <span class="pill">256×256 精确 60° 等边骨架</span>
      <span class="pill">浅色 #F2F7F4 / 深色 #142328 双环境实测</span>
    </div>
  </header>

  <section class="baseline">
    <div class="base-left">
      <span class="base-tag">CURRENT BASELINE</span>
      <div>
        <div class="base-title">当前现版 · static/logo-collaboration.svg</div>
        <div class="base-diag">位置关系与 ∀/A 双关识别成立；局限在于纯平面叠放缺乏纵深、10 处斜边微偏离 60°、双色明度在深色端略平。</div>
      </div>
    </div>
    <div class="base-samples">
      <div class="base-box light">{load_inline_svg(base_svg, "base-l")}</div>
      <div class="base-box dark">{load_inline_svg(base_svg, "base-d")}</div>
      <div class="lk light">
        {load_inline_svg(base_svg, "base-lk-l", "mark-28")}
        {load_wordmark("#18302B", "base-wm-l")}
      </div>
      <div class="lk dark">
        {load_inline_svg(base_svg, "base-lk-d", "mark-28")}
        {load_wordmark("#F3F2E7", "base-wm-d")}
      </div>
    </div>
  </section>

  <main class="grid">
    {''.join(cards_html)}
  </main>
</div>
</body>
</html>"""
    out = os.path.join(DIR, "board-overview.html")
    with open(out, "w", encoding="utf-8") as fh:
        fh.write(html)
    return out


def build_stress_test() -> str:
    cols = [{"code": "现版", "name": "当前现版", "file": "00-current-baseline.svg"}] + [
        {"code": e["code"], "name": e["name"], "file": e["file"]} for e in EXPERIMENTS
    ]

    col_headers = "".join(f'<div class="col-hd"><span class="b">{c["code"]}</span>{c["name"]}</div>' for c in cols)

    app_tiles = []
    grey_cells = []
    mono_cells = []
    tab_cells = []

    for i, c in enumerate(cols):
        p = os.path.join(DIR, c["file"])
        app_tiles.append(f"""
        <div class="cell">
          <div class="tile-pair">
            <div class="tile light">{load_inline_svg(p, f"tile-l-{i}", "t-svg")}</div>
            <div class="tile dark">{load_inline_svg(p, f"tile-d-{i}", "t-svg")}</div>
          </div>
        </div>""")
        grey_cells.append(f"""
        <div class="cell">
          <div class="grey-box">{load_inline_svg(p, f"gr-{i}", "m64 grey")}</div>
        </div>""")
        mono_cells.append(f"""
        <div class="cell">
          <div class="mono-box">{load_inline_svg(p, f"mn-{i}", "m64 mono")}</div>
        </div>""")
        tab_cells.append(f"""
        <div class="cell tabs">
          <div class="tab light">{load_inline_svg(p, f"tb-l-{i}", "m16")}<span>AnY — 会议室</span></div>
          <div class="tab dark">{load_inline_svg(p, f"tb-d-{i}", "m16")}<span>AnY — 会议室</span></div>
        </div>""")

    html = f"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<title>AnY 客户端标志压力测试</title>
<style>
{BASE_CSS}
.row-card{{
  background:#FFFFFF;border:1.5px solid #DCE6E0;border-radius:16px;padding:20px 24px;margin-bottom:20px;
}}
.row-title{{display:flex;align-items:baseline;justify-content:space-between;margin-bottom:14px}}
.row-title h2{{font-size:17px;font-weight:700;color:#18302B}}
.row-title span{{font-size:12.5px;color:#526B65}}
.cols{{display:grid;grid-template-columns:repeat(7,1fr);gap:16px;align-items:center}}
.col-hd{{text-align:center;font-size:13.5px;font-weight:700;color:#18302B;display:flex;align-items:center;justify-content:center;gap:6px;padding-bottom:6px}}
.col-hd .b{{font-size:11px;padding:2px 7px;border-radius:6px;background:#18302B;color:#FAF9F5}}
.cell{{display:flex;justify-content:center;align-items:center}}
.tile-pair{{display:flex;gap:12px}}
.tile{{width:82px;height:82px;border-radius:18px;display:grid;place-items:center;box-shadow:0 4px 12px rgba(24,48,43,.09)}}
.tile.light{{background:#FCFBF7;border:1.5px solid #DCE6E0}}
.tile.dark{{background:#132328;border:1.5px solid #284148}}
.t-svg{{width:56px;height:56px}}
.grey-box,.mono-box{{width:120px;height:96px;border-radius:12px;background:#F2F7F4;border:1px solid #DCE6E0;display:grid;place-items:center}}
.m64{{width:68px;height:68px}}
.grey{{filter:grayscale(1)}}
.mono{{filter:brightness(0) saturate(100%)}}
.tabs{{flex-direction:column;gap:10px}}
.tab{{
  width:100%;display:flex;align-items:center;gap:8px;padding:9px 11px;border-radius:10px;font-size:12px;font-weight:600;
}}
.tab.light{{background:#FFFFFF;border:1px solid #DCE6E0;color:#18302B;box-shadow:0 2px 6px rgba(24,48,43,.05)}}
.tab.dark{{background:#192C32;border:1px solid #284148;color:#F3F2E7}}
.m16{{width:16px;height:16px;flex:none}}
.tab span{{white-space:nowrap;overflow:hidden;text-overflow:ellipsis}}
</style>
</head>
<body>
<div class="page">
  <header class="hdr">
    <div>
      <h1>AnY 客户端标志压力测试</h1>
      <p>横向对比现版与 A–F 在桌面 App 图标容器、去色灰度明度分离、纯单色外轮廓剪影以及 16px 实测下的表现</p>
    </div>
    <div class="hdr-meta">
      <span class="pill">App 图标 22% 圆角</span>
      <span class="pill">16px 标签页实测</span>
    </div>
  </header>

  <section class="row-card">
    <div class="row-title">
      <h2>1 · 桌面端 App 图标容器实测（浅色 #FCFBF7 / 深色 #132328）</h2>
      <span>检查色彩边缘是否吃进深色底、立体投影与 22% 圆角框是否融洽</span>
    </div>
    <div class="cols" style="margin-bottom:10px">{col_headers}</div>
    <div class="cols">{''.join(app_tiles)}</div>
  </section>

  <section class="row-card">
    <div class="row-title">
      <h2>2 · 灰度明度分离度测试（去色后 A 与 Y 是否仍能凭亮度区分）</h2>
      <span>现版红绿在灰度下亮度过于接近；A–F 通过受光面、穿插影或明度差拉开了层次</span>
    </div>
    <div class="cols">{''.join(grey_cells)}</div>
  </section>

  <section class="row-card">
    <div class="row-title">
      <h2>3 · 纯单色外剪影测试（完全压平为单一墨色时的可识别度）</h2>
      <span>可见无负空间缝的叠加方案在单色下会糊成一团，而 F（折纸留白）凭真实 5px 切缝仍保持完整 A+Y 识别</span>
    </div>
    <div class="cols">{''.join(mono_cells)}</div>
  </section>

  <section class="row-card" style="margin-bottom:0">
    <div class="row-title">
      <h2>4 · 16px 浏览器标签页 / 极小图标实测</h2>
      <span>直接检验 16×16 真实像素下的清晰度与中心三角镂空是否糊死</span>
    </div>
    <div class="cols">{''.join(tab_cells)}</div>
  </section>
</div>
</body>
</html>"""
    out = os.path.join(DIR, "board-stress-test.html")
    with open(out, "w", encoding="utf-8") as fh:
        fh.write(html)
    return out


def main() -> None:
    p1 = build_overview()
    p2 = build_stress_test()
    print(f"Wrote {p1}")
    print(f"Wrote {p2}")


if __name__ == "__main__":
    main()

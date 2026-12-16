# -*- coding: utf-8 -*-
"""Math rendering in the message markdown pipeline (KaTeX-backed).

Covers the regression where LaTeX output from agents (common in debates) was
shown as raw backslash commands instead of rendered math."""
from pathlib import Path
import shutil
import subprocess
import unittest

ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(shutil.which('node'), 'Node is required for frontend unit tests')
class MathRenderingTests(unittest.TestCase):
    def run_node(self, script):
        result = subprocess.run(
            ['node', '-e', script],
            cwd=ROOT,
            capture_output=True,
            text=True,
            encoding='utf-8',
            errors='replace',
            timeout=20,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_math_pipeline(self):
        self.run_node(r"""
const fs = require('fs'), vm = require('vm'), assert = require('assert/strict');
const chatSrc = fs.readFileSync('static/app-chat.js', 'utf8');
const part = chatSrc.slice(chatSrc.indexOf('function highlightCode'), chatSrc.indexOf('function fmtSize'));
const katexSrc = fs.readFileSync('static/vendor/katex/katex.min.js', 'utf8');
const ctx = vm.createContext({
  esc: s => String(s).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;'),
});
vm.runInContext(katexSrc, ctx);
assert.ok(ctx.katex && typeof ctx.katex.renderToString === 'function', 'vendored katex must load in isolation');
vm.runInContext(part, ctx);

// 1. 行首 \[…\] 展示公式：渲染成 katex-display，可见部分不再裸露反斜杠命令
//（katex 会把源码收进不可见的 <annotation> 无障碍注释，检查前先剥掉）
const visible = s => s.replace(/<annotation[\s\S]*?<\/annotation>/g, '');
let html = ctx.render('原因如下：\n\\[\nf(x_1)=f(x_2)\n\\Rightarrow D_{\\mathrm{TV}}\\big[P(Y\\mid do(x_1),u)\\big]\\leq\\varepsilon\n\\]\n说人话就是换成员。', true);
assert.match(html, /katex-display/, 'display math must render in display mode');
assert.ok(!visible(html).includes('\\Rightarrow'), 'raw backslash commands must not leak: ' + visible(html).slice(0, 400));
assert.ok(!visible(html).includes('\\['), 'display delimiters must not leak');
assert.ok(html.includes('说人话就是换成员'), 'surrounding text preserved');

// 2. $$…$$ 单行展示公式
html = ctx.render('结论：\n$$E=mc^2$$\n完。', true);
assert.match(html, /katex-display/);
assert.ok(!html.includes('$$'), 'no raw $$ remains');

assert.match(ctx.render('标题\r\n$$x^2$$\r\n结束', true), /katex-display/);
html = ctx.render('[<b> $x$](https://example.test)', true);
assert.match(html, /<a href="https:\/\/example.test"[^>]*>&lt;b&gt; <span class="katex">/);
assert.ok(!html.includes('\u0000'));

// 3. 行内 \(…\) 公式
html = ctx.render('设 \\(x\\) 是所有成员的详细状态。', true);
assert.match(html, /class="katex"/, 'inline math must render');
assert.ok(!html.includes('\\(x\\)'), 'raw inline delimiters must not leak');
assert.ok(!html.includes('katex-display'), 'inline math must not become display math');

// 4. 行内 $…$ 公式
html = ctx.render('满足 $x^2+y^2=z^2$ 时成立。', true);
assert.match(html, /class="katex"/);
assert.ok(!html.includes('$x^2'), 'raw dollar math must not leak');

// 5. 金额不误判：$5 和 $10 保持字面
html = ctx.render('预算 $5 到 $10 就够了', true);
assert.ok(!html.includes('class="katex"'), 'currency must not render as math: ' + html);
assert.ok(html.includes('$5'), 'currency text preserved');

// 6. 行内代码里的公式写法保持字面
html = ctx.render('写法是 `\\(x\\)` 就这样', true);
assert.ok(!html.includes('class="katex"'), 'code span must not render math');
assert.match(html, /<code>\\\(x\\\)<\/code>/, 'code span keeps raw latex');

// 7. 围栏代码块里的公式写法保持字面
html = ctx.render('```\n\\[x^2\\]\n```', true);
assert.ok(!html.includes('class="katex"'), 'fenced code must not render math');

// 8. 非法公式回退为原文（转义后的普通文字）
html = ctx.render('坏了 \\(\\badcommand{x}\\) 咋办', true);
assert.ok(!html.includes('class="katex"'), 'invalid latex must not render');
assert.ok(html.includes('badcommand'), 'invalid latex falls back to readable source');

// 9. 行首以外的 \\[ 不算展示公式
html = ctx.render('见 \\[x\\] 这个写法', true);
assert.ok(!html.includes('katex-display'), 'mid-line bracket must not become display math');

// 10. 普通文本的 HTML 转义不受公式管线影响
html = ctx.render('a <b> & "c"', true);
assert.ok(html.includes('&lt;b&gt;'), 'html still escaped');
assert.ok(!html.includes('<b>'), 'no raw html injection');

// 11. 展示公式独占一行时不包在 <p> 里
html = ctx.render('前文\n\\[x\\]\n后文', true);
assert.ok(!/<p>\s*<span class="katex-display">/.test(html), 'display math should be a bare block');

// 12. $x$ 单字符公式
html = ctx.render('变量 $x$ 很小', true);
assert.match(html, /class="katex"/);

// 13. \\r\\n 换行的消息里展示公式同样生效
html = ctx.render('前文\r\n\\[x^2\\]\r\n后文', true);
assert.match(html, /katex-display/, 'CRLF text must render display math');

// 14. 加粗里的行内公式：公式先提取，加粗仍然生效
html = ctx.render('**重要：$x^2$ 成立**', true);
assert.match(html, /<strong>/, 'bold still applies');
assert.match(html, /class="katex"/, 'math inside emphasis renders');
""")

    def test_math_pipeline_degrades_without_katex(self):
        self.run_node(r"""
const fs = require('fs'), vm = require('vm'), assert = require('assert/strict');
const chatSrc = fs.readFileSync('static/app-chat.js', 'utf8');
const part = chatSrc.slice(chatSrc.indexOf('function highlightCode'), chatSrc.indexOf('function fmtSize'));
const ctx = vm.createContext({
  esc: s => String(s).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;'),
});
vm.runInContext(part, ctx);
// katex 未加载时：公式保持原文、其余 markdown 正常
const html = ctx.render('设 \\(x\\) 是状态。\n\\[x^2\\]\n**加粗**', true);
assert.ok(!/katex/.test(html), 'no katex markup without the library');
assert.ok(html.includes('\\(x\\)'), 'inline source preserved for graceful degradation');
assert.ok(html.includes('<strong>加粗</strong>'), 'markdown still works');
""")

    def test_katex_vendor_files_present_and_licensed(self):
        vendor = ROOT / 'static' / 'vendor' / 'katex'
        self.assertTrue((vendor / 'katex.min.js').is_file())
        self.assertTrue((vendor / 'katex.min.css').is_file())
        self.assertTrue((vendor / 'LICENSE').is_file())
        fonts = list((vendor / 'fonts').glob('*.woff2'))
        self.assertGreaterEqual(len(fonts), 18, 'woff2 font families must ship with the renderer')
        css = (vendor / 'katex.min.css').read_text(encoding='utf-8')
        self.assertIn('fonts/KaTeX_Main-Regular.woff2', css)

    def test_index_loads_katex_before_chat_script(self):
        html = (ROOT / 'index.html').read_text(encoding='utf-8')
        css_pos = html.find('vendor/katex/katex.min.css')
        self.assertIn('type="module" src="/static/app/main.js"', html)
        entry = (ROOT / 'static/app/main.js').read_text(encoding='utf-8')
        js_pos = entry.find('vendor/katex/katex.min.js')
        chat_pos = entry.find('../app-chat.js')
        self.assertGreater(css_pos, 0, 'index.html must reference the katex stylesheet')
        self.assertGreater(js_pos, 0, 'main.js must import the katex script')
        self.assertGreater(chat_pos, js_pos, 'katex must load before the chat renderer')

    def test_nested_static_assets_served_and_traversal_rejected(self):
        import urllib.error
        import urllib.request

        import test_multiroom as support  # 复用它的隔离实例

        def fetch(path):
            req = urllib.request.Request(
                "http://127.0.0.1:%d%s" % (support.PORT, path),
                headers={"X-RT-Token": support.web.RT_TOKEN})
            try:
                with urllib.request.urlopen(req) as r:
                    return r.status, r.headers.get("Content-Type"), len(r.read())
            except urllib.error.HTTPError as e:
                return e.code, e.headers.get("Content-Type") if e.headers else None, 0

        status, ctype, size = fetch("/static/vendor/katex/katex.min.js")
        self.assertEqual(status, 200)
        self.assertIn("javascript", ctype or "")
        self.assertGreater(size, 100000)
        status, ctype, size = fetch("/static/vendor/katex/fonts/KaTeX_Main-Regular.woff2")
        self.assertEqual(status, 200)
        self.assertEqual(ctype, "font/woff2")
        self.assertGreater(size, 1000)
        for evil in ("/static/../bridge/web.py", "/static/vendor/../../bridge/web.py",
                     "/static//app-chat.js", "/static/./app-chat.js"):
            status, _ctype, _size = fetch(evil)
            self.assertNotEqual(status, 200, evil)

    def test_electron_shell_static_route_allows_nested_vendor_paths(self):
        main = (ROOT / 'desktop_electron' / 'main.cjs').read_text(encoding='utf-8')
        self.assertIn("part !== '..'", main, 'electron static route must reject traversal segments')
        self.assertIn(r'/^\/static\/[\w.\-/]+$/', main, 'electron static route must allow nested paths')


if __name__ == '__main__':
    unittest.main()

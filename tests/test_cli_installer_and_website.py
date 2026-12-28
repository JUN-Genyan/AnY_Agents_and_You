"""Verify CLI bootstrap scripts, macOS DMG packaging config, and download page wiring."""
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import importlib.util
import io
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
from threading import Thread
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location('any_cli_installer', ROOT / 'website' / 'install-cli.py')
INSTALLER = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(INSTALLER)


class CliInstallerAndWebsiteTests(unittest.TestCase):
    def test_shell_scripts_use_lf_line_endings(self):
        for rel in ('packaging/build_macos.sh', 'website/install-cli.sh'):
            raw = (ROOT / rel).read_bytes()
            self.assertNotIn(b'\r', raw, f'{rel} must use LF line endings')

    @unittest.skipUnless(shutil.which('powershell') or shutil.which('pwsh'), 'powershell is needed for the syntax parse test')
    def test_powershell_installer_parses_without_syntax_errors(self):
        ps1 = ROOT / 'website' / 'install-cli.ps1'
        script = (
            "$tokens=$null; $errors=$null; "
            f"[void][System.Management.Automation.Language.Parser]::ParseFile('{ps1}', [ref]$tokens, [ref]$errors); "
            "if ($errors.Count) { $errors | ForEach-Object { Write-Error $_.Message }; exit 1 }"
        )
        shell_exe = shutil.which('powershell') or shutil.which('pwsh')
        res = subprocess.run([shell_exe, '-NoProfile', '-Command', script], capture_output=True, text=True)
        self.assertEqual(res.returncode, 0, res.stderr + res.stdout)

    def test_download_page_exposes_dmg_and_curl_irm_commands(self):
        html = (ROOT / 'website' / 'download.html').read_text(encoding='utf-8')
        index_html = (ROOT / 'website' / 'index.html').read_text(encoding='utf-8')
        self.assertIn('https://get.microsoft.com/installer/download/9NZST5K4R2LT', html)
        self.assertIn('https://apps.microsoft.com/detail/9NZST5K4R2LT', html)
        self.assertIn('https://get.microsoft.com/installer/download/9NZST5K4R2LT', index_html)
        self.assertNotIn('AnY-Setup-', html)
        self.assertNotIn('AnY-Portable-', html)
        self.assertNotIn('AnY-Setup-', index_html)
        self.assertNotIn('AnY-Portable-', index_html)
        self.assertNotIn('data-dl-target="win-setup"', html)
        self.assertNotIn('data-dl-target="win-setup"', index_html)
        self.assertIn('downloads/AnY-macOS-arm64.dmg', html)
        self.assertIn('downloads/AnY-macOS-x86_64.dmg', html)
        self.assertIn('install-cli.sh', html)
        self.assertIn('install-cli.ps1', html)
        self.assertIn('data-platform="cmd"', html)
        self.assertIn('data-cmd-command=', html)
        self.assertIn('powershell -NoProfile -ExecutionPolicy Bypass -Command "irm https://jun-genyan.github.io/AnY_Agents_and_You/install-cli.ps1 | iex"', html)
        self.assertIn('data-install-guide', html)
        self.assertIn('data-wechat-banner', html)

    def test_install_cli_print_launcher_writes_launcher_and_handles_uv_fallback(self):
        buf = io.BytesIO()
        with tarfile.open(fileobj=buf, mode='w:gz') as tar:
            payload = b'[project]\nname="ai-bridge-room"\nversion="0.0.1"\n'
            info = tarfile.TarInfo('AnY-CLI/pyproject.toml')
            info.size = len(payload)
            tar.addfile(info, io.BytesIO(payload))
        bundle = buf.getvalue()
        commit = 'a' * 40
        manifest = json.dumps({'commit': commit, 'sha256': hashlib.sha256(bundle).hexdigest(), 'size': len(bundle)}).encode()

        def fake_download(path, _limit):
            if path == 'cli/current.json':
                return manifest
            if path == f'cli/any-cli-{commit}.tar.gz':
                return bundle
            raise AssertionError(path)

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / 'cli'

            def fake_run(cmd, **kwargs):
                self.assertIs(kwargs.get('stdout'), INSTALLER.sys.stderr)
                if cmd[1:3] == ['-m', 'venv']:
                    raise subprocess.CalledProcessError(1, cmd)
                if Path(cmd[0]).name.startswith('uv') and cmd[1] == 'venv':
                    interp = INSTALLER.python_in(Path(cmd[-1]).parent)
                    interp.parent.mkdir(parents=True, exist_ok=True)
                    interp.write_text('stub', encoding='utf-8')
                return subprocess.CompletedProcess(cmd, 0)

            stdout = io.StringIO()
            with patch.object(INSTALLER, 'download', side_effect=fake_download), \
                 patch.object(INSTALLER, '_find_uv', return_value='uv'), \
                 patch.object(INSTALLER.subprocess, 'run', side_effect=fake_run), \
                 patch.dict(INSTALLER.os.environ, {'ANY_CLI_INSTALL_DIR': str(root)}), \
                 patch('sys.stdout', stdout):
                rc = INSTALLER.main(['--print-launcher'])
            self.assertEqual(rc, 0)
            launcher = Path(stdout.getvalue().strip())
            self.assertTrue(launcher.is_file())
            self.assertEqual(launcher.parent, root.resolve())
            self.assertIn('-I -X utf8 -m bridge.cli', launcher.read_text(encoding='utf-8'))

    def test_shell_installer_requires_working_venv_and_pip(self):
        script = (ROOT / 'website' / 'install-cli.sh').read_text(encoding='utf-8')
        self.assertIn('import sys, venv, ensurepip', script)
        self.assertIn('-m venv "$probe_dir"', script)
        self.assertIn('-m pip --version', script)

    @unittest.skipUnless(sys.platform == 'win32', 'Windows cmd.exe check')
    def test_cmd_install_command_executes_via_cmd_exe(self):
        html = (ROOT / 'website' / 'download.html').read_text(encoding='utf-8')
        match = re.search(r"data-cmd-command='([^']+)'", html)
        self.assertIsNotNone(match)

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b"Write-Output 'cmd-bridge-ok'")

            def log_message(self, *_args):
                pass

        server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        Thread(target=server.serve_forever, daemon=True).start()
        try:
            cmd = match.group(1).replace(
                'https://jun-genyan.github.io/AnY_Agents_and_You/install-cli.ps1',
                f'http://127.0.0.1:{server.server_port}/install-cli.ps1',
            )
            res = subprocess.run(f'cmd.exe /c {cmd}', capture_output=True, text=True)
            self.assertEqual(res.returncode, 0, res.stderr + res.stdout)
            self.assertIn('cmd-bridge-ok', res.stdout)
        finally:
            server.shutdown()
            server.server_close()

    def test_website_cli_docs_page_structure_and_command_completeness(self):
        cli_html_path = ROOT / 'website' / 'cli.html'
        self.assertTrue(cli_html_path.is_file(), 'website/cli.html must exist')
        html = cli_html_path.read_text(encoding='utf-8')
        for marker in (
            'id="quickstart"',
            'id="tui"',
            'id="slash-commands"',
            'id="subcommands"',
            'id="workflows"',
            'id="scripting"',
            'id="env"',
            'id="troubleshooting"',
            'data-doc-search',
            'data-doc-nav',
            'data-copy-code',
        ):
            self.assertIn(marker, html, f'Missing marker {marker} in website/cli.html')

        # Code-to-docs completeness: every TUI slash command in bridge/terminal_input.py
        if str(ROOT) not in sys.path:
            sys.path.insert(0, str(ROOT))
        from bridge.terminal_input import COMMANDS
        for name in COMMANDS:
            self.assertIn(f'/{name}', html, f'TUI slash command /{name} missing from website/cli.html')

        # Every top-level CLI subcommand in bridge/cli.py
        for subcmd in (
            'any open', 'any serve', 'any rooms', 'any send', 'any messages',
            'any contact', 'any room', 'any device', 'any network',
            'any connect', 'any hosts', 'any use', 'any join', 'any leave',
            'any guest', 'any member', 'any login', 'any logout', 'any account',
            'any agents', 'any doctor', 'any update', 'any status', 'any settings',
        ):
            self.assertIn(subcmd, html, f'CLI subcommand `{subcmd}` missing from website/cli.html')

        site_js = (ROOT / 'website' / 'site.js').read_text(encoding='utf-8')
        self.assertIn('data-copy-code', site_js)
        self.assertIn('data-doc-row', site_js)
        self.assertIn('origLabel', site_js)
        self.assertIn('local_only', html)
        self.assertNotIn('any network mode &lt;local|', html)
        self.assertIn(f'{len(COMMANDS)} 条斜杠命令', (ROOT / 'website' / 'support.html').read_text(encoding='utf-8'))

    def test_website_pages_and_docs_cross_link_cli_html(self):
        for page in ('index.html', 'capabilities.html', 'support.html', 'download.html', 'mcp.html'):
            content = (ROOT / 'website' / page).read_text(encoding='utf-8')
            self.assertIn('cli.html', content, f'website/{page} must link to cli.html')
        cli_md = (ROOT / 'docs' / 'CLI.md').read_text(encoding='utf-8')
        self.assertIn('https://jun-genyan.github.io/AnY_Agents_and_You/cli.html', cli_md)
        self.assertIn('local_only', cli_md)
        self.assertNotIn('any network mode <local|', cli_md)
        for cmd in ('any doctor', 'any agents', 'any device', 'any network', 'any connect', 'any join'):
            self.assertIn(cmd, cli_md, f'docs/CLI.md missing `{cmd}`')


if __name__ == '__main__':
    unittest.main()

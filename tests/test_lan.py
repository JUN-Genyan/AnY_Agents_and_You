"""LAN reachability: a private-address listener beside the loopback-only admin one."""
import os
from pathlib import Path
import socket
import ssl
import sys
import tempfile
import unittest
import urllib.request
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ['ROUNDTABLE_LOG_DIR'] = tempfile.mkdtemp(prefix='bridge_lan_')
from bridge import common, tls, web


class LanAddress(unittest.TestCase):
    def test_only_private_addresses_are_usable(self):
        self.assertEqual(common.pick_lan_ip(['127.0.0.1', '8.8.8.8', '192.168.1.23']), '192.168.1.23')
        self.assertIsNone(common.pick_lan_ip(['127.0.0.1', '169.254.2.3', '100.64.0.2', '198.18.0.1']))
        self.assertIsNone(common.pick_lan_ip(['not-an-ip', '']))

    def test_tun_default_route_falls_back_to_private_route(self):
        class FakeUdp:
            def __init__(self):
                self._target = ''
            def connect(self, addr):
                self._target = addr[0]
            def getsockname(self):
                if self._target == '8.8.8.8':
                    return ('198.18.0.1', 43210)
                return ('192.168.3.42', 43211)
            def close(self):
                pass
        with patch.object(common.socket, 'socket', side_effect=lambda *a, **k: FakeUdp()), \
             patch.object(common.socket, 'getaddrinfo') as resolve:
            self.assertEqual(common.lan_ipv4(), '192.168.3.42')
            resolve.assert_not_called()

    def test_order_prefers_the_default_route(self):
        self.assertEqual(common.pick_lan_ip(['10.0.0.7', '192.168.1.23']), '10.0.0.7')
        self.assertEqual(common.pick_lan_ip(['172.16.4.9']), '172.16.4.9')

    def test_usable_default_route_bypasses_hostname_resolution(self):
        with patch.object(common.socket, 'socket') as udp, patch.object(common.socket, 'getaddrinfo') as resolve:
            udp.return_value.getsockname.return_value = ('192.168.1.23', 43210)
            self.assertEqual(common.lan_ipv4(), '192.168.1.23')
            resolve.assert_not_called()

    def test_tailscale_address_is_detected_separately(self):
        import subprocess
        completed = subprocess.CompletedProcess([], 0, stdout='100.64.0.5\nfd7a:115c:a1e0::1\n', stderr='')
        with patch('shutil.which', return_value=r'C:\Program Files\Tailscale\tailscale.exe'), \
             patch.object(common.subprocess, 'run', return_value=completed):
            self.assertEqual(common.tailscale_ipv4(), '100.64.0.5')

    def test_tailscale_address_is_none_when_unavailable(self):
        from bridge.pal import _win32
        with patch.object(common.pal, "_impl", _win32), patch.object(common.os, "name", "nt"), \
             patch('shutil.which', return_value=None), \
             patch.object(common.os.path, 'isfile', return_value=False):
            self.assertIsNone(common.tailscale_ipv4())
        with patch('shutil.which', return_value='/usr/bin/tailscale'), \
             patch.object(common.subprocess, 'run', side_effect=OSError):
            self.assertIsNone(common.tailscale_ipv4())


class LanListener(unittest.TestCase):
    def test_binding_a_numeric_address_does_not_resolve_its_hostname(self):
        with patch.object(common.socket, 'getfqdn') as resolve, \
             web.ExclusiveServer(('127.0.0.1', 0), web.Handler) as server:
            self.assertEqual(server.server_name, '127.0.0.1')
            self.assertEqual(server.server_port, server.server_address[1])
            resolve.assert_not_called()

    def test_no_private_address_means_no_listener(self):
        with patch.object(common, 'lan_ipv4', return_value=None):
            self.assertEqual(web.start_lan_listener(0), (None, None))

    def test_second_listener_reports_its_own_address(self):
        with patch.object(common, 'lan_ipv4', return_value='127.0.0.1'):
            server, url = web.start_lan_listener(0)
        self.assertIsNotNone(server)
        try:
            self.assertEqual(url, 'http://127.0.0.1:%d' % server.server_address[1])
            self.assertEqual(server.lan_url, url)
            with urllib.request.urlopen(url + '/api/server/info', timeout=5) as response:
                self.assertEqual(__import__('json').loads(response.read())['lan_url'], url)
            request = urllib.request.Request(url + '/', headers={'Host': '192.168.1.9:' + str(server.server_address[1])})
            with urllib.request.urlopen(request, timeout=5) as response:
                self.assertIn('邀请链接或接入密钥', response.read().decode('utf-8'))
        finally:
            server.shutdown()
            server.server_close()

    def test_loopback_listener_keeps_the_admin_page(self):
        server = web.ExclusiveServer(('127.0.0.1', 0), web.Handler)
        server.lan_url = None
        import threading
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            url = 'http://127.0.0.1:%d' % server.server_address[1]
            with urllib.request.urlopen(url + '/', timeout=5) as response:
                self.assertNotIn('邀请链接或接入密钥', response.read().decode('utf-8'))
        finally:
            server.shutdown()
            thread.join(4)
            server.server_close()


class TailscaleListener(unittest.TestCase):
    def test_tailscale_listener_reports_its_own_url(self):
        with patch.object(common, 'tailscale_ipv4', return_value='127.0.0.1'):
            server, url = web.start_tailscale_listener(0)
        self.assertIsNotNone(server)
        try:
            self.assertEqual(url, 'http://127.0.0.1:%d' % server.server_address[1])
            self.assertEqual(server.tailscale_url, url)
            with urllib.request.urlopen(url + '/api/server/info', timeout=5) as response:
                self.assertEqual(__import__('json').loads(response.read())['tailscale_url'], url)
            request = urllib.request.Request(url + '/', headers={'Host': '100.64.0.5:8767'})
            with urllib.request.urlopen(request, timeout=5) as response:
                self.assertIn('邀请链接或接入密钥', response.read().decode('utf-8'))
        finally:
            server.shutdown()
            server.server_close()

    def test_no_tailscale_address_means_no_listener(self):
        with patch.object(common, 'tailscale_ipv4', return_value=None):
            self.assertEqual(web.start_tailscale_listener(0), (None, None))

    def test_tailscale_https_status_parses_bom_cert_domain_and_serve_proxy(self):
        status_raw = (
            '\ufeff{"Self":{"TailscaleIPs":["100.121.185.89"]},'
            '"CertDomains":["box.example.ts.net."]}'
        ).encode('utf-8')
        serve_raw = (
            '\ufeff{"Web":{"box.example.ts.net:443":{"Handlers":{"/":{"Proxy":"http://127.0.0.1:8765"}}}}}'
        ).encode('utf-8')
        parsed = tls.parse_tailscale_status(status_raw, serve_raw, local_port=8765)
        self.assertEqual(parsed['ips'], ['100.121.185.89'])
        self.assertEqual(parsed['cert_domain'], 'box.example.ts.net')
        self.assertEqual(parsed['serve_url'], 'https://box.example.ts.net')
        other_port = tls.parse_tailscale_status(status_raw, serve_raw, local_port=9999)
        self.assertIsNone(other_port['serve_url'])

    def test_tailscale_listener_enables_https_and_redirects_plain_http(self):
        fake_ctx = unittest.mock.MagicMock(spec=ssl.SSLContext)
        with patch.object(common, 'tailscale_ipv4', return_value='127.0.0.1'), \
             patch.object(tls, 'explicit_cert_pair', return_value=None), \
             patch.object(tls, 'tailscale_https_status', return_value={
                 'ips': ['127.0.0.1'],
                 'cert_domain': 'box.example.ts.net',
                 'serve_url': 'https://box.example.ts.net',
             }), \
             patch.object(tls, 'ensure_tailscale_cert', return_value=('ts.crt', 'ts.key')), \
             patch.object(tls, 'build_server_context', return_value=fake_ctx):
            server, url = web.start_tailscale_listener(0, local_port=8765)
        self.assertIsNotNone(server)
        try:
            port = server.server_address[1]
            self.assertEqual(url, f'https://box.example.ts.net:{port}')
            self.assertEqual(server.tailscale_serve_url, 'https://box.example.ts.net')
            self.assertIs(server.tls_context, fake_ctx)
            # 访问该端口的明文 HTTP 请求会自动 308 跳转到对应的 HTTPS 地址
            with socket.create_connection(('127.0.0.1', port), timeout=5) as sock:
                sock.sendall(b'GET /join?room=1 HTTP/1.1\r\nHost: 127.0.0.1\r\n\r\n')
                resp = sock.recv(4096).decode('latin-1')
            self.assertIn('308 Permanent Redirect', resp)
            self.assertIn(f'Location: https://box.example.ts.net:{port}/join?room=1', resp)
        finally:
            server.shutdown()
            server.server_close()

    def test_lan_listener_uses_https_when_explicit_cert_present(self):
        fake_ctx = unittest.mock.MagicMock(spec=ssl.SSLContext)
        with patch.object(common, 'lan_ipv4', return_value='127.0.0.1'), \
             patch.object(tls, 'explicit_cert_pair', return_value=('srv.crt', 'srv.key')), \
             patch.object(tls, 'build_server_context', return_value=fake_ctx):
            server, url = web.start_lan_listener(0)
        self.assertIsNotNone(server)
        try:
            self.assertEqual(url, f'https://127.0.0.1:{server.server_address[1]}')
            self.assertIs(server.tls_context, fake_ctx)
        finally:
            server.shutdown()
            server.server_close()


if __name__ == '__main__':
    unittest.main()

"""Temporary HTTPS preview, same Python server and business APIs on both devices.

python scripts/start_mobile_preview.py [--port 8788] [--demo]
Requires cloudflared on PATH or .runtime/tools/cloudflared.exe.
Ctrl+C stops both children; no firewall or persistent service changes.
"""
import argparse
import json
import os
from pathlib import Path
import re
import shutil
import socket
import subprocess
import sys
import time
import urllib.request

ROOT = Path(__file__).resolve().parents[1]


def ensure_port_available(port):
    # Check before touching the existing preview's host file or logs.
    with socket.socket() as probe:
        if os.name=='nt':probe.setsockopt(socket.SOL_SOCKET,socket.SO_EXCLUSIVEADDRUSE,1)
        try:probe.bind(('127.0.0.1',port))
        except OSError as exc:
            raise RuntimeError(f'Port {port} is already in use; stop the existing preview first.') from exc


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--port', type=int, default=8788)
    parser.add_argument('--demo', action='store_true')
    args = parser.parse_args()
    ensure_port_available(args.port)
    # Concurrent previews must never overwrite each other's allowed hostname.
    runtime = ROOT / '.runtime' / ('mobile-preview' if args.port == 8788 else f'mobile-preview-{args.port}')
    runtime.mkdir(parents=True, exist_ok=True)
    binary = shutil.which('cloudflared') or str(ROOT / '.runtime/tools/cloudflared.exe')
    if not Path(binary).is_file():
        raise SystemExit('Install cloudflared or place it at .runtime/tools/cloudflared.exe')
    host_file = runtime / 'public-host.txt'
    host_file.write_text('', encoding='utf-8')
    env = dict(os.environ, TRACEMATE_PUBLIC_HOST_FILE=str(host_file), PYTHONUTF8='1')
    children = []
    hidden = subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0
    with (runtime / 'server.log').open('w', encoding='utf-8') as server_log, (runtime / 'tunnel.log').open('w', encoding='utf-8') as tunnel_log:
        try:
            server = subprocess.Popen([sys.executable, 'web_server.py', '--port', str(args.port)] + (['--demo'] if args.demo else []), cwd=ROOT, env=env, stdout=server_log, stderr=server_log, creationflags=hidden)
            children.append(server)
            for _ in range(40):
                if server.poll() is not None:
                    raise RuntimeError('Server stopped; inspect server.log')
                try:
                    with urllib.request.urlopen(f'http://127.0.0.1:{args.port}/', timeout=1) as response:
                        if response.status == 200:
                            break
                except OSError:
                    time.sleep(.25)
            else:
                raise RuntimeError('Server did not become ready')
            tunnel = subprocess.Popen([binary, 'tunnel', '--no-autoupdate', '--protocol', 'http2', '--url', f'http://127.0.0.1:{args.port}'], cwd=ROOT, stdout=tunnel_log, stderr=tunnel_log, creationflags=hidden)
            children.append(tunnel)
            for _ in range(120):
                if tunnel.poll() is not None:
                    raise RuntimeError('Tunnel stopped; inspect tunnel.log')
                log = (runtime / 'tunnel.log').read_text(encoding='utf-8', errors='replace')
                match = re.search(r'https://([a-z0-9-]+\.trycloudflare\.com)', log)
                if match:
                    host_file.write_text(match[1], encoding='utf-8')
                    info = dict(url=match[0], port=args.port, launcher_pid=os.getpid(), server_pid=server.pid, tunnel_pid=tunnel.pid, demo=args.demo)
                    (runtime / 'preview.json').write_text(json.dumps(info, indent=2), encoding='utf-8')
                    print(match[0], flush=True)
                    break
                time.sleep(.5)
            else:
                raise RuntimeError('No tunnel URL after 60 seconds')
            while all(child.poll() is None for child in children):
                time.sleep(1)
        finally:
            for child in reversed(children):
                if child.poll() is None:
                    child.terminate()
                    child.wait(timeout=10)
            host_file.write_text('', encoding='utf-8')


if __name__ == '__main__':
    try:
        main()
    except KeyboardInterrupt:
        pass

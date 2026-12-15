#!/usr/bin/env python3
"""Install the passive status-line sampler in the Parallels console user's home."""
import argparse
import shlex
import subprocess
from pathlib import Path

INSTALL = r'''
import json
import os
import shlex
import stat
import sys
import tempfile
from pathlib import Path

home = Path.home()
settings = home / '.claude' / 'settings.json'
if settings.is_symlink():
    raise SystemExit('Claude settings is a symlink; no change made.')
original = settings.read_bytes() if settings.exists() else b'{}\n'
config = json.loads(original)
old = config.get('statusLine') or {}
if not isinstance(old, dict) or old.get('type', 'command') != 'command':
    raise SystemExit('Unsupported existing Claude status line; no change made.')

directory = home / '.local' / 'share' / 'pcbvisual'
directory.mkdir(parents=True, exist_ok=True, mode=0o700)
program = directory / 'claude-statusline.py'
invocation = '/usr/bin/python3 ' + shlex.quote(str(program))
previous = old.get('command', '')
if not isinstance(previous, str):
    raise SystemExit('Unsupported existing Claude status line; no change made.')
program.write_text(sys.argv[1])
if previous == invocation or previous.startswith(invocation + ' '):
    print('Claude status-line sampler already installed.')
    raise SystemExit(0)

with (directory / 'settings.before-statusline.json').open('xb') as backup:
    os.fchmod(backup.fileno(), 0o600)
    backup.write(original)
config['statusLine'] = {**old, 'type': 'command', 'command': invocation + ' ' + shlex.quote(previous)}
settings.parent.mkdir(exist_ok=True, mode=0o700)
mode = stat.S_IMODE(settings.stat().st_mode) if settings.exists() else 0o600
with tempfile.NamedTemporaryFile(mode='w', dir=settings.parent, delete=False) as temp:
    try:
        os.fchmod(temp.fileno(), mode)
        json.dump(config, temp, ensure_ascii=False, indent=2)
        temp.write('\n')
        temp.close()
        if settings.exists() and settings.read_bytes() != original:
            raise SystemExit('Claude settings changed during installation; no change made.')
        os.replace(temp.name, settings)
    finally:
        Path(temp.name).unlink(missing_ok=True)
print('Claude status-line sampler installed; original command kept.')
'''


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--vm", default="macOS")
    vm = parser.parse_args().vm
    source = Path(__file__).with_name("claude-statusline.py").read_text()
    command = shlex.join(["/usr/bin/python3", "-c", INSTALL, source])
    subprocess.run([
        "/usr/local/bin/prlctl", "exec", vm, "--current-user", "/bin/sh", "-c", shlex.quote(command),
    ], check=True, timeout=15)

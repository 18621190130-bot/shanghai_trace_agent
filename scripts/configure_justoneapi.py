"""Store a research-only token locally. Never sends a request."""
import getpass
import json
from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parents[1]
TARGET = ROOT / 'data/private/research/justoneapi.json'

def save_token(token, target=TARGET):
    token = token.strip()
    if not token or any(c.isspace() for c in token):
        raise ValueError('Token must be non-empty and contain no whitespace.')
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps({'token': token}, indent=2), encoding='utf-8')

def main():
    # Refuse to write a credential unless the destination is ignored and untracked.
    relative = str(TARGET.relative_to(ROOT))
    ignored = subprocess.run(['git','check-ignore','-q',relative],cwd=ROOT).returncode == 0
    tracked = subprocess.run(['git','ls-files','--error-unmatch',relative],cwd=ROOT,
                             stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL).returncode == 0
    if not ignored or tracked:
        raise SystemExit('Credential path is not safely Git-ignored; nothing saved.')
    token = getpass.getpass('JustOneAPI token (hidden): ')
    try:
        save_token(token)
    except ValueError as exc:
        raise SystemExit(str(exc)) from None
    print('Saved to data/private/research/justoneapi.json (local plaintext, Git ignored).')
    print('No API requests sent. The provider is still disabled pending test configuration.')

if __name__ == '__main__':
    main()

"""Local-only QQ SMTP setup. Authorization code input is hidden; never printed."""
import getpass
import json
from pathlib import Path
import re

def main():
    email=input('QQ sender email (for example 123456@qq.com): ').strip()
    if not re.fullmatch(r'[^\s@]+@(?:qq|foxmail)\.com',email,re.I):raise SystemExit('Enter a QQ / Foxmail address.')
    password=getpass.getpass('QQ SMTP authorization code (hidden, not your QQ password): ').strip()
    if not password:raise SystemExit('No code entered; nothing saved.')
    root=Path(__file__).resolve().parents[1]/'data/private';root.mkdir(parents=True,exist_ok=True)
    (root/'mail.json').write_text(json.dumps(dict(HOST='smtp.qq.com',PORT=465,FROM=email,USER=email,PASSWORD=password),indent=2),encoding='utf-8')
    print('Saved locally to data/private/mail.json (Git ignored). Restart web_server.py to apply.')
    print('No test email has been sent. Use My > Sign in > Send code to test.')

if __name__=='__main__':main()

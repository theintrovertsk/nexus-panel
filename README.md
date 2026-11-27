# Nexus API Panel + Telegram Bot

## API Format
```
/api/insta?key=demo081&username=cristiano
```

## Login
- Username: findingankush
- Password: nexushere

## Run Panel (terminal 1)
```bash
cd nexus-panel
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
uvicorn main:app --host 0.0.0.0 --port 8000
```

## Run Telegram Bot for LARGE files (terminal 2)
```bash
cd nexus-panel
source venv/bin/activate
python bot.py
```

Bot commands:
- /start
- /upload  → send file → select section (Instagram, Telegram...)
- /sections
- /cancel

File auto-saves into that section + registers in panel.
API becomes ready immediately.

## Flow
1. Panel → Create Section (e.g. Instagram / insta)
2. Big DB → Telegram /upload → select section
3. Panel → API Keys → select that section → create custom key
4. Call: /api/insta?key=YOURKEY&username=someone

## Render note
Web panel can run on Render.
Telegram bot should run on your Kali/VPS (always-on) so large files land on the same machine as the panel DB.
If panel is only on Render free tier, use web upload for smaller files.

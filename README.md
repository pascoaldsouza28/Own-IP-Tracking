# PsYcGoD IP Tracker

By - PsYcGoD AI&ML

A free standalone Windows-friendly public IP monitor for tracking your own internet IP. It sends Telegram alerts and local computer notifications when your public IPv4 or IPv6 changes, and it keeps a local state file so you can see how long the current IP has remained the same.

## Features

- Public IPv4 and IPv6 checks.
- Telegram startup, resume, heartbeat, and IP-change notifications.
- Local computer notification and alert sound on IP change.
- IP metadata: ISP, org, ASN, location, reverse DNS, DNS A/AAAA records, hostname IPs, and system DNS servers when available.
- Local state showing when the current IP was first seen.
- Watchdog batch file that restarts the monitor if it exits.
- Uses only this folder's `.env`; no shared parent project config is required.

## Setup

1. Install Python 3.10 or newer.
2. Install dependencies:

```powershell
pip install -r requirements.txt
```

3. Edit `.env` in this folder:

```dotenv
TELEGRAM_BOT_TOKEN=your_bot_token
TELEGRAM_CHAT_ID=your_chat_id
```

4. Start the monitor:

```powershell
python ip_monitor.py
```

Or start the watchdog:

```powershell
.\ip_watchdog.bat
```

## Telegram Notes

Create a Telegram bot with BotFather, send at least one message to your bot, then use your bot token and chat ID in `.env`.

## Privacy

This tool is for tracking your own computer or network public IP. It does not run a web server, does not collect visitor IPs, and does not send information anywhere except the Telegram bot/chat configured in your local `.env`.

Runtime files are intentionally ignored by Git:

- `.env`
- `ip_state.json`
- `ip_monitor_log.txt`

## Optional Settings

```dotenv
CHECK_INTERVAL_SECONDS=30
HEARTBEAT_HOURS=6
OPEN_BROWSER_ON_CHANGE=false
WHITELIST_URL=
```

If `OPEN_BROWSER_ON_CHANGE=true` and `WHITELIST_URL` is set, the URL opens when an IP change is detected.

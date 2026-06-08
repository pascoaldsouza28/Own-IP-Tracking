"""
PsYcGoD IP Tracker
------------------
Standalone public-IP monitor with Telegram and local computer notifications.

This tool is designed for users to track their own machine/network public IP.
It does not expose a web server, collect visitor IPs, or send data anywhere
except the Telegram bot configured by the user in this folder's .env file.
"""

from __future__ import annotations

import ctypes
import ipaddress
import json
import os
import socket
import subprocess
import sys
import time
import webbrowser
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import pytz
import requests
from colorama import Fore, Style, init as colorama_init
from dotenv import load_dotenv

try:
    import winsound
except ImportError:  # pragma: no cover - only used outside Windows.
    winsound = None


APP_NAME = "PsYcGoD IP Tracker"
BRAND_LINE = "By - PsYcGoD AI&ML"
DEFAULT_CHECK_INTERVAL = 30
DEFAULT_HEARTBEAT_HOURS = 6
REQUEST_TIMEOUT = 8
LOG_MAX_LINES = 500
LOG_TRIM_LINES = 100

SCRIPT_DIR = Path(__file__).resolve().parent
ENV_FILE = SCRIPT_DIR / ".env"
STATE_FILE = SCRIPT_DIR / "ip_state.json"
LOG_FILE = SCRIPT_DIR / "ip_monitor_log.txt"
FAVICON_FILE = SCRIPT_DIR / "favicon.ico"

IST = pytz.timezone("Asia/Kolkata")

IPV4_SERVICES = [
    "https://api.ipify.org",
    "https://checkip.amazonaws.com",
    "https://icanhazip.com",
]
IPV6_SERVICES = [
    "https://api64.ipify.org",
    "https://ifconfig.co/ip",
]
GEO_URL = "http://ip-api.com/json/{ip}?fields=status,message,query,country,regionName,city,zip,lat,lon,timezone,isp,org,as,reverse,mobile,proxy,hosting"


def load_config() -> dict[str, Any]:
    load_dotenv(dotenv_path=ENV_FILE, override=False)
    return {
        "telegram_bot_token": os.getenv("TELEGRAM_BOT_TOKEN") or os.getenv("BOT_TOKEN"),
        "telegram_chat_id": os.getenv("TELEGRAM_CHAT_ID") or os.getenv("CHAT_ID"),
        "check_interval": int(os.getenv("CHECK_INTERVAL_SECONDS", str(DEFAULT_CHECK_INTERVAL))),
        "heartbeat_hours": int(os.getenv("HEARTBEAT_HOURS", str(DEFAULT_HEARTBEAT_HOURS))),
        "open_browser_on_change": os.getenv("OPEN_BROWSER_ON_CHANGE", "false").strip().lower() == "true",
        "whitelist_url": os.getenv("WHITELIST_URL", "").strip(),
    }


def now_ist() -> datetime:
    return datetime.now(IST)


def human_duration(start_iso: str | None) -> str:
    if not start_iso:
        return "unknown"
    try:
        start = datetime.fromisoformat(start_iso)
        delta = now_ist() - start
    except ValueError:
        return "unknown"

    seconds = max(0, int(delta.total_seconds()))
    days, seconds = divmod(seconds, 86400)
    hours, seconds = divmod(seconds, 3600)
    minutes, _ = divmod(seconds, 60)
    parts = []
    if days:
        parts.append(f"{days}d")
    if hours:
        parts.append(f"{hours}h")
    if minutes or not parts:
        parts.append(f"{minutes}m")
    return " ".join(parts)


def log_line(message: str) -> None:
    stamp = now_ist().strftime("%Y-%m-%d %H:%M:%S")
    try:
        with open(LOG_FILE, "a", encoding="utf-8") as f:
            f.write(f"[{stamp}] {message}\n")

        with open(LOG_FILE, "r", encoding="utf-8") as f:
            lines = f.readlines()
        if len(lines) > LOG_MAX_LINES:
            with open(LOG_FILE, "w", encoding="utf-8") as f:
                f.writelines(lines[LOG_TRIM_LINES:])
    except OSError as exc:
        print(Fore.YELLOW + f"(log failed: {exc})" + Style.RESET_ALL)


def load_state() -> dict[str, Any]:
    if not STATE_FILE.exists():
        return {
            "ipv4": None,
            "ipv6": None,
            "change_count": 0,
            "first_seen": None,
            "current_ip_since": None,
            "last_updated": None,
        }

    try:
        with open(STATE_FILE, "r", encoding="utf-8") as f:
            state = json.load(f)
    except (OSError, json.JSONDecodeError):
        state = {}

    # Backward compatibility with the old ipv4-only state format.
    if "ip" in state and "ipv4" not in state:
        state["ipv4"] = state.get("ip")

    state.setdefault("ipv4", None)
    state.setdefault("ipv6", None)
    state.setdefault("change_count", 0)
    state.setdefault("first_seen", None)
    state.setdefault("current_ip_since", state.get("first_seen"))
    state.setdefault("last_updated", None)
    return state


def save_state(state: dict[str, Any]) -> None:
    state["last_updated"] = now_ist().isoformat()
    with open(STATE_FILE, "w", encoding="utf-8") as f:
        json.dump(state, f, indent=2)


def fetch_text(url: str) -> str | None:
    try:
        resp = requests.get(url, timeout=REQUEST_TIMEOUT, headers={"User-Agent": APP_NAME})
        if resp.status_code == 200:
            return resp.text.strip()
    except requests.RequestException:
        return None
    return None


def is_ip(value: str | None, version: int) -> bool:
    if not value:
        return False
    try:
        return ipaddress.ip_address(value).version == version
    except ValueError:
        return False


def fetch_public_ip(version: int) -> str | None:
    services = IPV4_SERVICES if version == 4 else IPV6_SERVICES
    for service in services:
        value = fetch_text(service)
        if is_ip(value, version):
            return value
    return None


def fetch_geo_info(ip: str | None) -> dict[str, Any]:
    if not ip:
        return {}
    try:
        resp = requests.get(GEO_URL.format(ip=ip), timeout=REQUEST_TIMEOUT, headers={"User-Agent": APP_NAME})
        if resp.status_code == 200:
            data = resp.json()
            if data.get("status") == "success":
                return data
    except (requests.RequestException, ValueError):
        pass
    return {}


def reverse_dns(ip: str | None) -> str | None:
    if not ip:
        return None
    try:
        return socket.gethostbyaddr(ip)[0]
    except (socket.herror, socket.gaierror, OSError):
        return None


def forward_dns(hostname: str | None) -> dict[str, list[str]]:
    records = {"A": [], "AAAA": []}
    if not hostname:
        return records
    try:
        for family, _, _, _, sockaddr in socket.getaddrinfo(hostname, None):
            if family == socket.AF_INET:
                records["A"].append(sockaddr[0])
            elif family == socket.AF_INET6:
                records["AAAA"].append(sockaddr[0])
    except socket.gaierror:
        return records
    return {key: sorted(set(value)) for key, value in records.items()}


def local_dns_info() -> dict[str, Any]:
    hostname = socket.gethostname()
    records = forward_dns(hostname)
    dns_servers: list[str] = []

    if os.name == "nt":
        try:
            output = subprocess.check_output(
                ["ipconfig", "/all"],
                text=True,
                encoding="utf-8",
                errors="ignore",
                timeout=REQUEST_TIMEOUT,
            )
            collect_next = False
            for raw_line in output.splitlines():
                line = raw_line.strip()
                if "DNS Servers" in line:
                    _, _, value = line.partition(":")
                    value = value.strip()
                    if value:
                        dns_servers.append(value)
                    collect_next = True
                    continue
                if collect_next:
                    if not line:
                        collect_next = False
                    elif is_ip(line, 4) or is_ip(line, 6):
                        dns_servers.append(line)
                    elif ":" in line and not line.startswith(" "):
                        collect_next = False
        except (subprocess.SubprocessError, OSError):
            pass

    return {
        "hostname": hostname,
        "hostname_ipv4": records["A"],
        "hostname_ipv6": records["AAAA"],
        "dns_servers": sorted(set(dns_servers)),
    }


def collect_ip_report() -> dict[str, Any]:
    ipv4 = fetch_public_ip(4)
    ipv6 = fetch_public_ip(6)
    primary_ip = ipv4 or ipv6
    ptr = reverse_dns(primary_ip)
    return {
        "ipv4": ipv4,
        "ipv6": ipv6,
        "primary_ip": primary_ip,
        "reverse_dns": ptr,
        "forward_dns": forward_dns(ptr),
        "local_dns": local_dns_info(),
        "geo": fetch_geo_info(primary_ip),
    }


def format_list(values: list[str]) -> str:
    return ", ".join(values) if values else "not available"


def build_report_text(report: dict[str, Any], state: dict[str, Any], title: str) -> str:
    geo = report.get("geo") or {}
    local_dns = report.get("local_dns") or {}
    forward = report.get("forward_dns") or {}
    same_since = state.get("current_ip_since") or now_ist().isoformat()

    lines = [
        title,
        "",
        f"Public IPv4: {report.get('ipv4') or 'not available'}",
        f"Public IPv6: {report.get('ipv6') or 'not available'}",
        f"Same IP since: {same_since} ({human_duration(same_since)})",
        f"Reverse DNS/PTR: {report.get('reverse_dns') or geo.get('reverse') or 'not available'}",
        f"DNS A records: {format_list(forward.get('A', []))}",
        f"DNS AAAA records: {format_list(forward.get('AAAA', []))}",
        f"Computer hostname: {local_dns.get('hostname') or 'not available'}",
        f"Computer IPv4: {format_list(local_dns.get('hostname_ipv4', []))}",
        f"Computer IPv6: {format_list(local_dns.get('hostname_ipv6', []))}",
        f"DNS servers: {format_list(local_dns.get('dns_servers', []))}",
        f"ISP/Org: {geo.get('isp') or 'not available'} / {geo.get('org') or 'not available'}",
        f"ASN: {geo.get('as') or 'not available'}",
        f"Location: {', '.join(str(x) for x in [geo.get('city'), geo.get('regionName'), geo.get('country')] if x) or 'not available'}",
        f"Timezone: {geo.get('timezone') or 'not available'}",
        f"Mobile/Proxy/Hosting: {geo.get('mobile', 'unknown')} / {geo.get('proxy', 'unknown')} / {geo.get('hosting', 'unknown')}",
        f"Checked at: {now_ist().strftime('%Y-%m-%d %H:%M:%S %Z')}",
    ]
    return "\n".join(lines)


def send_telegram(token: str | None, chat_id: str | None, text: str) -> bool:
    if not token or not chat_id:
        print(Fore.YELLOW + "(Telegram skipped: credentials missing in .env)" + Style.RESET_ALL)
        return False
    url = f"https://api.telegram.org/bot{token}/sendMessage"
    payload = {"chat_id": chat_id, "text": text[:3900], "disable_web_page_preview": True}
    try:
        resp = requests.post(url, data=payload, timeout=REQUEST_TIMEOUT)
        return resp.status_code == 200
    except requests.RequestException as exc:
        print(Fore.YELLOW + f"(Telegram send failed: {exc})" + Style.RESET_ALL)
        return False


def notify_computer(title: str, message: str) -> None:
    try:
        if winsound:
            winsound.MessageBeep(winsound.MB_ICONEXCLAMATION)
    except Exception:
        pass

    if os.name == "nt":
        try:
            ctypes.windll.user32.MessageBoxW(None, message[:950], title, 0x40)
        except Exception:
            pass


def print_banner(config: dict[str, Any], report: dict[str, Any]) -> None:
    bar = "=" * 72
    print(Fore.CYAN + bar)
    print(Fore.CYAN + f"{APP_NAME:^72}")
    print(Fore.CYAN + f"{BRAND_LINE:^72}")
    print(Fore.CYAN + bar + Style.RESET_ALL)
    print(Fore.GREEN + f"  Public IPv4       : {report.get('ipv4') or 'not available'}")
    print(Fore.GREEN + f"  Public IPv6       : {report.get('ipv6') or 'not available'}")
    print(Fore.GREEN + f"  Check interval    : {config['check_interval']}s")
    print(Fore.GREEN + f"  Heartbeat         : every {config['heartbeat_hours']}h")
    print(Fore.GREEN + f"  Local .env        : {ENV_FILE}")
    print(Fore.GREEN + f"  Favicon           : {FAVICON_FILE if FAVICON_FILE.exists() else 'not found'}")
    print(Fore.CYAN + bar + Style.RESET_ALL)
    print(Fore.YELLOW + "  Press Ctrl+C to stop." + Style.RESET_ALL)
    print()


def print_bottom_toolbar(report: dict[str, Any], check_count: int, state: dict[str, Any]) -> None:
    same_since = human_duration(state.get("current_ip_since"))
    line = (
        f"[{now_ist().strftime('%H:%M:%S')}] "
        f"IPv4 {report.get('ipv4') or 'n/a'} | IPv6 {report.get('ipv6') or 'n/a'} | "
        f"Same {same_since} | Checks {check_count} | Changes {state.get('change_count', 0)}"
    )
    print(Fore.CYAN + "-" * 72)
    print(Fore.CYAN + f"{BRAND_LINE} | {line}" + Style.RESET_ALL)


def ips_changed(state: dict[str, Any], report: dict[str, Any]) -> bool:
    return bool(state.get("ipv4") != report.get("ipv4") or state.get("ipv6") != report.get("ipv6"))


def update_state_for_report(state: dict[str, Any], report: dict[str, Any], changed: bool) -> dict[str, Any]:
    timestamp = now_ist().isoformat()
    if not state.get("first_seen"):
        state["first_seen"] = timestamp
    if changed or not state.get("current_ip_since"):
        state["current_ip_since"] = timestamp
    state["ipv4"] = report.get("ipv4")
    state["ipv6"] = report.get("ipv6")
    if changed:
        state["change_count"] = state.get("change_count", 0) + 1
        state["last_change"] = timestamp
    save_state(state)
    return state


def handle_ip_change(
    state: dict[str, Any],
    old_ipv4: str | None,
    old_ipv6: str | None,
    report: dict[str, Any],
    config: dict[str, Any],
) -> dict[str, Any]:
    state = update_state_for_report(state, report, changed=True)
    message = build_report_text(
        report,
        state,
        title=f"IP changed\nOld IPv4: {old_ipv4 or 'not available'}\nOld IPv6: {old_ipv6 or 'not available'}",
    )
    print(Fore.RED + Style.BRIGHT + "\n" + "!" * 72)
    print(Fore.RED + Style.BRIGHT + message)
    print(Fore.RED + Style.BRIGHT + "!" * 72 + Style.RESET_ALL)
    notify_computer(APP_NAME, f"IP changed\nIPv4: {report.get('ipv4') or 'n/a'}\nIPv6: {report.get('ipv6') or 'n/a'}")
    send_telegram(config["telegram_bot_token"], config["telegram_chat_id"], message)
    log_line(f"CHANGE old_ipv4={old_ipv4} new_ipv4={report.get('ipv4')} old_ipv6={old_ipv6} new_ipv6={report.get('ipv6')}")

    if config["open_browser_on_change"] and config["whitelist_url"]:
        webbrowser.open(config["whitelist_url"])

    return state


def main() -> None:
    colorama_init(autoreset=False)
    config = load_config()

    print(Fore.CYAN + "Detecting public IP and DNS details..." + Style.RESET_ALL)
    report = collect_ip_report()
    while not report.get("primary_ip"):
        print(Fore.YELLOW + f"No internet/public IP yet. Retrying in {config['check_interval']}s..." + Style.RESET_ALL)
        log_line("CHECK fail no_public_ip")
        time.sleep(config["check_interval"])
        report = collect_ip_report()

    state = load_state()
    first_run = not state.get("ipv4") and not state.get("ipv6")
    changed = False if first_run else ips_changed(state, report)

    if first_run:
        state = update_state_for_report(state, report, changed=False)
        startup_text = build_report_text(report, state, f"{APP_NAME} started")
        send_telegram(config["telegram_bot_token"], config["telegram_chat_id"], startup_text)
        log_line(f"START ipv4={report.get('ipv4')} ipv6={report.get('ipv6')}")
    elif changed:
        state = handle_ip_change(state, state.get("ipv4"), state.get("ipv6"), report, config)
    else:
        state = update_state_for_report(state, report, changed=False)
        resume_text = build_report_text(report, state, f"{APP_NAME} resumed")
        send_telegram(config["telegram_bot_token"], config["telegram_chat_id"], resume_text)
        log_line(f"RESUME ipv4={report.get('ipv4')} ipv6={report.get('ipv6')}")

    print_banner(config, report)
    print(build_report_text(report, state, "Current IP report"))
    print_bottom_toolbar(report, 0, state)

    last_heartbeat = datetime.now()
    check_count = 0

    try:
        while True:
            time.sleep(config["check_interval"])
            check_count += 1
            report = collect_ip_report()
            if not report.get("primary_ip"):
                print(Fore.YELLOW + f"[{now_ist().strftime('%H:%M:%S')}] No internet/public IP available." + Style.RESET_ALL)
                log_line(f"CHECK fail checks={check_count}")
                continue

            current_state = load_state()
            if ips_changed(current_state, report):
                state = handle_ip_change(current_state, current_state.get("ipv4"), current_state.get("ipv6"), report, config)
            else:
                state = update_state_for_report(current_state, report, changed=False)
                log_line(f"OK ipv4={report.get('ipv4')} ipv6={report.get('ipv6')} checks={check_count}")
                print(Fore.GREEN + f"[{now_ist().strftime('%H:%M:%S')}] IP unchanged." + Style.RESET_ALL)

            if datetime.now() - last_heartbeat >= timedelta(hours=config["heartbeat_hours"]):
                heartbeat = build_report_text(report, state, f"{APP_NAME} heartbeat")
                send_telegram(config["telegram_bot_token"], config["telegram_chat_id"], heartbeat)
                notify_computer(APP_NAME, "Heartbeat: IP tracker is still running.")
                log_line(f"HEARTBEAT ipv4={report.get('ipv4')} ipv6={report.get('ipv6')}")
                last_heartbeat = datetime.now()

            print_bottom_toolbar(report, check_count, state)

    except KeyboardInterrupt:
        print()
        print(Fore.CYAN + "Monitor stopped." + Style.RESET_ALL)
        log_line("STOP manual")
        send_telegram(config["telegram_bot_token"], config["telegram_chat_id"], f"{APP_NAME} stopped manually.")
        sys.exit(0)


if __name__ == "__main__":
    main()

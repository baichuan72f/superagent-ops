#!/usr/bin/env python3
"""Keep DSH-IM Feishu/WeCom bots reconnected after transient WS failures."""

from __future__ import annotations

import json
import re
from pathlib import Path

import requests

DSH_LOG = Path("/home/agent/state/super-agent/service.log")
STATE_DIR = Path("/home/agent/src/S_Quanter/state/dsh-im-health")


def log(message: str) -> None:
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    with (STATE_DIR / "health.log").open("a", encoding="utf-8") as handle:
        from datetime import datetime, timezone
        handle.write(f"[{datetime.now(timezone.utc).isoformat(timespec='seconds')}] {message}\n")
    print(message, flush=True)


def current_url() -> str | None:
    try:
        text = DSH_LOG.read_text(encoding="utf-8", errors="replace")
        urls = re.findall(r"http://[^ \n]+", text)
        return urls[-1] if urls else None
    except OSError:
        return None


def call(session: requests.Session, channel: str, method: str, payload: dict) -> dict:
    body = {
        "type": "client-request",
        "rpcId": "health-check",
        "method": f"dsh-im/{channel}",
        "payload": {"method": method, "payload": payload},
    }
    response = session.post(
        f"http://127.0.0.1:3083/api/dsh-im/{channel}",
        json=body,
        timeout=25,
    )
    response.raise_for_status()
    return response.json()


def bot_id(path: str, key: str) -> str:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    return data["bots"][0][key]


def check_channel(session: requests.Session, channel: str, config_path: str, id_key: str) -> None:
    try:
        status = call(session, channel, "connection.status", {})
        value = status.get("result", {}).get("value") or {}
        bots = value.get("bots") or []
        offline = [bot for bot in bots if bot.get("connected") is not True]
        if value.get("state") == "connected" and not offline:
            return
        for bot in offline:
            bot_id_value = bot.get("botId")
            if not bot_id_value:
                continue
            log(f"{channel} {bot_id_value} offline; reconnecting")
            result = call(session, channel, "bot.reconnect", {"botId": bot_id_value})
            if result.get("result", {}).get("ok") is False:
                log(f"{channel} reconnect failed: {result.get('result', {}).get('error')}")
            else:
                log(f"{channel} reconnect requested")
    except Exception as error:
        log(f"{channel} health check failed: {type(error).__name__}: {error}")


def main() -> int:
    url = current_url()
    if not url:
        log("no DSH URL found in service log")
        return 0
    session = requests.Session()
    session.trust_env = False
    try:
        session.get(url, timeout=15)
    except Exception as error:
        log(f"DSH panel login failed: {type(error).__name__}: {error}")
        return 0
    check_channel(
        session,
        "feishu",
        "/home/agent/.dsh/integrations/dsh-feishu/config.json",
        "id",
    )
    check_channel(
        session,
        "wecom",
        "/home/agent/.dsh/integrations/dsh-wecom/config.json",
        "botId",
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

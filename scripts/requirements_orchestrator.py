#!/usr/bin/env python3
"""飞书聊天群 -> 需求台账 -> 话题群自动建话题。

阶段 1：静默读取 dsh-im 的 group-history.sqlite，把聊天群消息写入需求台账。
阶段 2：对识别出的需求，在话题群创建根消息，并用 reply_in_thread 回复需求卡片，
        飞书返回的 thread_id / root_message_id 写入 feature-topics.json。

安全默认：dry_run=true，只有显式关闭后才会向飞书发送消息。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sqlite3
import subprocess
import sys
import tempfile
import urllib.error
import urllib.parse
import urllib.request
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

try:
    import yaml
except ImportError:  # pragma: no cover
    yaml = None

BASE_DIR = Path(__file__).resolve().parent
CONFIG_PATH = BASE_DIR / "config.json"

REQUIREMENT_CUES = (
    "需求", "希望", "建议", "能不能", "能否", "可不可以", "最好", "想要",
    "需要", "支持", "增加", "新增", "加上", "优化", "改进", "修复", "bug",
    "问题", "缺陷", "报错", "异常", "卡顿", "太慢", "不方便", "体验",
    "实现", "开发", "加个", "做一个", "考虑", "期待",
)

CATEGORY_RULES = (
    ("data", ("数据", "行情", "日历", "复权", "分片", "新鲜度", "下载", "接口", "数据源")),
    ("strategy", ("回测", "策略", "信号", "轮动", "选股", "仓位", "交易", "因子", "收益")),
    ("ui", ("看板", "界面", "页面", "图表", "展示", "按钮", "样式", "前端", "交互", "可视化")),
    ("auth", ("登录", "权限", "账号", "鉴权", "认证", "token", "密钥")),
    ("ops", ("部署", "安装", "依赖", "环境", "配置", "服务", "启动", "docker", "定时")),
    ("performance", ("性能", "速度", "卡顿", "太慢", "内存", "cpu", "并发", "延迟")),
)

FEATURE_WORDS = (
    "数据新鲜度", "数据源", "行情", "日历", "回测", "策略", "信号", "轮动",
    "选股", "仓位", "看板", "界面", "图表", "权限", "登录", "部署", "安装",
    "性能", "速度", "定时", "通知", "导出", "导入", "记忆", "话题", "飞书",
)


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def log(message: str, *, config: dict[str, Any] | None = None) -> None:
    line = f"[{utc_now()}] {message}"
    print(line, flush=True)
    if config:
        log_path = Path(config["state_dir"]) / "orchestrator.log"
        log_path.parent.mkdir(parents=True, exist_ok=True)
        with log_path.open("a", encoding="utf-8") as handle:
            handle.write(line + "\n")


def read_json(path: Path, default: Any) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return default


def write_json_atomic(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(value, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
        os.replace(tmp, path)
    finally:
        try:
            os.unlink(tmp)
        except FileNotFoundError:
            pass


def append_jsonl(path: Path, record: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(record, ensure_ascii=False) + "\n")


def clean_text(text: str) -> str:
    text = re.sub(r"@_user_\d+", "", text or "")
    text = re.sub(r"\s+", " ", text).strip()
    return text


def category_for(text: str) -> str:
    lower = text.lower()
    for name, words in CATEGORY_RULES:
        if any(word in lower for word in words):
            return name
    return "general"


def feature_key_for(category: str, text: str) -> str:
    lower = text.lower()
    for word in FEATURE_WORDS:
        if word in lower:
            return f"{category}-{word}"
    digest = hashlib.sha1(text.encode("utf-8")).hexdigest()[:8]
    return f"{category}-{digest}"


def heuristic_classify(text: str) -> dict[str, Any] | None:
    text = clean_text(text)
    if not text or text.startswith("/"):
        return None
    if len(text) < 4 or re.fullmatch(r"[\W_]+", text):
        return None

    lower = text.lower()
    cue_hit = any(cue in lower for cue in REQUIREMENT_CUES)
    question_hit = text.endswith(("?", "？"))
    is_requirement = cue_hit or (question_hit and len(text) >= 8)

    category = category_for(text)
    feature_key = feature_key_for(category, text)
    title = text
    if len(title) > 48:
        title = title[:48].rstrip() + "…"

    return {
        "is_requirement": bool(is_requirement),
        "category": category,
        "feature_key": feature_key,
        "title": title,
        "classifier": "heuristic",
    }


def extract_json_object(text: str) -> dict[str, Any] | None:
    start = text.find("{")
    end = text.rfind("}")
    if start < 0 or end <= start:
        return None
    try:
        value = json.loads(text[start:end + 1])
    except json.JSONDecodeError:
        return None
    return value if isinstance(value, dict) else None


def credential_value(config: dict[str, Any], ref: str) -> str | None:
    value = os.environ.get(ref)
    if value:
        return value
    if yaml is None:
        return None
    try:
        credentials = yaml.safe_load(Path(config["credentials"]).read_text(encoding="utf-8"))
        value = (credentials.get("refs") or {}).get(ref)
        return str(value) if value else None
    except Exception:
        return None


def model_classify(text: str, config: dict[str, Any]) -> dict[str, Any] | None:
    classifier = config.get("classifier") or {}
    if classifier.get("mode", "auto") not in ("auto", "model"):
        return None
    base_url = str(classifier.get("base_url") or "").rstrip("/")
    model = str(classifier.get("model") or "")
    ref = str(classifier.get("api_key_ref") or classifier.get("api_key_env") or "")
    if not base_url or not model or not ref:
        return None
    api_key = credential_value(config, ref)
    if not api_key:
        return None
    url = base_url + ("/chat/completions" if base_url.endswith("/v1") else "/v1/chat/completions")
    prompt = (
        "你是需求分类器。判断下面这条飞书群消息是否包含产品/工程需求或改进建议，"
        "并输出严格 JSON，不要 markdown。字段：\n"
        '{"is_requirement": boolean, "category": "data|strategy|ui|auth|ops|performance|general", '
        '"feature_key": "不超过40字符的中文/英文短标识", "title": "不超过48字的标题"}\n'
        "已有功能补充、bug、性能、体验、部署问题都算需求；纯聊天、寒暄、命令不算。\n"
        "消息：\n" + text
    )
    body = {
        "model": model,
        "messages": [{"role": "user", "content": prompt}],
        "temperature": 0,
        "max_tokens": 300,
    }
    request = urllib.request.Request(
        url,
        data=json.dumps(body).encode("utf-8"),
        headers={"Authorization": "Bearer " + api_key, "Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=float(classifier.get("timeout_sec", 8))) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except Exception as error:
        log(f"模型分类不可用，回退启发式: {type(error).__name__}: {error}", config=config)
        return None
    choices = payload.get("choices") or []
    if not choices:
        return None
    content = ((choices[0].get("message") or {}).get("content") or "")
    parsed = extract_json_object(content)
    if not parsed or not isinstance(parsed.get("is_requirement"), bool):
        return None
    category = str(parsed.get("category") or "general")
    if category not in {name for name, _ in CATEGORY_RULES} | {"general"}:
        category = "general"
    # feature_key 必须稳定：模型每次可能给中文或英文标识，统一用本地规则归一化，
    # 避免同一个功能因为措辞不同而在话题群重复建话题。
    model_feature_key = re.sub(r"[^\w\u4e00-\u9fff.-]+", "-", str(parsed.get("feature_key") or "")).strip("-")[:80]
    feature_key = feature_key_for(category, text)
    title = clean_text(str(parsed.get("title") or ""))[:48] or text[:48]
    return {
        "is_requirement": parsed["is_requirement"],
        "category": category,
        "feature_key": feature_key,
        "title": title,
        "classifier": "model",
        "model_feature_key": model_feature_key,
    }


def classify(text: str, config: dict[str, Any] | None = None) -> dict[str, Any] | None:
    heuristic = heuristic_classify(text)
    if heuristic is None:
        return None
    if config:
        modeled = model_classify(clean_text(text), config)
        if modeled is not None:
            return modeled
    return heuristic


def requirement_id_for(message_id: str) -> str:
    digest = hashlib.sha1(message_id.encode("utf-8")).hexdigest()[:10]
    day = datetime.now(timezone.utc).strftime("%Y%m%d")
    return f"req_{day}_{digest}"


class FeishuClient:
    """只用标准库访问飞书 OpenAPI。"""

    def __init__(self, config: dict[str, Any]):
        self.config = config
        self.token_value: str | None = None
        self._load_credentials()

    def _load_credentials(self) -> None:
        if yaml is None:
            raise RuntimeError("PyYAML is required to read DSH credentials")
        bot_doc = read_json(Path(self.config["bot_config"]), {})
        bots = bot_doc.get("bots") or []
        if not bots:
            raise RuntimeError("no Feishu bot in dsh-feishu config")
        bot = bots[0]
        self.app_id = bot["appId"]
        self.secret_ref = bot["secretRef"]
        credentials = yaml.safe_load(Path(self.config["credentials"]).read_text(encoding="utf-8"))
        self.app_secret = credentials["refs"][self.secret_ref]

    def _request(self, method: str, path: str, body: dict[str, Any] | None = None) -> dict[str, Any]:
        headers = {"Content-Type": "application/json; charset=utf-8"}
        if self.token_value:
            headers["Authorization"] = "Bearer " + self.token_value
        data = json.dumps(body).encode("utf-8") if body is not None else None
        req = urllib.request.Request(
            "https://open.feishu.cn" + path,
            data=data,
            headers=headers,
            method=method,
        )
        try:
            with urllib.request.urlopen(req, timeout=30) as response:
                payload = json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as error:
            detail = error.read().decode("utf-8", "replace")[:2000]
            raise RuntimeError(f"Feishu HTTP {error.code}: {detail}") from error
        if payload.get("code") not in (0, None):
            raise RuntimeError(
                f"Feishu API {path} failed: code={payload.get('code')} msg={payload.get('msg')}"
            )
        return payload

    def tenant_token(self) -> str:
        if self.token_value:
            return self.token_value
        payload = self._request(
            "POST",
            "/open-apis/auth/v3/tenant_access_token/internal",
            {"app_id": self.app_id, "app_secret": self.app_secret},
        )
        token = payload.get("tenant_access_token")
        if not token:
            raise RuntimeError("Feishu auth returned no tenant_access_token")
        self.token_value = token
        return token

    def send_text(self, chat_id: str, text: str, idempotency_key: str) -> str:
        self.tenant_token()
        payload = self._request(
            "POST",
            "/open-apis/im/v1/messages?receive_id_type=chat_id",
            {
                "receive_id": chat_id,
                "msg_type": "text",
                "content": json.dumps({"text": text}, ensure_ascii=False),
                "uuid": idempotency_key[:50],
            },
        )
        return payload["data"]["message_id"]

    def reply_card(
        self,
        root_message_id: str,
        card: dict[str, Any],
        *,
        idempotency_key: str,
        reply_in_thread: bool,
    ) -> dict[str, Any]:
        self.tenant_token()
        body: dict[str, Any] = {
            "msg_type": "interactive",
            "content": json.dumps(card, ensure_ascii=False),
            "uuid": idempotency_key[:50],
        }
        if reply_in_thread:
            body["reply_in_thread"] = True
        return self._request(
            "POST",
            f"/open-apis/im/v1/messages/{urllib.parse.quote(root_message_id)}/reply",
            body,
        )

    def reply_text(
        self,
        root_message_id: str,
        text: str,
        *,
        idempotency_key: str,
        reply_in_thread: bool,
    ) -> dict[str, Any]:
        self.tenant_token()
        body: dict[str, Any] = {
            "msg_type": "text",
            "content": json.dumps({"text": text}, ensure_ascii=False),
            "uuid": idempotency_key[:50],
        }
        if reply_in_thread:
            body["reply_in_thread"] = True
        return self._request(
            "POST",
            f"/open-apis/im/v1/messages/{urllib.parse.quote(root_message_id)}/reply",
            body,
        )

    def get_thread_id(self, message_id: str) -> str | None:
        self.tenant_token()
        payload = self._request(
            "GET",
            f"/open-apis/im/v1/messages/{urllib.parse.quote(message_id)}",
        )
        items = (payload.get("data") or {}).get("items") or []
        if not items:
            return None
        value = items[0].get("thread_id")
        return value if isinstance(value, str) and value else None

    def create_topic(self, chat_id: str, requirement: dict[str, Any]) -> dict[str, Any]:
        self.tenant_token()
        root_text = (
            f"【需求】{requirement['title']}\n"
            f"编号：{requirement['requirement_id']}\n"
            f"来源：聊天群 {requirement['source_group_id']}"
        )
        root_id = self.send_text(chat_id, root_text, f"root-{requirement['requirement_id']}")
        card = requirement_card(requirement, "新建需求")
        response = self.reply_card(
            root_id,
            card,
            idempotency_key=f"card-{requirement['requirement_id']}",
            reply_in_thread=True,
        )
        thread_id = (response.get("data") or {}).get("thread_id")
        if not thread_id:
            try:
                thread_id = self.get_thread_id(root_id)
            except Exception as error:  # 不是致命错误；后续仍可用 root_message_id 回复
                log(f"读取 topic thread_id 失败: {error}", config=self.config)
        return {
            "topic_group_id": chat_id,
            "topic_root_message_id": root_id,
            "thread_id": thread_id,
            "created_at": utc_now(),
        }

    def reply_topic_update(self, root_message_id: str, requirement: dict[str, Any]) -> dict[str, Any]:
        card = requirement_card(requirement, "追加需求")
        return self.reply_card(
            root_message_id,
            card,
            idempotency_key=f"update-{requirement['requirement_id']}",
            reply_in_thread=True,
        )


def requirement_card(requirement: dict[str, Any], badge: str) -> dict[str, Any]:
    lines = [
        f"**需求编号**：{requirement['requirement_id']}",
        f"**分类**：{requirement['category']}",
        f"**功能键**：`{requirement['feature_key']}`",
        f"**来源消息**：{requirement['source_message_id']}",
        "",
        requirement["raw_text"],
        "",
        "---",
        "在话题内 @机器人 可继续讨论、补充要求或派发实现任务。",
    ]
    return {
        "config": {"wide_screen_mode": True},
        "header": {
            "template": "blue",
            "title": {"tag": "plain_text", "content": f"{badge} · {requirement['title']}"},
        },
        "elements": [
            {"tag": "div", "text": {"tag": "lark_md", "content": "\n".join(lines)}},
        ],
    }


def super_agent_settings(config: dict[str, Any]) -> dict[str, Any]:
    value = config.get("super_agent") or {}
    return value if isinstance(value, dict) else {}


def run_super_agent(config: dict[str, Any], args: list[str], timeout: int = 60) -> dict[str, Any]:
    settings = super_agent_settings(config)
    node = str(settings.get("node") or "/usr/bin/node")
    bin_path = str(settings.get("bin") or "")
    project = str(settings.get("project") or config["project_dir"])
    data_dir = str(settings.get("data_dir") or "")
    if not bin_path:
        raise RuntimeError("super_agent.bin is not configured")
    command = [node, bin_path, *args, "--project", project, "--json"]
    if data_dir:
        command.extend(["--data-dir", data_dir])
    completed = subprocess.run(command, capture_output=True, text=True, timeout=timeout)
    if completed.returncode != 0:
        raise RuntimeError(
            f"super-agent {' '.join(args)} failed: {(completed.stderr or completed.stdout).strip()[:1000]}"
        )
    text = completed.stdout.strip()
    if not text:
        return {}
    try:
        return json.loads(text)
    except json.JSONDecodeError as error:
        raise RuntimeError(f"super-agent returned non-JSON output: {text[:500]}") from error


def dispatch_requirement(config: dict[str, Any], record: dict[str, Any], topic: dict[str, Any]) -> dict[str, Any] | None:
    settings = super_agent_settings(config)
    if not settings.get("enabled", False) or not settings.get("dispatch", True):
        return None
    thread = f"feishu:{record['feature_key']}"
    text = (
        f"{record['raw_text']}\n\n"
        f"[编排器] 需求编号：{record['requirement_id']}\n"
        f"来源：飞书聊天群 {record['source_group_id']}\n"
        f"话题：{topic.get('topic_root_message_id', '')}\n"
        f"要求：先给出实现方案，再在 S_Quanter 中开分支实现；完成测试后提 PR，不要自动合并。"
    )
    payload = run_super_agent(config, [
        "emit",
        "--source", "im",
        "--thread", thread,
        "--actor", record.get("sender_name") or record.get("sender_id") or "feishu",
        "--title", record["title"],
        "--text", text,
        "--direct",
        "--external-id", record["requirement_id"],
    ])
    append_jsonl(
        Path(config["ledger_dir"]) / "dispatches.jsonl",
        {
            "requirement_id": record["requirement_id"],
            "feature_key": record["feature_key"],
            "thread": thread,
            "event_id": payload.get("id"),
            "dispatched_at": utc_now(),
        },
    )
    topic["super_agent_thread"] = thread
    topic["last_dispatch_at"] = utc_now()
    log(f"已派发 Super-agent thread={thread} event={payload.get('id')}", config=config)
    return payload


def poll_super_agent_outbox(config: dict[str, Any], state: dict[str, Any], topic_map: dict[str, Any]) -> None:
    settings = super_agent_settings(config)
    if not settings.get("enabled", False) or not settings.get("outbox_bridge", True):
        return
    try:
        payload = run_super_agent(config, ["outbox", "--channel", "im"], timeout=30)
    except Exception as error:
        log(f"读取 Super-agent outbox 失败: {error}", config=config)
        return
    messages = payload.get("messages") or []
    sent = set(str(value) for value in state.get("sent_outbox_ids", []))
    for message in messages:
        message_id = str(message.get("id") or "")
        text = str(message.get("text") or "").strip()
        thread = str(message.get("threadId") or "")
        if not message_id or not text or message_id in sent:
            continue
        topic = next(
            (item for item in topic_map.get("topics", {}).values()
             if item.get("super_agent_thread") == thread),
            None,
        )
        if not topic or not topic.get("topic_root_message_id"):
            log(f"outbox {message_id} 没有匹配话题，跳过 thread={thread}", config=config)
            continue
        try:
            client = FeishuClient(config)
            client.reply_text(
                topic["topic_root_message_id"],
                text,
                idempotency_key=f"out-{message_id}",
                reply_in_thread=True,
            )
            sent.add(message_id)
            log(f"已回推 outbox {message_id} → {topic['topic_root_message_id']}", config=config)
        except Exception as error:
            log(f"回推 outbox {message_id} 失败: {error}", config=config)
    state["sent_outbox_ids"] = sorted(sent)[-1000:]


def load_config(path: Path = CONFIG_PATH) -> dict[str, Any]:
    config = read_json(path, None)
    if not isinstance(config, dict):
        raise SystemExit(f"missing config: {path}")
    return config


def discover_groups(config: dict[str, Any]) -> None:
    db = Path(config["history_db"])
    conn = sqlite3.connect(db)
    conn.row_factory = sqlite3.Row
    rows = conn.execute(
        """
        SELECT g.platform_group_id, g.name, g.recording_started_at, g.last_received_at,
               (SELECT text FROM messages m WHERE m.group_id = g.id ORDER BY m.sent_at DESC LIMIT 1) AS last_text,
               (SELECT sender_name FROM messages m WHERE m.group_id = g.id ORDER BY m.sent_at DESC LIMIT 1) AS last_sender
        FROM groups g
        WHERE g.channel = 'feishu'
        ORDER BY g.last_received_at DESC
        """
    ).fetchall()
    if not rows:
        print("没有采集到飞书群。请确认机器人已入群且 im:message.group_msg 已授权。")
        return
    for row in rows:
        print(json.dumps({
            "chat_id": row["platform_group_id"],
            "name": row["name"],
            "last_sender": row["last_sender"],
            "last_text": (row["last_text"] or "")[:80],
            "last_received_at": row["last_received_at"],
        }, ensure_ascii=False))


def process_once(config: dict[str, Any], *, dry_run: bool | None = None) -> int:
    dry_run = config.get("dry_run", True) if dry_run is None else dry_run
    state_dir = Path(config["state_dir"])
    ledger_dir = Path(config["ledger_dir"])
    state_dir.mkdir(parents=True, exist_ok=True)
    ledger_dir.mkdir(parents=True, exist_ok=True)

    state_path = state_dir / "state.json"
    topic_map_path = ledger_dir / "feature-topics.json"
    state = read_json(state_path, {"version": 1, "checkpoints": {}, "pending_topics": []})
    state.setdefault("checkpoints", {})
    state.setdefault("pending_topics", [])
    state.setdefault("pending_dispatches", [])
    state.setdefault("sent_outbox_ids", [])
    topic_map = read_json(topic_map_path, {"version": 1, "topics": {}})
    topic_map.setdefault("topics", {})

    intake_groups = [str(value) for value in config.get("intake_group_ids") or [] if value]
    topic_group = str(config.get("topic_group_id") or "")
    if not intake_groups:
        log("未配置 intake_group_ids，跳过采集。先运行 --discover 获取群 chat_id。", config=config)

    db = Path(config["history_db"])
    conn = sqlite3.connect(db)
    conn.row_factory = sqlite3.Row
    processed = 0
    collected = 0

    for group_id in intake_groups:
        last_rowid = int(state["checkpoints"].get(group_id, 0))
        rows = conn.execute(
            """
            SELECT m.rowid AS rowid, m.platform_message_id, m.sender_id, m.sender_name,
                   m.sent_at, m.text, m.thread_id, g.platform_group_id
            FROM messages m
            JOIN groups g ON g.id = m.group_id
            WHERE g.channel = 'feishu' AND g.platform_group_id = ? AND m.rowid > ?
            ORDER BY m.rowid
            LIMIT ?
            """,
            (group_id, last_rowid, int(config.get("poll_limit", 200))),
        ).fetchall()
        for row in rows:
            processed += 1
            message_id = row["platform_message_id"]
            text = clean_text(row["text"])
            state["checkpoints"][group_id] = int(row["rowid"])
            if not text or text.startswith("/"):
                continue
            analysis = classify(text, config)
            if not analysis:
                continue
            record = {
                "version": 1,
                "requirement_id": requirement_id_for(message_id),
                "source": "feishu_chat_group",
                "source_group_id": row["platform_group_id"],
                "source_message_id": message_id,
                "source_thread_id": row["thread_id"],
                "sender_id": row["sender_id"],
                "sender_name": row["sender_name"],
                "sent_at": row["sent_at"],
                "collected_at": utc_now(),
                "raw_text": text,
                **analysis,
            }
            month = datetime.now(timezone.utc).strftime("%Y-%m")
            ledger_path = ledger_dir / f"requirements-{month}.jsonl"
            append_jsonl(ledger_path, record)
            collected += 1
            log(
                f"采集 {record['requirement_id']} requirement={analysis['is_requirement']} "
                f"category={analysis['category']} key={analysis['feature_key']}",
                config=config,
            )
            if not analysis["is_requirement"]:
                continue

            existing = topic_map["topics"].get(analysis["feature_key"])
            if existing:
                if dry_run:
                    log(f"[dry-run] 追加到已有话题 {existing.get('topic_root_message_id')}", config=config)
                else:
                    try:
                        client = FeishuClient(config)
                        client.reply_topic_update(existing["topic_root_message_id"], record)
                        existing["updated_at"] = utc_now()
                        write_json_atomic(topic_map_path, topic_map)
                        log(f"已追加到话题 {existing.get('topic_root_message_id')}", config=config)
                        try:
                            dispatch_requirement(config, record, existing)
                            write_json_atomic(topic_map_path, topic_map)
                        except Exception as error:
                            log(f"派发 Super-agent 失败，转 pending: {error}", config=config)
                            state["pending_dispatches"].append(record)
                    except Exception as error:
                        log(f"追加话题失败，转 pending: {error}", config=config)
                        state["pending_topics"].append(record)
            else:
                if dry_run or not topic_group:
                    reason = "dry-run" if dry_run else "未配置 topic_group_id"
                    log(f"[{reason}] 将新建话题 key={analysis['feature_key']}", config=config)
                else:
                    try:
                        client = FeishuClient(config)
                        created = client.create_topic(topic_group, record)
                        mapping = {
                            "feature_key": analysis["feature_key"],
                            "title": record["title"],
                            "requirement_ids": [record["requirement_id"]],
                            **created,
                        }
                        topic_map["topics"][analysis["feature_key"]] = mapping
                        write_json_atomic(topic_map_path, topic_map)
                        log(
                            f"已创建话题 root={created['topic_root_message_id']} "
                            f"thread={created.get('thread_id')}",
                            config=config,
                        )
                        try:
                            dispatch_requirement(config, record, mapping)
                            write_json_atomic(topic_map_path, topic_map)
                        except Exception as error:
                            log(f"派发 Super-agent 失败，转 pending: {error}", config=config)
                            state["pending_dispatches"].append(record)
                    except Exception as error:
                        log(f"创建话题失败，转 pending: {error}", config=config)
                        state["pending_topics"].append(record)

    # 重试之前失败的 topic 创建/追加。
    if not dry_run and topic_group:
        remaining: list[dict[str, Any]] = []
        for record in state["pending_topics"]:
            try:
                client = FeishuClient(config)
                existing = topic_map["topics"].get(record["feature_key"])
                if existing:
                    client.reply_topic_update(existing["topic_root_message_id"], record)
                    existing["updated_at"] = utc_now()
                    mapping = existing
                else:
                    created = client.create_topic(topic_group, record)
                    mapping = {
                        "feature_key": record["feature_key"],
                        "title": record["title"],
                        "requirement_ids": [record["requirement_id"]],
                        **created,
                    }
                    topic_map["topics"][record["feature_key"]] = mapping
                write_json_atomic(topic_map_path, topic_map)
                log(f"pending 已处理 {record['requirement_id']}", config=config)
                try:
                    dispatch_requirement(config, record, mapping)
                    write_json_atomic(topic_map_path, topic_map)
                except Exception as error:
                    log(f"pending 派发失败: {error}", config=config)
                    state["pending_dispatches"].append(record)
            except Exception as error:
                remaining.append(record)
                log(f"pending 仍失败 {record['requirement_id']}: {error}", config=config)
        state["pending_topics"] = remaining

    # 重试之前失败的 Super-agent 派发。
    if not dry_run and super_agent_settings(config).get("enabled", False):
        remaining_dispatches: list[dict[str, Any]] = []
        for record in state["pending_dispatches"]:
            topic = topic_map["topics"].get(record.get("feature_key", ""))
            if not topic:
                remaining_dispatches.append(record)
                continue
            try:
                dispatch_requirement(config, record, topic)
                write_json_atomic(topic_map_path, topic_map)
            except Exception as error:
                log(f"pending 派发仍失败 {record.get('requirement_id')}: {error}", config=config)
                remaining_dispatches.append(record)
        state["pending_dispatches"] = remaining_dispatches

    if not dry_run:
        poll_super_agent_outbox(config, state, topic_map)

    write_json_atomic(state_path, state)
    conn.close()
    log(
        f"本轮完成 processed={processed} collected={collected} "
        f"pending_topics={len(state['pending_topics'])} "
        f"pending_dispatches={len(state['pending_dispatches'])} dry_run={dry_run}",
        config=config,
    )
    return 0


def show_status(config: dict[str, Any]) -> None:
    state = read_json(Path(config["state_dir"]) / "state.json", {})
    topics = read_json(Path(config["ledger_dir"]) / "feature-topics.json", {"topics": {}})
    print(json.dumps({
        "intake_group_ids": config.get("intake_group_ids"),
        "topic_group_id": config.get("topic_group_id"),
        "dry_run": config.get("dry_run", True),
        "checkpoints": state.get("checkpoints", {}),
        "pending_topics": len(state.get("pending_topics", [])),
        "pending_dispatches": len(state.get("pending_dispatches", [])),
        "sent_outbox": len(state.get("sent_outbox_ids", [])),
        "topics": topics.get("topics", {}),
    }, ensure_ascii=False, indent=2))


def classify_command(text: str, config: dict[str, Any]) -> None:
    print(json.dumps(classify(text, config), ensure_ascii=False, indent=2))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", default=str(CONFIG_PATH))
    parser.add_argument("--once", action="store_true", help="运行一轮采集")
    parser.add_argument("--dry-run", action="store_true", help="只记录，不发飞书")
    parser.add_argument("--no-dry-run", action="store_true", help="允许发送飞书消息")
    parser.add_argument("--discover", action="store_true", help="列出已采集的飞书群 chat_id")
    parser.add_argument("--status", action="store_true", help="显示状态")
    parser.add_argument("--classify", metavar="TEXT", help="测试文本分类")
    args = parser.parse_args(argv)

    config = load_config(Path(args.config))
    if args.discover:
        discover_groups(config)
        return 0
    if args.status:
        show_status(config)
        return 0
    if args.classify:
        classify_command(args.classify, config)
        return 0
    if args.once:
        dry_run = True if args.dry_run else (False if args.no_dry_run else None)
        return process_once(config, dry_run=dry_run)
    parser.print_help()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

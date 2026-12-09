#!/usr/bin/env python3
"""Offline tests for the requirements orchestrator (no Feishu network calls)."""

from __future__ import annotations

import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import orchestrator


class OrchestratorTests(unittest.TestCase):
    def test_classify_requirement(self) -> None:
        result = orchestrator.classify("希望数据新鲜度检查支持按分片日期判断，最好每天自动跑一次")
        self.assertIsNotNone(result)
        assert result is not None
        self.assertTrue(result["is_requirement"])
        self.assertEqual(result["category"], "data")
        self.assertIn("数据新鲜度", result["feature_key"])

    def test_command_is_ignored(self) -> None:
        self.assertIsNone(orchestrator.classify("/status"))

    def test_dry_run_is_idempotent(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            db = root / "history.sqlite"
            conn = sqlite3.connect(db)
            conn.executescript(
                """
                CREATE TABLE groups (
                  id TEXT PRIMARY KEY, channel TEXT NOT NULL,
                  platform_scope TEXT NOT NULL DEFAULT '',
                  platform_group_id TEXT NOT NULL,
                  name TEXT NOT NULL DEFAULT '',
                  recording_started_at INTEGER, last_received_at INTEGER,
                  capability TEXT NOT NULL DEFAULT '',
                  UNIQUE(channel, platform_scope, platform_group_id)
                );
                CREATE TABLE messages (
                  id TEXT PRIMARY KEY, group_id TEXT NOT NULL REFERENCES groups(id),
                  platform_message_id TEXT NOT NULL, sender_id TEXT NOT NULL,
                  sender_name TEXT NOT NULL DEFAULT '', sent_at INTEGER NOT NULL,
                  received_at INTEGER NOT NULL, type TEXT NOT NULL, text TEXT NOT NULL,
                  thread_id TEXT, reply_to_message_id TEXT,
                  UNIQUE(group_id, platform_message_id)
                );
                """
            )
            conn.execute(
                "INSERT INTO groups(id,channel,platform_scope,platform_group_id) VALUES(?,?,?,?)",
                ("g1", "feishu", "feishu", "oc_test"),
            )
            conn.execute(
                "INSERT INTO messages(id,group_id,platform_message_id,sender_id,sender_name,sent_at,received_at,type,text)"
                " VALUES(?,?,?,?,?,?,?,?,?)",
                ("m1", "g1", "om_1", "ou_1", "tester", 1, 1, "text", "/status"),
            )
            conn.execute(
                "INSERT INTO messages(id,group_id,platform_message_id,sender_id,sender_name,sent_at,received_at,type,text)"
                " VALUES(?,?,?,?,?,?,?,?,?)",
                ("m2", "g1", "om_2", "ou_1", "tester", 2, 2, "text", "希望看板增加今日收益曲线"),
            )
            conn.commit()
            conn.close()

            config = {
                "history_db": str(db),
                "intake_group_ids": ["oc_test"],
                "topic_group_id": "oc_topic",
                "ledger_dir": str(root / "ledger"),
                "state_dir": str(root / "state"),
                "dry_run": True,
                "poll_limit": 100,
            }
            orchestrator.process_once(config, dry_run=True)
            ledger_files = list((root / "ledger").glob("requirements-*.jsonl"))
            self.assertEqual(len(ledger_files), 1)
            records = [json.loads(line) for line in ledger_files[0].read_text(encoding="utf-8").splitlines()]
            self.assertEqual(len(records), 1)
            self.assertEqual(records[0]["is_requirement"], True)

            orchestrator.process_once(config, dry_run=True)
            records_after = [
                json.loads(line)
                for line in ledger_files[0].read_text(encoding="utf-8").splitlines()
            ]
            self.assertEqual(len(records_after), 1)
            state = json.loads((root / "state" / "state.json").read_text(encoding="utf-8"))
            self.assertEqual(state["checkpoints"]["oc_test"], 2)
            self.assertEqual(state["pending_topics"], [])

    def test_dispatch_and_outbox_bridge(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            config = {
                "ledger_dir": str(root / "ledger"),
                "state_dir": str(root / "state"),
                "project_dir": "/home/agent/src/S_Quanter",
                "super_agent": {
                    "enabled": True,
                    "node": "/usr/bin/node",
                    "bin": "/home/agent/.dsh/profiles/superagent/node_modules/dsh-super-agent/bin/super-agent.mjs",
                    "project": "/home/agent/src/S_Quanter",
                    "data_dir": str(root / "super-agent"),
                    "dispatch": True,
                    "outbox_bridge": True,
                },
            }
            record = {
                "requirement_id": "req_test_dispatch",
                "feature_key": "data-测试",
                "title": "测试派发",
                "raw_text": "希望增加测试功能",
                "source_group_id": "oc_chat",
                "sender_name": "tester",
                "sender_id": "ou_test",
            }
            topic = {"topic_root_message_id": "om_topic", "thread_id": "omt_topic"}
            result = orchestrator.dispatch_requirement(config, record, topic)
            self.assertIsNotNone(result)
            self.assertTrue((root / "super-agent" / "inbox.jsonl").exists())
            self.assertTrue((root / "ledger" / "dispatches.jsonl").exists())

            outbox = root / "super-agent" / "outbox.jsonl"
            outbox.write_text(json.dumps({
                "id": "ob_test",
                "channel": "im",
                "text": "实现完成",
                "threadId": "feishu:data-测试",
            }, ensure_ascii=False) + "\n", encoding="utf-8")
            topic_map = {"topics": {"data-测试": {
                "topic_root_message_id": "om_topic",
                "super_agent_thread": "feishu:data-测试",
            }}}
            sent = []
            class FakeClient:
                def __init__(self, _config):
                    pass
                def reply_text(self, root_id, text, *, idempotency_key, reply_in_thread):
                    sent.append((root_id, text, idempotency_key, reply_in_thread))
                    return {"code": 0}
            state = {"sent_outbox_ids": []}
            with mock.patch.object(orchestrator, "FeishuClient", FakeClient):
                orchestrator.poll_super_agent_outbox(config, state, topic_map)
            self.assertEqual(sent, [("om_topic", "实现完成", "out-ob_test", True)])
            self.assertEqual(state["sent_outbox_ids"], ["ob_test"])



if __name__ == "__main__":
    unittest.main()

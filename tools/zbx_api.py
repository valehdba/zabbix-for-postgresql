"""Minimal Zabbix JSON-RPC client (stdlib only). Credentials come from the environment, never from code.

  ZBX_URL     e.g. http://localhost:8080          (default)
  ZBX_TOKEN   API token (preferred in prod)       OR
  ZBX_USER / ZBX_PASSWORD
"""
from __future__ import annotations

import json
import os
import urllib.request


class ZbxError(RuntimeError):
    pass


class Zabbix:
    def __init__(self, url: str | None = None, token: str | None = None) -> None:
        self.url = (url or os.environ.get("ZBX_URL", "http://localhost:8080")).rstrip("/") + "/api_jsonrpc.php"
        self.token = token or os.environ.get("ZBX_TOKEN")
        self._id = 0
        if not self.token:
            user, pw = os.environ.get("ZBX_USER"), os.environ.get("ZBX_PASSWORD")
            if not (user and pw):
                raise ZbxError("set ZBX_TOKEN or ZBX_USER+ZBX_PASSWORD")
            self.token = self.call("user.login", {"username": user, "password": pw}, auth=False)

    def call(self, method: str, params, auth: bool = True):
        self._id += 1
        body = json.dumps({"jsonrpc": "2.0", "method": method, "params": params, "id": self._id}).encode()
        headers = {"Content-Type": "application/json-rpc"}
        if auth:
            headers["Authorization"] = "Bearer " + self.token
        req = urllib.request.Request(self.url, body, headers)
        with urllib.request.urlopen(req, timeout=120) as r:
            out = json.load(r)
        if "error" in out:
            e = out["error"]
            raise ZbxError("%s: %s %s" % (method, e.get("message"), e.get("data")))
        return out["result"]

    # convenience
    def import_config(self, text: str, fmt: str = "json") -> None:
        rules = {
            "template_groups": {"createMissing": True, "updateExisting": True},
            "templates": {"createMissing": True, "updateExisting": True},
            "items": {"createMissing": True, "updateExisting": True, "deleteMissing": True},
            "discoveryRules": {"createMissing": True, "updateExisting": True, "deleteMissing": True},
            "triggers": {"createMissing": True, "updateExisting": True, "deleteMissing": True},
            "graphs": {"createMissing": True, "updateExisting": True, "deleteMissing": True},
            "valueMaps": {"createMissing": True, "updateExisting": True},
            "templateDashboards": {"createMissing": True, "updateExisting": True, "deleteMissing": False},
            "templateLinkage": {"createMissing": True, "deleteMissing": False},
        }
        self.call("configuration.import", {"format": fmt, "rules": rules, "source": text})

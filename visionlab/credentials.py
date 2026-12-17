"""Bind model credentials to one immutable destination. No plaintext disk fallback."""

import sys

from fastapi import HTTPException

from .store import digest

SERVICE = "VisionLab · Model API"


class Secrets:
    def __init__(self, backend=None):
        self.memory = {}
        self.label = "系统凭据库"
        self.backend = backend
        if backend is None and sys.platform == "darwin":
            self.label = "macOS 钥匙串"
            try:
                # Explicitly select the OS backend. Never use a file or third-party fallback.
                from keyring.backends.macOS import Keyring

                if Keyring.priority > 0:
                    self.backend = Keyring()
            except Exception:
                self.backend = None

    @staticmethod
    def account(config):
        return digest([config["id"], config["protocol"], config["url"]])

    def _access(self, method, account, *args):
        if self.backend is None:
            raise HTTPException(503, "系统凭据库不可用。请检查安装或选择仅本次会话。")
        try:
            return getattr(self.backend, method)(SERVICE, account, *args)
        except Exception:
            raise HTTPException(
                503, "系统凭据库操作失败。请检查解锁状态和访问授权。"
            ) from None

    def put(self, config, key):
        account = self.account(config)
        if config["storage"] == "keychain":
            self._access("set_password", account, key)
        else:
            self.memory[account] = key

    def get(self, config):
        account = self.account(config)
        key = (
            self._access("get_password", account)
            if config["storage"] == "keychain"
            else self.memory.get(account)
        )
        if not key:
            raise HTTPException(409, "此连接缺少密钥，请在模型与密钥中重新填写。")
        return key

    def remove(self, config):
        account = self.account(config)
        if (
            config["storage"] == "keychain"
            and self._access("get_password", account) is not None
        ):
            self._access("delete_password", account)
        self.memory.pop(account, None)

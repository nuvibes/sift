# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal

import aiohttp

from sift.kernel.config import Settings
from sift.kernel.log import get_logger
from sift.kernel.refused import Answered

log = get_logger(__name__)

READ_SECONDS = 30.0

PROMPT_SECONDS = 200.0

UPDATE_SECONDS = 900.0

Scope = Literal["private", "any"]


class NoShell(Answered):
    status = 409
    says = "You can't change this from here, because the computer running Sift isn't using the Sift app."


class ShellUnreachable(Answered):
    status = 503
    says = "The Sift app on the computer running Sift didn't respond. Try again."


@dataclass(frozen=True)
class ShellLink:
    url: str | None
    token: str | None

    @classmethod
    def from_settings(cls, settings: Settings) -> ShellLink:
        token = settings.shell_token.get_secret_value() if settings.shell_token else None
        return cls(url=settings.shell_url, token=token)

    @property
    def present(self) -> bool:
        return bool(self.url) and bool(self.token)

    async def _ask(
        self,
        method: str,
        act: str,
        body: dict[str, Any] | None,
        seconds: float,
        query: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        if not self.present:
            raise NoShell
        timeout = aiohttp.ClientTimeout(total=seconds)
        headers = {"authorization": f"Bearer {self.token}"}
        address = f"{self.url}{act}"
        try:
            async with (
                aiohttp.ClientSession(timeout=timeout) as session,
                session.request(method, address, json=body, headers=headers, params=query) as reply,
            ):
                if reply.status != 200:
                    log.warning("desktop.shell_refused", act=act, status=reply.status)
                    raise ShellUnreachable
                answer: dict[str, Any] = await reply.json()
                return answer
        except (aiohttp.ClientError, TimeoutError) as error:
            log.warning("desktop.shell_unreachable", act=act, reason=type(error).__name__)
            raise ShellUnreachable from error

    async def facts(self) -> dict[str, Any]:
        return await self._ask("GET", "/facts", None, READ_SECONDS)

    async def start_with_windows(self, on: bool) -> bool | None:
        answer = await self._ask("PUT", "/start-with-windows", {"on": on}, READ_SECONDS)
        now = answer.get("startsWithWindows")
        return now if isinstance(now, bool) else None

    async def firewall(self) -> dict[str, Any]:
        return await self._ask("GET", "/firewall", None, READ_SECONDS)

    async def open_firewall(self, scope: Scope) -> dict[str, Any]:
        return await self._ask("POST", "/firewall", {"scope": scope}, PROMPT_SECONDS)

    async def set_sharing(self, on: bool) -> dict[str, Any]:
        return await self._ask("PUT", "/sharing", {"on": on}, READ_SECONDS)

    async def storage(self) -> dict[str, Any]:
        return await self._ask("GET", "/storage", None, READ_SECONDS)

    async def move_storage(self, folder: str) -> dict[str, Any]:
        return await self._ask("POST", "/storage/move", {"folder": folder}, READ_SECONDS)

    async def update(self) -> dict[str, Any]:
        return await self._ask("POST", "/update", {}, UPDATE_SECONDS)

    async def log(self, lines: int) -> dict[str, Any]:
        return await self._ask("GET", "/log", None, READ_SECONDS, {"lines": str(lines)})

    async def libraries(self) -> dict[str, Any]:
        return await self._ask("GET", "/libraries", None, READ_SECONDS)

    async def open_library(self, data_dir: str) -> dict[str, Any]:
        return await self._ask("POST", "/libraries/open", {"dataDir": data_dir}, READ_SECONDS)

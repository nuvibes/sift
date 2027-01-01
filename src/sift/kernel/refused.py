# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from collections.abc import Mapping

from fastapi import FastAPI, Request, Response
from starlette.exceptions import HTTPException


class Answered(Exception):
    status: int
    says: str = ""
    headers: Mapping[str, str] | None = None

    def told(self) -> str:
        return self.says or str(self)


def answer_with_the_errors_own(app: FastAPI) -> None:
    @app.exception_handler(Answered)
    async def _answered(request: Request, exc: Answered) -> Response:
        answer = HTTPException(exc.status, exc.told(), dict(exc.headers or {}) or None)
        answer.__cause__ = exc.__cause__ or exc
        return await app.exception_handlers[HTTPException](request, answer)  # type: ignore[no-any-return, misc]

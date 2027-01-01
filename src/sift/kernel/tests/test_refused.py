# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from fastapi import FastAPI
from fastapi.testclient import TestClient

import sift.main
from sift.kernel.refused import Answered

FIELD = {"Sift-Field": "folder"}


class _Gone(Answered):
    status = 404
    says = "That folder isn't here."
    headers = FIELD


class _InItsOwnWords(Answered, ValueError):
    status = 422


class _Broken(Answered):
    status = 500
    says = "Sift couldn't do that."


def _app() -> FastAPI:
    app = FastAPI()
    sift.main._add_error_handlers(app)
    seen: dict[str, object] = {}
    app.state.seen = seen

    @app.middleware("http")
    async def note(request, call_next):  # type: ignore[no-untyped-def]
        answer = await call_next(request)
        seen["reason"] = getattr(request.state, "reason", None)
        return answer

    @app.get("/gone")
    async def gone() -> None:
        raise _Gone("the row of 01ABC")

    @app.get("/words")
    async def words() -> None:
        raise _InItsOwnWords("Enter a name.")

    @app.get("/broken")
    async def broken() -> None:
        try:
            raise OSError("the disk is full")
        except OSError as error:
            raise _Broken from error

    return app


def test_the_answer_is_the_errors_own() -> None:
    client = TestClient(_app())
    gone = client.get("/gone")
    assert (gone.status_code, gone.json()) == (404, {"detail": "That folder isn't here."})
    assert gone.headers["Sift-Field"] == "folder"
    words = client.get("/words")
    assert (words.status_code, words.json()) == (422, {"detail": "Enter a name."})


def test_an_answer_of_500_keeps_its_cause_for_the_log() -> None:
    app = _app()
    broken = TestClient(app).get("/broken")
    assert (broken.status_code, broken.json()) == (500, {"detail": "Sift couldn't do that."})
    assert app.state.seen["reason"] == "the disk is full"

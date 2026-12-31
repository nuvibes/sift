# SPDX-License-Identifier: AGPL-3.0-or-later
"""The manifest's and the receipt's routes over HTTP: a page of a group, a token read before Join,
Try now, the receipt and its Undo, each with its refusals. Who may call them is the authz matrix's;
here an admitted press is what is asserted (`test_router`'s world)."""

from __future__ import annotations

import os
import time
from types import SimpleNamespace
from typing import Any

import pytest

from sift.kernel import wiring
from sift.kernel.tunnels import TUNNELS
from sift.kernel.wiring import provide
from sift.slices.swap import leftovers, receipt, token, undo_task
from sift.slices.swap.device import device_id_of
from sift.slices.swap.guest import GuestSession
from sift.slices.swap.models import ReceiptUndo
from sift.slices.swap.router import BEING_UNDONE
from sift.slices.swap.tests.test_router import world  # noqa: F401 (the routes' world)
from sift.slices.swap.tests.test_session import VIEWER

pytestmark = [pytest.mark.integration]


class _Folders:
    """A library with the swap's one folder in it, holding nothing any more."""

    async def get_folder(self, folder_id: str) -> object | None:
        if folder_id != "f-swap":
            return None
        return SimpleNamespace(
            id="f-swap", root_id="r1", rel_path="Received/Swap-00000001", name="Swap-00000001"
        )

    async def folders_in_subtree(self, root_id: str, under: str) -> list[object]:
        return []

    async def get_root(self, root_id: str) -> object | None:
        return None

    async def locations_in_folder(self, folder_id: str) -> list[object]:
        return []


class _Remover:
    def __init__(self) -> None:
        self.folders: list[str] = []

    async def remove(self, *_args: Any, **_kwargs: Any) -> None:  # pragma: no cover (no files)
        return None

    async def remove_many(self, *_args: Any, **_kwargs: Any) -> Any:  # pragma: no cover
        return None

    async def remove_folder(self, folder_id: str, **_kwargs: Any) -> None:
        self.folders.append(folder_id)


class _Queue:
    """The task queue, as far as the Undo's press reaches it."""

    def __init__(self) -> None:
        self.queued: list[tuple[str, dict[str, Any]]] = []
        self.live = True

    async def enqueue(self, job_type: str, payload: dict[str, Any], **_kwargs: Any) -> str:
        self.queued.append((job_type, payload))
        return "job-1"

    async def is_live(self, job_type: str, payload: dict[str, Any]) -> bool:
        return self.live


class _Context:
    """A task's run, as far as the Undo reads it: its payload, no stop, a note."""

    def __init__(self, payload: dict[str, Any]) -> None:
        self.payload = payload
        self.notes: list[str] = []

    def require_str(self, key: str, message: str) -> str:
        return str(self.payload[key])

    def stopping(self) -> str | None:
        return None

    async def set_note(self, note: str) -> None:
        self.notes.append(note)


class _Content:
    async def existing_ids(self, asset_ids: list[str]) -> set[str]:
        return set(asset_ids)


class _Access:
    async def load_viewer(self, user_id: str, **_kwargs: Any) -> object:
        return SimpleNamespace(id=user_id, is_admin=True)


class _OneTunnel:
    async def list(self) -> list[object]:
        return [SimpleNamespace(id="t1", name="Tunnel one", can_host=True, up=False, endpoint=None)]


async def test_a_token_is_read_before_join_without_a_dial(world: Any) -> None:  # noqa: F811
    client, sessions, _hoster, _route = world
    device = device_id_of(os.urandom(32))
    made = token.mint("8.8.4.4", 40000, device, sessions.now())
    read = await client.post("/api/swap/token/read", json={"token": made.text})
    assert read.status_code == 200, read.text
    assert read.json() == {
        "device_id": device,
        "device_name": None,
        "expires": made.expires,
        "swapped_before": 0,
    }
    bad = await client.post("/api/swap/token/read", json={"token": "not a token"})
    assert bad.status_code == 409 and bad.headers["Sift-Field"]


async def test_a_page_try_now_and_the_answer_refuse_what_is_not_there(world: Any) -> None:  # noqa: F811
    client, _sessions, _hoster, _route = world
    provide(client._transport.app, wiring.ACCESS, SimpleNamespace())
    assert (await client.get("/api/swap/sessions/nope/groups/loose/files")).status_code == 404
    assert (await client.post("/api/swap/sessions/nope/retry")).status_code == 404
    for page in ("shared-files", "refused-files", "added-files"):
        assert (await client.get(f"/api/swap/sessions/nope/{page}")).status_code == 404
    started = await client.post(
        "/api/swap/start",
        json={"chosen": [{"kind": "person", "id": "p1"}], "tunnel_id": "tunnel-host"},
    )
    session_id = started.json()["session_id"]
    page = await client.get(f"/api/swap/sessions/{session_id}/groups/loose/files?limit=10")
    assert page.status_code == 409
    assert (
        await client.get(f"/api/swap/sessions/{session_id}/groups/x/files?limit=999")
    ).status_code == 422
    retry = await client.post(f"/api/swap/sessions/{session_id}/retry")
    assert retry.status_code == 409
    # A waiting host: the token's expiry, and nothing of a manifest yet.
    view = (await client.get(f"/api/swap/sessions/{session_id}")).json()
    assert view["token_expires"] == started.json()["expires"] and view["manifest"] is None
    for page in ("shared-files", "refused-files", "added-files"):
        nothing = await client.get(f"/api/swap/sessions/{session_id}/{page}?limit=200")
        assert nothing.json() == {"files": [], "total": 0}
    # A group the offer does not have is said so; an answer with no offer, as before.
    taken = await client.post(
        f"/api/swap/sessions/{session_id}/take", json={"skipped_groups": ["loose"]}
    )
    assert taken.status_code == 409
    no_receipt = await client.get(f"/api/swap/receipts/{session_id}")
    assert no_receipt.status_code == 404
    await client.post(f"/api/swap/sessions/{session_id}/end")


async def test_a_group_not_in_the_offer_is_refused_by_name(
    world: Any,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, sessions, _hoster, _route = world
    started = await client.post(
        "/api/swap/start",
        json={"chosen": [{"kind": "person", "id": "p1"}], "tunnel_id": "tunnel-host"},
    )
    session_id = started.json()["session_id"]

    def no_such_group(*_args: Any) -> Any:
        raise ValueError("That group isn't in the offer.")

    def no_page(*_args: Any, **_kwargs: Any) -> Any:
        raise KeyError("site:9")

    monkeypatch.setattr(sessions, "with_groups", no_such_group)
    monkeypatch.setattr(sessions, "group_files", no_page)
    for route in ("take", "weigh"):
        answer = await client.post(
            f"/api/swap/sessions/{session_id}/{route}", json={"skipped_groups": ["site:9"]}
        )
        assert answer.status_code == 422 and "group" in answer.text
    page = await client.get(f"/api/swap/sessions/{session_id}/groups/site:9/files")
    assert page.status_code == 404
    await client.post(f"/api/swap/sessions/{session_id}/end")


async def test_the_receipt_reads_back_and_its_undo_runs_once(world: Any) -> None:  # noqa: F811
    client, sessions, _hoster, _route = world
    app = client._transport.app
    remover = _Remover()
    provide(app, wiring.LIBRARY, _Folders())
    provide(app, wiring.ACCESS, SimpleNamespace())
    provide(app, receipt.REMOVER, remover)
    provide(app, TUNNELS, _OneTunnel())
    queue = _Queue()
    provide(app, wiring.QUEUE, queue)
    provide(app, wiring.CONTENT, _Content())
    store = sessions.store
    session_id = "01HRECEIPT" + "ROUTES00000001"
    await store.create(session_id, role="guest", started_at=1, started_by=VIEWER, tunnel_id="t1")
    await store.add_sent(session_id, files=1, sent_bytes=10)
    await store.set_rate(session_id, 8000)
    await sessions.store.database.execute(
        "UPDATE swap_sessions SET folder_id = 'f-swap' WHERE id = ?", (session_id,)
    )
    await store.end(session_id, state="done", reason="done", now=int(time.time()))

    shown = await client.get(f"/api/swap/receipts/{session_id}")
    assert shown.status_code == 200, shown.text
    said = shown.json()
    assert said["can_undo"] and said["tunnel"] == "Tunnel one"
    assert said["folder"] == {"id": "f-swap", "path": "Received/Swap-00000001", "own": True}
    # The last rate through a tunnel is the one a swap through it measured.
    tunnels = (await client.get("/api/swap/tunnels")).json()
    assert tunnels[0]["rate_bps"] == 8000

    # The press answers at once: the Undo is under way, and its task is queued.
    undoing = await client.post(f"/api/swap/receipts/{session_id}/undo")
    assert undoing.status_code == 200, undoing.text
    body = undoing.json()
    assert body["undoing"] and not body["can_undo"] and body["undo"] is None
    assert queue.queued == [(undo_task.UNDO_SWAP, {"session": session_id})]
    assert remover.folders == []
    # A second press while it runs is refused; one whose task was lost hands it back to one.
    queue.live = False
    second = await client.post(f"/api/swap/receipts/{session_id}/undo")
    assert second.status_code == 409 and "Sift is still undoing this Swap." in second.text
    assert len(queue.queued) == 2

    await undo_task.run(
        _Context({"session": session_id}),  # type: ignore[arg-type]
        sessions=sessions,
        parts=lambda: (_Folders(), _Access(), remover),  # type: ignore[arg-type,return-value]
    )
    shown_again = (await client.get(f"/api/swap/receipts/{session_id}")).json()
    assert shown_again["undo"]["files"] == 0 and shown_again["undo"]["from_disk"]
    assert not shown_again["can_undo"] and not shown_again["undoing"]
    assert remover.folders == ["f-swap"]
    again = await client.post(f"/api/swap/receipts/{session_id}/undo")
    assert again.status_code == 409 and "already" in again.text

    other = "01HRECEIPTROUTES00000002"
    await store.create(other, role="guest", started_at=1, started_by=VIEWER)
    await store.end(other, state="ended", reason="ended_by_you", now=2)
    nothing = await client.post(f"/api/swap/receipts/{other}/undo")
    assert (
        nothing.status_code == 409
        and "This Swap didn't add any files to your library, so there's nothing to undo."
        in nothing.text
    )


async def test_two_presses_of_undo_at_once_begin_it_once(world: Any) -> None:  # noqa: F811
    """The second press lands while the first is still reading what the swap made."""
    client, sessions, _hoster, _route = world
    app = client._transport.app
    swap = "01HRECEIPTROUTES00000003"
    path = f"/api/swap/receipts/{swap}/undo"
    other: list[Any] = []

    class _PressedMeanwhile(_Content):
        async def existing_ids(self, asset_ids: list[str]) -> set[str]:
            if not other:
                other.append(None)
                other[0] = await client.post(path)
            return await super().existing_ids(asset_ids)

    queue = _Queue()
    provide(app, wiring.LIBRARY, _Folders())
    provide(app, wiring.ACCESS, SimpleNamespace())
    provide(app, wiring.QUEUE, queue)
    provide(app, wiring.CONTENT, _PressedMeanwhile())
    store = sessions.store
    await store.create(swap, role="guest", started_at=1, started_by=VIEWER)
    await store.add_sent(swap, files=1, sent_bytes=10)
    await store.database.execute(
        "UPDATE swap_sessions SET folder_id = 'f-swap' WHERE id = ?", (swap,)
    )
    await store.end(swap, state="done", reason="done", now=2)

    first = await client.post(path)

    assert other[0].status_code == 200 and other[0].json()["undoing"]
    assert (first.status_code, first.json()["detail"]) == (409, BEING_UNDONE)
    assert queue.queued == [(undo_task.UNDO_SWAP, {"session": swap})], "one task"
    (said,) = await store.database.fetch_all(
        "SELECT COUNT(*) AS n FROM workbench_decisions WHERE verb = 'swap_undone'", ()
    )
    assert said["n"] == 1, "History says one Undo"


class _Refusing(_Remover):
    async def remove_folder(self, folder_id: str, **_kwargs: Any) -> None:
        raise PermissionError("read-only")


async def test_a_folder_the_remover_refuses_stays_and_is_said() -> None:
    folder = await _Folders().get_folder("f-swap")
    left = await receipt._clear_emptied(
        _Folders(),  # type: ignore[arg-type]
        _Refusing(),
        [folder],  # type: ignore[list-item]
        actor=SimpleNamespace(),  # type: ignore[arg-type]
        short_id="00000001",
    )
    assert left == 0


async def test_a_page_and_try_now_answer_with_what_the_session_says(
    world: Any,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, sessions, _hoster, _route = world
    started = await client.post(
        "/api/swap/start",
        json={"chosen": [{"kind": "person", "id": "p1"}], "tunnel_id": "tunnel-host"},
    )
    session_id = started.json()["session_id"]
    monkeypatch.setattr(sessions, "group_files", lambda *_args, **_kwargs: ([], 3))
    monkeypatch.setattr(sessions, "try_now", lambda *_args: None)
    page = await client.get(f"/api/swap/sessions/{session_id}/groups/loose/files?offset=5")
    assert page.json() == {"files": [], "total": 3}
    assert (await client.post(f"/api/swap/sessions/{session_id}/retry")).status_code == 200
    await client.post(f"/api/swap/sessions/{session_id}/end")


async def test_past_swaps_are_listed_newest_first_a_page_at_a_time(world: Any) -> None:  # noqa: F811
    """Only swaps that have ended, newest first, each with whom, which way, how much, how it ended
    and whether it was undone; a live one is not a past swap."""
    client, sessions, _hoster, _route = world
    store = sessions.store
    for n, (role, reason) in enumerate((("guest", "done"), ("host", "lost"), ("guest", "done"))):
        session_id = f"01HPASTSWAPS000000000000{n}"
        await store.create(session_id, role=role, started_at=10 + n, started_by=VIEWER)
        await store.add_sent(session_id, files=n + 1, sent_bytes=100 * (n + 1))
        await store.end(
            session_id, state="done" if reason == "done" else "failed", reason=reason, now=20 + n
        )
    await store.create("01HPASTSWAPSLIVE000000000", role="guest", started_at=99, started_by=VIEWER)
    await receipt.mark_undone(
        store.database, "01HPASTSWAPS0000000000000", ReceiptUndo(at=30, files=1)
    )

    first = await client.get("/api/swap/past?limit=2")
    assert first.status_code == 200, first.text
    page = first.json()
    assert page["total"] == 3
    assert [one["session_id"][-1] for one in page["swaps"]] == ["2", "1"]
    newest = page["swaps"][0]
    assert (newest["role"], newest["files"], newest["bytes"], newest["reason"]) == (
        "guest",
        3,
        300,
        "done",
    )
    rest = (await client.get("/api/swap/past?limit=2&offset=2")).json()
    assert [(one["session_id"][-1], one["undone"]) for one in rest["swaps"]] == [("0", True)]
    assert (await client.get("/api/swap/past?limit=1000")).status_code == 422


async def test_an_undo_calls_off_sifts_tasks_on_its_files_and_clears_what_it_left_staged(
    world: Any,  # noqa: F811
) -> None:
    _client, sessions, _hoster, _route = world
    database = sessions.store.database
    called_off: list[tuple[str, str | None]] = []

    async def cancel(job_id: str, *, why: str | None = None) -> list[str]:
        called_off.append((job_id, why))
        return [job_id]

    queued: list[tuple[str, dict[str, Any], int]] = []

    async def enqueue(job_type: str, payload: dict[str, Any], **kwargs: Any) -> str:
        queued.append((job_type, payload, kwargs["priority"]))
        return "again"

    sessions.jobs = SimpleNamespace(cancel=cancel, enqueue=enqueue)
    for job_id, asset_id, state in (
        ("j-1", "a-1", "running"),
        ("j-2", "a-1", "queued"),
        ("j-3", "a-2", "done"),
        ("j-4", "a-9", "queued"),
        ("j-5", "a-2", "paused"),
    ):
        await database.execute(
            "INSERT INTO jobs (id, type, state, payload, created_at, updated_at)"
            " VALUES (?, 'probe', ?, ?, 1, 1)",
            (job_id, state, f'{{"asset_id": "{asset_id}"}}'),
        )
    assert await sessions.release_files(["a-1", "a-2"]) == 3
    assert [one for one, _ in called_off] == ["j-1", "j-2", "j-5"] and called_off[0][1]
    # The file stayed (held open, or kept): what was called off on it is queued again, once; what
    # was kept of a file that went is let go.
    assert await sessions.restore_files(["a-1"], ["a-1", "a-2"]) == 2
    assert queued == [("probe", {"asset_id": "a-1"}, 100)] * 2
    assert sessions.called_off == {}
    assert await sessions.restore_files(["a-1"], ["a-1"]) == 2 - 2, "never twice"
    # Nothing running on the files: nothing called off. A queue that refuses is not the Undo's end.
    assert await sessions.release_files(["a-3"]) == 0

    async def refuses(job_id: str, *, why: str | None = None) -> list[str]:
        raise RuntimeError("the queue is closed")

    sessions.jobs = SimpleNamespace(cancel=refuses)
    assert await sessions.release_files(["a-1"]) == 0
    sessions.jobs = SimpleNamespace()
    assert await sessions.release_files(["a-1"]) == 0

    store = sessions.store
    swap = "01HUNDOCLEARSSTAGED000001"
    await store.create(swap, role="guest", started_at=1, started_by=VIEWER)
    sessions.staging.mkdir(parents=True, exist_ok=True)
    staged = sessions.staging / "left.part"
    staged.write_bytes(b"part of a file")
    outside = sessions.staging.parent / "not-ours.part"
    outside.write_bytes(b"never staged here")
    for key, path in (("k1", staged), ("k2", outside)):
        await store.put_manifest(
            swap, key, size=14, chunk_size=4, digest=None, staged_path=str(path), now=1
        )
    sessions._live[swap] = SimpleNamespace()
    assert await sessions.clear_staged(swap) == 0, "a live swap's staged files are its own"
    del sessions._live[swap]
    assert await sessions.clear_staged(swap) == 2
    assert not staged.exists() and outside.exists()
    assert await store.manifests_of(swap) == []


async def test_the_tokens_joined_before_are_kept_to_a_bound(
    world: Any,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _client, sessions, _hoster, _route = world
    monkeypatch.setattr(leftovers, "JOINED_TOKENS_KEPT", 2)
    for n in range(3):
        guest = object.__new__(GuestSession)
        guest.__dict__.update(
            id=f"g{n}", secret=bytes([n]) * 16, peer=object(), reason=None, job_id=None
        )
        sessions.forget(guest)
    assert len(sessions.joined) == 2
    assert bytes([0]) * 16 not in sessions.joined, "the oldest goes first"
    assert bytes([2]) * 16 in sessions.joined and "not a secret" not in sessions.joined

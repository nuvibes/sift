# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from sift.kernel.refused import Answered


class BackupError(Answered):
    status = 422


class NotABackup(BackupError):
    pass


class BackupTooNew(BackupError):
    pass


class BackupTooOld(BackupError):
    pass


class DestinationRefused(BackupError):
    status = 409


class Busy(BackupError):
    status = 409


class NotThere(BackupError):
    status = 404


class NoRoomToUnpack(BackupError):
    pass


class SnapshotDamaged(BackupError):
    pass

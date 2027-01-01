# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations


class BackupError(Exception):
    pass


class NotABackup(BackupError):
    pass


class BackupTooNew(BackupError):
    pass


class BackupTooOld(BackupError):
    pass


class DestinationRefused(BackupError):
    pass


class Busy(BackupError):
    pass


class NotThere(BackupError):
    pass


class NoRoomToUnpack(BackupError):
    pass


class SnapshotDamaged(BackupError):
    pass

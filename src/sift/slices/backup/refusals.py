# SPDX-License-Identifier: AGPL-3.0-or-later
"""The refusals the backup feature and its libraries make."""

from __future__ import annotations


class BackupError(Exception):
    """Base for the refusals this feature makes, so a router can catch one thing."""


class NotABackup(BackupError):
    """The file offered for restore is not a backup Sift wrote."""


class BackupTooNew(BackupError):
    """The backup came from a newer Sift; migrating backwards would destroy the good copy."""


class BackupTooOld(BackupError):
    """The backup came from a Sift too old for this one to bring forward; refused first."""


class DestinationRefused(BackupError):
    """The folder chosen for scheduled backups cannot be written to."""


class Busy(BackupError):
    """Work that copies, replaces or leaves this library is already running. Tried again later."""


class NotThere(BackupError):
    """The backup a press named is not in the backup folder, or could not be moved from it."""


class NoRoomToUnpack(BackupError):
    """The drive a backup would be unpacked onto has no room for what the archive holds."""


class SnapshotDamaged(BackupError):
    """The copy of the library failed its check, so no backup was made of it."""

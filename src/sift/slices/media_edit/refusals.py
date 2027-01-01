# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from sift.kernel.jobs import JobFailedPermanently
from sift.kernel.reach import VAULT_LOCKED, ConcealedByVault
from sift.kernel.refused import Answered


class Refused(Answered, ValueError):
    status = 409


class NotFound(Refused):
    status = 404


class NotAllowed(Refused):
    status = 403


class VaultLocked(NotFound, ConcealedByVault):
    status = 423
    says = VAULT_LOCKED


class ProductionFailed(JobFailedPermanently):
    pass

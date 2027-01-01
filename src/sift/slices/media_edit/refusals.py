# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from sift.kernel.jobs import JobFailedPermanently
from sift.kernel.reach import ConcealedByVault


class Refused(ValueError):
    pass


class NotFound(Refused):
    pass


class NotAllowed(Refused):
    pass


class VaultLocked(NotFound, ConcealedByVault):
    pass


class ProductionFailed(JobFailedPermanently):
    pass

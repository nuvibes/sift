# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from sift.kernel.db import registered_components, too_old_to_bring_forward


def wind_one_back(versions: dict[str, int]) -> str:
    for name in sorted(versions):
        trial = {**versions, name: versions[name] - 1}
        if too_old_to_bring_forward(trial) is None:
            versions[name] = trial[name]
            return name
    raise AssertionError("no component has a baseline below its pin")


def wind_below_a_baseline(versions: dict[str, int]) -> str:
    components = registered_components()
    for name in sorted(versions):
        baseline = components[name].baseline if name in components else None
        if baseline is not None and baseline > 1:
            versions[name] = baseline - 1
            return name
    raise AssertionError("no component has a baseline above its first version")

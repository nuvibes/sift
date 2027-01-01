#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import json
import sys
from dataclasses import dataclass
from typing import Any

ALLOWED_SPDX = frozenset(
    {
        "MIT",
        "MIT-0",
        "BSD-2-Clause",
        "BSD-3-Clause",
        "BSD-3-Clause-Clear",
        "ISC",
        "Apache-2.0",
        "Apache-1.1",
        "Python-2.0",
        "Python-2.0.1",
        "PSF-2.0",
        "HPND",
        "MIT-CMU",
        "Zlib",
        "0BSD",
        "Unlicense",
        "CC0-1.0",
        "BlueOak-1.0.0",
        "WTFPL",
        "MPL-2.0",
        "LGPL-2.0-or-later",
        "LGPL-2.1-only",
        "LGPL-2.1-or-later",
        "LGPL-3.0-only",
        "LGPL-3.0-or-later",
        "GPL-2.0-or-later",
        "GPL-3.0-only",
        "GPL-3.0-or-later",
        "AGPL-3.0-only",
        "AGPL-3.0-or-later",
    }
)

INCOMPATIBLE_SPDX = frozenset(
    {
        "GPL-1.0-only",
        "GPL-1.0-or-later",
        "GPL-2.0-only",
        "GPL-2.0",
        "GPL-1.0",
        "SSPL-1.0",
        "Elastic-2.0",
        "BUSL-1.1",
    }
)

ALLOWED_NAME_SUBSTRINGS = (
    "mit license",
    "mit-0",
    "bsd license",
    "bsd-2",
    "bsd-3",
    "3-clause bsd",
    "2-clause bsd",
    "apache software license",
    "apache-2",
    "apache 2",
    "mozilla public license",
    "mpl-2",
    "mpl 2",
    "isc license",
    "python software foundation",
    "psf",
    "the unlicense",
    "unlicense",
    "public domain",
    "cc0",
    "zlib",
    "gnu lesser general public license",
    "lgpl",
    "gnu library or lesser general public license",
    "gnu general public license v3",
    "gplv3",
    "gnu affero",
    "agpl",
)

INCOMPATIBLE_NAME_SUBSTRINGS = (
    "server side public license",
    "sspl",
    "commons clause",
    "business source",
    "proprietary",
)

REVIEWED_EXCEPTIONS = {
    "protobuf": "BSD-3-Clause, read from the bundled LICENSE and metadata.",
    "multidict": "Apache-2.0, read from the package metadata License field.",
    "sqlite-vec": "MIT or Apache-2.0, read from the package metadata and the project's own "
    "LICENSE-APACHE and LICENSE-MIT files.",
}

ALLOWED = "allowed"
INCOMPATIBLE = "incompatible"
UNKNOWN = "unknown"


@dataclass(frozen=True)
class Finding:
    name: str
    version: str
    license: str
    verdict: str


def _verdict_for_token(token: str) -> str:
    token = token.strip().strip("()").strip()
    if not token:
        return UNKNOWN
    if token in ALLOWED_SPDX:
        return ALLOWED
    if token in INCOMPATIBLE_SPDX:
        return INCOMPATIBLE
    low = token.lower()
    if any(bad in low for bad in INCOMPATIBLE_NAME_SUBSTRINGS):
        return INCOMPATIBLE
    if any(good in low for good in ALLOWED_NAME_SUBSTRINGS):
        return ALLOWED
    return UNKNOWN


def _verdict_for_expression(expression: str) -> str:
    expr = expression.strip().strip("()").strip()
    if " AND " in expr:
        parts = [_verdict_for_token(p) for p in expr.split(" AND ")]
        if all(p == ALLOWED for p in parts):
            return ALLOWED
        return INCOMPATIBLE if INCOMPATIBLE in parts else UNKNOWN
    if " OR " in expr:
        parts = [_verdict_for_token(p) for p in expr.split(" OR ")]
        if ALLOWED in parts:
            return ALLOWED
        return INCOMPATIBLE if INCOMPATIBLE in parts else UNKNOWN
    return _verdict_for_token(expr)


def _license_strings(component: dict[str, Any]) -> list[str]:
    strings: list[str] = []
    for entry in component.get("licenses", []):
        if "expression" in entry:
            strings.append(str(entry["expression"]))
        elif "license" in entry:
            lic = entry["license"]
            strings.append(str(lic.get("id") or lic.get("name") or "").strip())
    return [s for s in strings if s]


def _component_verdict(component: dict[str, Any]) -> tuple[str, str]:
    declared = _license_strings(component)
    if not declared:
        name = str(component.get("name", "")).lower()
        if name in REVIEWED_EXCEPTIONS:
            return ALLOWED, f"undeclared; {REVIEWED_EXCEPTIONS[name]}"
        return UNKNOWN, "no license declared"

    verdicts = [_verdict_for_expression(s) for s in declared]
    joined = "; ".join(declared)
    if ALLOWED in verdicts:
        return ALLOWED, joined
    return (INCOMPATIBLE if INCOMPATIBLE in verdicts else UNKNOWN), joined


def scan(sbom: dict[str, Any]) -> list[Finding]:
    findings: list[Finding] = []
    for component in sbom.get("components", []):
        verdict, detail = _component_verdict(component)
        if verdict != ALLOWED:
            findings.append(
                Finding(
                    name=str(component.get("name", "?")),
                    version=str(component.get("version", "?")),
                    license=detail,
                    verdict=verdict,
                )
            )
    return findings


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print("usage: check_licenses.py sbom.cdx.json", file=sys.stderr)
        return 2

    with open(argv[1]) as handle:
        sbom = json.load(handle)

    total = len(sbom.get("components", []))
    findings = scan(sbom)

    if not findings:
        print(f"licenses: {total} components, all compatible with AGPL-3.0")
        return 0

    print(
        f"licenses: {len(findings)} of {total} components are not known-compatible with AGPL-3.0:"
    )
    for f in sorted(findings, key=lambda f: (f.verdict, f.name)):
        print(f"  {f.verdict:12} {f.name} {f.version}: {f.license}")
    print(
        "\nAn incompatible license cannot ship in an AGPL-3.0 distribution. An unrecognized one has "
        "to be read by hand: if it is compatible, add its identifier to ALLOWED_SPDX, or the package "
        "to REVIEWED_EXCEPTIONS with the license you verified."
    )
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))

# SPDX-License-Identifier: AGPL-3.0-or-later
"""A capture hears a logger an earlier test used, and used again under another configuration."""

from __future__ import annotations

from structlog.testing import capture_logs

from sift.kernel.log import configure_logging, get_logger


def test_a_logger_used_before_the_log_was_configured_again_is_heard() -> None:
    log = get_logger("sift.testing.heard")
    configure_logging("INFO")
    log.info("heard.first")
    configure_logging("INFO")

    with capture_logs() as said:
        log.info("heard.again")

    assert [line["event"] for line in said] == ["heard.again"]

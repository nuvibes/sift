# SPDX-License-Identifier: AGPL-3.0-or-later
"""A capture hears a logger an earlier test used, and used again under another configuration;
and a log one test configured is not the next test's."""

from __future__ import annotations

import logging

from structlog.testing import capture_logs

from sift.kernel.log import (
    configure_logging,
    get_logger,
    redacts_personal,
    root_handlers,
    root_level,
)
from sift.testing.logs import log_handed_back


def test_a_logger_used_before_the_log_was_configured_again_is_heard() -> None:
    log = get_logger("sift.testing.heard")
    configure_logging("INFO")
    log.info("heard.first")
    configure_logging("INFO")

    with capture_logs() as said:
        log.info("heard.again")

    assert [line["event"] for line in said] == ["heard.again"]


def test_a_log_configured_inside_the_keeping_is_gone_after_it() -> None:
    level, handlers = root_level(), root_handlers()
    with log_handed_back():
        configure_logging("DEBUG")
        assert root_level() == logging.DEBUG
        assert root_handlers() != handlers
    assert root_level() == level
    assert root_handlers() == handlers


def test_a_log_told_to_show_names_scrubs_them_again_after_the_keeping() -> None:
    assert redacts_personal()
    with log_handed_back():
        configure_logging("INFO", redact_personal=False)
        assert not redacts_personal()
    assert redacts_personal()


def test_one_test_configures_the_log() -> None:
    configure_logging("DEBUG")


def test_the_next_test_finds_the_log_as_the_run_began() -> None:
    assert root_level() != logging.DEBUG

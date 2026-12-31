# SPDX-License-Identifier: AGPL-3.0-or-later
"""What a download can fail with, in words a person can act on; never the URL or a path."""

from __future__ import annotations


class DownloadError(Exception):
    """A download did not complete; the type alone decides retry or wait, never the wording."""

    def __init__(
        self,
        message: str,
        *,
        code: str | None = None,
        tier: int | None = None,
        a_tunnel_would_help: bool = False,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.tier = tier
        self.a_tunnel_would_help = a_tunnel_would_help


PRIVATE_NETWORK_REFUSED = (
    "Sift blocked this link because it tried to connect to the computer running Sift"
    " or your private network."
)


class PrivateNetworkRefused(DownloadError):
    """The proxy refused a connection into this device or the private network; never retried."""


class UnsupportedURL(DownloadError):
    """Nothing here knows how to fetch this address. Not retryable."""


class LoginRequired(DownloadError):
    """The site needs a login and there is no usable saved one."""


class CookiesNeeded(LoginRequired):
    """The site refused and no Cookies are saved: a wait, so catch it before LoginRequired."""


class NothingFound(DownloadError):
    """The address was reachable, but no media came back from it. Not retryable."""


class FetchFailed(DownloadError):
    """A direct fetch of a media address did not complete; often transient, so retryable."""


class NoAnswer(FetchFailed):
    """The Site went quiet past Give up after no response for; final, since a retry waits the same."""


NO_ANSWER_MESSAGE = "The Site stopped responding. Try again later."


def nothing_message(site: str) -> str:
    return (
        f"Sift couldn't find anything to download from {site}. The post may be private,"
        " deleted, or not have any media."
    )


def busy_message(site: str) -> str:
    return f"{site} is busy. Try again in a few minutes."

# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations


class DownloadError(Exception):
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
    pass


class UnsupportedURL(DownloadError):
    pass


class LoginRequired(DownloadError):
    pass


class CookiesNeeded(LoginRequired):
    pass


class NothingFound(DownloadError):
    pass


class FetchFailed(DownloadError):
    pass


class NoAnswer(FetchFailed):
    pass


NO_ANSWER_MESSAGE = "The Site stopped responding. Try again later."


def nothing_message(site: str) -> str:
    return (
        f"Sift couldn't find anything to download from {site}. The post may be private,"
        " deleted, or not have any media."
    )


def busy_message(site: str) -> str:
    return f"{site} is busy. Try again in a few minutes."

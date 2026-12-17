"""
This module contains helpers for multi-factor-authentication tasks.
"""

from __future__ import annotations

import logging
import random
import string
from datetime import timedelta
from typing import TYPE_CHECKING

from django.conf import settings
from django.contrib.auth import get_user_model
from django.utils import timezone

if TYPE_CHECKING:
    from django.http import HttpRequest

    from ..models import User

authlog = logging.getLogger("auth")


def generate_challenge(challenge_len: int) -> str:
    """
    This function generates a random challenge of the given length. It consists of ascii letters and digits.

    Example usage: :class:`~integreat_cms.cms.views.settings.webauthn.get_mfa_challenge_view.GetMfaChallengeView`

    :param challenge_len: The desired length of the challenge
    :return: A random string of the requested length
    """
    return "".join(
        [
            random.SystemRandom().choice(string.ascii_letters + string.digits)
            for i in range(challenge_len)
        ],
    )


def start_mfa_login(request: HttpRequest, user: User, passwordless: bool) -> None:
    """
    Store the user who wants to log in in the session, so the second step of the login can be performed.

    :param request: The current request
    :param user: The user who tries to log in
    :param passwordless: Whether the first step was the passwordless login (i.e. no password was verified)
    """
    request.session["mfa_user_id"] = user.id
    request.session["mfa_passwordless"] = passwordless


def get_mfa_user(request: HttpRequest) -> User | None:
    """
    Get the user from the session if it exists. This method can be used for the passwordless login, as well as the usual login mode.

    :param request: The current request
    :return: The user
    """
    if "mfa_user_id" in request.session:
        return (
            get_user_model().objects.filter(id=request.session["mfa_user_id"]).first()
        )
    return None


def is_passwordless_mfa_login(request: HttpRequest) -> bool:
    """
    Check whether the current login attempt was started via the passwordless login. In this case, the password has not
    been verified and only the FIDO key may be used for authentication.

    :param request: The current request
    :return: Whether the password step was skipped
    """
    return request.session.get("mfa_passwordless", True)


def lock_mfa_user(user: User) -> User:
    """
    Fetch the given user from the database and lock the row until the end of the current transaction. This serializes
    concurrent attempts to authenticate with the second factor, so they cannot bypass the lockout by racing each other.
    Must be called inside :func:`~django.db.transaction.atomic`.

    :param user: The user who tries to log in
    :return: The locked user with up-to-date values
    """
    users = get_user_model().objects.select_for_update()
    if hasattr(users, "nocache"):
        users = users.nocache()
    return users.get(id=user.id)


def is_mfa_locked(user: User) -> bool:
    """
    Check whether the second factor of the given user is temporarily locked because of too many failed attempts.
    To prevent races, the user should be locked via :func:`lock_mfa_user` beforehand.

    :param user: The user who tries to log in
    :return: Whether the user is locked
    """
    return bool(user.mfa_locked_until and user.mfa_locked_until > timezone.now())


def register_failed_mfa_attempt(user: User) -> None:
    """
    Count a failed attempt to authenticate with the second factor and lock the second factor of the user
    temporarily if :attr:`~integreat_cms.core.settings.MFA_MAX_FAILED_ATTEMPTS` is reached.
    To prevent races, the user should be locked via :func:`lock_mfa_user` beforehand.

    :param user: The user who failed to log in
    """
    user.failed_mfa_attempts += 1
    if user.failed_mfa_attempts >= settings.MFA_MAX_FAILED_ATTEMPTS:
        authlog.warning(
            "Second factor of account %r locked for %d minutes after %d failed attempts",
            user,
            settings.MFA_LOCKOUT_MINUTES,
            user.failed_mfa_attempts,
        )
        user.failed_mfa_attempts = 0
        user.mfa_locked_until = timezone.now() + timedelta(
            minutes=settings.MFA_LOCKOUT_MINUTES,
        )
    user.save(update_fields=["failed_mfa_attempts", "mfa_locked_until"])


def reset_failed_mfa_attempts(user: User) -> None:
    """
    Reset the counter of failed attempts after a successful authentication with the second factor

    :param user: The user who successfully logged in
    """
    if user.failed_mfa_attempts or user.mfa_locked_until:
        user.failed_mfa_attempts = 0
        user.mfa_locked_until = None
        user.save(update_fields=["failed_mfa_attempts", "mfa_locked_until"])

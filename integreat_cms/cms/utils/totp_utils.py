"""
This module contains helper functions that are used within the TOTP registration and authentication.
"""

from __future__ import annotations

import base64
import io
from datetime import datetime, UTC
from typing import TYPE_CHECKING

import pyotp
import qrcode
from django.conf import settings
from django.contrib.auth import get_user_model
from django.db.models import Q
from pyotp.utils import strings_equal

if TYPE_CHECKING:
    from ..models import User


def generate_totp_qrcode(key: str, user: User) -> str:
    """
    Render event form for HTTP GET requests

    :param key: The required key to generate the QR code
    :param user: The user account that is trying to add TOTP to its account
    :return: The QR code as a base64-encoded string
    """
    qr_string = pyotp.TOTP(key).provisioning_uri(
        name=user.username,
        issuer_name=settings.BRANDING_TITLE,
    )

    img = qrcode.make(qr_string)

    img_byte_arr = io.BytesIO()
    img.save(img_byte_arr, format="PNG")
    img_byte_val = img_byte_arr.getvalue()

    return "data:image/png;base64," + base64.b64encode(
        img_byte_val,
    ).decode("utf-8")


def get_totp_timestep(given_totp_code: str | None, key: str | None) -> int | None:
    r"""
    Get the time step of the given code, accepting one time step of clock drift in each direction

    :param given_totp_code: The entered TOTP code form the user
    :param key: The key that is used for the generation of the true code
    :return: The time step for which the given code is valid or ``None`` if the code is invalid
    """
    if not key or not given_totp_code:
        return None
    totp = pyotp.TOTP(key)
    current_timestep = totp.timecode(datetime.now(tz=UTC))
    for timestep in (current_timestep - 1, current_timestep, current_timestep + 1):
        if strings_equal(str(given_totp_code), totp.generate_otp(timestep)):
            return timestep
    return None


def check_totp_code(given_totp_code: str | None, key: str | None) -> bool:
    r"""
    Helper method to check the given code with the initial key

    :param given_totp_code: The entered TOTP code form the user
    :param key: The key that is used for the generation of the true code
    :return: True if the given code matches the initiated
    """
    return get_totp_timestep(given_totp_code, key) is not None


def use_totp_code(given_totp_code: str | None, user: User) -> bool:
    r"""
    Check the given code of the user and mark it as used, so the same code (or any older one) cannot be used again.
    This is safe against concurrent requests, because the time step is only stored if it is newer than the last one.

    :param given_totp_code: The entered TOTP code form the user
    :param user: The user who tries to authenticate
    :return: True if the given code is valid and was not used before
    """
    if (timestep := get_totp_timestep(given_totp_code, user.totp_key)) is None:
        return False
    users = get_user_model().objects.filter(
        Q(totp_last_used_timestep__isnull=True)
        | Q(totp_last_used_timestep__lt=timestep),
        id=user.id,
    )
    if hasattr(users, "invalidated_update"):
        return users.invalidated_update(totp_last_used_timestep=timestep) == 1
    return users.update(totp_last_used_timestep=timestep) == 1

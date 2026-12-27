from __future__ import annotations

from datetime import timedelta
from typing import TYPE_CHECKING

import pyotp
import pytest
from django.contrib import auth
from django.contrib.auth import get_user_model
from django.urls import reverse
from django.utils import timezone

from integreat_cms.cms.models import FidoKey

if TYPE_CHECKING:
    from django.test.client import Client
    from pytest_django.fixtures import Settings

    from integreat_cms.cms.models import User

USERNAME = "management"
PASSWORD = "root1234"


def setup_mfa(
    totp: bool = False,
    fido: bool = False,
    passwordless: bool = False,
) -> tuple[User, str]:
    """
    Configure the second factors of the test user

    :param totp: Whether to add a TOTP key
    :param fido: Whether to add a FIDO key
    :param passwordless: Whether to enable passwordless authentication
    :return: The user and the TOTP key (only stored for the user if ``totp`` is set)
    """
    key = pyotp.random_base32()
    user = get_user_model().objects.get(username=USERNAME)
    user.totp_key = key if totp else None
    user.passwordless_authentication_enabled = passwordless
    user.save()
    if fido:
        FidoKey.objects.create(
            user=user,
            name="Test key",
            key_id=b"test-key-id",
            public_key=b"test-public-key",
            sign_count=0,
        )
    return user, key


def password_login(client: Client, settings: Settings) -> str | None:
    """
    Perform the first login step with username and password

    :param client: The test client
    :param settings: The Django settings
    :return: The redirect target
    """
    response = client.post(
        settings.LOGIN_URL,
        data={"username": USERNAME, "password": PASSWORD},
    )
    assert response.status_code == 302
    return response.headers.get("location")


@pytest.mark.django_db
@pytest.mark.parametrize(
    "totp,fido,expected_view",
    [
        (True, False, "public:login_totp"),
        (False, True, "public:login_webauthn"),
        (True, True, "public:login_webauthn"),
    ],
)
@pytest.mark.parametrize("passwordless", [False, True])
def test_password_login_requires_second_factor(
    load_test_data: None,
    client: Client,
    settings: Settings,
    totp: bool,
    fido: bool,
    expected_view: str,
    passwordless: bool,
) -> None:
    """
    The password login must always require the second factor, even if passwordless authentication is enabled
    """
    setup_mfa(totp=totp, fido=fido, passwordless=passwordless)
    assert password_login(client, settings) == reverse(expected_view)
    assert not auth.get_user(client).is_authenticated


@pytest.mark.django_db
@pytest.mark.parametrize("start_mfa", [False, True])
def test_webauthn_login_view_rejects_password_post(
    load_test_data: None,
    client: Client,
    settings: Settings,
    start_mfa: bool,
) -> None:
    """
    Posting the credentials directly to the WebAuthn login page must not log the user in
    """
    setup_mfa(fido=True)
    if start_mfa:
        password_login(client, settings)
    response = client.post(
        reverse("public:login_webauthn"),
        data={"username": USERNAME, "password": PASSWORD},
    )
    # Without started MFA login, the user is redirected to the login form, otherwise POST is not allowed at all
    assert response.status_code == (405 if start_mfa else 302)
    assert not auth.get_user(client).is_authenticated


@pytest.mark.django_db
def test_webauthn_login_view_requires_first_step(
    load_test_data: None,
    client: Client,
    settings: Settings,
) -> None:
    """
    The WebAuthn login page is only available after the first login step
    """
    setup_mfa(fido=True)
    response = client.get(reverse("public:login_webauthn"))
    assert response.status_code == 302
    assert response.headers.get("location") == reverse("public:login")
    password_login(client, settings)
    response = client.get(reverse("public:login_webauthn"))
    assert response.status_code == 200


@pytest.mark.django_db
def test_totp_login_success(
    load_test_data: None,
    client: Client,
    settings: Settings,
) -> None:
    """
    A valid TOTP code completes the login
    """
    _, key = setup_mfa(totp=True)
    password_login(client, settings)
    response = client.post(
        reverse("public:login_totp"),
        data={"totp_code": pyotp.TOTP(key).now()},
    )
    assert response.status_code == 302
    assert auth.get_user(client).is_authenticated


@pytest.mark.django_db
def test_totp_not_available_after_passwordless_login(
    load_test_data: None,
    client: Client,
) -> None:
    """
    The passwordless login (username only) must not allow the TOTP login, since the password was not verified
    """
    _, key = setup_mfa(totp=True, fido=True, passwordless=True)
    response = client.post(
        reverse("public:passwordless_login"),
        data={"username": USERNAME},
    )
    assert response.headers.get("location") == reverse("public:login_webauthn")
    response = client.post(
        reverse("public:login_totp"),
        data={"totp_code": pyotp.TOTP(key).now()},
    )
    assert response.status_code == 302
    assert response.headers.get("location") == reverse("public:login")
    assert not auth.get_user(client).is_authenticated


@pytest.mark.django_db
def test_totp_code_cannot_be_reused(
    load_test_data: None,
    client: Client,
    settings: Settings,
) -> None:
    """
    A TOTP code may only be used once
    """
    _, key = setup_mfa(totp=True)
    code = pyotp.TOTP(key).now()
    password_login(client, settings)
    client.post(reverse("public:login_totp"), data={"totp_code": code})
    assert auth.get_user(client).is_authenticated

    client.logout()
    password_login(client, settings)
    response = client.post(reverse("public:login_totp"), data={"totp_code": code})
    assert response.status_code == 200
    assert not auth.get_user(client).is_authenticated


@pytest.mark.django_db
def test_totp_lockout(
    load_test_data: None,
    client: Client,
    settings: Settings,
) -> None:
    """
    After too many failed attempts, even the correct code is rejected
    """
    settings.LANGUAGE_CODE = "en"
    user, key = setup_mfa(totp=True)
    totp = pyotp.TOTP(key)
    wrong_code = str((int(totp.now()) + 1) % 1000000).zfill(6)
    password_login(client, settings)
    for _ in range(settings.MFA_MAX_FAILED_ATTEMPTS):
        client.post(reverse("public:login_totp"), data={"totp_code": wrong_code})
    response = client.post(
        reverse("public:login_totp"),
        data={"totp_code": totp.now()},
    )
    assert response.status_code == 200
    assert "Too many failed login attempts." in response.content.decode()
    assert not auth.get_user(client).is_authenticated
    user.refresh_from_db()
    assert user.mfa_locked_until is not None


@pytest.mark.django_db
@pytest.mark.parametrize("factors", [{"totp"}, {"fido"}, {"totp", "fido"}])
@pytest.mark.parametrize(
    "actor,target_is_superuser,verification,status",
    [
        ("root", True, "callback", 302),
        ("service_team", False, "in_person", 302),
        ("service_team", False, "", 400),
        ("service_team", False, "incoming_call", 400),
        ("service_team", True, "callback", 403),
        ("marketing_team", False, "callback", 403),
        # The user themselves, once with and once without access to the network management
        (USERNAME, True, "callback", 403),
        (USERNAME, False, "callback", 403),
    ],
)
def test_reset_mfa(
    load_test_data: None,
    client: Client,
    settings: Settings,
    factors: set[str],
    actor: str,
    target_is_superuser: bool,
    verification: str,
    status: int,
) -> None:
    """
    Privileged staff can remove all second factors of others after verifying their identity,
    but only superusers can do so for other superusers
    """
    totp, fido = "totp" in factors, "fido" in factors
    user, key = setup_mfa(totp=totp, fido=fido, passwordless=fido)
    user.is_superuser = target_is_superuser
    user.failed_mfa_attempts = 1
    user.mfa_locked_until = timezone.now() + timedelta(minutes=5)
    user.save()
    client.force_login(get_user_model().objects.get(username=actor))
    url = reverse("reset_mfa", kwargs={"user_id": user.id})
    edit_url = reverse("edit_user", kwargs={"user_id": user.id})

    assert (url in client.get(edit_url).content.decode()) == (status != 403)
    assert client.post(url, {"verification": verification}).status_code == status

    user = get_user_model().objects.get(id=user.id)
    if status != 302:
        assert user.totp_key == (key if totp else None)
        assert user.fido_keys.exists() == fido
        return
    assert user.totp_key is None
    assert not user.fido_keys.exists()
    assert not user.passwordless_authentication_enabled
    assert not user.failed_mfa_attempts
    assert user.mfa_locked_until is None
    assert url not in client.get(edit_url).content.decode()
    client.logout()
    password_login(client, settings)
    assert auth.get_user(client).is_authenticated

from __future__ import annotations

from typing import TYPE_CHECKING

from django.contrib import messages
from django.contrib.auth import login as auth_login
from django.db import transaction
from django.shortcuts import redirect, render
from django.utils.translation import gettext_lazy as _
from django.views.generic import TemplateView

from ...utils.mfa_utils import (
    get_mfa_user,
    is_mfa_locked,
    is_passwordless_mfa_login,
    lock_mfa_user,
    register_failed_mfa_attempt,
    reset_failed_mfa_attempts,
)
from ...utils.totp_utils import use_totp_code
from ...utils.translation_utils import gettext_many_lazy as __

if TYPE_CHECKING:
    from typing import Any

    from django.http import HttpRequest, HttpResponse

    from ..models import User


class TOTPLoginView(TemplateView):
    """
    View to extend the default login behavior from :class:`~django.contrib.auth.views.LoginView` with
    multi-factor-authentication using TOTP.
    """

    #: The template to render (see :class:`~django.views.generic.base.TemplateResponseMixin`)
    template_name: str = "authentication/login_totp.html"
    #: The user who tries to authenticate
    user: User | None = None

    def get_context_data(self, **kwargs: Any) -> dict[str, Any]:
        r"""
        Get revision context data

        :return: The context dictionary
        """
        context = super().get_context_data(**kwargs)

        if TYPE_CHECKING:
            assert self.user
        context["can_use_webauthn"] = self.user.fido_keys.exists()
        return context

    def dispatch(self, request: HttpRequest, *args: Any, **kwargs: Any) -> HttpResponse:
        r"""
        Check whether TOTP login can be used right now

        :param request: The current request
        :param \*args: The supplied arguments
        :param \**kwargs: The supplied keyword arguments
        :return: Redirection to login form or region selection
        """

        if request.user.is_authenticated:
            return redirect("public:region_selection")

        self.user = get_mfa_user(request)

        # TOTP may only be used as second factor after the password was verified
        if (
            not self.user
            or not self.user.totp_key
            or is_passwordless_mfa_login(request)
        ):
            return redirect("public:login")

        # Now process dispatch as it otherwise normally would
        return super().dispatch(request, *args, **kwargs)

    def post(self, request: HttpRequest, *args: Any, **kwargs: Any) -> HttpResponse:
        r"""
        Retrieves the entered TOTP code of the user and validates it.

        :param request: The current request
        :param \*args: The supplied arguments
        :param \**kwargs: The supplied keyword arguments
        :return: Redirection to region selection or rendered login form
        """
        if TYPE_CHECKING:
            assert self.user

        # Lock the user row so concurrent requests cannot race the lockout
        with transaction.atomic():
            user = lock_mfa_user(self.user)
            locked = is_mfa_locked(user)
            success = not locked and use_totp_code(request.POST.get("totp_code"), user)
            if success:
                reset_failed_mfa_attempts(user)
            elif not locked:
                register_failed_mfa_attempt(user)

        if locked:
            messages.error(
                request,
                __(
                    _("Too many failed login attempts."),
                    _("Please try again later."),
                ),
            )
            return render(request, self.template_name, self.get_context_data(**kwargs))

        if success:
            auth_login(
                request,
                self.user,
                backend="django.contrib.auth.backends.ModelBackend",
            )
            return redirect("public:region_selection")

        messages.error(request, __(_("Login failed."), _("Please try again.")))
        return render(request, self.template_name, self.get_context_data(**kwargs))

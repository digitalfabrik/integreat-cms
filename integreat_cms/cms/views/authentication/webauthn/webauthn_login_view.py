from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from django.shortcuts import redirect
from django.views.generic import TemplateView

from ....utils.mfa_utils import get_mfa_user, is_passwordless_mfa_login

if TYPE_CHECKING:
    from typing import Any

    from django.http import HttpRequest, HttpResponse

    from ....models import User

logger = logging.getLogger(__name__)


class WebAuthnLoginView(TemplateView):
    """
    View to extend the default login behavior from :class:`~django.contrib.auth.views.LoginView` with
    multi-factor-authentication.

    This view only renders the page which triggers the WebAuthn flow in the browser. The actual authentication happens
    in :class:`~integreat_cms.cms.views.authentication.webauthn.webauthn_verify_view.WebAuthnVerifyView`. It
    intentionally does not inherit from :class:`~django.contrib.auth.views.LoginView` and does not accept POST requests,
    because that would allow to log in with username and password only, skipping the second factor.
    """

    #: The template to render (see :class:`~django.views.generic.base.TemplateResponseMixin`)
    template_name = "authentication/login_webauthn.html"
    #: Only allow rendering the page
    http_method_names = ["get"]
    #: The user who tries to authenticate
    user: User | None = None

    def dispatch(self, request: HttpRequest, *args: Any, **kwargs: Any) -> HttpResponse:
        r"""
        Check whether WebAuthn login can be used right now

        :param request: The current request
        :param \*args: The supplied arguments
        :param \**kwargs: The supplied keyword arguments
        :return: Redirection to login form or region selection
        """
        if request.user.is_authenticated:
            return redirect("public:region_selection")

        self.user = get_mfa_user(request)
        if not self.user or not self.user.fido_keys.exists():
            return redirect("public:login")

        return super().dispatch(request, *args, **kwargs)

    def get_context_data(self, **kwargs: Any) -> dict[str, Any]:
        r"""
        Get the context data for the WebAuthn login template

        :param \**kwargs: The supplied keyword arguments
        :return: The context dictionary
        """
        if TYPE_CHECKING:
            assert self.user
        context = super().get_context_data(**kwargs)
        context["has_totp"] = bool(self.user.totp_key)
        context["passwordless_route"] = is_passwordless_mfa_login(self.request)
        return context

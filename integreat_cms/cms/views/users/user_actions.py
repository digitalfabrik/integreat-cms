"""
This module contains view actions for user objects.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from django.contrib import messages
from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied
from django.shortcuts import get_object_or_404, redirect
from django.utils.translation import gettext_lazy as _
from django.views.decorators.http import require_POST

from ...decorators import permission_required
from ...utils.welcome_mail_utils import send_welcome_mail

if TYPE_CHECKING:
    from django.http import HttpRequest, HttpResponseRedirect

logger = logging.getLogger(__name__)


@require_POST
@permission_required("cms.delete_user")
def delete_user(request: HttpRequest, user_id: int) -> HttpResponseRedirect:
    """
    This view deletes a user

    :param request: The current request
    :param user_id: The id of the user which should be deleted
    :return: A redirection to user list
    """

    user = get_object_or_404(get_user_model(), id=user_id)

    # Mark feedback read by the user as unread to prevent IntegrityError
    user.feedback.update(read_by=None)

    user.delete()
    logger.info("%r deleted %r", request.user, user)
    messages.success(
        request,
        _('Account "{}" was successfully deleted.').format(user.full_user_name),
    )

    return redirect("users")


@require_POST
@permission_required("cms.change_user")
def resend_activation_link(request: HttpRequest, user_id: int) -> HttpResponseRedirect:
    """
    Resends an activation link to an user

    :param request: The current request
    :param user_id: users id to send the activation link
    :return: A redirection to region user list
    """
    user = get_object_or_404(get_user_model(), id=user_id)
    send_welcome_mail(request, user, activation=True)
    return redirect("users")


@require_POST
@permission_required("cms.change_user")
def reset_mfa(request: HttpRequest, user_id: int) -> HttpResponseRedirect:
    """
    Removes all second factors of a user

    :param request: The current request
    :param user_id: The id of the user whose second factors should be removed
    :raises ~django.core.exceptions.PermissionDenied: If a non-superuser tries to reset the MFA of a superuser
    :return: A redirection to the user form
    """
    user = get_object_or_404(get_user_model(), id=user_id)
    if user.is_superuser and not request.user.is_superuser:
        raise PermissionDenied("Only superusers can reset the MFA of superusers")
    user.fido_keys.all().delete()
    user.totp_key = None
    user.passwordless_authentication_enabled = False
    user.save()
    logger.info("%r reset the MFA of %r", request.user, user)
    messages.success(request, _("2-factor authentication was successfully reset."))
    return redirect("edit_user", user_id=user_id)

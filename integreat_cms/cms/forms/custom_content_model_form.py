from __future__ import annotations

from contextlib import suppress
from typing import TYPE_CHECKING

from django import forms
from django.contrib import messages
from django.core.exceptions import ObjectDoesNotExist
from django.utils.translation import gettext_lazy as _

from ..constants import status
from ..utils.content_translation_utils import (
    save_new_version_with_retry,
    update_links_to,
)
from ..utils.content_utils import clean_content
from ..utils.link_ignore_preservation import preserve_ignored_links
from ..utils.slug_utils import generate_unique_slug_helper
from .custom_model_form import CustomModelForm

if TYPE_CHECKING:
    from typing import Any

    from django.http import HttpRequest


class CustomContentModelForm(CustomModelForm):
    """
    Form for the content model forms for pages, events and places.
    """

    def __init__(self, **kwargs: Any) -> None:
        r"""
        Initialize custom content model form

        :param \**kwargs: The supplied keyword arguments
        """
        # Handle content edit lock
        self.changed_by_user = kwargs.pop("changed_by_user", None)
        self.locked_by_user = kwargs.pop("locked_by_user", None)

        # Instantiate CustomModelForm
        super().__init__(**kwargs)

        # Always set the minor edit and the automatic translation to unchecked
        # to make sure it does not influence future versions (unless manually enabled)
        self.initial["minor_edit"] = False
        self.initial["automatic_translation"] = False

        # The slug is not required because it will be auto-generated if left blank
        if "slug" in self.fields:
            self.fields["slug"].required = False

        if not self.locked_by_user:
            with suppress(ObjectDoesNotExist):
                self.locked_by_user = self.instance.foreign_object.get_locking_user()

        # Check for isinstance(self.data["content"], str) to exclude `TextResult` returned by MT
        content = self.data.get("content")
        if isinstance(content, str) and "\r" in content:
            self.data = self.data.copy()
            self.data["content"] = content.replace("\r\n", "\n").replace("\r", "\n")

    def clean(self) -> dict[str, Any]:
        """
        This method extends the ``clean()``-method to verify that a user can modify this content model

        :return: The cleaned data (see :ref:`overriding-modelform-clean-method`)
        """
        # Validate CustomModelForm
        cleaned_data = super().clean()

        force_update = cleaned_data.get("status") == status.AUTO_SAVE
        if (
            not force_update
            and self.changed_by_user
            and self.locked_by_user
            and self.changed_by_user != self.locked_by_user
        ):
            self.add_error(
                None,
                forms.ValidationError(
                    _(
                        "Could not update because this content because it is already being edited by another user",
                    ),
                    code="invalid",
                ),
            )

        if cleaned_data.get("automatic_translation") and cleaned_data.get("minor_edit"):
            self.add_error(
                None,
                forms.ValidationError(
                    _(
                        'The options "automatic translation" and "minor edit" are mutually exclusive.',
                    ),
                    code="invalid",
                ),
            )

        return cleaned_data

    def clean_content(self) -> str:
        """
        Validate the content field (see :ref:`overriding-modelform-clean-method`) and applies changes
        to any element to match the guidelines.

        :raises ~django.core.exceptions.ValidationError: When a heading 1 (``<h1>``) is used in the text content

        :return: The valid content
        """
        content = self.cleaned_data["content"]
        try:
            region_id = self.instance.foreign_object.region_id
        except ObjectDoesNotExist:
            region_id = None
        return clean_content(
            content,
            language_slug=self.instance.language.slug,
            region_id=region_id,
        )

    def clean_slug(self) -> str:
        """
        Validate the slug field (see :ref:`overriding-modelform-clean-method`)

        :return: A unique slug based on the input value
        """
        unique_slug = generate_unique_slug_helper(
            self,
            self._meta.model.foreign_field(),
        )
        self.data = self.data.copy()
        self.data["slug"] = unique_slug
        return unique_slug

    def save(self, commit: bool = True) -> Any:
        """
        This method extends the default ``save()``-method of the base :class:`~django.forms.ModelForm` to set attributes
        which are not directly determined by input fields.

        :param commit: Whether or not the changes should be written to the database
        :return: The saved content translation object
        """

        # Changes which are pending approval must not outdate the translations in other languages until they are accepted
        # (only the first version can never be a minor edit)
        if self.instance.status == status.REVIEW and self.instance.version > 0:
            self.instance.minor_edit = True
        # If none of the text content fields were changed, treat as minor edit (even if checkbox isn't clicked)
        # so that existing translations in other languages are not incorrectly flagged as outdated.
        # Accepting pending changes is an exception, since the content differs from the last accepted version.
        elif {"title", "content"}.isdisjoint(self.changed_data) and not (
            self.instance.status != status.AUTO_SAVE
            and self.instance.has_pending_changes
        ):
            self.logger.debug("Set 'minor_edit=True' since the content did not change")
            self.instance.minor_edit = True

        parent_save = super().save

        if commit:
            with preserve_ignored_links(self.instance):
                # Delete now outdated link objects
                self.instance.links.all().delete()
                # Save new version
                self.instance.version += 1
                self.instance.pk = None
                # Save CustomModelForm, retrying with a recomputed version on conflict
                # to handle race conditions from concurrent saves (e.g. bulk MT)
                result = save_new_version_with_retry(
                    self.instance, lambda: parent_save(commit=commit)
                )
        else:
            self.instance.version += 1
            self.instance.pk = None
            result = save_new_version_with_retry(
                self.instance, lambda: parent_save(commit=commit)
            )

        # Update links to this content translation
        # Also update if the status got changed, since title or slug might have changed in a previous draft version
        if (
            commit
            and self.instance.status == status.PUBLIC
            and not {"title", "slug", "status"}.isdisjoint(self.changed_data)
        ):
            update_links_to(self.instance, self.instance.creator)

        return result

    def add_success_message(self, request: HttpRequest) -> None:
        """
        This adds a success message for a translation form.
        Requires the attributes "title", "status" and "foreign_object" on the form instance.

        :param request: The current request submitting the translation form
        """
        status_messages = {
            status.AUTO_SAVE: _('{} "{}" was saved automatically'),
            status.REVIEW: _('{} "{}" was successfully submitted for review'),
            status.DRAFT: _('{} "{}" was successfully saved as draft'),
            status.PUBLIC: (
                _('{} "{}" was successfully published')
                if "status" in self.changed_data
                else _('{} "{}" was successfully updated')
            ),
        }

        model_name = type(self.instance.foreign_object)._meta.verbose_name.title()
        if message := status_messages.get(self.instance.status):
            messages.success(request, message.format(model_name, self.instance.title))

    class Meta:
        fields = [
            "title",
            "status",
            "content",
            "minor_edit",
            "automatic_translation",
            "machine_translated",
        ]

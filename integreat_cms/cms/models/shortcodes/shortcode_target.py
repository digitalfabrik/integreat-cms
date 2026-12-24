from __future__ import annotations

from django.contrib.contenttypes.fields import GenericForeignKey
from django.contrib.contenttypes.models import ContentType
from django.db import models
from django.utils.translation import gettext_lazy as _

from ...constants import shortcode_status
from ..abstract_base_model import AbstractBaseModel
from ..languages.language import Language
from ..regions.region import Region


class ShortcodeTarget(AbstractBaseModel):
    """
    Data model representing an object which is referenced by shortcodes, in the language it is
    requested in, together with the outcome of resolving it.

    All :class:`~integreat_cms.cms.models.shortcodes.shortcode_occurrence.ShortcodeOccurrence`
    objects which reference the same object in the same language share one target, so that it
    only has to be resolved once. The targets are derived data: they are only written when
    resolving shortcodes and can be rebuilt from the content at any time
    (see ``ADR/0006-track-shortcode-occurrences-and-resolution-status.md``).
    """

    content_type = models.ForeignKey(
        ContentType,
        on_delete=models.CASCADE,
        related_name="+",
        verbose_name=_("content type"),
    )
    #: Deliberately no foreign key, because the target has to outlive the referenced object:
    #: that is exactly when the shortcodes referencing it are broken
    object_id = models.PositiveBigIntegerField(verbose_name=_("object id"))
    #: The referenced object, or ``None`` if it does not exist (anymore)
    content_object = GenericForeignKey("content_type", "object_id")
    #: The language of the content which contains the shortcodes
    language = models.ForeignKey(
        Language,
        on_delete=models.CASCADE,
        related_name="shortcode_targets",
        verbose_name=_("language"),
    )
    #: The region of the referenced object, or ``None`` if it does not exist (anymore).
    #: This can differ from the region of the content which contains the shortcodes.
    region = models.ForeignKey(
        Region,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="shortcode_targets",
        verbose_name=_("region"),
    )
    #: Manage choices in :mod:`~integreat_cms.cms.constants.shortcode_status`
    status = models.CharField(
        max_length=10,
        choices=shortcode_status.CHOICES,
        default=shortcode_status.UNRESOLVED,
        verbose_name=_("status"),
    )
    #: Details about the status, e.g. the exception which was raised while resolving
    message = models.TextField(blank=True, verbose_name=_("message"))
    last_resolved = models.DateTimeField(
        null=True,
        blank=True,
        verbose_name=_("last resolved"),
    )

    def __str__(self) -> str:
        """
        This overwrites the default Django :meth:`~django.db.models.Model.__str__` method which
        would return ``ShortcodeTarget object (id)``.

        :return: A readable string representation of the shortcode target
        """
        return f"{self.content_type.model} {self.object_id} ({self.language})"

    def get_repr(self) -> str:
        """
        This overwrites the default Django ``__repr__()`` method which would return
        ``<ShortcodeTarget: ShortcodeTarget object (id)>``.

        :return: The canonical string representation of the shortcode target
        """
        return f"<ShortcodeTarget (id: {self.id}, content_type: {self.content_type.model}, object_id: {self.object_id}, language: {self.language.slug})>"

    class Meta:
        #: The verbose name of the model
        verbose_name = _("shortcode target")
        #: The plural verbose name of the model
        verbose_name_plural = _("shortcode targets")
        #: The default permissions for this model
        default_permissions = ()
        constraints = [
            models.UniqueConstraint(
                fields=["content_type", "object_id", "language"],
                name="shortcodetarget_unique_per_language",
            ),
        ]

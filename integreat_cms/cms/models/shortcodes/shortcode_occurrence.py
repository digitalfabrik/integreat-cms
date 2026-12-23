from __future__ import annotations

from django.contrib.contenttypes.fields import GenericForeignKey
from django.contrib.contenttypes.models import ContentType
from django.db import models
from django.utils.translation import gettext_lazy as _

from ..abstract_base_model import AbstractBaseModel
from ..regions.region import Region
from .shortcode_target import ShortcodeTarget


class ShortcodeOccurrence(AbstractBaseModel):
    """
    Data model representing a shortcode which is contained in the content of a translation.

    The occurrences are derived data: they are replaced whenever the content which contains them
    changes and can be rebuilt from the content at any time
    (see ``ADR/0006-track-shortcode-occurrences-and-resolution-status.md``).
    """

    source_content_type = models.ForeignKey(
        ContentType,
        on_delete=models.CASCADE,
        related_name="+",
        verbose_name=_("source content type"),
    )
    source_id = models.PositiveBigIntegerField(verbose_name=_("source id"))
    #: The translation whose content contains the shortcode. The translation models declare a
    #: :class:`~django.contrib.contenttypes.fields.GenericRelation` to this model, so that the
    #: occurrences are deleted together with their translation.
    source = GenericForeignKey("source_content_type", "source_id")
    #: The region of the source, which never changes. It is stored here so that the occurrences
    #: of a region can be queried without joining every kind of source.
    region = models.ForeignKey(
        Region,
        on_delete=models.CASCADE,
        related_name="shortcode_occurrences",
        verbose_name=_("region"),
    )
    #: The referenced object, or ``None`` if the shortcode does not reference a valid object
    #: (e.g. ``[page abc]``), which counts as broken
    target = models.ForeignKey(
        ShortcodeTarget,
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name="occurrences",
        verbose_name=_("target"),
    )
    #: The shortcode as it is contained in the content, e.g. ``[page 42 "hier"]``
    shortcode = models.TextField(verbose_name=_("shortcode"))

    def __str__(self) -> str:
        """
        This overwrites the default Django :meth:`~django.db.models.Model.__str__` method which
        would return ``ShortcodeOccurrence object (id)``.

        :return: A readable string representation of the shortcode occurrence
        """
        return self.shortcode

    def get_repr(self) -> str:
        """
        This overwrites the default Django ``__repr__()`` method which would return
        ``<ShortcodeOccurrence: ShortcodeOccurrence object (id)>``.

        :return: The canonical string representation of the shortcode occurrence
        """
        return f"<ShortcodeOccurrence (id: {self.id}, source: {self.source_content_type.model} {self.source_id}, shortcode: {self.shortcode})>"

    class Meta:
        #: The verbose name of the model
        verbose_name = _("shortcode occurrence")
        #: The plural verbose name of the model
        verbose_name_plural = _("shortcode occurrences")
        #: The default permissions for this model
        default_permissions = ()
        indexes = [
            models.Index(
                fields=["source_content_type", "source_id"],
                name="shortcodeoccurrence_source",
            ),
            models.Index(
                fields=["region", "target"],
                name="shortcodeoccurrence_region",
            ),
        ]

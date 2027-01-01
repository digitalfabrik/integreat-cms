from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.utils.functional import cached_property

from integreat_cms.cms.models.utils import get_default_opening_hours

if TYPE_CHECKING:
    from django.db.models.base import ModelBase
    from django.db.models.query import QuerySet


from django.utils.translation import gettext_lazy as _
from linkcheck.models import Link

from ...utils.translation_utils import gettext_many_lazy as __
from ..abstract_content_model import AbstractContentModel
from ..media.media_file import MediaFile
from ..place_categories.place_category import PlaceCategory
from ..places.place_translation import PlaceTranslation
from ..users.organization import Organization

logger = logging.getLogger(__name__)


class Place(AbstractContentModel):
    """
    Data model representing a Place. It contains all relevant data about its exact position, including
    coordinates.
    """

    search_fields = ["translations__title", "translations__slug"]

    address = models.CharField(
        max_length=250,
        verbose_name=_("street and house number"),
    )
    postcode = models.CharField(max_length=10, verbose_name=_("postal code"))
    city = models.CharField(max_length=250, verbose_name=_("city"))
    country = models.CharField(max_length=250, verbose_name=_("country"))
    latitude = models.FloatField(
        null=True,
        blank=True,
        verbose_name=_("latitude"),
        help_text=_("The latitude coordinate"),
        validators=[MinValueValidator(-90.0), MaxValueValidator(90.0)],
    )
    longitude = models.FloatField(
        null=True,
        blank=True,
        verbose_name=_("longitude"),
        help_text=_("The longitude coordinate"),
        validators=[MinValueValidator(-180.0), MaxValueValidator(180.0)],
    )
    place_on_map = models.BooleanField(
        default=False,
        verbose_name=_("Show this place on map"),
        help_text=_("Tick if you want to show this place on map"),
    )
    icon = models.ForeignKey(
        MediaFile,
        verbose_name=_("icon"),
        on_delete=models.SET_NULL,
        blank=True,
        null=True,
        help_text=_("The best results are achieved with images in 16:9 aspect ratio."),
    )
    archived = models.BooleanField(
        default=False,
        verbose_name=_("archived"),
        help_text=_("Whether or not the place is read-only and hidden in the API."),
    )
    category = models.ForeignKey(
        PlaceCategory,
        on_delete=models.PROTECT,
        related_name="places",
        verbose_name=_("category"),
    )
    temporarily_closed = models.BooleanField(
        default=False,
        verbose_name=_("temporarily closed"),
        help_text=__(
            _("Whether or not the place is temporarily closed."),
            _("The opening hours remain and are only hidden."),
        ),
    )
    appointment_url = models.URLField(
        max_length=500,
        blank=True,
        verbose_name=_("appointment link"),
        help_text=_(
            "Link to an external website where an appointment for this place can be made.",
        ),
    )
    opening_hours = models.JSONField(
        default=get_default_opening_hours,
        verbose_name=_("opening hours"),
    )
    organization = models.ForeignKey(
        Organization,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="places",
        verbose_name=_("organization"),
        help_text=_("Specify which organization operates this place."),
    )
    barrier_free = models.BooleanField(
        null=True,
        default=None,
        verbose_name=_("barrier free"),
        help_text=_("Indicate if the place is barrier free."),
    )

    @property
    def fallback_translations_enabled(self) -> bool:
        """
        Whether translations should be returned in the default language if they do not exist

        :return: Whether fallback translations are enabled
        """
        return self.region.fallback_translations_enabled

    @staticmethod
    def get_translation_model() -> ModelBase:
        """
        Returns the translation model of this content model

        :return: The class of translations
        """
        return PlaceTranslation

    def can_be_deleted(self) -> tuple[bool, str | None]:
        """
        Checks if place can be deleted
        """
        if self.is_used:
            return False, _("a place used by an event or a contact cannot be deleted.")
        return True, None

    def archive(self) -> bool:
        """
        Archives the place and removes all links of this place from the linkchecker
        """
        was_successful = False
        if self.can_be_archived:
            self.archived = True
            self.save()
            # Delete related link objects as they are no longer required
            Link.objects.filter(place_translation__place=self).delete()
            was_successful = True
        else:
            logger.debug(
                "Can't be archived because this place is used by a contact or an upcoming event",
            )
        return was_successful

    def restore(self) -> None:
        """
        Restores the place and adds all links of this place back
        """
        self.archived = False
        self.save()

        # Restore related link objects
        for translation in self.translations.distinct("place__pk", "language__pk"):
            # The post_save signal will create link objects from the content
            translation.save(update_timestamp=False)

    @property
    def referring_contacts_exist(self) -> bool:
        """
        :return: whether there are contact objects referring the Place.
            If the contact module is disabled in the region, it's always False
        """
        if not self.region.contacts_enabled:
            return False
        return self.contacts.exists()

    @property
    def non_archived_contacts(self) -> QuerySet:
        """
        :return: contacts that are not archived and referencing the Place
        """
        if not self.region.contacts_enabled:
            return self.contacts.none()
        return self.contacts.exclude(archived=True)

    @property
    def is_used(self) -> bool:
        """
        :return: whether this place is used by another model
        """
        return self.events.exists() or self.referring_contacts_exist

    @property
    def can_be_archived(self) -> bool:
        """
        :return: whether this place can be archived
        """
        return (
            not self.non_archived_contacts.exists()
            and not self.events.filter_upcoming_non_archived().exists()
        )

    @cached_property
    def short_address(self) -> str:
        """
        :return: one-line representation of this Place's address
        """
        return f"{self.address}, {self.postcode} {self.city}"

    @cached_property
    def map_url(self) -> str:
        """
        :return: the link to the Place of the default (public) translation
        """
        return (
            self.default_public_translation.map_url
            if self.default_public_translation
            else self.default_translation.map_url
        )

    def get_map_url(self, language_slug: str) -> str:
        """
        :param language_slug: The slug of the requested language
        :return: the link to the Place in the requested language, or in the default language if there is no public translation
        """
        if language_slug in self.region.language_node_by_slug and (
            translation := self.get_public_translation(language_slug)
        ):
            return translation.map_url
        return self.map_url

    class Meta:
        #: The verbose name of the model
        verbose_name = _("place")
        #: The plural verbose name of the model
        verbose_name_plural = _("places")
        #: The name that will be used by default for the relation from a related object back to this one
        default_related_name = "places"
        #: The default permissions for this model
        default_permissions = ("change", "delete", "view")
        #: The fields which are used to sort the returned objects of a QuerySet
        ordering = ["pk"]

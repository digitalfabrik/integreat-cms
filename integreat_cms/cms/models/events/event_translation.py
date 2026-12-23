from __future__ import annotations

from typing import TYPE_CHECKING

import pgtrigger
from django.contrib.contenttypes.fields import GenericRelation
from django.db import models
from django.db.models import Q
from django.db.models.functions import Lower
from django.urls import reverse
from django.utils.functional import cached_property
from django.utils.translation import gettext_lazy as _
from linkcheck.models import Link

from integreat_cms.cms.utils.slug_utils import generate_unique_slug

if TYPE_CHECKING:
    from typing import Any, Literal

    from django.db.models import QuerySet

    from integreat_cms.cms.utils.slug_utils import SlugKwargs

    from ...models import Event, Region

from ...constants import status
from ..abstract_content_translation import AbstractContentTranslation
from ..decorators import modify_fields
from ..utils import format_object_translation


@modify_fields(
    slug={"verbose_name": _("event link")},
    title={"verbose_name": _("title of the event")},
    content={"verbose_name": _("description")},
)
class EventTranslation(AbstractContentTranslation):
    """
    Data model representing an event translation
    """

    event = models.ForeignKey(
        "cms.Event",
        on_delete=models.CASCADE,
        related_name="translations",
        verbose_name=_("event"),
    )
    links = GenericRelation(Link, related_query_name="event_translation")
    #: The shortcodes contained in the content, which are deleted together with the translation
    shortcode_occurrences = GenericRelation(
        "cms.ShortcodeOccurrence",
        content_type_field="source_content_type",
        object_id_field="source_id",
        related_query_name="event_translation",
    )

    @cached_property
    def foreign_object(self) -> Event:
        """
        This property is an alias of the event foreign key and is needed to generalize the :mod:`~integreat_cms.cms.utils.slug_utils`
        for all content types

        :return: The event to which the translation belongs
        """
        return self.event

    @staticmethod
    def foreign_field() -> Literal["event"]:
        """
        Returns the string "event" which ist the field name of the reference to the event which the translation belongs to

        :return: The foreign field name
        """
        return "event"

    @cached_property
    def url_infix(self) -> Literal["events"]:
        """
        Returns the string "events" which is the infix of the url of  the event translation object
        Generates the infix of the url of the event translation object

        For information about the components of such an url,
        see :meth:`~integreat_cms.cms.models.abstract_content_translation.AbstractContentTranslation.get_absolute_url`

        :return: The infix of the url
        """
        return "events"

    @cached_property
    def backend_edit_link(self) -> str:
        """
        This function returns the absolute url to the editor for this translation

        :return: The url
        """
        return reverse(
            "edit_event",
            kwargs={
                "event_id": self.event.id,
                "language_slug": self.language.slug,
                "region_slug": self.event.region.slug,
            },
        )

    @staticmethod
    def default_icon() -> str | None:
        """
        :return: The default icon that should be used for this content translation type, or ``None`` for no icon
        """
        return "clock"

    @classmethod
    def search(cls, region: Region, language_slug: str, query: str) -> QuerySet:
        """
        Searches for all content translations which match the given `query` in their title or slug.
        :param region: The current region
        :param language_slug: The language slug
        :param query: The query string used for filtering the content translations
        :return: A query for all matching objects
        """
        queryset = super().search(region, language_slug, query)

        if region.fallback_translations_enabled:
            default_language_queryset = (
                super()
                .search(region, region.default_language.slug, query)
                .exclude(event__translations__language__slug=language_slug)
            )
            queryset = cls.objects.filter(
                Q(id__in=queryset) | Q(id__in=default_language_queryset),
            )

        return queryset

    @classmethod
    def suggest(cls, **kwargs: Any) -> list[dict[str, Any]]:
        r"""
        Suggests keywords for event search

        :param \**kwargs: The supplied kwargs
        :return: Json object containing all matching elements, of shape {title: str, url: str, type: str}
        """
        results: list[dict[str, Any]] = []

        region = kwargs["region"]
        query = kwargs["query"]
        archived_flag = kwargs["archived_flag"]
        language_slug = kwargs["language_slug"]
        link_suggestion_flag = kwargs["link_suggestion_flag"]

        event_translations = (
            cls.search(region, language_slug, query)
            .filter(event__archived=archived_flag, status=status.PUBLIC)
            .select_related("event__region", "language")
        )

        if not link_suggestion_flag:
            event_translations = event_translations.order_by("title").distinct("title")

        results.extend(
            format_object_translation(obj, "event", language_slug)
            for obj in event_translations
        )

        return results

    def clean(self) -> None:
        """
        Checks if the slug is unique and generates when necessary
        """
        if not getattr(self, "is_validated", False):
            kwargs: SlugKwargs = {
                "slug": self.slug,
                "manager": type(self).objects,
                "object_instance": self,
                "foreign_model": "event",
                "region": self.event.region,
                "language": self.language,
                "fallback": self.title,
            }
            self.slug = generate_unique_slug(**kwargs)

    def save(self, *args: Any, **kwargs: Any) -> None:
        """
        Override save to perform unique slug validation
        """
        self.clean()
        super().save(*args, **kwargs)

    class Meta:
        #: The verbose name of the model
        verbose_name = _("event translation")
        #: The plural verbose name of the model
        verbose_name_plural = _("event translations")
        #: The name that will be used by default for the relation from a related object back to this one
        default_related_name = "event_translations"
        #: The default permissions for this model
        default_permissions = ()
        #: The fields which are used to sort the returned objects of a QuerySet
        ordering = ["event__pk", "language__pk", "-version"]
        #: A list of database constraints for this model
        constraints = [
            models.UniqueConstraint(
                fields=["event", "language", "version"],
                name="%(class)s_unique_version",
            ),
            models.CheckConstraint(
                condition=Q(slug=Lower("slug")), name="%(class)s_slug_lowercase"
            ),
        ]
        triggers = [
            # Trigger for INSERT and UPDATE
            pgtrigger.Trigger(
                name="enforce_slug_uniqueness",
                when=pgtrigger.Before,
                operation=pgtrigger.Insert | pgtrigger.Update,
                func="""
                DECLARE
                    new_region_id INTEGER;
                BEGIN
                    -- Look up the region for the new/updated event
                    SELECT region_id INTO new_region_id
                    FROM cms_event
                    WHERE id = NEW.event_id;

                    -- Set advisory lock (Postgresql specific)
                    PERFORM pg_advisory_xact_lock(hashtextextended(NEW.language_id || ':' || new_region_id || ':' || NEW.slug, 0));

                    -- Check if there's a conflict (same slug/language/region but different event)
                    IF EXISTS (
                        SELECT 1
                        FROM cms_eventtranslation t
                        JOIN cms_event p ON t.event_id = p.id
                        WHERE t.slug = NEW.slug
                        AND t.language_id = NEW.language_id
                        AND p.region_id = new_region_id
                        AND t.event_id <> NEW.event_id
                    ) THEN
                        RAISE EXCEPTION 'Slug must be unique per language and region across different event.' USING ERRCODE = 'unique_violation'; -- SQLSTATE 23505
                    END IF;

                    RETURN NEW;
                END;
                """,
            ),
        ]

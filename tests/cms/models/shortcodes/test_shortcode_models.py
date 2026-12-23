from collections.abc import Callable

import pytest
from django.db import IntegrityError, transaction

from integreat_cms.cms.models import (
    Language,
    Page,
    PageTranslation,
    Region,
    ShortcodeOccurrence,
    ShortcodeTarget,
)


@pytest.mark.django_db
def test_deleting_a_translation_deletes_its_shortcode_occurrences(
    create_page: Callable[..., Page],
    create_language: Callable[..., Language],
) -> None:
    region = Region.objects.create(name="new-region")
    language = create_language()
    source = PageTranslation.objects.create(
        page=create_page(region=region), language=language, slug="source"
    )
    referenced_page = create_page(region=region)
    target = ShortcodeTarget.objects.create(
        content_object=referenced_page, language=language, region=region
    )
    occurrence = ShortcodeOccurrence.objects.create(
        source=source,
        region=region,
        target=target,
        shortcode=f"[page {referenced_page.id}]",
    )

    source.delete()

    assert not ShortcodeOccurrence.objects.filter(pk=occurrence.pk).exists()
    assert ShortcodeTarget.objects.filter(pk=target.pk).exists()


@pytest.mark.django_db
def test_shortcode_target_outlives_the_referenced_object(
    create_page: Callable[..., Page],
    create_language: Callable[..., Language],
) -> None:
    region = Region.objects.create(name="new-region")
    page = create_page(region=region)
    page_id = page.id
    target = ShortcodeTarget.objects.create(
        content_object=page, language=create_language(), region=region
    )

    page.delete()

    target.refresh_from_db()
    assert target.object_id == page_id
    assert target.content_object is None


@pytest.mark.django_db
def test_shortcode_target_is_unique_per_object_and_language(
    create_page: Callable[..., Page],
    create_language: Callable[..., Language],
) -> None:
    page = create_page(region=Region.objects.create(name="new-region"))
    language = create_language()
    ShortcodeTarget.objects.create(content_object=page, language=language)

    with pytest.raises(IntegrityError), transaction.atomic():
        ShortcodeTarget.objects.create(content_object=page, language=language)

    ShortcodeTarget.objects.create(content_object=page, language=create_language())
    assert ShortcodeTarget.objects.filter(object_id=page.id).count() == 2


@pytest.mark.django_db
def test_shortcode_occurrences_can_be_queried_through_their_source(
    create_page: Callable[..., Page],
    create_language: Callable[..., Language],
) -> None:
    region = Region.objects.create(name="new-region")
    page = create_page(region=region)
    source = PageTranslation.objects.create(
        page=page, language=create_language(), slug="source"
    )
    # A shortcode without a valid id has no target
    occurrence = ShortcodeOccurrence.objects.create(
        source=source, region=region, shortcode="[page abc]"
    )

    assert list(ShortcodeOccurrence.objects.filter(page_translation__page=page)) == [
        occurrence
    ]
    assert list(source.shortcode_occurrences.all()) == [occurrence]

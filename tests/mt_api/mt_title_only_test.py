"""
Tests for content objects whose only translatable attribute is a title that is not to be translated
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
from django.test.client import RequestFactory

from integreat_cms.cms.models import Event, Page, Place, Region
from integreat_cms.core.utils.machine_translation_api_client import (
    MachineTranslationApiClient,
    TranslationContext,
)

if TYPE_CHECKING:
    from integreat_cms.cms.models import Language
    from integreat_cms.cms.models.abstract_content_model import AbstractContentModel

#: The place of the test data which is used in these tests (it belongs to the region "augsburg")
PLACE_ID = 4
SOURCE_LANGUAGE_SLUG = "de"
TARGET_LANGUAGE_SLUG = "en"


class RecordingClient(MachineTranslationApiClient):
    """
    A machine translation client which does not call any API, but records
    the content objects it is asked to translate
    """

    invoked_with: list[TranslationContext]

    def invoke_translation_api(self, context: list[TranslationContext]) -> None:
        """
        Record the translation contexts instead of translating them

        :param context: The translation contexts which passed all filters
        """
        self.invoked_with = context

    @staticmethod
    def get_target_language_key(target_language: Language) -> str:
        """
        Use the language slug as key

        :param target_language: The target language
        :return: The language slug
        """
        return target_language.slug


def translate_content(
    content_object: AbstractContentModel,
    *,
    do_not_translate_title: bool,
    source_content: str,
    keep_target_translation: bool = False,
) -> RecordingClient:
    """
    Set up the content object and run :meth:`~integreat_cms.core.utils.machine_translation_api_client.MachineTranslationApiClient.translate_queryset` on it

    :param content_object: The page, event or place
    :param do_not_translate_title: Whether the title is not to be translated
    :param source_content: The content of the source translation (and of the target translation if it is kept)
    :param keep_target_translation: Whether to keep the existing target translation
    :return: The client which was used
    """
    content_object.do_not_translate_title = do_not_translate_title
    content_object.save()
    translations = content_object.translations
    empty = {"content": source_content}
    if "meta_description" in {field.name for field in translations.model._meta.fields}:
        empty["meta_description"] = ""
    if keep_target_translation:
        # Source and target translation have the same (empty) content, so nothing changed
        translations.update(**empty)
    else:
        translations.filter(language__slug=SOURCE_LANGUAGE_SLUG).update(**empty)
        translations.filter(language__slug=TARGET_LANGUAGE_SLUG).delete()

    request = RequestFactory().get("/")
    request.region = Region.objects.get(slug="augsburg")
    client = RecordingClient(request, None)
    client.invoked_with = []
    client.translate_queryset([content_object], TARGET_LANGUAGE_SLUG)
    return client


@pytest.mark.django_db
@pytest.mark.parametrize(
    "model,object_id",
    [(Page, 1), (Event, 1), (Place, PLACE_ID)],
)
def test_content_without_content_and_untranslated_title_is_translated(
    load_test_data: None,
    model: type[AbstractContentModel],
    object_id: int,
) -> None:
    """
    A page, event or place without content whose title is not to be translated still gets a
    target translation, which takes over the title. It is not reported as unchanged.

    :param load_test_data: The fixture providing the test data (see :meth:`~tests.conftest.load_test_data`)
    :param model: The content model
    :param object_id: The id of the content object
    """
    client = translate_content(
        model.objects.get(id=object_id),
        do_not_translate_title=True,
        source_content="",
    )
    assert [ctx.instance.id for ctx in client.invoked_with] == [object_id]
    assert client.failed_because_no_changes_made == []


@pytest.mark.django_db
def test_place_with_description_and_untranslated_title_is_translated(
    load_test_data: None,
) -> None:
    """
    A place with a description is translated as before, without the title.

    :param load_test_data: The fixture providing the test data (see :meth:`~tests.conftest.load_test_data`)
    """
    client = translate_content(
        Place.objects.get(id=PLACE_ID),
        do_not_translate_title=True,
        source_content="<p>Beschreibung</p>",
    )
    assert [ctx.instance.id for ctx in client.invoked_with] == [PLACE_ID]
    attributes = [attr for attr, _ in client.invoked_with[0].translatable_attributes]
    assert "content" in attributes
    assert "title" not in attributes
    assert client.failed_because_no_changes_made == []


@pytest.mark.django_db
def test_place_without_description_is_translated_if_title_is_translated(
    load_test_data: None,
) -> None:
    """
    If the title is to be translated, it is the translatable attribute (unchanged behavior).

    :param load_test_data: The fixture providing the test data (see :meth:`~tests.conftest.load_test_data`)
    """
    client = translate_content(
        Place.objects.get(id=PLACE_ID),
        do_not_translate_title=False,
        source_content="",
    )
    assert [ctx.instance.id for ctx in client.invoked_with] == [PLACE_ID]
    attributes = [attr for attr, _ in client.invoked_with[0].translatable_attributes]
    assert "title" in attributes
    assert client.failed_because_no_changes_made == []


@pytest.mark.django_db
def test_unchanged_place_with_target_translation_is_still_reported(
    load_test_data: None,
) -> None:
    """
    The title is only copied to a new target translation. A place which already has
    one and has nothing to translate is still reported as unchanged.

    :param load_test_data: The fixture providing the test data (see :meth:`~tests.conftest.load_test_data`)
    """
    # Use a separate instance here, since a place caches its translations
    assert Place.objects.get(id=PLACE_ID).get_translation(TARGET_LANGUAGE_SLUG)
    place = Place.objects.get(id=PLACE_ID)
    client = translate_content(
        place,
        do_not_translate_title=True,
        source_content="",
        keep_target_translation=True,
    )
    assert client.invoked_with == []
    assert client.failed_because_no_changes_made == [
        place.best_translation.title,
    ]

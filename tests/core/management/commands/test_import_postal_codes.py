from __future__ import annotations

import re
from typing import TYPE_CHECKING

import pytest
from django.conf import settings

from integreat_cms.cms.models import Region

from ..utils import get_command_output

if TYPE_CHECKING:
    from requests_mock.mocker import Mocker

GVZ_URL = f"{settings.GVZ_API_URL}/api/administrative_divisions/"
GVZ_CHILD_URL = f"{GVZ_URL}2/"


def mock_gvz_api(requests_mock: Mocker) -> None:
    """
    Mock the GVZ API so that only Augsburg is found, with the alias Mering as its only child

    :param requests_mock: Fixture for mocking requests, see :doc:`requests-mock:pytest`
    """
    # All other regions are not found (registered first, because later matchers take precedence)
    requests_mock.get(re.compile(GVZ_URL), json={"count": 0, "results": []})
    requests_mock.get(
        f"{GVZ_URL}?search=Augsburg&division_category=60",
        json={"results": [{"ags": "09761000", "name": "Augsburg"}]},
    )
    requests_mock.get(
        f"{GVZ_URL}?ags=09761000",
        json={
            "count": 1,
            "results": [
                {
                    "id": 1,
                    "ags": "09761000",
                    "name": "Augsburg",
                    "longitude": 10.897594,
                    "latitude": 48.368384,
                    "division_type": 61,
                    "children": [GVZ_CHILD_URL],
                    "zip_codes": ["86152", "86150", "86150"],
                },
            ],
        },
    )
    requests_mock.get(
        GVZ_CHILD_URL,
        json={
            "name": "Mering",
            "longitude": 10.98,
            "latitude": 48.26,
            "children": [],
            "zip_codes": ["86415"],
        },
    )


@pytest.mark.django_db
def test_import_postal_codes(load_test_data: None, requests_mock: Mocker) -> None:
    """
    Tests that the postal codes of regions and their aliases are imported from the GVZ API

    :param load_test_data: The fixture providing the test data (see :meth:`~tests.conftest.load_test_data`)
    :param requests_mock: Fixture for mocking requests, see :doc:`requests-mock:pytest`
    """
    mock_gvz_api(requests_mock)

    out, _err = get_command_output("import_postal_codes")
    assert "✔ Postal codes have been imported." in out

    augsburg = Region.objects.get(slug="augsburg")
    assert augsburg.postal_codes == ["86150", "86152"]
    assert augsburg.aliases["Mering"]["postal_codes"] == ["86415"]
    assert "postal_codes" not in augsburg.aliases["Kissing"], (
        "Aliases which are not known in the GVZ should remain unchanged"
    )


@pytest.mark.django_db
def test_import_postal_codes_keeps_existing_postal_codes(
    load_test_data: None,
    requests_mock: Mocker,
) -> None:
    """
    Tests that postal codes which already exist are not overwritten

    :param load_test_data: The fixture providing the test data (see :meth:`~tests.conftest.load_test_data`)
    :param requests_mock: Fixture for mocking requests, see :doc:`requests-mock:pytest`
    """
    mock_gvz_api(requests_mock)
    Region.objects.filter(slug="augsburg").update(postal_codes=["86150"])

    get_command_output("import_postal_codes")

    assert Region.objects.get(slug="augsburg").postal_codes == ["86150"]

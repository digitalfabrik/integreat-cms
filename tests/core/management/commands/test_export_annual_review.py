from __future__ import annotations

import re
import zipfile
from typing import TYPE_CHECKING

import pytest
from django.conf import settings
from django.core.management.base import CommandError

from integreat_cms.cms.models import Region

from ..utils import get_command_output

if TYPE_CHECKING:
    from pathlib import Path

    from requests_mock.mocker import Mocker


def read_sheet(path: Path, number: int) -> str:
    """
    Read the XML of one worksheet of an exported workbook

    :param path: The path of the workbook
    :param number: The number of the worksheet (starting at 1)
    :return: The XML of the worksheet
    """
    with zipfile.ZipFile(path) as archive:
        return archive.read(f"xl/worksheets/sheet{number}.xml").decode()


def enable_statistics(slug: str) -> Region:
    """
    Enable the statistics of a region

    :param slug: The slug of the region
    :return: The region
    """
    region = Region.objects.get(slug=slug)
    region.statistics_enabled = True
    region.matomo_id = 1
    region.matomo_token = "secret"
    region.save()
    return region


@pytest.mark.django_db
def test_export_annual_review_invalid_region(tmp_path: Path) -> None:
    """
    Ensure that a non-existing region raises an error
    """
    with pytest.raises(CommandError) as exc_info:
        get_command_output(
            "export_annual_review",
            "--region-slug",
            "non-existing",
            "--output-dir",
            str(tmp_path),
        )
    assert str(exc_info.value) == "Region(s) with slug non-existing do not exist."


@pytest.mark.django_db
def test_export_annual_review(load_test_data: None, tmp_path: Path) -> None:
    """
    Ensure that the export creates a workbook with four worksheets
    """
    region = Region.objects.get(slug="augsburg")
    region.statistics_enabled = False
    region.save()
    out, err = get_command_output(
        "export_annual_review",
        "--region-slug",
        "augsburg",
        "--year",
        "2026",
        "--output-dir",
        str(tmp_path),
    )
    assert "✔ Exported the annual review 2026 of 1 region(s)" in out
    assert not err

    path = tmp_path / "augsburg.xlsx"
    with zipfile.ZipFile(path) as archive:
        assert archive.testzip() is None
        workbook = archive.read("xl/workbook.xml").decode()
    assert re.findall(r'<sheet name="([^"]+)"', workbook) == [
        "Overview",
        "Overall statistics",
        "Page statistics",
        "Published pages",
    ]
    overview = read_sheet(path, 1)
    assert region.full_name in overview
    assert "Published pages (total)" in overview
    assert "Statistics are not enabled for this region." in read_sheet(path, 2)
    assert "Willkommen in Augsburg" in read_sheet(path, 4)


@pytest.mark.django_db
def test_export_annual_review_matomo(
    load_test_data: None, tmp_path: Path, requests_mock: Mocker
) -> None:
    """
    Ensure that the Matomo requests are sent sequentially, segmented ones month by month
    """
    region = enable_statistics("augsburg")
    matomo = requests_mock.post(settings.MATOMO_URL, json={"value": 5})
    out, _ = get_command_output(
        "export_annual_review",
        "--region-slug",
        "augsburg",
        "--year",
        "2026",
        "--output-dir",
        str(tmp_path),
    )
    assert "Incomplete statistics" not in out
    languages = len(region.active_languages)
    # One yearly request for the total plus twelve monthly requests per segment
    assert matomo.call_count == 1 + 12 * (2 + languages)
    statistics = read_sheet(tmp_path / "augsburg.xlsx", 2)
    assert "<v>5</v>" in statistics
    assert "<v>60</v>" in statistics


@pytest.mark.django_db
def test_export_annual_review_matomo_failure(
    load_test_data: None, tmp_path: Path, requests_mock: Mocker
) -> None:
    """
    Ensure that the statistics of a region are aborted after the first failed request
    """
    enable_statistics("augsburg")
    matomo = requests_mock.post(
        settings.MATOMO_URL,
        json={
            "result": "error",
            "message": "Maximum execution time of 30 seconds exceeded",
        },
    )
    out, _ = get_command_output(
        "export_annual_review",
        "--region-slug",
        "augsburg",
        "--year",
        "2026",
        "--output-dir",
        str(tmp_path),
        "--matomo-cooldown",
        "0",
    )
    assert matomo.call_count == 1
    assert "Incomplete statistics for 1 region(s)" in out
    assert "--region-slug augsburg" in out
    assert "Maximum execution time" in read_sheet(tmp_path / "augsburg.xlsx", 2)


@pytest.mark.django_db
def test_export_annual_review_skip_matomo(
    load_test_data: None, tmp_path: Path, requests_mock: Mocker
) -> None:
    """
    Ensure that Matomo is not contacted with --skip-matomo
    """
    enable_statistics("augsburg")
    matomo = requests_mock.post(settings.MATOMO_URL, json={"value": 5})
    get_command_output(
        "export_annual_review",
        "--region-slug",
        "augsburg",
        "--output-dir",
        str(tmp_path),
        "--skip-matomo",
    )
    assert not matomo.called
    assert "Statistics were skipped" in read_sheet(tmp_path / "augsburg.xlsx", 2)

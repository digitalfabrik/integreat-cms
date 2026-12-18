from __future__ import annotations

import logging
import re
import time
import zipfile
from collections import defaultdict
from datetime import date
from pathlib import Path
from typing import TYPE_CHECKING
from xml.sax.saxutils import escape, quoteattr

import requests
from django.conf import settings
from django.core.management.base import CommandError
from django.db.models import Sum
from django.utils import timezone

from ....cms.constants.region_status import ACTIVE
from ....cms.models import PageAccesses, Region
from ..log_command import LogCommand

if TYPE_CHECKING:
    from collections.abc import Sequence
    from datetime import datetime
    from typing import Any

    from django.core.management.base import CommandParser

    from ....cms.models import Language, Page

    Row = Sequence[str | int | None]

logger = logging.getLogger(__name__)

#: Characters which are not allowed in XML documents
ILLEGAL_XML_CHARS = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f]")


def column_letter(index: int) -> str:
    """
    Convert a zero-based column index into a spreadsheet column name (0 -> A, 26 -> AA)

    :param index: The zero-based column index
    :return: The column name
    """
    name = ""
    index += 1
    while index:
        index, remainder = divmod(index - 1, 26)
        name = chr(65 + remainder) + name
    return name


def render_sheet(rows: list[Row]) -> str:
    """
    Render the rows of one worksheet as SpreadsheetML

    :param rows: The rows of the worksheet
    :return: The XML of the worksheet
    """
    xml_rows = []
    for row_index, row in enumerate(rows, start=1):
        cells = []
        for column_index, value in enumerate(row):
            if value is None or value == "":
                continue
            ref = f"{column_letter(column_index)}{row_index}"
            if isinstance(value, int):
                cells.append(f'<c r="{ref}"><v>{value}</v></c>')
            else:
                text = escape(ILLEGAL_XML_CHARS.sub("", str(value)))
                cells.append(
                    f'<c r="{ref}" t="inlineStr"><is><t xml:space="preserve">{text}</t></is></c>'
                )
        xml_rows.append(f'<row r="{row_index}">{"".join(cells)}</row>')
    return (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        f"<sheetData>{''.join(xml_rows)}</sheetData></worksheet>"
    )


def write_xlsx(path: Path, sheets: dict[str, list[Row]]) -> None:
    """
    Write a minimal XLSX workbook with one worksheet per entry of ``sheets``.
    This avoids an additional dependency for a command which is only run once per year.

    :param path: The path of the file to write
    :param sheets: A mapping from sheet names (max. 31 characters) to their rows
    """
    content_types = "".join(
        f'<Override PartName="/xl/worksheets/sheet{i}.xml" '
        'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
        for i in range(1, len(sheets) + 1)
    )
    workbook_sheets = "".join(
        f'<sheet name={quoteattr(name)} sheetId="{i}" r:id="rId{i}"/>'
        for i, name in enumerate(sheets, start=1)
    )
    workbook_rels = "".join(
        f'<Relationship Id="rId{i}" '
        'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" '
        f'Target="worksheets/sheet{i}.xml"/>'
        for i in range(1, len(sheets) + 1)
    )
    header = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr(
            "[Content_Types].xml",
            f"{header}"
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            '<Default Extension="xml" ContentType="application/xml"/>'
            '<Override PartName="/xl/workbook.xml" '
            'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
            f"{content_types}</Types>",
        )
        archive.writestr(
            "_rels/.rels",
            f"{header}"
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" '
            'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
            'Target="xl/workbook.xml"/></Relationships>',
        )
        archive.writestr(
            "xl/workbook.xml",
            f"{header}"
            '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
            'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
            f"<sheets>{workbook_sheets}</sheets></workbook>",
        )
        archive.writestr(
            "xl/_rels/workbook.xml.rels",
            f"{header}"
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            f"{workbook_rels}</Relationships>",
        )
        for i, rows in enumerate(sheets.values(), start=1):
            archive.writestr(f"xl/worksheets/sheet{i}.xml", render_sheet(rows))


class MatomoRequestError(Exception):
    """
    Raised when a request to the Matomo API fails or times out
    """


def count_actions(result: Any) -> int:
    """
    Sum up the numbers of a Matomo response (``{"value": n}``, ``n`` or ``{"<date>": n, ...}``)

    :param result: The parsed Matomo response
    :return: The number of actions
    """
    if isinstance(result, bool):
        return 0
    if isinstance(result, int | float):
        return int(result)
    if isinstance(result, str):
        return int(result) if result.isdigit() else 0
    if isinstance(result, dict):
        return sum(count_actions(value) for value in result.values())
    if isinstance(result, list):
        return sum(count_actions(value) for value in result)
    return 0


def matomo_actions(region: Region, timeout: int, **params: str) -> int:
    r"""
    Perform one synchronous request to the Matomo API and return the number of actions

    :param region: The region
    :param timeout: The timeout of the request in seconds
    :param \**params: Additional parameters of the request (``period``, ``date``, ``segment``)
    :raises MatomoRequestError: When the request fails
    :return: The number of actions
    """
    data = {
        "module": "API",
        "format": "JSON",
        "method": "VisitsSummary.getActions",
        "idSite": region.matomo_id,
        "token_auth": region.matomo_token,
        **params,
    }
    try:
        # POST to keep the token out of the access logs
        response = requests.post(settings.MATOMO_URL, data=data, timeout=timeout)
        response.raise_for_status()
        result = response.json()
    except requests.Timeout:
        raise MatomoRequestError(f"no answer within {timeout} seconds") from None
    except (requests.RequestException, ValueError) as e:
        raise MatomoRequestError(type(e).__name__) from None
    if isinstance(result, dict) and result.get("result") == "error":
        raise MatomoRequestError(result.get("message", "unknown error"))
    return count_actions(result)


def in_year(timestamp: datetime | None, year: int) -> bool:
    """
    Check whether a timestamp lies within the given year (in the local timezone)

    :param timestamp: The timestamp
    :param year: The year
    :return: Whether the timestamp lies within the year
    """
    return timestamp is not None and timezone.localtime(timestamp).year == year


class Command(LogCommand):
    """
    Management command to export the annual review ("Jahresrückblick") of regions
    """

    help = (
        "Export the annual review of regions (page numbers, page tree and statistics) "
        "into one XLSX file per region"
    )

    def add_arguments(self, parser: CommandParser) -> None:
        """
        Define the arguments of this command

        :param parser: The argument parser
        """
        parser.add_argument(
            "--year",
            type=int,
            default=date.today().year - 1,
            help="The year of the review (defaults to the previous year)",
        )
        parser.add_argument(
            "--region-slug",
            help="Comma-separated slugs of the regions to export (defaults to all active regions)",
        )
        parser.add_argument(
            "--output-dir",
            default=".",
            help="The directory in which the files are created (defaults to the current directory)",
        )
        parser.add_argument(
            "--skip-matomo",
            action="store_true",
            help="Do not request the overall statistics from Matomo",
        )
        parser.add_argument(
            "--matomo-timeout",
            type=int,
            default=60,
            help="Timeout in seconds of each Matomo request (defaults to 60)",
        )
        parser.add_argument(
            "--matomo-cooldown",
            type=int,
            default=120,
            help="Pause in seconds after a failed Matomo request (defaults to 120)",
        )

    def handle(
        self,
        *args: Any,
        year: int,
        region_slug: str | None,
        output_dir: str,
        skip_matomo: bool,
        matomo_timeout: int,
        matomo_cooldown: int,
        **options: Any,
    ) -> None:
        r"""
        Try to run the command

        :param \*args: The supplied arguments
        :param year: The year of the review
        :param region_slug: Comma-separated slugs of the regions to export
        :param output_dir: The directory in which the files are created
        :param skip_matomo: Whether Matomo should not be contacted
        :param matomo_timeout: The timeout of each Matomo request in seconds
        :param matomo_cooldown: The pause after a failed Matomo request in seconds
        :param \**options: The supplied keyword options
        :raises ~django.core.management.base.CommandError: When a region does not exist
        """
        self.set_logging_stream()
        self.skip_matomo = skip_matomo
        self.matomo_timeout = matomo_timeout
        if region_slug:
            slugs = {slug.strip() for slug in region_slug.split(",") if slug.strip()}
            regions = list(Region.objects.filter(slug__in=slugs).order_by("slug"))
            if missing := slugs - {region.slug for region in regions}:
                raise CommandError(
                    f"Region(s) with slug {', '.join(sorted(missing))} do not exist."
                )
        else:
            regions = list(Region.objects.filter(status=ACTIVE).order_by("slug"))

        directory = Path(output_dir)
        directory.mkdir(parents=True, exist_ok=True)

        incomplete = []
        for region in regions:
            path = directory / f"{region.slug}.xlsx"
            sheets, statistics_complete = self.get_sheets(region, year)
            write_xlsx(path, sheets)
            logger.info("Exported annual review of %r to %s", region, path)
            if not statistics_complete:
                incomplete.append(region.slug)
                logger.info("Pausing %d seconds to let Matomo recover", matomo_cooldown)
                time.sleep(matomo_cooldown)
        self.stdout.write(
            self.style.SUCCESS(
                f"✔ Exported the annual review {year} of {len(regions)} region(s) to {directory}"
            )
        )
        if incomplete:
            self.stdout.write(
                self.style.WARNING(
                    f"Incomplete statistics for {len(incomplete)} region(s), retry them later with: "
                    f"--year {year} --region-slug {','.join(incomplete)}"
                )
            )

    def get_sheets(
        self, region: Region, year: int
    ) -> tuple[dict[str, list[Row]], bool]:
        """
        Collect the data of all worksheets of one region

        :param region: The region
        :param year: The year of the review
        :return: The worksheets and whether the overall statistics are complete
        """
        default_language = region.default_language
        default_slug = default_language.slug if default_language else ""
        languages = list(region.active_languages)
        visible_languages = list(region.visible_languages)

        # All non-archived pages in tree order, used for titles and the tree structure
        pages = sorted(
            region.get_pages(
                prefetch_translations=True, prefetch_public_translations=True
            ),
            key=lambda page: (page.tree_id, page.lft),
        )
        pages_by_id = {page.id: page for page in pages}
        # A page counts as published if it has a public version in the default language
        published_pages = [
            page
            for page in pages
            if default_slug in page.prefetched_public_translations_by_language_slug
        ]

        def title(page: Page) -> str:
            translation = page.get_translation(default_slug) or page.best_translation
            return translation.title if translation else f"[{page.id}]"

        def path(page: Page) -> str:
            titles = []
            node: Page | None = page
            while node:
                titles.append(title(node))
                node = pages_by_id.get(node.parent_id) if node.parent_id else None
            return " > ".join(reversed(titles))

        updated_default = [
            page
            for page in published_pages
            if in_year(
                page.prefetched_public_translations_by_language_slug[
                    default_slug
                ].last_updated,
                year,
            )
        ]
        updated_any = [
            page
            for page in published_pages
            if any(
                in_year(translation.last_updated, year)
                for translation in page.prefetched_public_translations_by_language_slug.values()
            )
        ]
        created = [page for page in published_pages if in_year(page.created_date, year)]

        overview: list[Row] = [
            ["Key", "Value"],
            ["Full name", region.full_name],
            ["Slug", region.slug],
            ["Year", year],
            ["Active and visible languages", len(visible_languages)],
            [
                "Names of active and visible languages",
                ", ".join(language.english_name for language in visible_languages),
            ],
            ["Published pages (total)", len(published_pages)],
            [
                f"Published pages updated in {year} (default language)",
                len(updated_default),
            ],
            [
                f"Published pages updated in {year} (any language)",
                len(updated_any),
            ],
            [f"Published pages created in {year}", len(created)],
            ["Statistics enabled", "yes" if region.statistics_enabled else "no"],
            ["Exported at", timezone.localtime().strftime("%Y-%m-%d %H:%M")],
        ]

        page_rows: list[Row] = [
            [
                "Page ID",
                "Parent page ID",
                "Level",
                "Title",
                "Path",
                "Created",
                "Last updated (default language)",
            ]
        ]
        page_rows.extend(
            [
                page.id,
                page.parent_id,
                page.depth,
                "    " * (page.depth - 1) + title(page),
                path(page),
                timezone.localtime(page.created_date).strftime("%Y-%m-%d"),
                timezone.localtime(
                    page.prefetched_public_translations_by_language_slug[
                        default_slug
                    ].last_updated
                ).strftime("%Y-%m-%d"),
            ]
            for page in published_pages
        )

        overall_statistics, statistics_complete = self.get_overall_statistics(
            region, year, languages
        )
        sheets = {
            "Overview": overview,
            "Overall statistics": overall_statistics,
            "Page statistics": self.get_page_statistics(
                region, year, languages, published_pages, title
            ),
            "Published pages": page_rows,
        }
        return sheets, statistics_complete

    def get_overall_statistics(
        self, region: Region, year: int, languages: list[Language]
    ) -> tuple[list[Row], bool]:
        """
        Fetch the accesses of the whole year from Matomo.
        The requests are sent strictly sequentially, and the segmented ones month by month, so that each request
        stays small and Matomo can reuse the archives of completed months when the export is repeated.
        After the first failed request, the remaining statistics of the region are skipped.

        :param region: The region
        :param year: The year of the review
        :param languages: The active languages of the region
        :return: The rows of the worksheet and whether all statistics could be fetched
        """
        rows: list[Row] = [["Category", "Accesses"]]
        if self.skip_matomo:
            return [*rows, ["Statistics were skipped (--skip-matomo).", None]], True
        if not region.statistics_enabled or not region.matomo_id:
            return [*rows, ["Statistics are not enabled for this region.", None]], True
        # Same segments as in MatomoApiClient.get_visits_per_language() to reuse existing archives
        categories: list[tuple[str, str | None]] = [
            ("Total accesses", None),
            ("Web app accesses", "pageUrl=@/children/?depth"),
            (
                "Phone app accesses",
                "pageUrl=@/wp-json/extensions/v3/pages,pageUrl=$/pages/",
            ),
            *(
                (
                    f"Accesses in {language.english_name}",
                    (
                        f"pageUrl=@/{language.slug}/wp-json/extensions/v3/,"
                        f"pageUrl=@/api/v3/{region.slug}/{language.slug}/"
                    ),
                )
                for language in languages
            ),
        ]
        for index, (label, segment) in enumerate(categories):
            try:
                if segment is None:
                    # The unsegmented yearly total is usually pre-archived and cheap
                    value = matomo_actions(
                        region, self.matomo_timeout, period="year", date=f"{year}-01-01"
                    )
                else:
                    value = sum(
                        matomo_actions(
                            region,
                            self.matomo_timeout,
                            period="month",
                            date=f"{year}-{month:02d}-01",
                            segment=segment,
                        )
                        for month in range(1, 13)
                    )
            except MatomoRequestError as e:
                logger.error(  # noqa: TRY400
                    "Matomo request for %r of %r failed: %s", label, region, e
                )
                rows.extend(
                    [remaining_label, None] for remaining_label, _ in categories[index:]
                )
                rows.append(
                    [f"Statistics incomplete, Matomo request failed: {e}", None]
                )
                return rows, False
            rows.append([label, value])
        return rows, True

    @staticmethod
    def get_page_statistics(
        region: Region,
        year: int,
        languages: list[Language],
        published_pages: list[Page],
        title: Any,
    ) -> list[Row]:
        """
        Sum up the page based accesses which were stored in the database by ``fetch_page_accesses``

        :param region: The region
        :param year: The year of the review
        :param languages: The active languages of the region
        :param published_pages: The published pages of the region in tree order
        :param title: A function returning the title of a page
        :return: The rows of the worksheet
        """
        accesses: dict[int, dict[str, int]] = defaultdict(dict)
        language_names = {
            language.slug: language.english_name for language in languages
        }
        for entry in (
            PageAccesses.objects.filter(
                page__region=region,
                access_date__range=(date(year, 1, 1), date(year, 12, 31)),
            )
            .values("page_id", "language__slug", "language__english_name")
            .annotate(total=Sum("accesses"))
        ):
            accesses[entry["page_id"]][entry["language__slug"]] = entry["total"]
            # Include languages which have been deactivated in the meantime
            language_names.setdefault(
                entry["language__slug"], entry["language__english_name"]
            )

        rows: list[Row] = [["Page ID", "Title", "Total", *language_names.values()]]
        for page in published_pages:
            page_accesses = accesses.get(page.id, {})
            rows.append(
                [
                    page.id,
                    title(page),
                    sum(page_accesses.values()),
                    *(page_accesses.get(slug, 0) for slug in language_names),
                ]
            )
        return rows

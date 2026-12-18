"""
Standalone export of the annual review ("Jahresrückblick") of regions.

Run it inside the Django shell of an existing installation without a new release:

    integreat-cms-cli shell < export.py

Configuration via environment variables (all optional):

    ANNUAL_REVIEW_YEAR             The year of the review (default: previous year)
    ANNUAL_REVIEW_REGION           Comma-separated region slugs (default: all active regions)
    ANNUAL_REVIEW_OUTPUT_DIR       Target directory (default: ./annual-review-<year>)
    ANNUAL_REVIEW_SKIP_MATOMO      Set to 1 to not contact Matomo at all (default: 0)
    ANNUAL_REVIEW_MATOMO_TIMEOUT   Timeout in seconds per Matomo request (default: 60)
    ANNUAL_REVIEW_MATOMO_COOLDOWN  Pause in seconds after a failed Matomo request (default: 120)

Examples:

    ANNUAL_REVIEW_YEAR=2026 ANNUAL_REVIEW_SKIP_MATOMO=1 integreat-cms-cli shell < export.py
    ANNUAL_REVIEW_YEAR=2026 ANNUAL_REVIEW_REGION=augsburg,bochum integreat-cms-cli shell < export.py

Creates one XLSX file per region (named after the region slug) with four worksheets:
Overview, Overall statistics, Page statistics and Published pages.

Matomo is queried strictly sequentially and with one request per month and segment,
so that each request stays small. Matomo stores the results of completed months, so
re-running the export for regions whose statistics failed only computes what is missing.
If a request fails, the remaining statistics of that region are skipped and the script
pauses to let Matomo recover. Failed regions are listed at the end.

This is the same logic as the management command ``export_annual_review``.
"""

import os
import re
import sys
import time
import zipfile
from collections import defaultdict
from datetime import date
from pathlib import Path
from xml.sax.saxutils import escape, quoteattr

import requests
from django.conf import settings
from django.db.models import Sum
from django.utils import timezone

from integreat_cms.cms.constants.region_status import ACTIVE
from integreat_cms.cms.models import PageAccesses, Region

YEAR = int(os.environ.get("ANNUAL_REVIEW_YEAR") or date.today().year - 1)
REGION_SLUGS = [
    slug.strip()
    for slug in os.environ.get("ANNUAL_REVIEW_REGION", "").split(",")
    if slug.strip()
]
OUTPUT_DIR = Path(os.environ.get("ANNUAL_REVIEW_OUTPUT_DIR") or f"annual-review-{YEAR}")
SKIP_MATOMO = os.environ.get("ANNUAL_REVIEW_SKIP_MATOMO", "0").lower() in (
    "1",
    "true",
    "yes",
)
MATOMO_TIMEOUT = int(os.environ.get("ANNUAL_REVIEW_MATOMO_TIMEOUT") or 60)
MATOMO_COOLDOWN = int(os.environ.get("ANNUAL_REVIEW_MATOMO_COOLDOWN") or 120)


class MatomoRequestError(Exception):
    pass


ILLEGAL_XML_CHARS = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f]")
XML_HEADER = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'


def column_letter(index):
    name = ""
    index += 1
    while index:
        index, remainder = divmod(index - 1, 26)
        name = chr(65 + remainder) + name
    return name


def render_sheet(rows):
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
        f"{XML_HEADER}"
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        f"<sheetData>{''.join(xml_rows)}</sheetData></worksheet>"
    )


def write_xlsx(path, sheets):
    count = len(sheets)
    content_types = "".join(
        f'<Override PartName="/xl/worksheets/sheet{i}.xml" '
        'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
        for i in range(1, count + 1)
    )
    workbook_sheets = "".join(
        f'<sheet name={quoteattr(name)} sheetId="{i}" r:id="rId{i}"/>'
        for i, name in enumerate(sheets, start=1)
    )
    workbook_rels = "".join(
        f'<Relationship Id="rId{i}" '
        'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" '
        f'Target="worksheets/sheet{i}.xml"/>'
        for i in range(1, count + 1)
    )
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr(
            "[Content_Types].xml",
            f"{XML_HEADER}"
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            '<Default Extension="xml" ContentType="application/xml"/>'
            '<Override PartName="/xl/workbook.xml" '
            'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
            f"{content_types}</Types>",
        )
        archive.writestr(
            "_rels/.rels",
            f"{XML_HEADER}"
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" '
            'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
            'Target="xl/workbook.xml"/></Relationships>',
        )
        archive.writestr(
            "xl/workbook.xml",
            f"{XML_HEADER}"
            '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
            'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
            f"<sheets>{workbook_sheets}</sheets></workbook>",
        )
        archive.writestr(
            "xl/_rels/workbook.xml.rels",
            f"{XML_HEADER}"
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            f"{workbook_rels}</Relationships>",
        )
        for i, rows in enumerate(sheets.values(), start=1):
            archive.writestr(f"xl/worksheets/sheet{i}.xml", render_sheet(rows))


def in_year(timestamp, year):
    return timestamp is not None and timezone.localtime(timestamp).year == year


def count_actions(result):
    """
    Sum up the numbers of a Matomo response ({"value": n}, n or {"<date>": n, ...})
    """
    if isinstance(result, bool):
        return 0
    if isinstance(result, (int, float)):
        return int(result)
    if isinstance(result, str):
        return int(result) if result.isdigit() else 0
    if isinstance(result, dict):
        return sum(count_actions(value) for value in result.values())
    if isinstance(result, list):
        return sum(count_actions(value) for value in result)
    return 0


def matomo_actions(region, **params):
    """
    Perform one synchronous request to the Matomo API and return the number of actions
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
        response = requests.post(settings.MATOMO_URL, data=data, timeout=MATOMO_TIMEOUT)
        response.raise_for_status()
        result = response.json()
    except requests.Timeout:
        raise MatomoRequestError(f"no answer within {MATOMO_TIMEOUT} seconds") from None
    except (requests.RequestException, ValueError) as e:
        raise MatomoRequestError(type(e).__name__) from None
    if isinstance(result, dict) and result.get("result") == "error":
        raise MatomoRequestError(result.get("message", "unknown error"))
    return count_actions(result)


def segment_actions(region, year, segment):
    """
    Sum up the actions of a segment month by month, so that each request stays small
    and Matomo can reuse the archives of completed months when the export is repeated
    """
    return sum(
        matomo_actions(
            region, period="month", date=f"{year}-{month:02d}-01", segment=segment
        )
        for month in range(1, 13)
    )


def get_overall_statistics(region, year, languages):
    """
    Return the rows of the worksheet and whether all statistics could be fetched
    """
    rows = [["Category", "Accesses"]]
    if SKIP_MATOMO:
        return [
            *rows,
            ["Statistics were skipped (ANNUAL_REVIEW_SKIP_MATOMO).", None],
        ], True
    if not region.statistics_enabled or not region.matomo_id:
        return [*rows, ["Statistics are not enabled for this region.", None]], True
    # Same segments as in MatomoApiClient.get_visits_per_language() to reuse existing archives
    categories = [
        ("Total accesses", None),
        ("Web app accesses", "pageUrl=@/children/?depth"),
        (
            "Phone app accesses",
            "pageUrl=@/wp-json/extensions/v3/pages,pageUrl=$/pages/",
        ),
        *(
            (
                f"Accesses in {language.english_name}",
                f"pageUrl=@/{language.slug}/wp-json/extensions/v3/,"
                f"pageUrl=@/api/v3/{region.slug}/{language.slug}/",
            )
            for language in languages
        ),
    ]
    for index, (label, segment) in enumerate(categories):
        try:
            if segment is None:
                # The unsegmented yearly total is usually pre-archived and cheap
                value = matomo_actions(region, period="year", date=f"{year}-01-01")
            else:
                value = segment_actions(region, year, segment)
        except MatomoRequestError as e:
            print(f"  ✘ Matomo request for {label!r} failed: {e}", file=sys.stderr)
            rows.extend(
                [remaining_label, None] for remaining_label, _ in categories[index:]
            )
            rows.append([f"Statistics incomplete, Matomo request failed: {e}", None])
            return rows, False
        rows.append([label, value])
    return rows, True


def get_page_statistics(region, year, languages, published_pages, title):
    accesses = defaultdict(dict)
    language_names = {language.slug: language.english_name for language in languages}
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
    rows = [["Page ID", "Title", "Total", *language_names.values()]]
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


def get_sheets(region, year):
    default_language = region.default_language
    default_slug = default_language.slug if default_language else ""
    languages = list(region.active_languages)
    visible_languages = list(region.visible_languages)

    pages = sorted(
        region.get_pages(prefetch_translations=True, prefetch_public_translations=True),
        key=lambda page: (page.tree_id, page.lft),
    )
    pages_by_id = {page.id: page for page in pages}
    # A page counts as published if it has a public version in the default language
    published_pages = [
        page
        for page in pages
        if default_slug in page.prefetched_public_translations_by_language_slug
    ]

    def public_default(page):
        return page.prefetched_public_translations_by_language_slug[default_slug]

    def title(page):
        translation = page.get_translation(default_slug) or page.best_translation
        return translation.title if translation else f"[{page.id}]"

    def path(page):
        titles = []
        node = page
        while node:
            titles.append(title(node))
            node = pages_by_id.get(node.parent_id) if node.parent_id else None
        return " > ".join(reversed(titles))

    updated_default = [
        page
        for page in published_pages
        if in_year(public_default(page).last_updated, year)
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

    overview = [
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
        [f"Published pages updated in {year} (default language)", len(updated_default)],
        [f"Published pages updated in {year} (any language)", len(updated_any)],
        [f"Published pages created in {year}", len(created)],
        ["Statistics enabled", "yes" if region.statistics_enabled else "no"],
        ["Exported at", timezone.localtime().strftime("%Y-%m-%d %H:%M")],
    ]

    page_rows = [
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
            timezone.localtime(public_default(page).last_updated).strftime("%Y-%m-%d"),
        ]
        for page in published_pages
    )

    overall_statistics, statistics_complete = get_overall_statistics(
        region, year, languages
    )
    sheets = {
        "Overview": overview,
        "Overall statistics": overall_statistics,
        "Page statistics": get_page_statistics(
            region, year, languages, published_pages, title
        ),
        "Published pages": page_rows,
    }
    return sheets, statistics_complete


def main():
    if REGION_SLUGS:
        regions = list(Region.objects.filter(slug__in=REGION_SLUGS).order_by("slug"))
        if missing := set(REGION_SLUGS) - {region.slug for region in regions}:
            print(
                f"Unknown region slug(s): {', '.join(sorted(missing))}", file=sys.stderr
            )
            return
    else:
        regions = list(Region.objects.filter(status=ACTIVE).order_by("slug"))

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    incomplete = []
    for region in regions:
        target = OUTPUT_DIR / f"{region.slug}.xlsx"
        try:
            sheets, statistics_complete = get_sheets(region, YEAR)
            write_xlsx(target, sheets)
        except Exception as e:  # noqa: BLE001
            print(f"✘ {region.slug}: {e!r}", file=sys.stderr)
            incomplete.append(region.slug)
            continue
        print(f"✔ {region.slug} -> {target}")
        if not statistics_complete:
            incomplete.append(region.slug)
            print(f"  Pausing {MATOMO_COOLDOWN} seconds to let Matomo recover...")
            time.sleep(MATOMO_COOLDOWN)
    print(
        f"Exported the annual review {YEAR} of {len(regions)} region(s) to {OUTPUT_DIR}"
    )
    if incomplete:
        print(
            f"\nIncomplete statistics for {len(incomplete)} region(s). Retry them later with:\n"
            f"ANNUAL_REVIEW_YEAR={YEAR} ANNUAL_REVIEW_REGION={','.join(incomplete)} "
            "integreat-cms-cli shell < export.py"
        )


main()

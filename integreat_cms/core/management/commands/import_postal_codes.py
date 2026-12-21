from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from django.conf import settings
from django.core.management.base import CommandError

from ....cms.constants import region_status
from ....cms.models import Region
from ....gvz_api.utils import GvzRegion
from ..log_command import LogCommand

if TYPE_CHECKING:
    from typing import Any

logger = logging.getLogger(__name__)


class Command(LogCommand):
    """
    Management command to import the postal codes of regions and their aliases from the GVZ API
    """

    help: str = (
        "Import missing postal codes of regions and their aliases from the GVZ API"
    )

    def handle(self, *args: Any, **options: Any) -> None:
        r"""
        Try to run the command

        :param \*args: The supplied arguments
        :param \**options: The supplied keyword options
        :raises ~django.core.management.base.CommandError: When the GVZ API is disabled
        """
        self.set_logging_stream()
        if not settings.GVZ_API_ENABLED:
            raise CommandError("GVZ API is disabled")

        for region in Region.objects.exclude(status=region_status.ARCHIVED):
            gvz_region = GvzRegion(
                region_name=region.name,
                region_ags=region.common_id,
                region_type=region.administrative_division,
            )
            if not gvz_region.ags:
                logger.warning("No GVZ match for %r", region)
                continue
            if not region.postal_codes:
                region.postal_codes = gvz_region.postal_codes
            if isinstance(region.aliases, dict):
                region.aliases = gvz_region.add_postal_codes_to_aliases(region.aliases)
            region.save(update_fields=["postal_codes", "aliases"])
            logger.info("Imported postal codes of %r", region)
        logger.success("✔ Postal codes have been imported.")  # type: ignore[attr-defined]

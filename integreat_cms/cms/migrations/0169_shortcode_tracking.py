import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("cms", "0168_user_mfa_hardening"),
        ("contenttypes", "0002_remove_content_type_name"),
    ]

    operations = [
        migrations.CreateModel(
            name="ShortcodeTarget",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                ("object_id", models.PositiveBigIntegerField(verbose_name="object id")),
                (
                    "status",
                    models.CharField(
                        choices=[
                            ("UNRESOLVED", "Not resolved yet"),
                            ("RESOLVES", "Resolves"),
                            ("FALLS_BACK", "Falls back to the default language"),
                            ("MISSING", "Missing"),
                            ("ARCHIVED", "Archived"),
                            ("NOT_PUBLIC", "Not public"),
                            ("ERROR", "Error"),
                        ],
                        default="UNRESOLVED",
                        max_length=10,
                        verbose_name="status",
                    ),
                ),
                ("message", models.TextField(blank=True, verbose_name="message")),
                (
                    "last_resolved",
                    models.DateTimeField(
                        blank=True,
                        null=True,
                        verbose_name="last resolved",
                    ),
                ),
                (
                    "content_type",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="+",
                        to="contenttypes.contenttype",
                        verbose_name="content type",
                    ),
                ),
                (
                    "language",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="shortcode_targets",
                        to="cms.language",
                        verbose_name="language",
                    ),
                ),
                (
                    "region",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="shortcode_targets",
                        to="cms.region",
                        verbose_name="region",
                    ),
                ),
            ],
            options={
                "verbose_name": "shortcode target",
                "verbose_name_plural": "shortcode targets",
                "default_permissions": (),
                "constraints": [
                    models.UniqueConstraint(
                        fields=("content_type", "object_id", "language"),
                        name="shortcodetarget_unique_per_language",
                    ),
                ],
            },
        ),
        migrations.CreateModel(
            name="ShortcodeOccurrence",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                ("source_id", models.PositiveBigIntegerField(verbose_name="source id")),
                ("shortcode", models.TextField(verbose_name="shortcode")),
                (
                    "source_content_type",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="+",
                        to="contenttypes.contenttype",
                        verbose_name="source content type",
                    ),
                ),
                (
                    "region",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="shortcode_occurrences",
                        to="cms.region",
                        verbose_name="region",
                    ),
                ),
                (
                    "target",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="occurrences",
                        to="cms.shortcodetarget",
                        verbose_name="target",
                    ),
                ),
            ],
            options={
                "verbose_name": "shortcode occurrence",
                "verbose_name_plural": "shortcode occurrences",
                "default_permissions": (),
                "indexes": [
                    models.Index(
                        fields=["source_content_type", "source_id"],
                        name="shortcodeoccurrence_source",
                    ),
                    models.Index(
                        fields=["region", "target"],
                        name="shortcodeoccurrence_region",
                    ),
                ],
            },
        ),
    ]

"""Full-text and trigram search of the ICD-10 table (search_icd10 by words and parts of words).

The core's operation installs the GIN index of the full-text vector of code and description
and, over the description without accents, a trigram index (``gin_trgm_ops``) when ``pg_trgm``
is installed or a prefix index otherwise.
"""

from django.db import migrations

from skeleton.common.migration_operations import InstallSearchIndex


class Migration(migrations.Migration):
    dependencies = [
        ("med_records", "0030_lab_order_discarded"),
        ("sk_system", "0008_search_function"),
    ]

    operations = [
        InstallSearchIndex("med_records", "Icd10Code", fields=["code", "description"], label="description"),
    ]

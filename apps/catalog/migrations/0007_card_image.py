import re

from django.db import migrations, models


def mark_seeded(apps, schema_editor):
    """Seeded placeholder art counts as default artwork; vendor uploads don't."""
    Product = apps.get_model("catalog", "Product")
    for p in Product.objects.exclude(thumbnail=""):
        if re.search(r"-(thumb|card)(_\w+)?\.webp$", p.thumbnail.name):
            Product.objects.filter(pk=p.pk).update(cover_is_generated=True)


class Migration(migrations.Migration):

    dependencies = [
        ("catalog", "0006_alter_product_support_extension_months"),
    ]

    operations = [
        migrations.AddField(
            model_name="product",
            name="cover_is_generated",
            field=models.BooleanField(default=False, editable=False, help_text="Card image is Codexa default artwork (re-rendered when the title or category changes)"),
        ),
        migrations.AlterField(
            model_name="product",
            name="thumbnail",
            field=models.ImageField(blank=True, help_text="Shown on item cards. 3:2 ratio, at least 600×400 (1200×800 recommended). JPG, PNG or WebP up to 5 MB.",
                                    upload_to="products/thumbs/%Y/%m/", verbose_name="Card image"),
        ),
        migrations.RunPython(mark_seeded, migrations.RunPython.noop),
    ]

"""Systems / apps / plugins taxonomy, industries and the pages built on them."""
from decimal import Decimal
from unittest import mock

from django.core.management import call_command
from django.test import TestCase, override_settings

from apps.accounts.models import User
from apps.vendors.models import VendorProfile

from .models import Category, Industry, Product

PW = "Test-Password-123!"


@override_settings(ALLOWED_HOSTS=["testserver"], DEBUG=True, CELERY_TASK_ALWAYS_EAGER=True, OSV_API_URL="")
class SystemsTaxonomyTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("seed_demo", "--no-demo", verbosity=0)
        cls.vu = User.objects.create_user("sv", "sv@example.test", PW)
        cls.vendor = VendorProfile.objects.create(user=cls.vu, store_name="SysCo", legal_name="S", contact_email="sv@example.test", country="KE", status="approved")
        cls.edu = Industry.objects.get(slug="education")

    def setUp(self):
        p = mock.patch("apps.ai.client.is_available", return_value=False)
        p.start()
        self.addCleanup(p.stop)

    def make(self, title, sub, **kw):
        p = Product.objects.create(vendor=self.vendor, title=title, short_description="x", description="<p>x</p>",
                                   primary_category=Category.objects.get(name=sub), price=Decimal("50"), status="published", **kw)
        return p

    def test_seeded_categories_and_default_types(self):
        self.assertEqual(Category.objects.get(name="Business Systems").default_item_type, "system")
        self.assertTrue(Category.objects.filter(parent__name="Business Systems", name="School Management").exists())
        self.assertTrue(Category.objects.filter(parent__name="Plugins & Extensions", name="Laravel Packages").exists())
        self.assertEqual(Industry.objects.count(), 15)
        # item type is inherited from the category tree
        self.assertEqual(self.make("EduSys", "School Management").item_type, "system")
        self.assertEqual(self.make("WooSMS", "WooCommerce Extensions").item_type, "plugin")
        self.assertEqual(self.make("Booky", "Booking & Scheduling").item_type, "app")
        self.assertEqual(self.make("Theme X", "Plugins", item_type="").item_type, "plugin")  # WordPress › Plugins override

    def test_type_and_industry_pages(self):
        s = self.make("EduSys - School Management", "School Management", modules="Admissions - enrol\nFees - M-Pesa\nExams - reports", user_roles="Admin\nTeacher",
                      deployment="self_hosted", includes_admin_panel=True, installation_price=Decimal("40"), demo_logins="Admin - a@demo.test / demo")
        s.industries.add(self.edu)
        self.make("WooSMS", "WooCommerce Extensions", host_platform="WooCommerce")
        r = self.client.get("/systems/")
        self.assertContains(r, "EduSys")
        self.assertNotContains(r, "WooSMS")
        self.assertContains(self.client.get("/plugins/"), "WooSMS")
        self.assertContains(self.client.get("/systems/?installation=1"), "EduSys")
        self.assertNotContains(self.client.get("/systems/?mobile_app=1"), "EduSys")
        r = self.client.get("/industry/education/")
        self.assertContains(r, "Software for Education")
        self.assertContains(r, "EduSys")
        # explicit routes must not shadow other top-level pages
        for url in ["/membership/", "/blog/", "/health/", "/affiliates/"]:
            self.assertNotEqual(self.client.get(url).status_code, 404, url)
        self.assertEqual(self.client.get("/not-a-type/").status_code, 404)

    def test_system_detail_page_shows_overview(self):
        s = self.make("EduSys", "School Management", modules="Admissions - enrol, transfer\nFees - M-Pesa\nExams - report cards",
                      user_roles="Admin\nTeacher\nParent", deployment="both", includes_mobile_app=True, white_label=True,
                      installation_price=Decimal("40"), demo_logins="Admin - admin@demo.test / demo")
        r = self.client.get(s.get_absolute_url())
        for text in ["System overview", "Modules included", "Admissions", "report cards", "👤 Parent", "Live demo accounts", "admin@demo.test", "Setup by the author", "White-label"]:
            self.assertContains(r, text)
        api = self.client.get(f"/api/v1/products/{s.slug}/").json()
        self.assertEqual(api["item_type"], "system")
        self.assertEqual(api["modules"][1], {"name": "Fees", "detail": "M-Pesa"})

    def test_vendor_form_requires_system_details(self):
        self.client.force_login(self.vu)
        cat = Category.objects.get(name="School Management")
        data = {"title": "My School System", "short_description": "s", "description": "<p>d</p>", "primary_category": cat.pk, "price": "40",
                "support_months": 6, "kind": "download", "item_type": "", "modules": "Only one", "industries": [self.edu.pk]}
        r = self.client.post("/vendor/products/new/", data)
        self.assertContains(r, "at least 3 modules")
        self.assertContains(r, "install it or you host it")
        data.update(modules="A - a\nB - b\nC - c", deployment="self_hosted", includes_admin_panel="on")
        r = self.client.post("/vendor/products/new/", data)
        self.assertEqual(r.status_code, 302, r.content[:2000])
        p = Product.objects.get(title="My School System")
        self.assertEqual(p.item_type, "system")
        self.assertEqual(list(p.industries.all()), [self.edu])
        r = self.client.post("/vendor/products/new/", {**data, "title": "Plug", "primary_category": Category.objects.get(name="Laravel Packages").pk, "modules": ""})
        self.assertContains(r, "Which platform does the plugin extend")

    def _png(self, w, h):
        import io

        from django.core.files.uploadedfile import SimpleUploadedFile
        from PIL import Image

        buf = io.BytesIO()
        Image.new("RGB", (w, h), (200, 30, 30)).save(buf, "PNG")
        return SimpleUploadedFile("cover.png", buf.getvalue(), content_type="image/png")

    def test_card_image_upload_or_default_artwork(self):
        from PIL import Image

        self.client.force_login(self.vu)
        cat = Category.objects.get(name="Laravel")
        data = {"title": "Invoice Pro", "short_description": "s", "description": "<p>d</p>", "primary_category": cat.pk, "price": "30",
                "support_months": 6, "kind": "download", "item_type": "", "industries": []}
        # No image -> Codexa default artwork, generated from the title.
        self.assertEqual(self.client.post("/vendor/products/new/", data).status_code, 302)
        p = Product.objects.get(title="Invoice Pro")
        self.assertTrue(p.thumbnail and p.cover_is_generated)
        first = p.thumbnail.name
        # Renaming re-renders the default artwork.
        self.client.post(f"/vendor/products/{p.pk}/", {**data, "title": "Invoice Pro 2"})
        p.refresh_from_db()
        self.assertTrue(p.cover_is_generated)
        self.assertNotEqual(p.thumbnail.name, first)
        # Too small is rejected with guidance.
        r = self.client.post(f"/vendor/products/{p.pk}/", {**data, "title": "Invoice Pro 2", "thumbnail": self._png(300, 200)})
        self.assertContains(r, "Use at least 600×400")
        # A real upload replaces it, cropped to 3:2, and is never overwritten by renames.
        self.client.post(f"/vendor/products/{p.pk}/", {**data, "title": "Invoice Pro 2", "thumbnail": self._png(1600, 1600)})
        p.refresh_from_db()
        self.assertFalse(p.cover_is_generated)
        with p.thumbnail.open("rb") as fh:
            self.assertEqual(Image.open(fh).size, (1200, 800))
        uploaded = p.thumbnail.name
        self.client.post(f"/vendor/products/{p.pk}/", {**data, "title": "Invoice Pro 3"})
        p.refresh_from_db()
        self.assertEqual(p.thumbnail.name, uploaded)
        # Removing it brings the default artwork back.
        self.client.post(f"/vendor/products/{p.pk}/", {**data, "title": "Invoice Pro 3", "thumbnail-clear": "on"})
        p.refresh_from_db()
        self.assertTrue(p.thumbnail and p.cover_is_generated)

    def test_natural_language_search_understands_systems(self):
        from apps.ai.search import rule_based

        i = rule_based("I need a school management system with M-Pesa", [])
        self.assertEqual((i.item_type, i.industry), ("system", "education"))
        self.assertEqual(rule_based("woocommerce plugin for sms", []).item_type, "plugin")
        self.assertEqual(rule_based("hospital software for clinics", []).industry, "healthcare")
        s = self.make("EduSys", "School Management", modules="Fees - M-Pesa fee collection\nA\nB")
        s.industries.add(self.edu)
        self.make("ClinicSys", "Hospital & Clinic").industries.add(Industry.objects.get(slug="healthcare"))
        r = self.client.get("/search/ai/", {"q": "I need a school management system with M-Pesa"})
        self.assertContains(r, "EduSys")
        self.assertNotContains(r, "ClinicSys")
        self.assertContains(r, "Complete systems")

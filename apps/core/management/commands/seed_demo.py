"""Seed reference data + optional demo content.

    python manage.py seed_demo            # reference data + demo users/products/orders
    python manage.py seed_demo --no-demo  # reference data only (safe for production)

Demo accounts use the DEMO_PASSWORD environment variable (see .env.example). They are for
local development only - never run with demo content against a production database.
"""
import io
import os
import random
import re
import zipfile
from datetime import timedelta
from decimal import Decimal

from django.contrib.auth.models import Group
from django.core.files.base import ContentFile
from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone
from django.utils.text import slugify

CATEGORIES = [
    ("Business Systems", "cube", "Complete, ready-to-run business software with admin panels, user roles and full source code",
     ["School Management", "Hospital & Clinic", "Point of Sale (POS)", "ERP & Business Management", "HR & Payroll", "Accounting & Invoicing",
      "Property & Real Estate", "SACCO & Microfinance", "Hotel & Booking", "Inventory & Warehouse", "CRM & Sales", "LMS & e-Learning",
      "Church & NGO", "Logistics & Delivery", "Restaurant & Food Ordering", "Multi-vendor Marketplaces", "Pharmacy Management", "Gym & Fitness"], True),
    ("Web & SaaS Apps", "layout", "Web applications and SaaS products you can rebrand and launch",
     ["SaaS Products", "Booking & Scheduling", "Chat & Messaging", "Job Boards", "Classifieds & Directories", "Social & Community", "Desktop Apps"], True),
    ("Scripts & Applications", "code", "PHP, Laravel, Python, Django and Node.js applications", ["PHP Scripts", "Laravel", "Python & Django", "Node.js", "SaaS Starters"], True),
    ("WordPress", "wordpress", "Themes, plugins, extensions and templates", ["Themes", "Plugins", "WooCommerce", "Elementor Templates"], True),
    ("Website Templates", "layout", "HTML, CSS, JavaScript and Bootstrap templates", ["HTML5", "Bootstrap", "Tailwind CSS", "Admin Dashboards", "Landing Pages"], True),
    ("Mobile Apps", "mobile", "Android, iOS, Flutter and React Native apps", ["Android", "iOS", "Flutter", "React Native"], True),
    ("UI & UX", "figma", "Figma, Adobe XD, Sketch and UI kits", ["Figma", "Adobe XD", "Sketch", "UI Kits"], False),
    ("Graphics", "image", "Logos, illustrations, icons, vectors and mockups", ["Logos", "Illustrations", "Icons", "Mockups"], False),
    ("Audio", "audio", "Music, sound effects and audio tracks", ["Music", "Sound Effects", "Logos & Idents"], False),
    ("Video", "video", "Video templates, animations and motion graphics", ["After Effects", "Premiere Pro", "Motion Graphics"], False),
    ("3D Assets", "cube", "3D models, textures and animations", ["Models", "Textures", "Animations"], False),
    ("Plugins & Extensions", "plug", "Add features to WordPress, WooCommerce, Shopify, Laravel, Django, browsers and editors",
     ["WordPress Plugins", "WooCommerce Extensions", "Shopify Apps", "Laravel Packages", "Django Apps", "Payment Integrations", "SMS & Messaging",
      "CMS Plugins", "Browser Extensions", "VS Code Extensions", "Figma Plugins"], True),
    ("E-commerce", "cart", "Store templates, extensions and modules", ["Shopify", "Magento", "OpenCart", "PrestaShop"], False),
    ("Documentation", "book", "Technical guides, manuals and digital publications", ["eBooks", "Courses", "Technical Guides"], False),
    ("AI Products", "ai", "AI agents, prompts, models and automation tools", ["AI Agents", "Prompt Packs", "Fine-tuned Models", "Automations"], True),
    ("Developer APIs & SDKs", "code", "Hosted APIs, SDKs, libraries, integrations and developer tools", ["Hosted APIs", "SDKs & Libraries", "Integrations", "CLI & DevOps Tools"], True),
]

CODE_EXT = "zip,rar,7z,tar,gz,pdf,md,txt"
# default item type per top-level category (subcategory overrides below)
CATEGORY_TYPES = {
    "Business Systems": "system", "Web & SaaS Apps": "app", "Scripts & Applications": "app", "Mobile Apps": "app",
    "WordPress": "theme", "Website Templates": "theme", "UI & UX": "design", "Graphics": "asset", "Audio": "asset",
    "Video": "asset", "3D Assets": "asset", "Plugins & Extensions": "plugin", "E-commerce": "theme", "Documentation": "doc",
    "AI Products": "ai", "Developer APIs & SDKs": "api",
}
SUBCATEGORY_TYPES = {"Plugins": "plugin", "WooCommerce": "plugin", "Magento": "plugin", "OpenCart": "plugin", "PrestaShop": "plugin",
                     "SaaS Starters": "app", "Admin Dashboards": "theme"}
INDUSTRIES = [
    ("Education", "🎓", "Schools, colleges, tutoring and e-learning"), ("Healthcare", "🏥", "Hospitals, clinics, pharmacies and labs"),
    ("Retail & POS", "🛒", "Shops, supermarkets and point of sale"), ("Finance & SACCOs", "🏦", "SACCOs, microfinance, lending and accounting"),
    ("Hospitality", "🏨", "Hotels, lodges, short stays and events"), ("Real Estate", "🏠", "Rentals, property and facility management"),
    ("Logistics & Transport", "🚚", "Delivery, fleet, ride-hailing and courier"), ("Restaurants & Food", "🍽️", "Restaurants, cafés and food delivery"),
    ("Agriculture", "🌾", "Farms, co-operatives and agri-supply"), ("Church & NGO", "⛪", "Churches, charities and community groups"),
    ("Human Resources", "👥", "HR, payroll and attendance"), ("E-commerce", "🛍️", "Online stores and marketplaces"),
    ("Fitness & Wellness", "💪", "Gyms, spas and wellness"), ("Professional Services", "💼", "Agencies, consultants, law and accounting firms"),
    ("Government & Public Sector", "🏛️", "Counties, permits and citizen services"),
]
DEMO_SYSTEMS = [
    # title, subcategory, short, price, languages, frameworks, platforms, industries, extra
    ("EduPro - School Management System with M-Pesa Fees", "School Management",
     "Admissions, fees with M-Pesa, exams, report cards, timetables and parent portal - for primary, secondary and colleges.", 79,
     "PHP, JavaScript", "Laravel, Livewire, Tailwind CSS", "Web, Android", ["Education"],
     {"modules": "Admissions - enrolment, transfers, alumni\nFees & M-Pesa - invoices, STK Push, Paybill reconciliation, balances\nExams & report cards - CBC and 8-4-4 grading, PDF reports\nTimetable - automatic clash-free scheduling\nAttendance - daily register, SMS to parents\nLibrary - catalogue, issue and returns\nTransport - routes, buses and fees\nParent portal - results, fees, announcements",
      "user_roles": "Super admin\nPrincipal\nBursar\nTeacher\nParent\nStudent", "deployment": "both", "includes_admin_panel": True, "includes_mobile_app": True,
      "white_label": True, "multi_tenant": True, "demo_logins": "Admin - admin@edupro.test / demo1234\nTeacher - teacher@edupro.test / demo1234\nParent - parent@edupro.test / demo1234",
      "installation_price": 50, "customization_available": True, "demo_url": "https://example.com/"}),
    ("AfyaCare - Hospital & Clinic Management System", "Hospital & Clinic",
     "Patients, appointments, EMR, pharmacy, lab, billing and insurance claims (SHA/NHIF) for clinics and hospitals.", 149,
     "Python, JavaScript", "Django, PostgreSQL, HTMX", "Web", ["Healthcare"],
     {"modules": "Patient registration - records, visits, triage\nAppointments - doctor calendars, SMS reminders\nEMR - notes, diagnoses (ICD-10), prescriptions\nPharmacy - stock, dispensing, expiry alerts\nLaboratory - orders, results, reference ranges\nBilling - cash, M-Pesa, insurance claims\nReports - revenue, morbidity, stock",
      "user_roles": "Administrator\nDoctor\nNurse\nPharmacist\nLab technician\nCashier\nReceptionist", "deployment": "self_hosted", "includes_admin_panel": True,
      "demo_logins": "Admin - admin@afyacare.test / demo1234\nDoctor - doctor@afyacare.test / demo1234", "installation_price": 120, "customization_available": True, "demo_url": "https://example.com/"}),
    ("DukaPOS - Point of Sale & Inventory with Mobile App", "Point of Sale (POS)",
     "Fast POS for shops and supermarkets: barcode sales, M-Pesa & card, stock, suppliers, branches and a Flutter mobile app.", 59,
     "PHP, Dart", "Laravel, Flutter", "Web, Android, iOS", ["Retail & POS", "Restaurants & Food"],
     {"modules": "Sales - barcode, receipts, returns, discounts\nPayments - cash, M-Pesa STK, card, split payments\nInventory - stock levels, transfers, low-stock alerts\nPurchasing - suppliers, orders, GRNs\nMulti-branch - central dashboard\nReports - sales, profit, cashier shifts\nOffline mode - keeps selling without internet",
      "user_roles": "Owner\nManager\nCashier\nStock keeper", "deployment": "self_hosted", "includes_admin_panel": True, "includes_mobile_app": True, "white_label": True,
      "demo_logins": "Owner - owner@dukapos.test / demo1234\nCashier - cashier@dukapos.test / demo1234", "installation_price": 40, "demo_url": "https://example.com/"}),
    ("SaccoLink - SACCO & Microfinance Management System", "SACCO & Microfinance",
     "Members, savings, shares, loans, guarantors, dividends and M-Pesa repayments with SASRA-style reports.", 199,
     "PHP, JavaScript", "Laravel, Vue", "Web, Android", ["Finance & SACCOs"],
     {"modules": "Members - KYC, next of kin, member portal\nSavings & shares - deposits, withdrawals, statements\nLoans - products, appraisal, guarantors, schedules\nRepayments - M-Pesa Paybill auto-posting\nDividends - interest on deposits and shares\nAccounting - double-entry GL, trial balance\nReports - portfolio at risk, regulatory returns",
      "user_roles": "Administrator\nCredit officer\nAccountant\nTeller\nMember", "deployment": "both", "includes_admin_panel": True, "includes_mobile_app": True,
      "multi_tenant": True, "demo_logins": "Admin - admin@saccolink.test / demo1234\nMember - member@saccolink.test / demo1234", "installation_price": 150, "customization_available": True}),
    ("StayEasy - Hotel & Lodge Booking System", "Hotel & Booking",
     "Room bookings, front desk, housekeeping, restaurant billing and an online booking engine with M-Pesa deposits.", 69,
     "PHP", "Laravel, Alpine.js", "Web", ["Hospitality"],
     {"modules": "Booking engine - website widget, deposits\nFront desk - check-in/out, room moves\nHousekeeping - room status board\nPOS - restaurant and bar charges to room\nChannel sync - iCal for Booking.com/Airbnb\nReports - occupancy, ADR, revenue",
      "user_roles": "Manager\nReceptionist\nHousekeeping\nAccountant", "deployment": "self_hosted", "includes_admin_panel": True, "installation_price": 45,
      "demo_logins": "Admin - admin@stayeasy.test / demo1234"}),
    ("RentWise - Property & Rental Management System", "Property & Real Estate",
     "Landlords and agents: properties, units, tenants, rent invoicing, M-Pesa collection, water bills and maintenance.", 89,
     "Python, JavaScript", "Django, Alpine.js", "Web, Android", ["Real Estate"],
     {"modules": "Properties & units - vacancy tracking\nTenants - leases, deposits, documents\nBilling - monthly rent, water and service charges\nCollections - M-Pesa Paybill matching, SMS reminders\nMaintenance - tickets and vendors\nOwner statements - monthly PDF payouts",
      "user_roles": "Agency admin\nProperty manager\nLandlord\nTenant", "deployment": "both", "includes_admin_panel": True, "multi_tenant": True, "white_label": True, "installation_price": 60}),
    ("PayRoll KE - HR & Payroll with PAYE, SHIF, NSSF & Housing Levy", "HR & Payroll",
     "Kenyan payroll done right: statutory deductions, P9 forms, payslips by email/SMS, leave and attendance.", 99,
     "PHP", "Laravel", "Web", ["Human Resources", "Professional Services"],
     {"modules": "Employees - contracts, documents, bank details\nPayroll - PAYE, SHIF, NSSF, Housing Levy, reliefs\nPayslips - PDF by email and SMS\nStatutory returns - P9, P10, NSSF and SHIF files\nLeave - policies, approvals, balances\nAttendance - clock-in, biometric import",
      "user_roles": "HR admin\nPayroll officer\nManager\nEmployee", "deployment": "self_hosted", "includes_admin_panel": True, "installation_price": 80, "customization_available": True}),
    ("Kanisa - Church Management System", "Church & NGO",
     "Members, groups, giving via M-Pesa, events, SMS announcements and finance reports for churches and ministries.", 39,
     "PHP", "Laravel", "Web", ["Church & NGO"],
     {"modules": "Membership - families, cell groups, ministries\nGiving - tithes and offerings via M-Pesa, statements\nEvents - registration and attendance\nCommunication - bulk SMS and email\nFinance - budgets and expense tracking",
      "user_roles": "Administrator\nPastor\nTreasurer\nGroup leader\nMember", "deployment": "both", "includes_admin_panel": True, "installation_price": 30}),
]
DEMO_APPS = [
    ("BookIt - Appointment Booking SaaS", "Booking & Scheduling", "Multi-tenant booking SaaS for salons, clinics and consultants with deposits and reminders.", 49,
     "TypeScript", "Next.js, Prisma, Tailwind CSS", "Web", ["Professional Services", "Fitness & Wellness"],
     {"deployment": "both", "multi_tenant": True, "white_label": True, "includes_admin_panel": True, "user_roles": "Platform owner\nBusiness\nStaff\nCustomer",
      "modules": "Online booking page\nStaff calendars\nDeposits via Stripe and M-Pesa\nSMS and email reminders\nSubscription billing for businesses"}),
    ("Ajira - Job Board & Recruitment Platform", "Job Boards", "Job portal with employer packages, CV database, applicant tracking and M-Pesa payments.", 45,
     "PHP", "Laravel, Vue", "Web", ["Human Resources"],
     {"deployment": "self_hosted", "includes_admin_panel": True, "user_roles": "Admin\nEmployer\nJob seeker", "modules": "Job posting packages\nCV builder & database\nApplicant tracking\nJob alerts"}),
    ("Gumzo - Real-time Chat App (Web + Mobile)", "Chat & Messaging", "WhatsApp-style chat with groups, voice notes, file sharing and push notifications.", 39,
     "TypeScript, Dart", "Node.js, Socket.IO, Flutter", "Web, Android, iOS", [],
     {"includes_mobile_app": True, "includes_admin_panel": True, "deployment": "self_hosted", "modules": "1:1 and group chat\nVoice notes & media\nPush notifications\nAdmin moderation"}),
]
DEMO_PLUGINS = [
    ("SMS Notify for WooCommerce - Africa's Talking & Twilio", "WooCommerce Extensions", "Order, shipping and OTP SMS for WooCommerce stores in Africa.", 19, "PHP", "WordPress, WooCommerce", "Web", ["E-commerce"], {"host_platform": "WooCommerce"}),
    ("laravel-mpesa - Daraja Package for Laravel", "Laravel Packages", "STK Push, C2B, B2C and transaction status for Laravel with events and webhooks.", 15, "PHP", "Laravel", "Web", ["Finance & SACCOs"], {"host_platform": "Laravel"}),
    ("Elementor Pro Widgets Pack - 60 Widgets", "WordPress Plugins", "60 polished Elementor widgets: pricing tables, sliders, timelines and forms.", 24, "PHP, JavaScript", "WordPress, Elementor", "Web", [], {"host_platform": "WordPress"}),
    ("KES Currency Switcher for Shopify", "Shopify Apps", "Show prices in KES, UGX and TZS with live rates and M-Pesa-friendly checkout notes.", 9, "JavaScript", "Shopify", "Web", ["E-commerce"], {"host_platform": "Shopify"}),
    ("PriceWatch - Chrome Price Tracker Extension", "Browser Extensions", "Track prices across Jumia, Kilimall and Amazon and get alerts when they drop.", 12, "JavaScript", "Chrome Extensions API", "Chrome, Edge", ["E-commerce"], {"host_platform": "Chrome"}),
]
ATTRS = {
    "Scripts & Applications": [("Framework", "framework", "select", "Laravel\nDjango\nExpress\nCodeIgniter\nNext.js\nNone"), ("Database", "database", "select", "MySQL\nPostgreSQL\nSQLite\nMongoDB")],
    "WordPress": [("Gutenberg ready", "gutenberg", "bool", ""), ("WooCommerce compatible", "woocommerce", "bool", "")],
    "Mobile Apps": [("Admin panel included", "admin_panel", "bool", ""), ("Backend", "backend", "select", "Firebase\nLaravel\nNode.js\nSupabase")],
    "UI & UX": [("Auto layout", "auto_layout", "bool", ""), ("Screens", "screens", "number", "")],
    "Audio": [("Length (sec)", "length", "number", ""), ("BPM", "bpm", "number", "")],
}

DEMO_PRODUCTS = [
    ("LaunchKit - Laravel 11 SaaS Starter with Billing & Teams", "Laravel", "Multi-tenant SaaS boilerplate with Stripe & M-Pesa billing, teams, roles and an admin panel.", 59, "PHP", "Laravel, Livewire, Tailwind", "Web", True),
    ("Duka - Multi-vendor Django eCommerce Platform", "Python & Django", "Production-ready multi-vendor store with M-Pesa STK Push, vendor payouts and REST API.", 79, "Python", "Django, DRF, Celery", "Web", True),
    ("Pulse Admin - Tailwind CSS Dashboard Template", "Admin Dashboards", "120+ pages, dark mode, charts and auth screens. Hand-crafted with Tailwind CSS 3.", 24, "HTML, JavaScript", "Tailwind CSS, Alpine.js", "Web", False),
    ("Safari Ride - Flutter Taxi App with Driver & Admin", "Flutter", "Complete ride-hailing solution: rider app, driver app and Laravel admin with live tracking.", 149, "Dart, PHP", "Flutter, Laravel", "Android, iOS", True),
    ("Nova - Modern Business WordPress Theme", "Themes", "Fast, accessible block theme with 40+ patterns and one-click demo import.", 49, "PHP", "WordPress, Gutenberg", "Web", False),
    ("Kipepeo - Figma Fintech Mobile UI Kit", "Figma", "180 screens for wallets, M-Pesa style transfers, savings and lending apps.", 32, "", "Figma", "iOS, Android", False),
    ("PayLink - M-Pesa & Card Payments for WooCommerce", "Payment Integrations", "Accept M-Pesa STK Push, Paybill and cards in WooCommerce with automatic reconciliation.", 29, "PHP", "WordPress, WooCommerce", "Web", False),
    ("Agentic CRM - AI Sales Agent Automation Pack", "AI Agents", "Pre-built AI agents for lead qualification, follow-ups and CRM updates with Python SDK.", 69, "Python", "FastAPI, LangGraph", "Web", True),
    ("Lumen - Corporate Bootstrap 5 Landing Page", "Bootstrap", "Conversion-focused landing page with 12 sections and RTL support.", 16, "HTML, CSS, JavaScript", "Bootstrap 5", "Web", False),
    ("Afro Beats Vol. 1 - Royalty-free Music Pack", "Music", "15 upbeat Afrobeats tracks for ads, YouTube and podcasts. WAV + MP3.", 19, "", "", "", False),
    ("Hexa Icons - 2,400 Line Icons (SVG, Figma, Font)", "Icons", "Pixel-perfect icon system in 3 weights with Figma components and web font.", 15, "", "Figma, SVG", "", False),
    ("ShopFlow - React Native eCommerce App", "React Native", "Expo-based store app with Stripe, push notifications and a Node.js API.", 59, "TypeScript", "React Native, Expo, Node.js", "Android, iOS", False),
    ("Prompt Atlas - 1,000 Business Prompts for LLMs", "Prompt Packs", "Curated prompt library for marketing, sales, HR and engineering teams.", 0, "", "", "", False),
    ("DevOps Handbook for Django on Linux (eBook)", "Technical Guides", "From VPS to zero-downtime deploys: Nginx, Gunicorn, Celery, backups and monitoring.", 12, "", "Django", "", False),
]

PAGES = {
    "terms": ("Terms of Service", "legal", "<h2>1. About Codexa</h2><p>Codexa is a marketplace where independent authors sell digital products. Codexa acts as the authors' commercial agent for sales made through the platform.</p><h2>2. Accounts</h2><p>You must provide accurate information and keep your credentials secure. You may use one account to buy and sell.</p><h2>3. Purchases & licences</h2><p>When you buy an item you receive a licence to use it, not ownership. The licence type you choose at checkout defines what you may do.</p><h2>4. Prohibited conduct</h2><ul><li>Redistributing items or sharing download links</li><li>Uploading content you don't have rights to</li><li>Fraud, chargeback abuse or review manipulation</li></ul><h2>5. Governing law</h2><p>These terms are governed by the laws of Kenya.</p>"),
    "privacy": ("Privacy Policy", "legal", "<p>We process personal data in accordance with the Kenya Data Protection Act 2019 and, where applicable, the EU GDPR.</p><h2>What we collect</h2><ul><li>Account data (name, email, phone)</li><li>Transaction data (orders, licences, payouts)</li><li>Technical data (IP address, device, cookies with consent)</li></ul><h2>Your rights</h2><p>Access, correction, deletion, objection and portability - use the Privacy Center in your account.</p><h2>Retention</h2><p>Financial records are retained for 7 years as required by tax law.</p>"),
    "licences": ("Licences", "legal", "<h2>Regular licence</h2><p>Use the item in one end product which end users are <b>not charged</b> for.</p><h2>Extended licence</h2><p>Use the item in one end product which end users <b>can be charged</b> for, including SaaS.</p><h2>Verification</h2><p>Every purchase has a unique purchase code that authors can verify through the Codexa API.</p>"),
    "refund-policy": ("Refund Policy", "legal", "<p>Refunds are available within 14 days when an item is not as described, doesn't work as stated, has a security vulnerability that isn't fixed, or the author fails to provide promised support.</p><p>Request a refund from your order page; the author responds first and Codexa makes the final decision on escalation.</p>"),
    "vendor-guidelines": ("Vendor Guidelines", "vendor_guide", "<h2>Quality bar</h2><p>Items must be original, well-documented, secure and accurately previewed.</p><h2>Code standards</h2><ul><li>No obfuscated or encrypted source (except licence checks)</li><li>No nulled or pirated components</li><li>Follow the framework's security best practices</li></ul><h2>Reviews</h2><p>Typical review time is 2–5 business days. Soft rejections include actionable feedback.</p>"),
    "vendor-agreement": ("Vendor Agreement", "legal", "<p>By selling on Codexa you appoint Codexa as your non-exclusive (or exclusive, if chosen) agent to sell licences to your items. Commission rates, settlement periods and payout methods are shown in your dashboard.</p>"),
    "about": ("About Codexa", "standard", "<p>Codexa is a premium marketplace for source code and digital assets, built in Nairobi for creators everywhere.</p>"),
}


def screenshot_image(product, k):
    """Realistic app screen k (0..2) for a demo item's gallery."""
    from apps.core.demo_art import render_screenshot, screens_for

    screens = screens_for(product)
    return ContentFile(render_screenshot(product.title, product.pk, screens[k % len(screens)], getattr(product, "modules", "") or ""))


def gradient_image(title, seed, size=(1200, 800), label=""):
    """Premium dark-studio placeholder artwork (see apps.core.demo_art)."""
    from apps.core.demo_art import render

    return ContentFile(render(title, seed, size, label))

def demo_zip(title, version):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("README.md", f"# {title}\n\nVersion {version}\n\nSee documentation/index.html for installation steps.\n")
        z.writestr("documentation/index.html", f"<h1>{title}</h1><p>Installation guide.</p>")
        z.writestr("src/app.py", "def main():\n    print('Hello from Codexa demo item')\n")
        z.writestr("LICENSE.txt", "Licensed via Codexa. See your licence certificate.")
    return ContentFile(buf.getvalue())


class Command(BaseCommand):
    help = "Seed Codexa reference data and demo content"

    def add_arguments(self, parser):
        parser.add_argument("--no-demo", action="store_true", help="Only reference data")
        parser.add_argument("--refresh-art", action="store_true", help="Only re-render placeholder artwork for existing demo products")

    @transaction.atomic
    def handle(self, *args, **opts):
        if opts["refresh_art"]:
            return self.refresh_art()
        self.reference_data()
        if not opts["no_demo"]:
            from django.conf import settings
            from django.core.management.base import CommandError
            pw = os.environ.get("DEMO_PASSWORD", "")
            if not settings.DEBUG and (not pw or pw == "Codexa!Demo2026"):
                raise CommandError("DEBUG is off: set a private DEMO_PASSWORD in .env before seeding demo accounts, or use --no-demo.")
            self.demo_content()
            self.demo_extras()
        self.stdout.write(self.style.SUCCESS("Seed complete."))

    def refresh_art(self):
        """Re-render generated images (thumbnail, preview, gallery) of demo products. Uploaded vendor images are left alone."""
        from apps.catalog.models import Product

        n = 0
        for p in Product.objects.select_related("primary_category", "primary_category__parent").order_by("pk"):
            if not (p.thumbnail and re.search(r"-thumb(_\w+)?\.webp$", p.thumbnail.name)):
                continue  # not a seeded image
            cat = p.primary_category.parent or p.primary_category if p.primary_category_id else None
            label, seed = (cat.name if cat else ""), p.pk
            for field, size in (("thumbnail", (600, 400)), ("preview_image", (1200, 800))):
                f = getattr(p, field)
                if f:
                    old = f.name  # keep the old file until the new one (with a fresh URL) is saved, so caches never serve stale art
                    f.save(old.rsplit("/", 1)[-1], gradient_image(p.title, seed, size, label), save=False)
                    f.storage.delete(old)
            p.save(update_fields=["thumbnail", "preview_image"])
            for k, m in enumerate(p.media.exclude(image="").order_by("order")):
                if m.image.name.endswith(".webp"):
                    old = m.image.name
                    m.image.save(old.rsplit("/", 1)[-1], screenshot_image(p, k), save=True)
                    m.image.storage.delete(old)
            n += 1
        self.stdout.write(self.style.SUCCESS(f"Re-rendered artwork for {n} products."))

    # ------------------------------------------------------------------
    def reference_data(self):
        from apps.catalog.models import Category, CategoryAttribute
        from apps.cms.models import FAQ, HomeSection, MenuItem, Page
        from apps.core.models import Currency, MarketplaceSettings, TaxRule
        from apps.finance.models import CommissionRule
        from apps.licensing.models import LicenceType
        from apps.marketing.models import SubscriptionPlan
        from apps.payments.models import PaymentGatewayConfig
        from apps.support.models import KnowledgeBaseArticle

        MarketplaceSettings.get()
        for code, name, sym, rate, dp, default in [
            ("USD", "US Dollar", "$", "1", 2, True), ("KES", "Kenyan Shilling", "KSh", "129.50", 0, False),
            ("EUR", "Euro", "€", "0.92", 2, False), ("GBP", "British Pound", "£", "0.78", 2, False),
            ("UGX", "Ugandan Shilling", "USh", "3700", 0, False), ("TZS", "Tanzanian Shilling", "TSh", "2650", 0, False),
            ("NGN", "Nigerian Naira", "₦", "1550", 0, False), ("ZAR", "South African Rand", "R", "18.20", 2, False),
        ]:
            Currency.objects.update_or_create(code=code, defaults={"name": name, "symbol": sym, "rate_to_base": Decimal(rate), "decimal_places": dp, "is_default": default})
        for country, name, rate in [("KE", "VAT", "16"), ("GB", "VAT", "20"), ("DE", "MwSt", "19"), ("FR", "TVA", "20"), ("ZA", "VAT", "15"), ("NG", "VAT", "7.5"), ("UG", "VAT", "18"), ("TZ", "VAT", "18"), ("IN", "GST", "18")]:
            TaxRule.objects.update_or_create(country=country, region="", defaults={"name": name, "rate": Decimal(rate)})

        LicenceType.objects.update_or_create(slug="regular", defaults={
            "name": "Regular", "summary": "Use in one end product that end users are not charged for.", "order": 1, "is_default": True,
            "price_multiplier": Decimal("1"), "max_activations": 1, "end_products": 1, "allows_paid_end_product": False,
            "permitted_usage": "Use in a single end product (personal or for one client)\nModify and combine with other works\nFree end product only",
            "prohibited_usage": "Selling the end product to end users\nRedistributing the source as-is\nUse in templates or stock items for sale"})
        LicenceType.objects.update_or_create(slug="extended", defaults={
            "name": "Extended", "summary": "Use in one end product that end users can be charged for (incl. SaaS).", "order": 2,
            "price_multiplier": Decimal("5"), "max_activations": 1, "end_products": 1, "allows_paid_end_product": True,
            "permitted_usage": "Use in a single end product that is sold or offered as paid SaaS\nModify and combine with other works",
            "prohibited_usage": "Redistributing the source as-is\nUse in templates or stock items for sale"})
        LicenceType.objects.update_or_create(slug="developer", defaults={
            "name": "Developer (5 sites)", "summary": "Up to 5 client projects or domains, free end products.", "order": 3, "is_active": True,
            "price_multiplier": Decimal("3"), "max_activations": 5, "end_products": 5,
            "permitted_usage": "Use in up to five end products / domains\nFree end products only"})

        for code, name, desc, cur, fee, order in [
            ("mpesa", "M-Pesa", "STK push, Paybill or Till - instant in Kenya", "KES", "1.5", 1),
            ("stripe", "Card (Visa / Mastercard)", "Secure checkout powered by Stripe", "USD,EUR,GBP,KES", "2.9", 2),
            ("paypal", "PayPal", "Pay with your PayPal balance or card", "USD,EUR,GBP", "3.4", 3),
            ("bank", "Bank transfer", "For larger orders - confirmed in 1–2 business days", "USD,KES", "0", 4),
            ("sandbox", "Test payment (dev only)", "Completes instantly - hidden when DEBUG is off", "USD,KES", "0", 9),
        ]:
            PaymentGatewayConfig.objects.update_or_create(code=code, defaults={"name": name, "description": desc, "supported_currencies": cur, "fee_percent": Decimal(fee), "order": order})

        # Uniform revenue share: vendor 60% / platform 40% on every sale (admins can still add vendor/category overrides).
        CommissionRule.objects.update_or_create(scope="global", vendor=None, category=None, defaults={"name": "Standard revenue share (60:40)", "rate": Decimal("40"), "is_active": True})
        CommissionRule.objects.filter(scope__in=["exclusive", "non_exclusive"]).update(is_active=False)
        from apps.finance.models import PayoutMethod

        PayoutMethod.seed_defaults()

        for g in ["Reviewers", "Moderators", "Finance", "Support", "Content"]:
            Group.objects.get_or_create(name=g)
        reviewers = Group.objects.get(name="Reviewers")

        for i, (name, icon, desc, subs, featured) in enumerate(CATEGORIES):
            parent, _ = Category.objects.update_or_create(
                name=name, parent=None,
                defaults={"icon": icon, "description": desc, "order": i, "is_featured": featured, "review_team": reviewers,
                          "requires_live_demo": name in ("Website Templates", "WordPress"), "requires_documentation": name in ("Scripts & Applications", "Mobile Apps", "Plugins & Extensions"),
                          "allowed_extensions": CODE_EXT if name in ("Scripts & Applications", "Mobile Apps", "Plugins & Extensions", "E-commerce", "AI Products") else "",
                          "submission_guidelines": f"Follow the {name} quality checklist in the vendor guidelines."},
            )
            if parent.default_item_type != CATEGORY_TYPES.get(name, ""):
                parent.default_item_type = CATEGORY_TYPES.get(name, "")
                parent.save(update_fields=["default_item_type"])
            for j, s in enumerate(subs):
                Category.objects.update_or_create(name=s, parent=parent, defaults={"order": j, "icon": icon, "description": f"{s} in {name}",
                                                                                  "default_item_type": SUBCATEGORY_TYPES.get(s, "")})
            for aname, key, ftype, options in ATTRS.get(name, []):
                CategoryAttribute.objects.update_or_create(category=parent, key=key, defaults={"name": aname, "field_type": ftype, "options": options})

        from apps.catalog.models import Industry

        for i, (name, icon, desc) in enumerate(INDUSTRIES):
            Industry.objects.update_or_create(slug=slugify(name), defaults={"name": name, "icon": icon, "description": desc, "order": i})

        for slug, (title, kind, body) in PAGES.items():
            Page.objects.update_or_create(slug=slug, language="en", defaults={"title": title, "kind": kind, "body": body, "status": "published", "version": "2026-01" if kind == "legal" else ""})
        for i, (label, url) in enumerate([("Terms of service", "/p/terms/"), ("Privacy policy", "/p/privacy/"), ("Licences", "/p/licences/"), ("Refund policy", "/p/refund-policy/"), ("About", "/p/about/")]):
            MenuItem.objects.update_or_create(menu="footer", label=label, defaults={"url": url, "order": i})
        for i, (q, a, s) in enumerate([
            ("Can I pay with M-Pesa?", "Yes. Choose M-Pesa at checkout and approve the STK push on your phone, or pay via Paybill/Till using your payment reference.", "Payments"),
            ("What's the difference between Regular and Extended licences?", "Regular covers one free end product. Extended covers one end product that end users pay for, including SaaS.", "Licensing"),
            ("How do I get updates?", "All future updates are included. We notify you when a new version is available - download it from your dashboard.", "Downloads"),
            ("Can I get a refund?", "Within 14 days if the item is broken, not as described, or the author doesn't provide promised support.", "Payments"),
            ("How much do vendors earn?", "Every sale is shared 60:40 - the author keeps 60% of the item price (before tax) and Codexa keeps 40% to cover payments, hosting, review, support and marketing.", "Selling"),
            ("How do I get paid?", "Choose any payout method Codexa has enabled - M-Pesa, bank transfer, PayPal and more - set your payout currency and whether to withdraw manually or automatically every week or month.", "Selling"),
        ]):
            FAQ.objects.update_or_create(question=q, defaults={"answer": a, "section": s, "order": i})
        for slug, title, section, body in [
            ("activate-licence", "How to activate your licence", "Licensing", "Find your purchase code under Downloads. Enter it in the item's settings screen. Each Regular licence allows one domain; deactivate an old domain from the licence page to move it."),
            ("mpesa-payments", "Paying with M-Pesa", "Payments", "Select M-Pesa, enter your Safaricom number and approve the prompt. If you don't receive a prompt, choose Paybill and use your payment reference as the account number."),
            ("vendor-payouts", "How vendor payouts work", "Selling", "Earnings become available after the settlement period. Request a withdrawal to M-Pesa, bank or PayPal once you reach the minimum."),
            ("submit-item", "Submitting your first item", "Selling", "Create the listing, upload a ZIP of your item with documentation, add screenshots and a live demo, then submit for review."),
        ]:
            KnowledgeBaseArticle.objects.update_or_create(slug=slug, defaults={"title": title, "section": section, "body": body})

        if not HomeSection.objects.exists():
            for i, (title, kind, sub) in enumerate([("Featured this week", "featured", "Hand-picked by our review team"), ("Trending now", "trending", "What developers are buying this week"), ("Editor's picks", "editors", ""), ("Fresh releases", "newest", "New items from our authors"), ("Free downloads", "free", "Quality items at no cost")]):
                HomeSection.objects.create(title=title, kind=kind, subtitle=sub, order=i, limit=8)
        for slug, name, price, interval, free, feats in [
            ("starter", "Starter", 0, "month", True, "Free monthly items\nWishlist & collections\nCommunity support"),
            ("pro", "Pro", 16.5, "month", False, "Unlimited downloads of eligible items\nCommercial licence for each project\n10% off marketplace purchases\nCancel any time"),
            ("team", "Team", 165, "year", False, "Everything in Pro for 5 seats\nShared licence management\nPriority support\nInvoice billing"),
        ]:
            SubscriptionPlan.objects.update_or_create(slug=slug, defaults={"name": name, "price": Decimal(str(price)), "interval": interval, "is_free": free, "features": feats, "description": {"starter": "Get a taste of Codexa", "pro": "For freelancers & makers", "team": "For agencies & studios"}[slug], "member_discount_percent": Decimal("10") if slug != "starter" else 0})
        self.stdout.write("Reference data ready.")

    # ------------------------------------------------------------------
    def demo_extras(self):
        """Idempotent demo data for bundles, compatibility, hosted APIs, sandboxes and reputation."""
        from apps.catalog.models import Bundle, Category, Product, ProductCompatibility
        from apps.licensing.models import LicenceType, ProductLicenceOption
        from apps.sandboxes.models import SandboxConfig
        from apps.vendors.models import VendorProfile
        from apps.vendors.reputation import refresh_all

        v1 = VendorProfile.objects.filter(slug="otieno-labs").first()
        v2 = VendorProfile.objects.filter(slug="pixel-savanna-studio").first()
        if not v1:
            return
        compat = {
            "launchkit-laravel-11-saas-starter-with-billing-teams": [("php", "^8.2", ""), ("laravel", "^11.0", "11.9"), ("mysql", ">=8.0", "")],
            "duka-multi-vendor-django-ecommerce-platform": [("python", ">=3.11", "3.13"), ("django", ">=5.0,<6.1", "6.0"), ("postgresql", ">=14", "")],
            "nova-modern-business-wordpress-theme": [("wordpress", ">=6.3", "6.6"), ("php", ">=7.4", "")],
            "paylink-m-pesa-card-payments-for-woocommerce": [("wordpress", ">=6.0", "6.6"), ("woocommerce", ">=8.0", "9.1"), ("php", ">=8.0", "")],
            "safari-ride-flutter-taxi-app-with-driver-admin": [("flutter", ">=3.19", "3.24"), ("dart", ">=3.3", ""), ("laravel", "^10.0 || ^11.0", "")],
            "shopflow-react-native-ecommerce-app": [("react-native", ">=0.73", "0.75"), ("node", ">=18", "")],
        }
        for slug, rows in compat.items():
            p = Product.objects.filter(slug=slug).first()
            for tech, c, tested in rows if p else []:
                ProductCompatibility.objects.get_or_create(product=p, technology=tech, defaults={"constraint": c, "tested_up_to": tested, "source": "vendor"})

        cat = Category.objects.filter(name="Hosted APIs").first()
        api, created = Product.objects.get_or_create(slug="mpesa-gateway-api-stk-push-b2c-as-a-service", defaults={
            "vendor": v1, "kind": "api", "title": "M-Pesa Gateway API - STK Push & B2C as a Service",
            "short_description": "Hosted REST API for M-Pesa STK Push, C2B and B2C payouts. No Daraja integration work - one key, clean webhooks.",
            "description": "<h2>Why</h2><p>Skip months of Daraja integration. Call one REST endpoint to charge customers via STK Push and pay out with B2C.</p><h2>Endpoints</h2><ul><li><code>POST /v1/stk-push</code></li><li><code>POST /v1/b2c</code></li><li><code>GET /v1/transactions/{id}</code></li></ul>",
            "primary_category": cat, "price": Decimal("19"), "status": "published", "published_at": timezone.now(), "last_updated_at": timezone.now(),
            "api_base_url": "https://api.example.com/mpesa/v1", "openapi_url": "https://api.example.com/mpesa/openapi.json",
            "features": "STK Push, C2B and B2C\nSigned webhooks\nSandbox & live keys\n99.9% uptime SLA\nKES & USD reporting",
            "frameworks": "REST, OpenAPI", "keywords": "mpesa, m-pesa, payments, daraja, api", "support_months": 12,
        })
        if created:
            api.preview_image.save(f"{api.slug}.webp", gradient_image(api.title, 7), save=False)
            api.thumbnail.save(f"{api.slug}-thumb.webp", gradient_image(api.title, 7, (600, 400)), save=False)
            api.save()
            for lt, price, quota, rate in [(LicenceType.objects.get(slug="regular"), Decimal("19"), 10_000, 60), (LicenceType.objects.get(slug="extended"), Decimal("99"), 250_000, 600)]:
                ProductLicenceOption.objects.update_or_create(product=api, licence_type=lt, defaults={"price": price, "monthly_quota": quota, "rate_limit_per_minute": rate})

        if v1 and not Bundle.objects.filter(vendor=v1).exists():
            items = Product.objects.filter(slug__in=["launchkit-laravel-11-saas-starter-with-billing-teams", "safari-ride-flutter-taxi-app-with-driver-admin", "agentic-crm-ai-sales-agent-automation-pack"])
            if items.count() >= 2:
                b = Bundle.objects.create(vendor=v1, title="Startup Launch Pack - SaaS, Mobile & AI", discount_percent=Decimal("30"),
                                          description="<p>Everything to launch in East Africa: a Laravel SaaS starter, a Flutter ride-hailing app and an AI sales agent pack.</p>")
                b.products.set(items)
        if v2 and not v2.hero_heading:
            v2.brand_color, v2.accent_color, v2.layout = "#DB2777", "#F59E0B", "showcase"
            v2.hero_heading, v2.hero_subheading = "Interfaces people love", "UI kits, icons and themes crafted in Lagos."
            v2.announcement = "New: Kipepeo Fintech UI Kit - 180 screens"
            v2.translations = {"sw": {"tagline": "Mifumo ya muundo, UI kits na themu"}, "fr": {"tagline": "Systèmes de design, kits UI et thèmes"}}
            v2.save()
            v2.featured_products.set(Product.objects.filter(vendor=v2, status="published")[:3])
        demo = Product.objects.filter(slug="pulse-admin-tailwind-css-dashboard-template").first()
        if demo:
            SandboxConfig.objects.get_or_create(product=demo, defaults={"provider": "shared", "is_enabled": True, "shared_url": "https://example.com/",
                                                                         "shared_username": "demo", "shared_password": "demo-password", "ttl_minutes": 30,
                                                                         "instructions": "Log in, switch to dark mode, and open the Analytics and Kanban pages."})
        self.demo_systems()
        refresh_all()
        self.stdout.write("Demo extras ready (bundle, compatibility, hosted API, sandbox, systems, reputations).")

    def _make_product(self, vendor, title, sub, short, price, langs, fws, plats, industries, extra, seed):
        """Create a published demo item with gallery, two versions and a ZIP; idempotent by slug."""
        from apps.catalog.models import Category, Industry, Product, ProductFile, ProductMedia, ProductVersion, Tag
        from apps.core.utils import sha256_file
        from apps.licensing.models import LicenceType, ProductLicenceOption

        slug = slugify(title)[:164]
        if Product.objects.filter(slug=slug).exists():
            return Product.objects.get(slug=slug), False
        cat = Category.objects.get(name=sub)
        now = timezone.now()
        extra = dict(extra)
        inst = extra.pop("installation_price", None)
        p = Product(
            vendor=vendor, slug=slug, title=title, short_description=short, primary_category=cat, price=Decimal(price),
            description=(f"<h2>Overview</h2><p>{short}</p><h2>Why teams choose it</h2><ul><li>Production-ready with clean, documented source code</li>"
                         "<li>Built for African businesses: M-Pesa, SMS and KES out of the box</li><li>Free lifetime updates and 6 months of support</li></ul>"),
            features="Responsive dashboard\nRole-based access control\nM-Pesa, card and cash payments\nSMS & email notifications\nPDF reports & exports\nMulti-language (English, Kiswahili)",
            requirements="PHP 8.2+ or Python 3.11+ (see compatibility)\nMySQL 8 / PostgreSQL 14\nLinux VPS or shared hosting with SSH",
            languages=langs, frameworks=fws, platforms=plats, compatible_with="Chrome, Firefox, Safari, Edge",
            installation_instructions="1. Upload and unzip\n2. Configure .env\n3. Run migrations and seeders\n4. Log in with the admin account",
            documentation_url="https://example.com/docs", support_months=6, keywords=f"{sub.lower()}, {short.split(':')[0][:40].lower()}",
            installation_price=Decimal(inst) if inst else None, status="published", published_at=now - timedelta(days=30 - seed), last_updated_at=now - timedelta(days=seed % 9),
            **extra,
        )
        p.save()
        p.preview_image.save(f"{slug}.webp", gradient_image(title, seed), save=False)
        p.thumbnail.save(f"{slug}-thumb.webp", gradient_image(title, seed, (600, 400)), save=False)
        p.save()
        for k in range(3):
            ProductMedia.objects.create(product=p, image=ContentFile(screenshot_image(p, k).read(), name=f"{slug}-{k}.webp"), order=k)
        p.industries.set(Industry.objects.filter(name__in=industries))
        for t in [w for w in fws.split(", ") if w][:4] + [sub]:
            p.tags.add(Tag.objects.filter(name__iexact=t).first() or Tag.objects.create(name=t))
        for lt in LicenceType.objects.filter(slug__in=["regular", "extended"]):
            ProductLicenceOption.objects.get_or_create(product=p, licence_type=lt)
        v = ProductVersion.objects.create(product=p, version="1.0.0", release_type="initial", release_notes="Initial release", status="approved", released_at=now - timedelta(days=30))
        z = demo_zip(title, "1.0.0")
        pf = ProductFile(version=v, kind="main", original_name=f"{slug}-1.0.0.zip", size=z.size, scan_status="clean")
        pf.sha256 = sha256_file(z)
        pf.file.save(pf.original_name, z, save=False)
        pf.save()
        v.make_current()
        return p, True

    def demo_systems(self):
        """Business systems, apps and plugins from a dedicated systems vendor plus the existing demo vendors."""
        from apps.accounts.models import User
        from apps.catalog.models import Industry, Product
        from apps.orders.models import Order, OrderItem
        from apps.orders.services import fulfil_order
        from apps.finance.services import resolve_commission_rate
        from apps.licensing.models import LicenceType
        from apps.payments.models import Payment
        from apps.reviews.models import Review
        from apps.vendors.models import VendorProfile

        pw = os.environ.get("DEMO_PASSWORD", "Codexa!Demo2026")
        u, created = User.objects.get_or_create(email="systems@codexa.test", defaults={"username": "systems", "display_name": "Savannah Systems", "country": "KE"})
        if created:
            u.set_password(pw)
            u.save()
            from allauth.account.models import EmailAddress

            EmailAddress.objects.get_or_create(user=u, email=u.email, defaults={"verified": True, "primary": True})
        now = timezone.now()
        vs, _ = VendorProfile.objects.get_or_create(user=u, defaults={
            "store_name": "Savannah Systems", "vendor_type": "company", "legal_name": "Savannah Systems Ltd", "registration_number": "PVT-2019-0042",
            "tagline": "Business systems built for Africa - schools, hospitals, SACCOs and retail", "contact_email": u.email, "country": "KE", "city": "Nairobi",
            "description": "We build and support management systems used by 600+ organisations across East Africa. Every system ships with full source code, installation help and M-Pesa integration.",
            "status": "approved", "is_verified": True, "is_exclusive": True, "is_featured": True, "approved_at": now, "agreement_accepted_at": now,
            "brand_color": "#0F766E", "accent_color": "#F59E0B", "hero_heading": "Software that runs your organisation",
            "hero_subheading": "Install it yourself or let us set it up in 48 hours.", "layout": "showcase", "payout_method": "mpesa", "mpesa_phone": "+254700000003"})
        v1 = VendorProfile.objects.get(slug="otieno-labs")
        made = []
        for i, row in enumerate(DEMO_SYSTEMS):
            p, new = self._make_product(vs, *row, seed=20 + i)
            made.append(p) if new else None
        for i, row in enumerate(DEMO_APPS):
            p, new = self._make_product(v1, *row, seed=40 + i)
            made.append(p) if new else None
        for i, row in enumerate(DEMO_PLUGINS):
            p, new = self._make_product(v1 if i % 2 else vs, *row, seed=50 + i)
            made.append(p) if new else None
        # Backfill item types on older items and tag a few with industries
        for p in Product.objects.filter(item_type=""):
            p.save()
        for slug, inds in {"duka-multi-vendor-django-ecommerce-platform": ["E-commerce", "Retail & POS"], "safari-ride-flutter-taxi-app-with-driver-admin": ["Logistics & Transport"],
                           "agentic-crm-ai-sales-agent-automation-pack": ["Professional Services"], "paylink-m-pesa-card-payments-for-woocommerce": ["E-commerce"]}.items():
            p = Product.objects.filter(slug=slug).first()
            if p:
                p.industries.add(*Industry.objects.filter(name__in=inds))
        if not made:
            return
        rnd = random.Random(11)
        buyers = list(User.objects.filter(email__startswith="customer")) or list(User.objects.filter(email="buyer@codexa.test"))
        regular = LicenceType.objects.get(slug="regular")
        for n in range(20):
            p, buyer = rnd.choice(made), rnd.choice(buyers)
            price = p.price_for(regular)
            rate = resolve_commission_rate(p)
            commission = (price * rate / 100).quantize(Decimal("0.01"))
            o = Order.objects.create(user=buyer, email=buyer.email, country=buyer.country, subtotal=price, total=price, total_charged=price, terms_accepted_at=now)
            item = OrderItem.objects.create(order=o, product=p, vendor=p.vendor, licence_type=regular, product_title=p.title, unit_price=price, net_amount=price,
                                            commission_rate=rate, commission_amount=commission, vendor_earning=price - commission)
            pay = Payment.objects.create(order=o, user=buyer, gateway="mpesa", amount=price, currency="USD", amount_base=price, status="succeeded", provider_receipt=f"SYS{n:04d}", verified_at=now)
            fulfil_order(o.pk, pay)
            if rnd.random() < 0.6 and not Review.objects.filter(product=p, user=buyer).exists():
                Review.objects.create(product=p, user=buyer, order_item=item, rating=rnd.choice([5, 5, 4, 5, 4]),
                                      title=rnd.choice(["Runs our whole school", "Installed in a day", "M-Pesa works perfectly", "Great value", "Support was quick"]),
                                      body=rnd.choice(["We replaced three spreadsheets with this. The M-Pesa reconciliation alone saves hours every week.",
                                                       "The author installed it for us and trained our staff. Very professional.",
                                                       "Clean code, easy to customise our reports. Recommended.",
                                                       "Solid system with all the modules we needed out of the box."]))
                Review.refresh_product_rating(p)
        self.stdout.write(f"Created {len(made)} demo systems, apps and plugins.")

    def demo_content(self):
        from apps.accounts.models import User
        from apps.catalog.models import Category, Product, ProductFile, ProductMedia, ProductVersion, Tag
        from apps.licensing.models import LicenceType, ProductLicenceOption
        from apps.orders.models import Order, OrderItem
        from apps.orders.services import fulfil_order
        from apps.finance.services import resolve_commission_rate
        from apps.payments.models import Payment
        from apps.reviews.models import Review
        from apps.vendors.models import VendorProfile
        from apps.core.utils import sha256_file

        if Product.objects.exists():
            self.stdout.write("Demo products already exist - skipping demo content.")
            return
        pw = os.environ.get("DEMO_PASSWORD", "Codexa!Demo2026")

        def mkuser(email, name, **extra):
            u, created = User.objects.get_or_create(email=email, defaults={"username": email.split("@")[0], "display_name": name, **extra})
            if created:
                u.set_password(pw)
                u.save()
            from allauth.account.models import EmailAddress

            EmailAddress.objects.get_or_create(user=u, email=email, defaults={"verified": True, "primary": True})
            return u

        admin = mkuser("admin@codexa.test", "Codexa Admin", is_staff=True, is_superuser=True, country="KE")
        admin.groups.add(*Group.objects.all())
        buyer = mkuser("buyer@codexa.test", "Amina Buyer", country="KE", phone="+254700000001", phone_verified=True)
        v1u = mkuser("vendor@codexa.test", "Brian Otieno", country="KE")
        v2u = mkuser("studio@codexa.test", "Pixel Savanna", country="NG")

        now = timezone.now()
        v1 = VendorProfile.objects.create(user=v1u, store_name="Otieno Labs", legal_name="Brian Otieno", tagline="Laravel, Django & Flutter products for African startups", description="We build production-grade starters and apps with first-class M-Pesa support.", contact_email=v1u.email, country="KE", city="Nairobi", status="approved", is_verified=True, is_exclusive=True, is_featured=True, approved_at=now, agreement_accepted_at=now, payout_method="mpesa", mpesa_phone="+254700000002")
        v2 = VendorProfile.objects.create(user=v2u, vendor_type="company", store_name="Pixel Savanna Studio", legal_name="Pixel Savanna Ltd", registration_number="RC-123456", tagline="Design systems, UI kits and themes", description="A design studio from Lagos crafting interfaces people love.", contact_email=v2u.email, country="NG", city="Lagos", status="approved", is_verified=True, is_featured=True, approved_at=now, agreement_accepted_at=now, payout_method="bank", payout_details={"bank_name": "Demo Bank", "account_number": "****1234"})
        VendorProfile.objects.create(user=mkuser("applicant@codexa.test", "New Applicant", country="UG"), store_name="Kampala Code Co", legal_name="Kampala Code Co", contact_email="applicant@codexa.test", country="UG", status="pending", agreement_accepted_at=now, description="Mobile apps for East Africa.")

        regular = LicenceType.objects.get(slug="regular")
        extended = LicenceType.objects.get(slug="extended")
        products = []
        for i, (title, cat_name, short, price, langs, fw, plats, featured) in enumerate(DEMO_PRODUCTS):
            cat = Category.objects.get(name=cat_name)
            vendor = v1 if cat.parent and cat.parent.name in ("Scripts & Applications", "Mobile Apps", "AI Products", "Plugins & Extensions", "Documentation") else v2
            p = Product(
                vendor=vendor, title=title, short_description=short, primary_category=cat, price=Decimal(price), is_free=price == 0,
                description=f"<h2>Overview</h2><p>{short}</p><h2>What's inside</h2><ul><li>Clean, documented source code</li><li>Step-by-step installation guide</li><li>Free lifetime updates</li></ul><h2>Highlights</h2><p>Built by {vendor.store_name} with performance, security and accessibility in mind.</p><pre><code>git clone your-download.zip\ncomposer install  # or pip install -r requirements.txt</code></pre>",
                features="Responsive & accessible\nDark mode\nWell-documented code\nM-Pesa & Stripe ready\nRegular updates\nDedicated support", requirements="Modern browser\nPHP 8.2+ or Python 3.11+ where applicable",
                languages=langs, frameworks=fw, platforms=plats, compatible_with="Chrome, Firefox, Safari, Edge", installation_instructions="1. Unzip the package\n2. Follow documentation/index.html\n3. Configure your .env\n4. Run migrations and start the app",
                documentation_url="https://example.com/docs", demo_url="https://example.com/" if cat.parent and cat.parent.name in ("Website Templates", "WordPress") else "",
                support_months=6 if price else 0, is_featured=featured, is_editors_pick=i in (1, 5, 7), keywords=cat_name,
                sale_price=Decimal(price) * Decimal("0.7") if i in (2, 4) else None, is_subscription_eligible=i % 2 == 0,
            )
            p.save()
            p.preview_image.save(f"{p.slug}.webp", gradient_image(title, i), save=False)
            p.thumbnail.save(f"{p.slug}-thumb.webp", gradient_image(title, i, (600, 400)), save=False)
            p.save()
            for k in range(3):
                ProductMedia.objects.create(product=p, image=ContentFile(screenshot_image(p, k).read(), name=f"{p.slug}-{k}.webp"), order=k)
            for t in [w for w in (fw or cat_name).split(", ") if w][:4]:
                tag = Tag.objects.filter(name__iexact=t).first() or Tag.objects.create(name=t)
                p.tags.add(tag)
            if not p.is_free:
                ProductLicenceOption.objects.create(product=p, licence_type=regular)
                ProductLicenceOption.objects.create(product=p, licence_type=extended)
            for vnum, rtype, notes in [("1.0.0", "initial", "Initial release"), ("1.1.0", "minor", "Added dark mode\nImproved performance\nFixed minor bugs")]:
                v = ProductVersion.objects.create(product=p, version=vnum, release_type=rtype, release_notes=notes, status="approved", released_at=now - timedelta(days=60 if vnum == "1.0.0" else 10))
                z = demo_zip(title, vnum)
                pf = ProductFile(version=v, kind="main", original_name=f"{p.slug}-{vnum}.zip", size=z.size, scan_status="clean")
                pf.sha256 = sha256_file(z)
                pf.file.save(pf.original_name, z, save=False)
                pf.save()
                v.make_current()
            p.status = "published"
            p.published_at = now - timedelta(days=70 - i * 3)
            p.last_updated_at = now - timedelta(days=i)
            p.save()
            products.append(p)

        # A pending submission for the review queue
        pending = Product.objects.create(vendor=v1, title="TaskHive - Laravel Project Management SaaS", short_description="Kanban, time tracking and invoicing for agencies.", description="<p>Pending review demo item.</p>", primary_category=Category.objects.get(name="Laravel"), price=Decimal("45"), status="pending", installation_instructions="See docs")
        pv = ProductVersion.objects.create(product=pending, version="1.0.0", status="pending")
        z = demo_zip(pending.title, "1.0.0")
        pf = ProductFile(version=pv, kind="main", original_name="taskhive-1.0.0.zip", size=z.size)
        pf.sha256 = sha256_file(z)
        pf.file.save(pf.original_name, z, save=False)
        pf.save()
        from apps.catalog.scanning import scan_product_file

        scan_product_file(pf)

        # Simulated paid orders through the real fulfilment + ledger pipeline
        rnd = random.Random(7)
        buyers = [buyer] + [mkuser(f"customer{n}@codexa.test", f"Customer {n}", country=rnd.choice(["KE", "NG", "GB", "US", "ZA"])) for n in range(1, 6)]
        for n in range(24):
            u = rnd.choice(buyers)
            p = rnd.choice([x for x in products if not x.is_free])
            lt = extended if rnd.random() < 0.15 else regular
            price = p.price_for(lt)
            rate = resolve_commission_rate(p)
            commission = (price * rate / 100).quantize(Decimal("0.01"))
            tax = (price * Decimal("0.16")).quantize(Decimal("0.01")) if u.country == "KE" else Decimal("0")
            o = Order.objects.create(user=u, email=u.email, country=u.country, subtotal=price, total=price + tax, tax_total=tax, tax_rate=Decimal("16") if tax else 0, tax_name="VAT" if tax else "", total_charged=price + tax, terms_accepted_at=now)
            OrderItem.objects.create(order=o, product=p, vendor=p.vendor, licence_type=lt, product_title=p.title, unit_price=price, net_amount=price, tax=tax, commission_rate=rate, commission_amount=commission, vendor_earning=price - commission)
            pay = Payment.objects.create(order=o, user=u, gateway=rnd.choice(["mpesa", "stripe", "paypal"]), amount=o.total, currency="USD", amount_base=o.total, status="succeeded", provider_receipt=f"DEMO{n:04d}", verified_at=now)
            fulfil_order(o.pk, pay)
            Order.objects.filter(pk=o.pk).update(paid_at=now - timedelta(days=rnd.randint(0, 29)), created_at=now - timedelta(days=rnd.randint(0, 29)))
            if rnd.random() < 0.7 and not Review.objects.filter(product=p, user=u).exists():
                item = o.items.first()
                Review.objects.create(product=p, user=u, order_item=item, rating=rnd.choice([5, 5, 5, 4, 4, 3]), title=rnd.choice(["Excellent quality", "Saved me weeks", "Great support", "Solid starter", "Clean code"]), body=rnd.choice([
                    "Clean, well-structured code and the documentation is spot on. M-Pesa integration worked first time.",
                    "The author answered my questions within hours. Highly recommended for anyone building in Kenya.",
                    "Good value. A few things to customise, but the foundation is excellent.",
                    "Beautiful design and very easy to adapt to our brand.",
                ]))
                Review.refresh_product_rating(p)
        # Make a share of earnings available so withdrawals can be demoed
        from apps.finance.models import VendorEarning

        VendorEarning.objects.filter(pk__in=list(VendorEarning.objects.values_list("pk", flat=True)[:16])).update(status="available", available_at=now - timedelta(days=1))
        from apps.catalog.search import refresh_trending_scores

        refresh_trending_scores()
        self.stdout.write(self.style.SUCCESS(f"Demo content created: {len(products)} products, 24 orders. Demo logins use DEMO_PASSWORD (see .env.example)."))

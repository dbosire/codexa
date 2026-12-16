"""End-to-end tests for Codexa's critical money, licensing and access-control paths.

Run:  python manage.py test apps
"""
import io
import json
import zipfile
from datetime import timedelta

from django.urls import reverse
from django.utils import timezone
from decimal import Decimal

from django.core.files.base import ContentFile
from django.core.management import call_command
from django.test import TestCase, override_settings

from apps.accounts.models import User
from apps.catalog.models import Category, Product, ProductFile, ProductVersion
from apps.finance.models import JournalLine, VendorEarning
from apps.finance.services import account, vendor_account, vendor_balances
from apps.licensing.models import Licence, LicenceType
from apps.orders.models import Order
from apps.payments.models import Payment
from apps.vendors.models import VendorProfile

PW = "Test-Password-123!"
TICKET_NEW = "/support/tickets/new/"


def make_zip():
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("readme.txt", "hello")
    return ContentFile(buf.getvalue(), name="item.zip")


@override_settings(ALLOWED_HOSTS=["testserver", "localhost"], DEBUG=True, CELERY_TASK_ALWAYS_EAGER=True)
class MarketplaceFlowTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("seed_demo", "--no-demo", verbosity=0)
        cls.vendor_user = User.objects.create_user("vend", "vend@example.test", PW)
        cls.vendor = VendorProfile.objects.create(user=cls.vendor_user, store_name="Test Store", legal_name="T", contact_email="v@example.test", country="KE", status="approved")
        cls.buyer = User.objects.create_user("buyer", "buyer@example.test", PW, country="KE")
        cls.other = User.objects.create_user("other", "other@example.test", PW)
        cat = Category.objects.get(name="Laravel")
        cls.product = Product.objects.create(vendor=cls.vendor, title="Test Script", short_description="x", description="<p>ok</p><script>alert(1)</script>", primary_category=cat, price=Decimal("50.00"), status="published")
        v = ProductVersion.objects.create(product=cls.product, version="1.0.0", status="approved")
        v.make_current()
        pf = ProductFile(version=v, original_name="item.zip", size=10, scan_status="clean")
        pf.file.save("item.zip", make_zip(), save=False)
        pf.save()
        cls.file = pf
        cls.regular = LicenceType.objects.get(slug="regular")

    def buy(self, user=None, country="KE", extend_support=False):
        if user:
            self.client.force_login(user)
        data = {"licence_type": self.regular.pk}
        if extend_support:
            data["extend_support"] = "1"
        self.client.post(f"/cart/add/{self.product.slug}/", data)
        return self.checkout(user, country)

    def checkout(self, user=None, country="KE"):
        r = self.client.post("/checkout/", {
            "email": (user or self.buyer).email, "billing_name": "B", "country": country, "currency": "USD",
            "gateway": "sandbox", "accept_terms": "on", "mpesa_mode": "stk_push",
        })
        self.assertEqual(r.status_code, 302, r.content[:500])
        r = self.client.get(r["Location"])  # payments:start
        return Order.objects.latest("created_at")

    def test_html_is_sanitised(self):
        self.assertNotIn("<script>", self.product.description)

    def test_full_purchase_issues_licence_and_balanced_ledger(self):
        order = self.buy(self.buyer)
        order.refresh_from_db()
        self.assertEqual(order.status, "paid")
        # KE VAT 16% on $50, non-exclusive commission 30%
        self.assertEqual(order.tax_total, Decimal("8.00"))
        self.assertEqual(order.total, Decimal("58.00"))
        item = order.items.get()
        self.assertEqual(item.commission_amount, Decimal("20.00"))  # 40% platform share
        self.assertEqual(item.vendor_earning, Decimal("30.00"))  # 60% vendor share
        lic = Licence.objects.get(order_item=item)
        self.assertEqual(lic.customer, self.buyer)
        self.assertTrue(lic.is_valid)
        # double-entry: every journal balances, vendor payable = earning
        from django.db.models import Sum

        agg = JournalLine.objects.aggregate(d=Sum("debit"), c=Sum("credit"))
        self.assertEqual(agg["d"], agg["c"])
        self.assertEqual(vendor_account(self.vendor).balance(), Decimal("30.00"))
        self.assertEqual(account("4000").balance(), Decimal("20.00"))
        self.assertEqual(account("2200").balance(), Decimal("8.00"))
        self.assertEqual(vendor_balances(self.vendor)["pending"], Decimal("30.00"))

    def test_fulfilment_is_idempotent(self):
        from apps.orders.services import fulfil_order

        order = self.buy(self.buyer)
        fulfil_order(order.pk)
        fulfil_order(order.pk)
        self.assertEqual(Licence.objects.filter(order_item__order=order).count(), 1)
        self.assertEqual(order.journal_entries.filter(kind="sale").count(), 1)
        self.product.refresh_from_db()
        self.assertEqual(self.product.sales_count, 1)

    def test_secure_download_flow_and_access_control(self):
        order = self.buy(self.buyer)
        lic = Licence.objects.get(order_item__order=order)
        r = self.client.post(f"/downloads/request/{lic.key}/{self.file.pk}/")
        self.assertEqual(r.status_code, 302)
        url = r["Location"]
        r = self.client.get(url)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(b"".join(r.streaming_content)[:2], b"PK")
        # Range / resume support
        r = self.client.get(url, HTTP_RANGE="bytes=0-9")
        self.assertEqual(r.status_code, 206)
        # Another user cannot use the link or request one
        self.client.force_login(self.other)
        self.assertEqual(self.client.get(url).status_code, 403)
        r = self.client.post(f"/downloads/request/{lic.key}/{self.file.pk}/")
        self.assertEqual(r.status_code, 302)
        self.assertIn("/account/downloads/", r["Location"])
        # Revoked licence blocks downloads
        lic.set_status("revoked", "fraud")
        self.client.force_login(self.buyer)
        r = self.client.post(f"/downloads/request/{lic.key}/{self.file.pk}/")
        self.assertIn("/account/downloads/", r["Location"])
        # Product files are not under the public media root
        self.assertNotIn("/media/", self.file.file.path.replace("\\", "/"))

    def test_refund_reverses_ledger_and_licence(self):
        from apps.payments.services import refund_item

        order = self.buy(self.buyer)
        item = order.items.get()
        refund_item(item, Decimal("58.00"), "Broken", by=self.other)
        item.refresh_from_db()
        order.refresh_from_db()
        self.assertEqual(item.status, "refunded")
        self.assertEqual(order.status, "refunded")
        self.assertEqual(Licence.objects.get(order_item=item).status, "refunded")
        self.assertEqual(vendor_account(self.vendor).balance(), Decimal("0.00"))
        self.assertEqual(account("4000").balance(), Decimal("0.00"))
        self.assertEqual(VendorEarning.objects.get(order_item=item).status, "reversed")

    def test_licence_api_verify_and_activation_limit(self):
        from apps.api.models import APIKey

        order = self.buy(self.buyer)
        lic = Licence.objects.get(order_item__order=order)
        _, raw = APIKey.create_key(self.vendor_user, "k", ["licences:verify"])
        h = {"HTTP_AUTHORIZATION": f"Bearer {raw}"}
        self.client.logout()
        r = self.client.post("/api/v1/licences/verify/", {"purchase_code": str(lic.purchase_code)}, content_type="application/json", **h)
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.json()["valid"])
        r = self.client.post("/api/v1/licences/activate/", {"purchase_code": str(lic.purchase_code), "domain": "https://www.shop.example"}, content_type="application/json", **h)
        self.assertEqual(r.status_code, 201)
        r = self.client.post("/api/v1/licences/activate/", {"purchase_code": str(lic.purchase_code), "domain": "second.example"}, content_type="application/json", **h)
        self.assertEqual(r.status_code, 409)
        # Another vendor's key cannot verify this licence
        ou = User.objects.create_user("ov", "ov@example.test", PW)
        VendorProfile.objects.create(user=ou, store_name="Other", legal_name="O", contact_email="o@example.test", country="KE", status="approved")
        _, raw2 = APIKey.create_key(ou, "k2", ["licences:verify"])
        r = self.client.post("/api/v1/licences/verify/", {"purchase_code": str(lic.purchase_code)}, content_type="application/json", HTTP_AUTHORIZATION=f"Bearer {raw2}")
        self.assertEqual(r.status_code, 404)
        # Missing scope is refused
        _, raw3 = APIKey.create_key(self.vendor_user, "k3", ["catalog:read"])
        r = self.client.post("/api/v1/licences/verify/", {"purchase_code": str(lic.purchase_code)}, content_type="application/json", HTTP_AUTHORIZATION=f"Bearer {raw3}")
        self.assertEqual(r.status_code, 403)

    def test_sandbox_gateway_blocked_in_production(self):
        self.client.force_login(self.buyer)
        self.client.post(f"/cart/add/{self.product.slug}/", {"licence_type": self.regular.pk})
        with override_settings(DEBUG=False, SECURE_SSL_REDIRECT=False):
            self.client.post("/checkout/", {"email": self.buyer.email, "billing_name": "B", "country": "KE", "currency": "USD", "gateway": "sandbox", "accept_terms": "on"})
            order = Order.objects.filter(user=self.buyer).latest("created_at") if Order.objects.filter(user=self.buyer).exists() else None
            if order:
                self.client.get(f"/payments/pay/{order.number}/sandbox/")
                order.refresh_from_db()
                self.assertNotEqual(order.status, "paid")
        self.assertFalse(Payment.objects.filter(gateway="sandbox", status="succeeded").exists())

    def test_mpesa_callback_is_idempotent_and_checks_amount(self):
        from apps.orders.services import create_order_from_cart
        from apps.orders.cart import add_to_cart
        from apps.orders.models import Cart

        cart = Cart.objects.create(user=self.buyer)
        add_to_cart(cart, self.product, self.regular)
        req = self.client.request().wsgi_request
        req.user = self.buyer
        order = create_order_from_cart(req, cart, email=self.buyer.email, country="KE", currency="KES")
        pay = Payment.objects.create(order=order, gateway="mpesa", amount=order.total_charged, currency="KES", amount_base=order.total, provider_reference="ws_CO_123", status="pending")
        body = {"Body": {"stkCallback": {"MerchantRequestID": "1", "CheckoutRequestID": "ws_CO_123", "ResultCode": 0, "ResultDesc": "ok",
                "CallbackMetadata": {"Item": [{"Name": "Amount", "Value": float(order.total_charged)}, {"Name": "MpesaReceiptNumber", "Value": "QWE123"}]}}}}
        for _ in range(2):
            r = self.client.post("/payments/webhooks/mpesa/", json.dumps(body), content_type="application/json")
            self.assertEqual(r.status_code, 200)
        pay.refresh_from_db()
        order.refresh_from_db()
        self.assertEqual(pay.status, "succeeded")
        self.assertEqual(order.status, "paid")
        self.assertEqual(Licence.objects.filter(order_item__order=order).count(), 1)

    def test_underpaid_mpesa_does_not_fulfil(self):
        order = Order.objects.create(user=self.buyer, email=self.buyer.email, total=Decimal("50"), total_charged=Decimal("6475"), currency="KES")
        pay = Payment.objects.create(order=order, gateway="mpesa", amount=Decimal("6475"), currency="KES", amount_base=Decimal("50"), provider_reference="ws_CO_999", status="pending")
        body = {"Body": {"stkCallback": {"CheckoutRequestID": "ws_CO_999", "ResultCode": 0, "CallbackMetadata": {"Item": [{"Name": "Amount", "Value": 10}, {"Name": "MpesaReceiptNumber", "Value": "LOW1"}]}}}}
        self.client.post("/payments/webhooks/mpesa/", json.dumps(body), content_type="application/json")
        pay.refresh_from_db()
        order.refresh_from_db()
        self.assertEqual(pay.status, "failed")
        self.assertEqual(order.status, "pending")

    def test_dashboards_require_correct_roles(self):
        self.client.force_login(self.buyer)
        self.assertEqual(self.client.get("/account/").status_code, 200)
        self.assertEqual(self.client.get("/vendor/").status_code, 302)  # → apply
        self.assertEqual(self.client.get("/staff/").status_code, 302)  # → login
        self.client.force_login(self.vendor_user)
        for url in ["/vendor/", "/vendor/products/", f"/vendor/products/{self.product.pk}/", f"/vendor/products/{self.product.pk}/versions/new/", "/vendor/sales/", "/vendor/earnings/", "/vendor/statement/", "/vendor/analytics/", "/vendor/coupons/", "/vendor/reviews/", "/vendor/storefront/"]:
            self.assertEqual(self.client.get(url).status_code, 200, url)
        # a vendor cannot edit another vendor's product
        ou = User.objects.create_user("v3", "v3@example.test", PW)
        VendorProfile.objects.create(user=ou, store_name="V3", legal_name="V3", contact_email="v3@example.test", country="KE", status="approved")
        self.client.force_login(ou)
        self.assertEqual(self.client.get(f"/vendor/products/{self.product.pk}/").status_code, 404)

    def _available(self):
        from apps.core.models import MarketplaceSettings

        s = MarketplaceSettings.get()
        s.min_withdrawal_amount = Decimal("10")
        s.save()
        self.buy(self.buyer)
        VendorEarning.objects.update(status="available")

    def test_withdrawal_and_payout_ledger(self):
        from apps.finance.services import mark_withdrawal_paid, request_withdrawal

        self._available()
        with self.assertRaises(ValueError):  # no M-Pesa number yet
            request_withdrawal(self.vendor)
        VendorProfile.objects.filter(pk=self.vendor.pk).update(mpesa_phone="0712345678", payout_currency="KES")
        self.vendor.refresh_from_db()
        w = request_withdrawal(self.vendor)
        self.assertEqual((w.amount, w.fee, w.method), (Decimal("30.00"), Decimal("0.00"), "mpesa"))
        with self.assertRaises(ValueError):
            request_withdrawal(self.vendor)  # one in flight
        mark_withdrawal_paid(w, self.other, "TX1")
        self.assertEqual(vendor_account(self.vendor).balance(), Decimal("0.00"))
        self.assertEqual(vendor_balances(self.vendor)["withdrawn"], Decimal("30.00"))

    def test_payout_fee_goes_to_platform(self):
        from apps.finance.services import mark_withdrawal_paid, request_withdrawal

        self._available()
        VendorProfile.objects.filter(pk=self.vendor.pk).update(payout_method="paypal", payout_currency="USD", payout_details={"paypal_email": "v@example.test"})
        self.vendor.refresh_from_db()
        w = request_withdrawal(self.vendor)
        self.assertEqual((w.amount, w.fee, w.amount_payout), (Decimal("30.00"), Decimal("0.60"), Decimal("29.40")))  # PayPal 2%
        mark_withdrawal_paid(w, self.other, "PP1")
        self.assertEqual(account("4100").balance(), Decimal("0.60"))
        self.assertEqual(vendor_account(self.vendor).balance(), Decimal("0.00"))

    def test_disabled_method_blocks_payout_and_is_not_offered(self):
        from apps.finance.models import PayoutMethod
        from apps.finance.services import request_withdrawal

        self._available()
        PayoutMethod.objects.filter(code="mpesa").update(is_enabled=False)
        VendorProfile.objects.filter(pk=self.vendor.pk).update(mpesa_phone="0712345678", payout_currency="KES")
        self.vendor.refresh_from_db()
        self.assertIn("no longer offered", self.vendor.payout_problem())
        with self.assertRaises(ValueError):
            request_withdrawal(self.vendor)
        self.client.force_login(self.vendor_user)
        r = self.client.post("/vendor/earnings/payout-settings/", {"payout_method": "mpesa", "mpesa_phone": "0712345678", "payout_currency": "KES", "payout_schedule": "manual"})
        self.assertEqual(r.status_code, 200)  # re-rendered with errors
        self.vendor.refresh_from_db()
        self.assertEqual(self.vendor.payout_currency, "KES")
        self.assertNotContains(r, 'value="mpesa"')
        r = self.client.post("/vendor/earnings/payout-settings/", {"payout_method": "paypal", "paypal_email": "v@example.test", "payout_currency": "KES", "payout_schedule": "manual"})
        self.assertContains(r, "PayPal pays out in")  # currency must match the method
        r = self.client.post("/vendor/earnings/payout-settings/", {"payout_method": "paypal", "paypal_email": "v@example.test", "payout_currency": "USD", "payout_schedule": "weekly", "auto_payout_minimum": "25"})
        self.assertEqual(r.status_code, 302)
        self.vendor.refresh_from_db()
        self.assertEqual((self.vendor.payout_method, self.vendor.payout_currency, self.vendor.payout_schedule), ("paypal", "USD", "weekly"))
        self.assertEqual(self.vendor.payout_problem(), "")

    def test_scheduled_payouts(self):
        import datetime

        from apps.finance.services import run_scheduled_payouts

        self._available()
        VendorProfile.objects.filter(pk=self.vendor.pk).update(payout_method="paypal", payout_currency="USD", payout_details={"paypal_email": "v@example.test"},
                                                               payout_schedule="weekly", auto_payout_minimum=Decimal("100"))
        monday, tuesday = datetime.date(2026, 11, 16), datetime.date(2026, 11, 17)
        self.assertEqual(run_scheduled_payouts(tuesday), [])
        self.assertEqual(run_scheduled_payouts(monday), [])  # below the vendor's $100 threshold
        VendorProfile.objects.filter(pk=self.vendor.pk).update(auto_payout_minimum=Decimal("20"))
        [w] = run_scheduled_payouts(monday)
        self.assertTrue(w.is_automatic)
        self.assertEqual(w.amount, Decimal("30.00"))
    # --- Support licence ----------------------------------------------------
    def test_extended_support_at_purchase(self):
        order = self.buy(self.buyer, extend_support=True)
        item = order.items.get()
        # $50 item + 37.5% to extend support 6 -> 12 months; the whole line is split 60:40.
        self.assertEqual((item.net_amount, item.support_amount, item.support_months), (Decimal("68.75"), Decimal("18.75"), 6))
        self.assertEqual((item.commission_amount, item.vendor_earning), (Decimal("27.50"), Decimal("41.25")))
        lic = Licence.objects.get(order_item=item)
        self.assertGreater(lic.supported_until, timezone.now() + timedelta(days=355))
        self.assertContains(self.client.get(f"/orders/{order.number}/"), "+ 6 months extended support")

    def test_support_renewal_extends_licence_and_refund_takes_it_back(self):
        from apps.payments.services import refund_item

        self.buy(self.buyer)
        lic = Licence.objects.get(customer=self.buyer)
        Licence.objects.filter(pk=lic.pk).update(supported_until=timezone.now() - timedelta(days=3))
        self.product.refresh_from_db()
        sales_before = self.product.sales_count
        self.client.post(f"/cart/renew-support/{lic.key}/")
        order = self.checkout(self.buyer)
        item = order.items.get()
        self.assertEqual(order.status, "paid")
        self.assertEqual((item.renews_licence_id, item.net_amount, item.support_months), (lic.pk, Decimal("31.25"), 6))  # 62.5% renewal
        self.assertEqual((item.commission_amount, item.vendor_earning), (Decimal("12.50"), Decimal("18.75")))
        lic.refresh_from_db()
        self.assertTrue(lic.support_active)
        self.assertGreater(lic.supported_until, timezone.now() + timedelta(days=175))
        self.assertEqual(Licence.objects.filter(customer=self.buyer).count(), 1)  # no new licence issued
        self.product.refresh_from_db()
        self.assertEqual(self.product.sales_count, sales_before)  # renewals are not item sales
        self.assertEqual(sum(x.debit for x in JournalLine.objects.all()), sum(x.credit for x in JournalLine.objects.all()))
        refund_item(item, item.net_amount + item.tax, "Changed my mind", by=self.other)
        lic.refresh_from_db()
        self.assertFalse(lic.support_active)
        self.assertEqual(lic.status, "active")  # the licence itself is untouched

    def test_support_expiry_reminders(self):
        from django.core import mail

        from apps.licensing.tasks import remind_support_expiry
        from apps.messaging.models import Notification

        self.buy(self.buyer)
        lic = Licence.objects.get(customer=self.buyer)
        Licence.objects.filter(pk=lic.pk).update(supported_until=timezone.now() + timedelta(days=13, hours=12))
        mail.outbox.clear()
        self.assertEqual(remind_support_expiry(), 1)
        n = Notification.objects.filter(user=self.buyer).latest("pk")
        self.assertIn("Support for Test Script ends", n.title)
        Licence.objects.filter(pk=lic.pk).update(supported_until=timezone.now() - timedelta(hours=6))
        self.assertEqual(remind_support_expiry(), 1)
        self.assertIn("has ended", Notification.objects.filter(user=self.buyer).latest("pk").title)
        Licence.objects.filter(pk=lic.pk).update(supported_until=timezone.now() + timedelta(days=60))
        self.assertEqual(remind_support_expiry(), 0)

    def test_tickets_need_active_support_except_bugs(self):
        from apps.support.models import Ticket

        self.buy(self.buyer)
        lic = Licence.objects.get(customer=self.buyer)
        Licence.objects.filter(pk=lic.pk).update(supported_until=timezone.now() - timedelta(days=1))
        base = {"licence": lic.pk, "subject": "Help", "body": "How do I install it?", "priority": "normal"}
        r = self.client.post(TICKET_NEW, {**base, "category": "technical"})
        self.assertContains(r, "Renew support")
        self.assertFalse(Ticket.objects.exists())
        self.client.post(TICKET_NEW, {**base, "category": "bug"})
        self.assertEqual(Ticket.objects.get().vendor, self.vendor)
        self.client.post(TICKET_NEW, {**base, "category": "billing", "subject": "Invoice"})
        t = Ticket.objects.get(subject="Invoice")
        self.assertIsNone(t.vendor)
        self.assertEqual(t.status, "escalated")

    # --- Private attachments -------------------------------------------------
    def test_ticket_attachments_are_private(self):
        from django.core.files.uploadedfile import SimpleUploadedFile

        from apps.support.models import Ticket, TicketMessage

        order = self.buy(self.buyer)
        lic = Licence.objects.get(order_item__order=order)
        self.client.post("/support/tickets/new/", {"licence": lic.pk, "subject": "Help", "body": "Broken", "category": "bug", "priority": "normal",
                                                   "attachment": SimpleUploadedFile("log.txt", b"stack trace")})
        t = Ticket.objects.get(customer=self.buyer)
        m = t.messages.get()
        self.assertTrue(m.attachment)
        self.assertNotIn("/media/", m.attachment.path.replace("\\", "/"))
        url = f"/attachments/ticket/{m.pk}/"
        self.assertEqual(self.client.get(url).status_code, 200)           # buyer
        self.client.force_login(self.vendor_user)
        self.assertEqual(self.client.get(url).status_code, 200)           # item author
        note = TicketMessage.objects.create(ticket=t, author=self.vendor_user, body="internal", is_internal=True, attachment=SimpleUploadedFile("n.txt", b"x"))
        self.client.force_login(self.other)
        self.assertEqual(self.client.get(url).status_code, 404)           # stranger
        self.client.force_login(self.buyer)
        self.assertEqual(self.client.get(f"/attachments/ticket/{note.pk}/").status_code, 404)  # internal note hidden
        self.client.logout()
        self.assertEqual(self.client.get(url).status_code, 302)           # login required
        # Executables are refused
        self.client.force_login(self.buyer)
        self.client.post(f"/support/tickets/{t.number}/", {"action": "reply", "body": "x", "attachment": SimpleUploadedFile("evil.exe", b"MZ")})
        self.assertFalse(t.messages.filter(attachment__endswith=".exe").exists())

    # --- Exchange rates --------------------------------------------------------
    def test_exchange_rate_sync_with_markup_and_safety_limit(self):
        from apps.core.models import Currency
        from apps.core.tasks import sync_exchange_rates

        kes = Currency.objects.get(code="KES")
        kes.markup_percent = Decimal("2")
        kes.save()
        r = sync_exchange_rates(rates={"KES": Decimal("130"), "EUR": Decimal("0.9")})
        kes.refresh_from_db()
        self.assertEqual(kes.rate_to_base, Decimal("132.600000"))
        self.assertIsNotNone(kes.rate_updated_at)
        # A >15% jump is treated as bad data and ignored
        r = sync_exchange_rates(rates={"KES": Decimal("300")})
        kes.refresh_from_db()
        self.assertEqual(kes.rate_to_base, Decimal("132.600000"))
        self.assertTrue(any("KES" in s for s in r["skipped"]))

    # --- Subscription renewals -----------------------------------------------
    def _subscribe(self):
        from apps.marketing.models import Subscription, SubscriptionPlan

        self.client.force_login(self.buyer)
        r = self.client.post("/membership/pro/subscribe/", {"gateway": "sandbox"})
        self.assertEqual(r.status_code, 302)
        return Subscription.objects.get(user=self.buyer, plan=SubscriptionPlan.objects.get(slug="pro"))

    def test_subscription_auto_renews(self):
        from datetime import timedelta

        from django.utils import timezone

        from apps.marketing.tasks import renew_subscriptions

        sub = self._subscribe()
        self.assertEqual(sub.status, "active")
        self.assertEqual(sub.renewal_gateway, "sandbox")
        sub.current_period_end = timezone.now() + timedelta(hours=5)
        sub.save()
        old_end = sub.current_period_end
        self.assertEqual(renew_subscriptions(), 1)
        sub.refresh_from_db()
        self.assertEqual(sub.status, "active")
        self.assertGreater(sub.current_period_end, old_end + timedelta(days=29))
        self.assertEqual(sub.payments.filter(status="succeeded").count(), 2)
        self.assertEqual(renew_subscriptions(), 0)  # not due again

    def test_subscription_failed_renewal_grace_then_expiry(self):
        from datetime import timedelta
        from unittest import mock

        from django.utils import timezone

        from apps.marketing.tasks import process_subscription_expiry, renew_subscriptions
        from apps.payments.gateways.base import VerifyResult

        sub = self._subscribe()
        sub.current_period_end = timezone.now() + timedelta(hours=2)
        sub.save()
        with mock.patch("apps.payments.gateways.sandbox.SandboxGateway.verify", return_value=VerifyResult(status="failed", reason="card_declined")):
            renew_subscriptions()
        sub.refresh_from_db()
        self.assertEqual(sub.status, "past_due")
        self.assertTrue(sub.is_active)  # grace period keeps access
        self.assertEqual(self.client.get(f"/membership/renew/{sub.pk}/").status_code, 200)
        sub.grace_until = timezone.now() - timedelta(minutes=1)
        sub.save()
        process_subscription_expiry()
        sub.refresh_from_db()
        self.assertEqual(sub.status, "expired")
        self.assertFalse(sub.is_active)
        # Manual renewal reactivates
        self.client.post(f"/membership/renew/{sub.pk}/", {"gateway": "sandbox"})
        sub.refresh_from_db()
        self.assertEqual(sub.status, "active")

    # --- Outbound webhooks ---------------------------------------------------
    def test_sale_webhook_is_signed_and_retried(self):
        import hashlib
        import hmac
        from unittest import mock

        from apps.api.models import WebhookDelivery, WebhookEndpoint
        from apps.api.tasks import retry_failed_webhooks

        ep = WebhookEndpoint.objects.create(user=self.vendor_user, url="https://hooks.example.test/codexa", events=["sale.created"])
        calls = []

        def fake_post(url, data, headers, **kw):
            calls.append((url, data, headers))
            return mock.Mock(status_code=500 if len(calls) == 1 else 200, text="ok")

        with mock.patch("apps.api.webhooks.requests.post", side_effect=fake_post), self.captureOnCommitCallbacks(execute=True):
            self.buy(self.buyer)
        d = WebhookDelivery.objects.get(endpoint=ep)
        self.assertFalse(d.delivered)
        self.assertIsNotNone(d.next_attempt_at)
        url, body, headers = calls[0]
        parts = dict(p.split("=", 1) for p in headers["X-Codexa-Signature"].split(","))
        expected = hmac.new(ep.secret.encode(), f"{parts['t']}.".encode() + body, hashlib.sha256).hexdigest()
        self.assertEqual(parts["v1"], expected)
        payload = json.loads(body)
        self.assertEqual(payload["event"], "sale.created")
        self.assertEqual(payload["data"]["amounts"]["earning"], "30.00")
        # retry succeeds
        WebhookDelivery.objects.filter(pk=d.pk).update(next_attempt_at=d.created_at)
        with mock.patch("apps.api.webhooks.requests.post", side_effect=fake_post):
            retry_failed_webhooks()
        d.refresh_from_db()
        self.assertTrue(d.delivered)
        self.assertEqual(d.attempts, 2)

    def test_webhook_ssrf_protection(self):
        from apps.api.webhooks import UnsafeURL, check_url_safe

        with override_settings(DEBUG=False):
            for bad in ["http://example.com/hook", "https://127.0.0.1/hook", "https://10.0.0.5/x", "https://169.254.169.254/latest", "ftp://x"]:
                with self.assertRaises(UnsafeURL, msg=bad):
                    check_url_safe(bad)

    def test_account_pages_render(self):
        from apps.api.models import WebhookDelivery, WebhookEndpoint

        ep = WebhookEndpoint.objects.create(user=self.vendor_user, url="https://hooks.example.test/x", events=["sale.created"])
        WebhookDelivery.objects.create(endpoint=ep, event="ping", payload={}, delivered=True, status_code=200)
        self._subscribe()
        for user in (self.buyer, self.vendor_user):
            self.client.force_login(user)
            for url in ["/accounts/settings/", "/accounts/settings/notifications/", "/accounts/settings/security/", "/accounts/settings/phone/",
                        "/accounts/settings/api/", "/accounts/settings/deactivate/", "/account/privacy/", "/account/subscriptions/", "/membership/",
                        "/support/tickets/", "/support/tickets/new/", "/account/messages/", "/account/notifications/", "/api/docs/"]:
                self.assertEqual(self.client.get(url).status_code, 200, f"{user} {url}")

    def test_coupon_discount_applies(self):
        from apps.marketing.models import Coupon

        Coupon.objects.create(code="SAVE10", value=Decimal("10"))
        self.client.force_login(self.buyer)
        self.client.post(f"/cart/add/{self.product.slug}/", {"licence_type": self.regular.pk})
        self.client.post("/cart/coupon/", {"code": "save10"})
        self.client.post("/checkout/", {"email": self.buyer.email, "billing_name": "B", "country": "US", "currency": "USD", "gateway": "sandbox", "accept_terms": "on"})
        order = Order.objects.latest("created_at")
        self.assertEqual(order.discount_total, Decimal("5.00"))
        self.assertEqual(order.total, Decimal("45.00"))


class ClientIPBehindSocketTests(TestCase):
    """Behind Apache on a unix socket REMOTE_ADDR is empty; allauth must still get the visitor IP."""

    def test_login_works_over_socket_with_apache_header(self):
        User.objects.create_user(username="sockuser", email="sock@example.test", password="Sock-pass-2026!")
        r = self.client.post(reverse("account_login"), {"login": "sock@example.test", "password": "Sock-pass-2026!"},
                             REMOTE_ADDR="", HTTP_X_REAL_IP="203.0.113.7")
        self.assertEqual(r.status_code, 302)

    def test_header_ignored_when_remote_addr_known(self):
        from django.http import HttpResponse
        from django.test import RequestFactory
        from apps.core.middleware import ClientIPMiddleware
        seen = {}
        mw = ClientIPMiddleware(lambda req: seen.update(ip=req.META["REMOTE_ADDR"]) or HttpResponse())
        mw(RequestFactory().get("/", REMOTE_ADDR="198.51.100.2", HTTP_X_REAL_IP="1.2.3.4"))
        self.assertEqual(seen["ip"], "198.51.100.2")
        mw(RequestFactory().get("/", REMOTE_ADDR="", HTTP_X_REAL_IP="not-an-ip"))
        self.assertEqual(seen["ip"], "")


@override_settings(PROTECTED_MEDIA_ROOT=__import__("tempfile").mkdtemp())
class KycDocumentAccessTests(TestCase):
    """KYC files sit in protected storage and are only served through the permission-checked viewer."""

    def setUp(self):
        from apps.vendors.models import VendorDocument
        self.vu = User.objects.create_user(username="kycv", email="kycv@example.test", password="Kyc-pass-2026!")
        vp = VendorProfile.objects.create(user=self.vu, store_name="KYC Co", legal_name="K", contact_email="kycv@example.test", country="KE")
        self.doc = VendorDocument.objects.create(vendor=vp, kind="national_id", file=ContentFile(b"%PDF-1.4 test", name="National_ID.pdf"))
        self.url = reverse("core:attachment", args=["kyc", self.doc.pk])

    def test_owner_and_admin_can_view_others_cannot(self):
        from apps.core.models import AuditLog
        self.client.force_login(self.vu)
        r = self.client.get(self.url)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r["Cache-Control"], "private, no-store")
        self.assertEqual(b"".join(r.streaming_content), b"%PDF-1.4 test")
        stranger = User.objects.create_user(username="kycx", email="kycx@example.test", password="Kyc-pass-2026!")
        self.client.force_login(stranger)
        self.assertEqual(self.client.get(self.url).status_code, 404)
        plain_staff = User.objects.create_user(username="kycs", email="kycs@example.test", password="Kyc-pass-2026!", is_staff=True)
        self.client.force_login(plain_staff)
        self.assertEqual(self.client.get(self.url).status_code, 404)
        admin = User.objects.create_superuser(username="kyca", email="kyca@example.test", password="Kyc-pass-2026!")
        self.client.force_login(admin)
        self.assertEqual(self.client.get(self.url).status_code, 200)
        self.assertEqual(AuditLog.objects.filter(action="kyc.document_viewed").count(), 2)
        page = self.client.get(reverse("admin:vendors_vendordocument_change", args=[self.doc.pk])).content.decode()
        self.assertIn(self.url, page)
        self.assertNotIn("/media/kyc/", page)
        page = self.client.get(reverse("admin:vendors_vendorprofile_change", args=[self.doc.vendor.pk])).content.decode()
        self.assertIn(self.url, page)
        self.assertNotIn("/media/kyc/", page)

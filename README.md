# Codexa - Premium code. Ready to ship.

Professional source code and digital assets marketplace (multi-vendor), built with **Django 5.2 LTS + DRF + Celery**.
Independent developers, designers and companies sell licences; customers discover, preview, buy (M-Pesa, cards, PayPal, bank)
and download securely. Every sale is split 60:40 (vendor:platform); vendors are paid out through the methods the admin enables.

## Quick start (development)

```bash
python -m venv .venv
.venv\Scripts\activate            # Windows  (source .venv/bin/activate on Linux/macOS)
pip install -r requirements.txt
copy .env.example .env            # then edit values
python manage.py migrate
python manage.py seed_demo        # reference data + demo vendors/products/orders
python manage.py runserver 8010
```

* Site: http://127.0.0.1:8010 · Admin: `/admin/` · Staff console: `/staff/` · Vendor dashboard: `/vendor/` · API docs: `/api/docs/`
* Demo accounts (local only): `admin@codexa.test`, `vendor@codexa.test`, `studio@codexa.test`, `buyer@codexa.test`,
  `applicant@codexa.test` - password is `DEMO_PASSWORD` from `.env.example`.
* Without Redis, Celery tasks run inline. With Redis: `celery -A codexa worker -B -l info`.
* The **“Test payment (dev only)”** gateway completes instantly and is automatically disabled when `DEBUG=False`.
* Tests: `python manage.py test apps` (checkout → payment → licence → download → ledger, refunds, webhooks, licence API, access control).

## Architecture - independently manageable modules

| Module (requirement §33) | App | Highlights |
|---|---|---|
| User management | `apps.accounts` | Email/Google login (allauth), email + phone (SMS OTP) verification, TOTP 2FA + recovery codes, account status (suspend / deactivate / anonymised delete), force-logout all devices, notification preferences, API keys |
| Vendor management | `apps.vendors` | Individual/company applications, KYC documents in **private storage**, approval workflow, storefront & portfolio, follow, payout details, exclusivity |
| Product management | `apps.catalog` | Unlimited nested categories, per-category attributes & submission rules (allowed file types, demo/docs required, review team, commission), tags, products, versions + changelogs, multiple files per version, per-licence packages, screenshots/video/audio previews, **resumable chunked uploads**, auto thumbnails, SHA-256 checksums, ClamAV + heuristic malware scan, duplicate detection, copyright reports |
| Review & approval | `apps.dashboard.staff` | Review queue per category team, archive browser + read-only **source inspector**, 8-point checklist, approve / soft reject / hard reject, version-update reviews, vendor risk signals, full history |
| Marketplace engine | `apps.catalog.search` | Keyword + relevance search, autocomplete, filters (category, price, rating, sales, language, framework, platform, compatibility, release/update date, custom attributes), sorts, trending score, related / also-bought / personalised recommendations, popular & zero-result searches |
| Order management | `apps.orders` | Multi-vendor cart, licence & seat selection, coupons + campaigns, jurisdiction tax, multi-currency, guest checkout, terms acceptance, per-vendor allocation, invoices/receipts, abandoned-cart reminders |
| Payment engine | `apps.payments` | Pluggable gateways: **M-Pesa STK Push / Paybill / Till / B2C payouts**, Stripe Checkout, PayPal Orders v2, bank transfer. Server-side verification, idempotent webhooks (stored for replay), amount checks, duplicate-receipt protection, retries, expiry, refunds/partial refunds, chargebacks, reconciliation reports, fraud scoring |
| Licensing engine | `apps.licensing` | Regular / Extended / custom licence types, vendor-selected licences & prices, unique key + purchase code, certificates, domain/instance activation with limits, verify/activate/deactivate API, revoke/suspend/renew/expire, full event log |
| Download engine | `apps.downloads` | Entitlement checks, hashed single-purpose time-limited tokens, Range/resume support, nginx `X-Accel-Redirect` or S3 presigned URLs in production, download limits & logs, suspension on refund/chargeback/revocation |
| Commission engine | `apps.finance` | Rule priority (vendor+category › vendor › category › exclusivity › global), **immutable double-entry ledger**, pending/available/on-hold/paid balances, settlement periods, withdrawals (manual or M-Pesa B2C), statements & CSV |
| Support engine | `apps.support` | Tickets (priority, category, attachments, internal notes, escalation, support-period awareness), refund/complaint/chargeback disputes with vendor response → admin decision → automatic refund + ledger, knowledge base & FAQ |
| Messaging | `apps.messaging` | 1:1 product conversations with attachments & unread counts, reporting, in-app + email + SMS (Africa's Talking) notifications, admin-editable templates, announcements |
| Marketing engine | `apps.marketing` | Coupons (marketplace/vendor/product/category, %/fixed, limits, min spend, channels), campaigns with banners, affiliates (links, clicks, attribution, fraud flags, approvals), subscription plans |
| Analytics | dashboards | Vendor: revenue, commission, views, CTR, conversion, by product/country/category. Admin: 40-point overview, gateway success rates, fraud alerts, reports with CSV export (sales by product/category/vendor/country/method, tax, refunds) |
| CMS | `apps.cms` | Pages (scheduled, multilingual, versioned legal docs), blog, banners, configurable homepage sections, menus, FAQs, per-URL SEO overrides |
| SEO & PWA | `apps.core` | SEO URLs, meta/OG/Twitter tags, Product + Breadcrumb JSON-LD, canonical URLs, XML sitemaps, robots.txt, GA (consent-gated), manifest + service worker |
| Compliance | `apps.core` | Immutable audit log, cookie consent, data export, access/correction/deletion requests (Kenya DPA 2019 / GDPR), anonymisation that preserves financial records |

## Money flow (USD base currency)

```
Customer pays $58.00 ($50 item + 16% KE VAT)
  Dr 1000 Gateway clearing   58.00
     Cr 2000-<vendor> Vendor payable   30.00   (60% vendor share)
     Cr 4000 Commission revenue        20.00   (40% platform share)
     Cr 2200 Tax payable                8.00
Refunds post the exact reverse pro-rata.
Payout of $30 via PayPal (2% fee):
  Dr 2000-<vendor> Vendor payable   30.00
     Cr 1000 Gateway clearing          29.40   (sent to the vendor)
     Cr 4100 Payout fee income          0.60
```

### Revenue share & payout preferences

- **60:40 on every sale.** `MarketplaceSettings.default_commission_rate = 40` plus an active global `CommissionRule` (40%).
  Vendor or category overrides are still possible for negotiated deals; past sales keep the rate they were sold at.
- **Payout methods are admin-managed.** Admin → Finance → *Payout methods* (or Staff → Withdrawals) enables M-Pesa, bank,
  PayPal, Payoneer, Wise, Airtel Money or Stripe Connect and sets currencies, % + fixed fees, min/max per withdrawal.
- **Vendors choose among enabled methods only** (Vendor → Earnings): method, the details it needs, payout currency
  (limited to that method's currencies) and a schedule - manual, every Monday or on the 1st - with an optional threshold.
  Disabling a method pauses payouts for vendors using it until they pick another one.
- `finance.tasks.run_scheduled_payouts` runs daily at 06:00 and queues scheduled withdrawals for finance approval;
  M-Pesa withdrawals can then be sent by B2C in one click.
```

### Support licence

- Every licence includes the item's `support_months` (default 6). Vendors can offer `support_extension_months` more,
  priced as a % of the licence price (Codexa defaults: **37.5% at checkout, 62.5% to renew later**; vendors may override).
- Buyers tick *Extend support* on the item page or in the cart, or renew from Downloads / the licence page
  (`/cart/renew-support/<licence key>/`). Renewals extend the existing licence - no new licence, no item-sale count.
- Support revenue is split 60:40 like any sale; refunding a renewal removes the months it bought.
- Questions / installation / customisation tickets need active support; bug reports are always accepted;
  billing, licensing and account tickets go to Codexa staff.
- `licensing.tasks.remind_support_expiry` (daily 08:00) emails buyers 14 days before support ends and the day after.
## Deploying to a Linux server (MySQL + Apache)

Everything lives in `deploy/`: `setup.sh` (one-time), `update.sh` (each release), the Apache site, systemd units for Gunicorn, the Celery worker and Celery beat, and `env.production.example`.

```bash
# On the server (Ubuntu 24.04+ / Debian 13+), with the domain's DNS A record pointing at it:
sudo git clone <repo-url> /var/www/codexa
cd /var/www/codexa
sudo bash deploy/setup.sh codexa.denfintech.co.ke you@denfintech.co.ke   # installs MySQL, Redis, Apache, HTTPS
sudo .venv/bin/python manage.py createsuperuser

# Every later release (after pushing from your machine):
cd /var/www/codexa && sudo bash deploy/update.sh
```

`setup.sh` creates the `codexa` MySQL database (utf8mb4) with a generated password, writes `/var/www/codexa/.env` (DEBUG off, new secret key), installs Python packages from `requirements-prod.txt`, migrates, loads reference data (`seed_demo --no-demo`), starts `codexa-web` (Gunicorn on 127.0.0.1:8001), `codexa-worker` and `codexa-beat`, enables the Apache site and gets a Let's Encrypt certificate. Apache serves `/static/` and `/media/` and streams purchased files via `mod_xsendfile` (`DOWNLOAD_BACKEND=x-sendfile`). Add payment, email and AI keys to `.env` afterwards and run `sudo systemctl restart codexa-web codexa-worker`. Logs: `journalctl -u codexa-web -f` and `/var/log/apache2/codexa_error.log`.

## Going to production - checklist

1. `DEBUG=False`, strong `SECRET_KEY`, `ALLOWED_HOSTS`, `CSRF_TRUSTED_ORIGINS`, HTTPS (HSTS is on automatically).
2. PostgreSQL (`DATABASE_URL`) with replicas + PITR backups; Redis for cache/Celery; run `celery worker` and `celery beat`.
3. `STORAGE_BACKEND=s3` (`pip install django-storages[s3]`), a **private** bucket for product files and `DOWNLOAD_BACKEND=s3`, or nginx `internal` location + `x-accel`. Serve `/media/` from a CDN (Cloudflare) and put a WAF in front.
4. Payment credentials: Daraja production keys + passkey, callback URL on HTTPS, register C2B validation/confirmation URLs, B2C initiator credential; Stripe + PayPal webhook secrets.
5. ClamAV daemon (`CLAMD_HOST`), SMTP provider, Africa's Talking SMS, Google OAuth app.
6. Tailwind is loaded from the Play CDN for speed of iteration - compile it with the Tailwind CLI for production.
7. `python manage.py collectstatic`, `python manage.py seed_demo --no-demo` (reference data only), create admins and assign the Reviewers / Finance / Support / Content groups.
8. Monitoring (Sentry, uptime on `/health/`), log shipping, scheduled DB + object storage backups, rotate keys.

## Private attachments, exchange rates, renewals and webhooks

* **Attachments** (tickets, messages, dispute evidence) live in protected storage and are served only via
  `/attachments/<kind>/<id>/`, which re-checks access every time (internal notes hidden from buyers; moderators
  see only reported conversations). Executables and files over 20 MB are refused.
* **Exchange rates** refresh every 6 hours from `EXCHANGE_RATE_URL` (default open.er-api.com, no key). Per-currency
  `markup_percent` and `auto_update` in the admin; moves over 15% are rejected as bad data. Manual: `python manage.py sync_rates`.
* **Membership auto-renewal**: card subscribers are charged off-session with the card saved at checkout (Stripe);
  M-Pesa subscribers get an STK prompt to their saved number; others receive a one-click renewal link. Failed renewals
  move to *past due* with a 3-day grace period (access kept) and up to 3 retries, then expire.
* **Outbound webhooks** (Settings → API): `sale.created`, `refund.created`, `licence.activated`, `licence.revoked`,
  `product.approved`, `product.updated`, `review.created`. HMAC-SHA256 signed (`X-Codexa-Signature: t=…,v1=…`),
  retried at 1 min → 24 h, auto-disabled after 20 consecutive failures, test-ping button, SSRF protection
  (HTTPS only, no private/loopback/metadata addresses in production).

## Systems, apps & plugins

Every item has a **type** (inherited from its category, overridable): *Complete system*, *App*, *Plugin / extension*, *Theme / template*,
*UI kit*, *Creative asset*, *API / SDK*, *AI tool*, *eBook / course* - each with its own storefront at `/systems/`, `/apps/`, `/plugins/`,
`/themes/`, `/ui-kits/`, `/assets/`, `/apis/`, `/ai-tools/`, `/ebooks/`. Items can also be tagged with up to 4 of 15 **industries**
(`/industry/<slug>/`, e.g. Education, Healthcare, Retail & POS, Finance & SACCOs, Hospitality, Real Estate).

* **Business Systems** category: School Management, Hospital & Clinic, POS, ERP, HR & Payroll, Accounting, Property, SACCO & Microfinance,
  Hotel & Booking, Inventory, CRM, LMS, Church & NGO, Logistics, Restaurant, Marketplaces, Pharmacy, Gym.
* **Web & SaaS Apps** and an expanded **Plugins & Extensions** category (WordPress, WooCommerce, Shopify, Laravel, Django, browser, VS Code, Figma).
* Systems/apps carry: modules, user roles, deployment (self-hosted / SaaS), admin panel, mobile app, source code, white-label, multi-organisation,
  public demo logins, and an optional **installation service price** + custom-development flag. Systems must list ≥3 modules; plugins must name the platform they extend.
* Filters for deployment, mobile app, installation service and white-label; search and AI search understand types and industries
  (“hospital management system”, “woocommerce plugin for sms”).
* Demo vendor **Savannah Systems** (`systems@codexa.test`) sells 8 complete systems.

## Competitive features

| # | Feature | Where | Notes |
|---|---|---|---|
| 1 | **AI product assistant** | Vendor › item editor | Drafts description, features, tags, SEO and tech fields from notes + the uploaded ZIP. Vendor reviews before saving. |
| 2 | **AI code review** | Runs on every upload; `/code-review/<file>/` | Static rules (secrets, SQLi/XSS, unsafe deserialisation, TLS off, debug), dependency audit against **OSV.dev**, hygiene metrics, then a Claude review. Grade A–F; buyers see a summary, authors/reviewers see findings. |
| 3 | **Automated documentation** | Generated per version; *Documentation* tab | Install/config/troubleshooting guide from manifests and `.env.example`; Claude writes it when configured. |
| 4 | **Live sandbox demos** | Vendor › item › Sandbox; *Try it in a sandbox* | Signed webhook to the vendor's infra creates a private instance (or a shared demo); per-buyer limits, auto-expiry + destroy call, no personal data sent. |
| 5 | **Compatibility checker** | Item sidebar, `GET /api/v1/products/<slug>/compatibility/?php=8.3` | Composer/npm constraint engine; auto-detected from composer.json, package.json, requirements, pubspec, WordPress headers; authors can override. Remembers the buyer's stack. |
| 6 | **Developer API marketplace** | *Developer APIs & SDKs* category; item type *Hosted API* | Licence key = API key; per-plan monthly quota + rate limit; vendors call `POST /api/v1/metering/authorize/`; buyers see usage meters. |
| 7 | Licence verification API | already built | `/api/v1/licences/verify|activate|deactivate/` |
| 8 | **Update centre** | `/account/updates/` | Compares each item with the version the buyer last downloaded; security releases first, changelogs inline. |
| 9 | **Vendor reputation** | Badges on items/stores; vendor dashboard | 0–100 from Bayesian rating, support response time, refund/dispute rate, sales, update recency, verification. Recomputed daily. |
| 10 | Automated quality checks | upload pipeline | ClamAV + heuristics, archive validation, duplicate detection, dependency audit (above). |
| 11 | **Multi-language** | Footer language switcher | English, Kiswahili, French UI strings (`python manage.py i18n_sync` extracts + compiles, no gettext needed); per-item translations (AI or manual); localized storefront text. |
| 12 | Multi-currency | already built | Live rates every 6 h. |
| 13 | **Storefront customisation** | Vendor › Storefront | Brand colours, hero, announcement bar, layout (grid/showcase/list), pinned items, section order, translations. |
| 14 | **AI marketplace search** | Any descriptive query in the search box | Claude turns “Laravel school system with M-Pesa under $60” into filters; rule-based fallback; constraints relax progressively; interpretations cached. |
| 15 | **Product bundles** | Vendor › Bundles; `/bundle/<slug>/` | Discounted price is allocated across items so commission, earnings and refunds stay exact. |

**Enabling AI:** set `ANTHROPIC_API_KEY` (or sign in with `ant auth login`). Model: `AI_MODEL` (default `claude-opus-5-5`), with server-side refusal fallback enabled. Every call is logged with tokens and estimated cost in *Admin › AI usage logs*; vendors are limited to `AI_DAILY_VENDOR_LIMIT` assistant/docs/translation calls per day and AI search to `AI_SEARCH_PER_IP_HOURLY` per IP. Uploaded code, notes and queries are passed to Claude fenced as untrusted data.

## Known gaps / next steps

* PayPal memberships renew via the emailed link (PayPal vaulting not implemented).
* Webhook DNS is checked before each delivery; for strict DNS-rebinding protection, route deliveries through an egress proxy.
* OpenSearch backend for very large catalogues (the search module is isolated so it can be swapped).
* Native Android/iOS apps (the REST API is ready for them).
* UI translation covers navigation, footer, homepage hero and purchase buttons; wrap the remaining template copy in `{% trans %}` and run `i18n_sync`.
* Hosted-API plans are one-off purchases with a validity period; recurring API billing could reuse the membership renewal engine.
* Sandboxes rely on the vendor's infrastructure (webhook) or a shared demo; Codexa-hosted container sandboxes would need a container platform.

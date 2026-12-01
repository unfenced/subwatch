from datetime import date

from subwatch.config import Config
from subwatch.detect import ACTIVE, DUE, MISSED, POSSIBLE, TRIAL, add_period, detect
from subwatch.emailparse import parse_message

from helpers import make_email

TODAY = date(2026, 12, 1)
CFG = Config()


def parse(*emails):
    return [parse_message(e, "me@example.com") for e in emails]


def by_name(subs):
    return {s.name: s for s in subs}


def test_add_period_clamps_month_end():
    assert add_period(date(2026, 1, 31), "monthly") == date(2026, 2, 28)
    assert add_period(date(2026, 12, 15), "monthly", -15) == date(2025, 9, 15)
    assert add_period(date(2024, 2, 29), "annual") == date(2025, 2, 28)


def test_monthly_from_charge_gaps():
    rs = parse(*[
        make_email("Netflix <info@account.netflix.com>", "Din kvittering fra Netflix", d,
                   "Tak for din betaling.\nI alt: 99,00 kr.")
        for d in [date(2026, 9, 10), date(2026, 10, 10), date(2026, 11, 10)]
    ])
    s = by_name(detect(rs, CFG, TODAY))["Netflix"]
    assert (s.status, s.period, s.next_date) == (ACTIVE, "monthly", date(2026, 12, 10))
    assert (s.amount, s.currency) == (99.0, "DKK")
    assert s.cancel_url and "netflix" in s.cancel_url
    assert s.monthly_cost == 99.0


def test_yearly_plan_with_one_charge_is_active_not_dormant():
    rs = parse(make_email(
        "1Password <billing@1password.com>", "Your 1Password receipt", date(2026, 3, 15),
        "Thanks for renewing your annual subscription.\nTotal: $35.88 USD\n"
        "Your subscription renews on March 15, 2027.",
    ))
    s = by_name(detect(rs, CFG, TODAY))["1Password"]
    assert (s.status, s.period, s.next_date) == (ACTIVE, "annual", date(2027, 3, 15))
    assert s.period_source == "renewal date in email"
    assert round(s.monthly_cost, 2) == 2.99


def test_stripe_merchant_from_subject_and_period_from_wording():
    rs = parse(make_email(
        "Notion Labs <invoice+statements@stripe.com>", "Your receipt from Notion Labs, Inc. #2345-6789",
        date(2026, 7, 1), html="<p>Notion Plus — billed yearly</p><p>Amount paid</p><td>€96,00</td>",
    ))
    s = by_name(detect(rs, CFG, TODAY))["Notion Labs"]
    assert (s.status, s.period, s.next_date, s.currency) == (ACTIVE, "annual", date(2027, 7, 1), "EUR")
    assert s.key == "stripe.com:notion labs"


def test_paypal_merchants_are_kept_apart():
    def pp(merchant, d, amount):
        return make_email("PayPal <service@paypal.dk>", f"Kvittering for din betaling til {merchant}", d,
                          f"Du har betalt {amount} til {merchant}.\nI alt {amount}\nAbonnement")
    rs = parse(
        pp("Proton AG", date(2026, 10, 3), "€4,99"), pp("Proton AG", date(2026, 11, 3), "€4,99"),
        pp("Mullvad VPN", date(2026, 11, 20), "€5,00"),
    )
    subs = by_name(detect(rs, CFG, TODAY))
    assert subs["Proton"].status == ACTIVE and subs["Proton"].next_date == date(2026, 12, 3)
    assert subs["Mullvad VPN"].status == POSSIBLE


def test_apple_receipts_split_by_price():
    def apple(d, amount):
        return make_email("Apple <no_reply@email.apple.com>", "Your receipt from Apple.", d,
                          f"Subscription\nRenews automatically\nTotal {amount}")
    rs = parse(
        apple(date(2026, 10, 5), "39,00 kr."), apple(date(2026, 11, 5), "39,00 kr."),
        apple(date(2026, 9, 20), "59,00 kr."), apple(date(2026, 10, 20), "59,00 kr."),
        apple(date(2026, 11, 20), "59,00 kr."),
    )
    subs = [s for s in detect(rs, CFG, TODAY) if s.key.startswith("apple.com")]
    assert sorted((s.amount, s.next_date) for s in subs) == [
        (39.0, date(2026, 12, 5)), (59.0, date(2026, 12, 20)),
    ]


def test_trial_shows_end_date():
    rs = parse(make_email(
        "Readwise <hello@readwise.io>", "Your Readwise trial has started", date(2026, 11, 20),
        "Your free trial ends on December 20, 2026. After that it's $9.99/month.",
    ))
    s = by_name(detect(rs, CFG, TODAY))["Readwise"]
    assert (s.status, s.next_date) == (TRIAL, date(2026, 12, 20))


def test_missed_and_due():
    spotify = [
        make_email("Spotify <no-reply@spotify.com>", "Your Spotify Premium receipt", d, "Total 109,00 kr.")
        for d in [date(2026, 5, 2), date(2026, 6, 2), date(2026, 7, 2)]
    ]
    gym = [
        make_email("Fitness <billing@fitnessworld.dk>", "Faktura: dit medlemskab", d, "Beløb 299,00 kr")
        for d in [date(2026, 9, 28), date(2026, 10, 28)]
    ]
    subs = by_name(detect(parse(*spotify, *gym), CFG, TODAY))
    assert subs["Spotify"].status == MISSED
    assert subs["Fitness"].status == DUE and subs["Fitness"].next_date == date(2026, 11, 28)


def test_shopping_is_not_a_subscription():
    rs = parse(*[
        make_email("Webshop <orders@coolblue.nl>", "Bevestiging van je bestelling, factuur", d, f"Totaal € {a}")
        for d, a in [(date(2026, 8, 1), "12,00"), (date(2026, 9, 1), "349,00"), (date(2026, 10, 1), "59,95")]
    ])
    assert detect(rs, CFG, TODAY) == []


def test_exclusions_and_overrides():
    cfg = Config(overrides={"netflix.com": {"name": "Netflix (family)", "period": "annual"}})
    rs = parse(
        make_email("Netflix <info@netflix.com>", "Your receipt", date(2026, 11, 10), "Total $15.49"),
        make_email("Uber <noreply@uber.com>", "Your Tuesday trip receipt", date(2026, 11, 11), "Total €23,10"),
        make_email("Shop <x@shop.com>", "Your refund receipt", date(2026, 11, 12), "Total €10,00 subscription"),
    )
    subs = detect(rs, cfg, TODAY)
    assert [s.name for s in subs] == ["Netflix (family)"]
    assert subs[0].period == "annual" and subs[0].next_date == date(2027, 11, 10)


def test_manual_entries_roll_forward():
    cfg = Config(manual=[{"name": "Domain", "amount": 15.0, "currency": "EUR", "period": "annual", "next": "2025-03-01"}])
    s = detect([], cfg, TODAY)[0]
    assert s.next_date == date(2027, 3, 1)


def test_duplicate_invoice_and_receipt_count_once():
    rs = parse(
        make_email("Acme <billing@acme.io>", "Invoice for your subscription", date(2026, 10, 1), "Total $20.00"),
        make_email("Acme <billing@acme.io>", "Receipt for your subscription", date(2026, 10, 2), "Total $20.00"),
        make_email("Acme <billing@acme.io>", "Invoice for your subscription", date(2026, 11, 1), "Total $20.00"),
    )
    s = detect(rs, CFG, TODAY)[0]
    assert s.period == "monthly" and s.next_date == date(2026, 12, 1)

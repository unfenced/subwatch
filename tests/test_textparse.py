from datetime import date

import pytest

from subwatch.textparse import (
    find_amounts,
    find_dates,
    find_renewal_date,
    find_trial_end,
    html_to_text,
    period_hint,
    pick_amount,
)


@pytest.mark.parametrize(
    "text,amount,currency",
    [
        ("Total: $12.99", 12.99, "USD"),
        ("Total 1,234.56 USD", 1234.56, "USD"),
        ("I alt: 79,00 kr.", 79.0, "KR"),
        ("Beløb kr. 1.299,00", 1299.0, "KR"),
        ("Totaal € 9,99", 9.99, "EUR"),
        ("Amount: EUR 1.234,50", 1234.5, "EUR"),
        ("Pris: 129 kr/md", 129.0, "KR"),
        ("Total £4.49", 4.49, "GBP"),
        ("Charged US$20.00", 20.0, "USD"),
        ("99 DKK per month", 99.0, "DKK"),
        ("Total 2 499,00 kr", 2499.0, "KR"),
    ],
)
def test_amounts(text, amount, currency):
    found = find_amounts(text)
    assert found, text
    assert found[0].amount == pytest.approx(amount)
    assert found[0].currency == currency


def test_no_amount_in_plain_numbers_or_words():
    assert find_amounts("Order 12345 shipped in 3 days to krogsgade 12") == []


def test_pick_amount_prefers_total_over_subtotal():
    body = "Subtotal $10.00\nTax $2.50\nTotal $12.50\nThanks"
    assert pick_amount("Your receipt", body).amount == 12.5


def test_pick_amount_resolves_kr():
    assert pick_amount("Kvittering", "I alt 79,00 kr.", kr_currency="DKK").currency == "DKK"
    assert pick_amount("Kvitto", "Totalt 79,00 kr", kr_currency="SEK").currency == "SEK"


@pytest.mark.parametrize(
    "text,expected",
    [
        ("renews on January 14, 2027", date(2027, 1, 14)),
        ("renews on Jan. 4 2027", date(2027, 1, 4)),
        ("fornyes den 14. januar 2027", date(2027, 1, 14)),
        ("wordt verlengd op 3 maart 2027", date(2027, 3, 3)),
        ("next billing date 2027-02-01", date(2027, 2, 1)),
        ("næste betaling 14.01.2027", date(2027, 1, 14)),
        ("on 25/01/2027", date(2027, 1, 25)),
    ],
)
def test_dates(text, expected):
    assert find_dates(text)[0][1] == expected


def test_ambiguous_numeric_dates_follow_currency_hint():
    assert find_dates("02/03/2027")[0][1] == date(2027, 3, 2)
    assert find_dates("02/03/2027", us_order=True)[0][1] == date(2027, 2, 3)


def test_renewal_date_must_follow_the_email():
    sent = date(2026, 6, 1)
    text = "Paid on May 30, 2026. Your plan renews on June 30, 2026."
    assert find_renewal_date(text, sent) == date(2026, 6, 30)
    assert find_renewal_date("renewed on May 1, 2026", sent) is None


def test_trial_end():
    sent = date(2026, 11, 20)
    text = "Your free trial ends on December 4, 2026. After that you'll be charged $9.99/month."
    assert find_trial_end("Welcome to Pro", text, sent) == date(2026, 12, 4)
    da = "Din prøveperiode udløber 4. december 2026."
    assert find_trial_end("Velkommen", da, sent) == date(2026, 12, 4)


def test_period_hint():
    assert period_hint("Your annual plan", "") == "annual"
    assert period_hint("Kvittering", "Abonnement: 99 kr pr. måned") == "monthly"
    assert period_hint("Receipt", "") is None


def test_html_to_text():
    html = "<html><head><style>p{}</style></head><body><p>Total</p><td>&euro;9,99</td><script>x</script></body></html>"
    text = html_to_text(html)
    assert "Total" in text and "€9,99" in text and "x" not in text and "p{}" not in text

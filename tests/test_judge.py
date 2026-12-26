"""Counterexamples where vocabulary overlap alone can be misleading."""

import pytest

from app.judge import case_passes, judge


@pytest.mark.parametrize("gold,answer", [
    ("Returns within 30 days.", "Returns within 300 days."),
    ("Shipping costs $6.99.", "Shipping costs $9.99."),
    ("Shipping costs $6.99.", "Shipping costs money."),
    ("Students get 10% off.", "Students get 10 dollars off."),
    ("Delivery takes 5-8 business days.", "Delivery takes 5-9 business days."),
    ("It is in stock.", "It is out of stock."),
    ("It is out of stock.", "It is in stock."),
    ("The book is available.", "The book isn't available."),
    ("Yes, we ship abroad.", "No, we ship abroad."),
    ("You can return the book.", "You cannot return the book."),
])
def test_wrong_or_missing_key_fact_fails_despite_high_overlap(gold, answer):
    scores = judge("Bookstore policy?", gold, answer)
    assert scores["accuracy"] == 0
    assert not case_passes(scores)


@pytest.mark.parametrize("gold,answer", [
    ("Shipping costs $6.00.", "Shipping costs $6."),
    ("Students get 10% off.", "Students get 10 percent off."),
    ("Delivery takes 5-8 business days.", "Delivery takes 5 to 8 business days."),
    ("Yes", "Yes!"),
    ("No", "No."),
    ("$12.99", "$12.99"),
])
def test_correct_short_and_equivalent_answers_pass(gold, answer):
    assert case_passes(judge("What does the bookstore offer international customers?", gold, answer))

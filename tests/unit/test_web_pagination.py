"""The small helpers behind the web page's paging: the page-size menu, the sort menu, and the
addresses of the Previous and Next links."""

import pytest

from app.domain import Ordering
from app.web.views import DEFAULT_PER_PAGE, PER_PAGE_STEPS, SORT_OPTIONS, parse_ordering, parse_per_page, window_url


def test_the_page_sizes_start_at_5_then_10_then_go_up_by_ten():
    assert PER_PAGE_STEPS[:3] == [5, 10, 20] and PER_PAGE_STEPS[-1] == 100
    assert all(b - a == 10 for a, b in zip(PER_PAGE_STEPS[1:], PER_PAGE_STEPS[2:], strict=False))
    assert DEFAULT_PER_PAGE == 5


@pytest.mark.parametrize("text, expected", [("5", 5), ("10", 10), ("100", 100), ("", 5), ("abc", 5), ("7", 5), ("0", 5), ("-10", 5), ("5000", 5), ("10.5", 5)])
def test_parse_per_page_only_accepts_the_sizes_in_the_menu(text, expected):
    assert parse_per_page(text) == expected


def test_every_sort_menu_choice_has_an_ordering():
    names = {parse_ordering(value).name for value, _label in SORT_OPTIONS}
    assert len(names) == len(SORT_OPTIONS)


@pytest.mark.parametrize(
    "sort, expected",
    [("dueDate:asc", Ordering("due_date")), ("createdAt:asc", Ordering("created_at")), ("status:asc", Ordering("status")), ("createdAt:desc", Ordering("created_at", True))],
)
def test_parse_ordering(sort, expected):
    assert parse_ordering(sort) == expected


@pytest.mark.parametrize("sort", ["", "nonsense", "title", "title:desc", "dueDate:sideways"])
def test_an_unknown_sort_means_newest_first(sort):
    assert parse_ordering(sort) == Ordering("created_at", True)


def test_a_link_with_nothing_special_is_just_the_page():
    assert window_url("", "", "createdAt:desc", 5) == "/app"


def test_a_link_keeps_the_filter_search_sort_size_and_cursor():
    url = window_url("todo", "a&b", "title:asc", 20, after="abc")
    assert url == "/app?status=todo&q=a%26b&sort=title%3Aasc&per_page=20&after=abc"
    assert window_url("", "", "createdAt:desc", 5, before="xyz") == "/app?before=xyz"

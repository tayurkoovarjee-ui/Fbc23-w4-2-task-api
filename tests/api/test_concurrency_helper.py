"""Do the concurrency tests really send requests at the same moment?

The brief asks for this to be checked, not assumed. These tests look at the server side: how many
requests it was working on at once."""

from tests.api.concurrency import fire_together
from tests.api.helpers import sign_in


def test_the_requests_really_overlap_on_the_server(client):
    h = sign_in(client)
    client.flight.peak = 0
    responses = fire_together([lambda: client.get("/tasks/summary", headers=h) for _ in range(25)])
    assert all(r.status_code == 200 for r in responses)
    # Sent one after another, the peak would be 1. Several at once means they were in flight together.
    assert client.flight.peak >= 5, f"only {client.flight.peak} requests were in progress at the same time"


def test_fire_together_returns_the_results_in_the_order_of_the_calls():
    assert fire_together([lambda n=n: n * 2 for n in range(10)]) == [0, 2, 4, 6, 8, 10, 12, 14, 16, 18]

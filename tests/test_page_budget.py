"""Every page of the four apps answers within the core's time budget (#278).

The core (v0.21.0, alaorneto/skeleton#1170) holds every page, in the core and in the apps, to
``SKELETON_REQUEST_BUDGET_MS`` (300 ms by default) on the server. In production a page over it
leaves ``http.slow_request`` in the log; ``skeleton.W062`` catches before a view that calls the
agent or ``outbound_http`` while drawing a page. Neither sees a slow query of an app before a person
feels it, so this test measures the pages here.

The clinic gets the demonstration data of ``tools/demo_data.py`` (professionals, 40 patients, two
weeks of agenda, encounters and charges). Then each person of the clinic opens the home page and the
configuration of each app and follows their links and redirects, as far as they go inside the four apps. A *page*
is what the core counts: a ``GET`` answered with HTML that is not a region asked by ``site.js``. One
URL of each route is measured per person: requested once to warm up, then ``REPEAT`` times, and the
median must stay within the budget. A route over it is measured once more before it counts, so a
passing hiccup of the machine does not fail the test. The search page and palette run the suite's
signals on POST, outside the crawl, so we measure both explicitly with the same demo data (#393, #394).
The organization's home (#460) is a page of the core with the boxes of the apps: we measure it too, and
each deferred box in its own request, which the person also waits for. The pages of an encounter hang from a
draft, an order or a collection that the demonstration data does not have: a second test opens them by
address, on the full chart of ``tests/clinical_day.py`` (#464).

Time is measured only with the machine to itself: under ``pytest -n`` the test is skipped, and the
CI runs it alone after the suite (``.github/workflows/ci.yml``).

What may take longer never runs in the page: it goes to a deferred region (``render_fragment``), an
operation with a status route, a ``POST`` that starts a job, or a job (``AGENTS.md``,
``docs/interface.md``).
"""

from __future__ import annotations

import importlib.util
import os
import re
import statistics
import time
from collections import deque
from collections.abc import Callable
from datetime import date, datetime
from datetime import time as clock
from functools import partial
from html import unescape
from html.parser import HTMLParser
from pathlib import Path
from typing import Any
from unittest import mock
from urllib.parse import urldefrag, urlsplit

import pytest
from django.conf import settings
from django.http import HttpResponse
from django.test import Client
from django.urls import Resolver404, resolve, reverse

from .clinical_day import prepare_day
from .journey import set_up_containers

ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location("demo_data", ROOT / "tools" / "demo_data.py")
demo = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(demo)

APPS = ("med_patients", "med_scheduling", "med_records", "med_finance")
# Where the crawl starts: the home of each app (its menu entry), the hub of its configuration and
# the clinic setup assistant (both reached from Configurações → Apps, a page of the core).
STARTS = (
    "med_patients:list",
    "med_scheduling:home",
    "med_records:home",
    "med_finance:home",
    *(f"{app}:settings" for app in APPS),
    "med_patients:clinic_setup",
)
PEOPLE = ("reception", "doctor", "finance", "admin")
# The core's default; SKELETON_REQUEST_BUDGET_MS changes it (deployment guide of the core).
DEFAULT_BUDGET_MS = 300
REPEAT = 3
FRAGMENT_HEADER = "X-Skeleton-Fragment"

pytestmark = pytest.mark.skipif(
    bool(os.environ.get("PYTEST_XDIST_WORKER")),
    reason="Time is measured with the machine to itself: run this file without -n.",
)

# Routes measured over the budget, or within 15% of it, each with the issue that brings it back under
# with room to spare. The list only shrinks: a route leaves it with the change that makes it fast, and
# a route not listed here fails the test. Empty since core v0.24.0 and #283 (the patient pages, the
# desk and the setups no longer re-read the patient, the archives, the practice and the setup state).
KNOWN_OVER: dict[str, int] = {}
# Shown with ``pytest -s``: every page above this share of the budget, for the evidence of a change.
REPORT_SHARE = 0.8


# The views of the exams in the chart, and the address of a region that ``site.js`` asks for.
LAB_VIEWS = ("evolution", "orders", "results", "reports")
REGION = re.compile(r'data-deferred-url="([^"]+)"')


class _Links(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.hrefs: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        href = dict(attrs).get("href")
        if tag == "a" and href:
            self.hrefs.append(href)


def budget_ms() -> int:
    return int(getattr(settings, "SKELETON_REQUEST_BUDGET_MS", DEFAULT_BUDGET_MS))


def app_route(path: str) -> str | None:
    """The route name of ``path`` when it is a page of one of the four apps."""
    try:
        match = resolve(urlsplit(path).path)
    except Resolver404:
        return None
    return match.view_name if match.namespace.split(":")[0] in APPS else None


def links(response) -> list[str]:
    parser = _Links()
    parser.feed(response.content.decode())
    hrefs = (urldefrag(href)[0] for href in parser.hrefs)
    return [href for href in hrefs if href.startswith("/") and not href.startswith("//")]


def is_page(response) -> bool:
    return (
        response.status_code == 200
        and response.get("Content-Type", "").startswith("text/html")
        and response.get(FRAGMENT_HEADER) != "1"
    )


def median_ms(request: Callable[[], HttpResponse]) -> float:
    timings = []
    for _ in range(REPEAT):
        started = time.perf_counter()
        response = request()
        timings.append((time.perf_counter() - started) * 1000)
        assert response.status_code == 200
    return statistics.median(timings)


def measured_ms(request: Callable[[], HttpResponse]) -> float:
    elapsed = median_ms(request)
    if elapsed > budget_ms():
        elapsed = min(elapsed, median_ms(request))
    return elapsed


def crawl(user, organization_id) -> dict[str, float]:
    """The median of each route the person reaches from the starting pages (one URL per route)."""
    client = Client()
    client.force_login(user)
    queue = deque(reverse(start, kwargs={"organization_id": organization_id}) for start in STARTS)
    seen: set[str] = set()
    timings: dict[str, float] = {}
    while queue:
        path = queue.popleft()
        route = app_route(path)
        if path in seen or route is None or route in timings:
            continue
        seen.add(path)
        response = client.get(path)
        if response.status_code == 302:
            # An entry that takes the person to the page of their routine (#464), or to the first tab they open.
            queue.append(urldefrag(response["Location"])[0])
        if not is_page(response):
            continue
        timings[route] = measured_ms(partial(client.get, path))
        queue.extend(links(response))
    for route in ("web:search", "web:search-palette"):
        path = reverse(route, kwargs={"organization_id": organization_id})
        search = partial(client.post, path, {"q": "Almeida"})
        response = search()
        assert response.status_code == 200 and b"Pacientes" in response.content and b"Almeida" in response.content
        timings[route] = measured_ms(search)
    home = reverse("web:dashboard", kwargs={"organization_id": organization_id})
    timings["web:dashboard"] = measured_ms(partial(client.get, home))
    boxes = dict.fromkeys(re.findall(r"dashboard/widgets/(med_[a-z0-9_.]+)/", client.get(home).content.decode()))
    assert boxes, "The home has no box of the apps."
    for name in boxes:
        path = reverse("web:dashboard-widget", kwargs={"organization_id": organization_id, "name": name})
        timings[f"web:dashboard-widget {name}"] = measured_ms(partial(client.get, path, headers={FRAGMENT_HEADER: "1"}))
    return timings


def early(today: date) -> Any:
    """Early on the day: the arrivals of the queue are registered on their day (#205)."""
    return mock.patch("django.utils.timezone.now", return_value=datetime.combine(today, clock(7), tzinfo=demo.SP))


@pytest.fixture
def today(clinic) -> date:
    """The clinic with the demonstration data, whose queue is of this day."""
    side = clinic.a
    set_up_containers(clinic, side)
    day = datetime.now(demo.SP).date()
    with early(day):
        demo.run(side.organization, side.admin, confirm=True, today=day)
    return day


def test_every_page_of_the_apps_answers_within_the_budget(clinic, today):
    side = clinic.a
    budget = budget_ms()
    reached: dict[str, set[str]] = {}
    timings: list[tuple[float, str, str]] = []
    for person in PEOPLE:
        for route, elapsed in crawl(getattr(side, person), side.pk).items():
            reached.setdefault(route.split(":")[0], set()).add(route)
            timings.append((elapsed, person, route))
    timings.sort(reverse=True)
    for ms, person, route in timings:
        if route.startswith(("web:search", "web:dashboard")):
            print(f"{ms:6.1f} ms  {person} {route}")
    print(
        f"{len(timings)} pages (route x person); medians above {REPORT_SHARE:.0%} of {budget} ms:",
        *(
            f"{ms:6.1f} ms  {person} {route}{' (known)' if route in KNOWN_OVER else ''}"
            for ms, person, route in timings
            if ms > budget * REPORT_SHARE
        ),
        sep="\n",
    )

    # The crawl reached the routine and the settings of every app: an empty crawl proves nothing.
    for app in APPS:
        assert len(reached.get(app, ())) >= 5, (app, sorted(reached.get(app, ())))
        assert any(":settings" in route for route in reached[app]), app
    over = [
        f"{person} {route}: {ms:.0f} ms" for ms, person, route in timings if ms > budget and route not in KNOWN_OVER
    ]
    assert not over, f"Pages over the {budget} ms budget:\n" + "\n".join(over)


def test_the_pages_of_an_encounter_answer_within_the_budget(clinic, today):
    """What a doctor has open all day (#464): the encounter, its documents, the orders and the results."""
    side = clinic.a
    with early(today):
        day = prepare_day(clinic, side, today)
    pages = (
        ("med_patients:detail", day.patient, ""),
        ("med_records:patient_section", day.patient, ""),
        *(("med_records:patient_labs", day.patient, f"?view={view}") for view in LAB_VIEWS),
        ("med_records:lists", day.chart, ""),
        ("med_records:encounter_new", day.chart, ""),
        ("med_records:document_new", day.chart, ""),
        ("med_records:lab_results_new", day.chart, ""),
        ("med_records:encounter", day.signed, ""),
        ("med_records:encounter_edit", day.draft, ""),
        ("med_records:encounter_edit", day.draft, "?add=med_records.evolution"),
        ("med_records:encounter_sign", day.draft, ""),
        ("med_records:document", day.document, ""),
        ("med_records:document_edit", day.document_draft, ""),
        ("med_records:document_issue", day.document_draft, ""),
        ("med_records:lab_order", day.order, ""),
        ("med_records:lab_order_edit", day.order_draft, ""),
        ("med_records:lab_order_issue", day.order_draft, ""),
        ("med_records:lab_results", day.results, ""),
        ("med_records:lab_results_edit", day.results_draft, ""),
        ("med_records:lab_results_confirm", day.results_draft, ""),
    )
    client = Client()
    client.force_login(side.doctor)
    timings = []
    regions: dict[str, str] = {}
    for route, record_id, query in pages:
        path = reverse(route, args=(side.pk, record_id)) + query
        response = client.get(path)
        assert is_page(response), (route, query, response.status_code)
        timings.append((measured_ms(partial(client.get, path)), f"{route}{query}"))
        for source in REGION.findall(response.content.decode()):
            regions[unescape(source)] = f"{route}{query}"
    # What comes after the page is also waited for: each deferred region, in its own request.
    for source, page in regions.items():
        elapsed = measured_ms(partial(client.get, source, headers={FRAGMENT_HEADER: "1"}))
        timings.append((elapsed, f"region {resolve(urlsplit(source).path).view_name} of {page}"))
    assert any("encounter_previous" in name for _, name in timings), sorted(regions)
    timings.sort(reverse=True)
    print(*(f"{ms:6.1f} ms  doctor {name}" for ms, name in timings), sep="\n")
    over = [f"{name}: {ms:.0f} ms" for ms, name in timings if ms > budget_ms()]
    assert not over, f"Pages over the {budget_ms()} ms budget:\n" + "\n".join(over)

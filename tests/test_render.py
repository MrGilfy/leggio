# SPDX-License-Identifier: GPL-3.0-or-later
"""The render queue: what is rendered in advance, and in which order."""

from __future__ import annotations

import threading

import pytest

pytest.importorskip("cairo")
pytest.importorskip("gi")

from leggio import render  # noqa: E402
from leggio.render import PRELOAD_SHARE, RenderService, make_key  # noqa: E402

SIZE = 100
PAGE_BYTES = SIZE * SIZE * 4


def key(page, size=SIZE):
    return make_key("score.pdf", page, size, size, 0, None)


class FakeDocument:
    """Notes the pages it renders; page 0 blocks until `gate` opens, so a
    test can queue work behind it."""

    def __init__(self):
        self.rendered = []
        self.gate = threading.Event()
        self.started = threading.Event()

    def get_page(self, number):
        document = self

        class Page:
            def get_size(self):
                return (100.0, 100.0)

            def render(self, _ctx):
                if number == 0:
                    document.started.set()
                    assert document.gate.wait(5)
                document.rendered.append(number)

        return Page()


@pytest.fixture
def document(monkeypatch):
    document = FakeDocument()
    monkeypatch.setattr(render, "open_document", lambda _path: document)
    # No main loop here, and nothing to redraw.
    monkeypatch.setattr(render.GLib, "idle_add", lambda *_args: 0)
    return document


@pytest.fixture
def service(document):
    service = RenderService(max_bytes=100 * PAGE_BYTES)
    service.request(key(0), None)
    assert document.started.wait(5)
    yield service
    document.gate.set()
    service.shutdown()


def finish(service, document):
    """Let the queue run dry; the last page asked for marks the end."""
    service.request(key(99), None, priority=9)
    document.gate.set()
    for _ in range(500):
        if service.cache.get(key(99)) is not None:
            break
        threading.Event().wait(0.01)
    assert document.rendered[0] == 0 and document.rendered[-1] == 99
    assert not service._pending or list(service._pending) == [key(99)]
    return document.rendered[1:-1]


def test_prefetch_renders_the_nearest_pages_first(service, document):
    service.prefetch([key(6), key(4), key(7), key(3)], None)
    assert finish(service, document) == [6, 4, 7, 3]


def test_a_page_turned_to_overtakes_the_prefetched_ones(service, document):
    service.prefetch([key(1), key(2), key(3)], None)
    assert service.request(key(3), None) is None
    assert finish(service, document) == [3, 1, 2]


def test_pages_left_behind_are_not_rendered(service, document):
    service.prefetch([key(1), key(2), key(3)], None)
    service.prefetch([key(3), key(4)], None)
    assert finish(service, document) == [3, 4]


def test_a_dropped_page_can_be_asked_for_again(service, document):
    service.prefetch([key(1)], None)
    service.prefetch([], None)
    service.prefetch([key(1)], None)
    assert finish(service, document) == [1]


def test_a_page_queued_before_a_resize_can_be_asked_for_after_it(
    service, document
):
    service.request(key(1), None)
    service.invalidate()
    service.request(key(1), None)
    service.request(key(2), None)
    assert finish(service, document) == [1, 2]


def test_prefetch_stops_at_its_share_of_the_cache(document):
    service = RenderService(max_bytes=10 * PAGE_BYTES)
    keys = [key(page) for page in range(1, 21)]
    shown = [key(50), key(51)]
    fits = service.prefetch(keys, None, shown=shown)
    service.shutdown()
    assert fits == keys[:int(10 * PRELOAD_SHARE) - 2]


def test_nothing_is_prefetched_when_the_screen_needs_the_cache(document):
    service = RenderService(max_bytes=10 * PAGE_BYTES)
    assert service.prefetch([key(1)], None, shown=[key(2, size=300)]) == []
    service.shutdown()

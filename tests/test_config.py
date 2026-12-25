# SPDX-License-Identifier: GPL-3.0-or-later
"""Viewer settings: what the preferences offer and what reaches the file."""

from leggio.config import (
    DEFAULTS,
    MAX_PRELOAD_PAGES,
    Config,
    clamp_preload,
    preload_choices,
    preload_label,
    timeout_choices,
    timeout_label,
)


def test_the_default_timeout_is_offered():
    default = DEFAULTS["viewer"]["overlay_timeout"]
    assert default == 4.0
    assert timeout_choices(default) == [2.0, 4.0, 6.0, 10.0, 20.0, 0.0]


def test_a_timeout_from_the_config_file_is_kept_as_a_choice():
    assert timeout_choices(7.5) == [2.0, 4.0, 6.0, 7.5, 10.0, 20.0, 0.0]
    assert timeout_choices(-1.0)[-1] == 0.0


def test_timeout_labels():
    assert [timeout_label(s) for s in (1.0, 4.0, 7.5, 0.0)] == [
        "1 second", "4 seconds", "7.5 seconds", "Until I tap again",
    ]


def test_until_i_tap_again_survives_saving(tmp_path):
    path = tmp_path / "config.toml"
    config = Config.load(path)
    config.set("viewer", "overlay_timeout", 0.0)
    config.save()
    assert Config.load(path).get("viewer", "overlay_timeout") == 0.0


def test_the_default_preload_is_offered():
    assert DEFAULTS["viewer"]["preload_pages"] in preload_choices(2)
    assert preload_choices(2) == [0, 1, 2, 3, 5, 10]


def test_a_preload_from_the_config_file_is_kept_but_capped():
    assert preload_choices(4) == [0, 1, 2, 3, 4, 5, 10]
    assert clamp_preload(500) == MAX_PRELOAD_PAGES
    assert clamp_preload(-3) == 0


def test_preload_labels():
    assert [preload_label(n) for n in (0, 1, 5)] == ["Off", "1 page", "5 pages"]

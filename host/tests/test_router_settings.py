"""The model router's menu-bar handlers: the switch, the typed names and the
private client-key file (`docs/local-model.md`, *The model router*)."""

import json
import logging
import os
import stat
from types import SimpleNamespace

import pytest

from dark_army_daemon import paths


@pytest.fixture
def app(tmp_path, monkeypatch):
    from dark_army_menubar import app as A
    monkeypatch.setattr(paths, "ROUTER_SETTINGS_PATH",
                        tmp_path / "router-settings.json")
    monkeypatch.setattr(paths, "ensure_state_dir", lambda: None)
    saved: list = []
    monkeypatch.setattr(A, "save_preferences",
                        lambda updates=None: saved.append(updates))
    calls: list = []
    instance = object.__new__(A.BobCompanionApp)
    instance._settings = {}
    instance._loop = None
    instance._daemon = SimpleNamespace(
        set_model_router=lambda *a: calls.append(a))
    return instance, saved, calls, tmp_path / "router-settings.json"


def test_the_actions_are_panel_actions():
    from dark_army_menubar import app as A
    for name in ("set_model_router", "set_model_router_models",
                 "set_model_router_key"):
        assert name in A.BobCompanionApp.PANEL_ACTIONS


def test_the_switch_is_stored_and_handed_to_the_daemon(app):
    a, saved, calls, _ = app
    a._set_model_router(True)
    assert a._settings["model_router_enabled"] is True
    assert saved == [{"model_router_enabled": True}]
    assert calls[-1][0] is True
    a._set_model_router("yes")  # not a bool: off
    assert a._settings["model_router_enabled"] is False


def test_typed_names_are_filtered(app):
    a, saved, calls, _ = app
    a._set_model_router_models("good/one, bad name\nsecond,good/one")
    assert a._settings["model_router_models"] == ["good/one", "second"]
    a._set_model_router_models(["x", 5, "-y"])
    assert a._settings["model_router_models"] == ["x"]
    a._set_model_router_models({"not": "a list"})
    assert a._settings["model_router_models"] == []


def test_the_key_file_is_private_and_holds_the_env_body(app):
    a, _saved, calls, path = app
    a._set_model_router_key("sk-router-12345")
    assert json.loads(path.read_text()) == {
        "env": {"ANTHROPIC_AUTH_TOKEN": "sk-router-12345"},
        "skillOverrides": {"auto-mode-setup": "off"}}
    assert stat.S_IMODE(os.stat(path).st_mode) == 0o600
    assert calls[-1][2] is True
    a._set_model_router_key("")
    assert not path.exists()
    assert calls[-1][2] is False
    a._set_model_router_key("")  # deleting nothing is fine


def test_a_bad_key_is_refused_and_never_logged(app, caplog):
    a, _saved, _calls, path = app
    with caplog.at_level(logging.DEBUG):
        a._set_model_router_key("has a space inside")
        a._set_model_router_key("short")
    assert not path.exists()
    assert "has a space" not in caplog.text and "short" not in caplog.text
    assert caplog.text


def test_a_good_key_is_never_logged(app, caplog):
    a, *_ = app
    with caplog.at_level(logging.DEBUG):
        a._set_model_router_key("sk-router-12345")
    assert "sk-router-12345" not in caplog.text


def test_the_key_file_is_a_private_file():
    assert paths.ROUTER_SETTINGS_PATH.name == "router-settings.json"
    assert paths.ROUTER_SETTINGS_PATH.name in paths._PRIVATE_FILES


def test_the_preferences_have_defaults_and_load_tolerantly():
    from dark_army_menubar import preferences
    assert preferences.DEFAULTS["model_router_enabled"] is False
    assert preferences.DEFAULTS["model_router_models"] == []
    from dark_army_menubar import app as A
    assert A._router_names(7) == [] and A._router_names(None) == []


def test_the_key_presence_helper_reads_the_file(app):
    from dark_army_menubar import app as A
    _a, _s, _c, path = app
    assert A._router_key_present() is False
    path.write_text("{}")
    assert A._router_key_present() is True


def test_the_key_file_is_written_exclusively_with_a_random_name(app, monkeypatch):
    a, _saved, _calls, path = app
    flags = []
    real_open = os.open

    def spy(p, f, mode=0o777, **kw):
        flags.append((str(p), f, mode))
        return real_open(p, f, mode, **kw)

    monkeypatch.setattr(os, "open", spy)
    a._set_model_router_key("sk-router-12345")
    a._set_model_router_key("sk-router-67890")
    temps = [x for x in flags if x[0].endswith(".tmp")]
    assert len(temps) == 2 and temps[0][0] != temps[1][0]
    for _p, f, mode in temps:
        assert f & os.O_EXCL and f & os.O_CREAT and mode == 0o600
        assert not f & os.O_TRUNC
    assert not [x for x in os.listdir(path.parent) if x.endswith(".tmp")]


def test_a_failed_key_write_leaves_no_temp_file(app, monkeypatch):
    a, _saved, _calls, path = app

    def boom(*_a, **_k):
        raise OSError("disk")

    monkeypatch.setattr(os, "replace", boom)
    a._set_model_router_key("sk-router-12345")
    assert not path.exists()
    assert not [x for x in os.listdir(path.parent) if x.endswith(".tmp")]

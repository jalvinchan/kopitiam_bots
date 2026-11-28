"""Tests for kopitiam: config. No network."""

def test_merge_config_tables_merge_lists_and_scalars_replace():
    from kopitiam.config import merge_config
    base = {"settings": {"a": 1, "b": [1, 2], "c": "x"}, "other": 5}
    out = merge_config(base, {"settings": {"b": [9], "c": "y"}})
    assert out == {"settings": {"a": 1, "b": [9], "c": "y"}, "other": 5}
    assert base["settings"]["b"] == [1, 2]  # inputs not changed


def test_merge_config_character_overrides_one_field_by_id():
    from kopitiam.config import merge_config
    base = {"characters": [{"id": "a", "name": "A", "x": 1}, {"id": "b", "name": "B"}]}
    out = merge_config(base, {"characters": [{"id": "b", "name": "Bee"}]})
    assert out["characters"] == [{"id": "a", "name": "A", "x": 1}, {"id": "b", "name": "Bee"}]


def test_load_config_missing_local_file_gives_defaults(tmp_path):
    from kopitiam.config import load_config
    (tmp_path / "config.toml").write_text('[settings]\nreactions = true\n', encoding="utf-8")
    assert load_config(tmp_path / "config.toml", tmp_path / "config.local.toml") == {"settings": {"reactions": True}}


def test_load_config_local_overrides_nested_value(tmp_path, caplog):
    from kopitiam.config import load_config
    (tmp_path / "config.toml").write_text('[settings]\nreactions = true\nids = [1]\nkeep = 3\n', encoding="utf-8")
    (tmp_path / "config.local.toml").write_text('[settings]\nreactions = false\nids = [7, 8]\n', encoding="utf-8")
    with caplog.at_level("INFO"):
        config = load_config(tmp_path / "config.toml", tmp_path / "config.local.toml")
    assert config == {"settings": {"reactions": False, "ids": [7, 8], "keep": 3}}
    assert "config.toml, config.local.toml" in caplog.text and "7" not in caplog.text

from pathlib import Path

import pytest

from assistant.config import (
    ConfigurationError,
    RestartRequiredError,
    Settings,
    SettingsManager,
)


def test_defaults_are_loaded():
    settings = Settings.from_sources(environ={})

    assert settings.app_name == "Local Assistant"
    assert settings.environment == "development"
    assert settings.log_level == "INFO"


def test_explicit_override_has_highest_precedence():
    settings = Settings.from_sources(
        environ={"ASSISTANT_LOG_LEVEL": "WARNING"},
        overrides={"log_level": "DEBUG"},
    )

    assert settings.log_level == "DEBUG"


def test_environment_overrides_defaults():
    settings = Settings.from_sources(environ={"ASSISTANT_ENVIRONMENT": "testing"})

    assert settings.environment == "testing"


def test_invalid_environment_raises_error():
    with pytest.raises(ConfigurationError):
        Settings.from_sources(environ={"ASSISTANT_ENVIRONMENT": "invalid"})


def test_unknown_override_is_rejected():
    with pytest.raises(ConfigurationError):
        Settings.from_sources(
            environ={},
            overrides={"unknown_setting": "value"},
        )


def test_data_dir_is_expanded():
    settings = Settings.from_sources(
        environ={},
        overrides={"data_dir": "~/assistant-data"},
    )

    assert settings.data_dir == Path("~/assistant-data").expanduser()


def test_toml_is_overridden_by_environment(tmp_path):
    config_file = tmp_path / "config.toml"
    config_file.write_text('app_name = "From TOML"\nlog_level = "WARNING"\n')

    settings = Settings.from_sources(
        config_file=config_file,
        environ={"ASSISTANT_APP_NAME": "From ENV"},
    )

    assert settings.app_name == "From ENV"
    assert settings.log_level == "WARNING"


def test_invalid_toml_raises_error(tmp_path):
    config_file = tmp_path / "config.toml"
    config_file.write_text("this is not valid toml =")

    with pytest.raises(ConfigurationError):
        Settings.from_sources(config_file=config_file, environ={})


def test_boolean_environment_value_is_parsed():
    settings = Settings.from_sources(
        environ={"ASSISTANT_OBSERVABILITY_ENABLED": "false"}
    )

    assert settings.observability_enabled is False


def test_runtime_reload_updates_safe_setting():
    env = {"ASSISTANT_LOG_LEVEL": "INFO"}
    initial = Settings.from_sources(environ=env)
    manager = SettingsManager(initial, environ=env)

    env["ASSISTANT_LOG_LEVEL"] = "DEBUG"
    updated = manager.reload()

    assert updated.log_level == "DEBUG"
    assert manager.current.log_level == "DEBUG"


def test_runtime_reload_rejects_restart_required_change():
    env = {"ASSISTANT_DATA_DIR": "first-data"}
    initial = Settings.from_sources(environ=env)
    manager = SettingsManager(initial, environ=env)

    env["ASSISTANT_DATA_DIR"] = "second-data"

    with pytest.raises(RestartRequiredError):
        manager.reload()

    assert manager.current.data_dir == initial.data_dir


def test_missing_toml_file_fails_clearly(tmp_path):
    with pytest.raises(ConfigurationError, match="does not exist"):
        Settings.from_sources(config_file=tmp_path / "missing.toml", environ={})


def test_toml_unknown_key_is_rejected(tmp_path):
    config_file = tmp_path / "config.toml"
    config_file.write_text('typo_setting = "oops"\n')

    with pytest.raises(ConfigurationError, match="Unknown configuration"):
        Settings.from_sources(config_file=config_file, environ={})


def test_invalid_boolean_is_rejected():
    with pytest.raises(ConfigurationError, match="must be a boolean"):
        Settings.from_sources(
            environ={"ASSISTANT_OBSERVABILITY_ENABLED": "sometimes"}
        )


def test_failed_restart_reload_keeps_all_active_settings(tmp_path):
    env = {"ASSISTANT_DATA_DIR": str(tmp_path / "initial")}
    initial = Settings.from_sources(environ=env)
    manager = SettingsManager(initial, environ=env)
    env["ASSISTANT_DATA_DIR"] = str(tmp_path / "new")
    env["ASSISTANT_LOG_LEVEL"] = "DEBUG"

    with pytest.raises(RestartRequiredError):
        manager.reload()

    assert manager.current == initial

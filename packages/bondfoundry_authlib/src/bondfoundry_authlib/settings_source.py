"""A pydantic-settings source that reads ``SecretStr`` fields from ``<NAME>_FILE``.

Add it to a settings class with::

    @classmethod
    def settings_customise_sources(cls, settings_cls, init_settings, env_settings,
                                   dotenv_settings, file_secret_settings):
        return (init_settings, SecretFileSettingsSource(settings_cls), env_settings,
                dotenv_settings, file_secret_settings)

Every field typed ``SecretStr`` (or ``SecretStr | None``) then also accepts
``<NAME>_FILE``, where ``NAME`` is the field's environment variable name.
Placed before the environment sources, the file wins over ``NAME``, the
same rule :func:`bondfoundry_authlib.secret_files.read_secret` uses.
"""

from __future__ import annotations

from typing import Any, get_args

from pydantic import AliasChoices, SecretStr
from pydantic.fields import FieldInfo
from pydantic_settings import PydanticBaseSettingsSource

from bondfoundry_authlib.secret_files import secret_from_file


def _is_secret(annotation: Any) -> bool:
    return annotation is SecretStr or SecretStr in get_args(annotation)


class SecretFileSettingsSource(PydanticBaseSettingsSource):
    """Fill ``SecretStr`` fields from the file their ``<NAME>_FILE`` variable names."""

    def _env_names(self, field_name: str, field: FieldInfo) -> list[str]:
        alias = field.validation_alias
        if isinstance(alias, str):
            return [alias.upper()]
        if isinstance(alias, AliasChoices):
            return [choice.upper() for choice in alias.choices if isinstance(choice, str)]
        prefix = str(self.config.get("env_prefix", ""))
        return [(prefix + field_name).upper()]

    def _data_key(self, field_name: str, field: FieldInfo) -> str:
        alias = field.validation_alias
        if isinstance(alias, str):
            return alias
        if isinstance(alias, AliasChoices):
            for choice in alias.choices:
                if isinstance(choice, str):
                    return choice
        return field_name

    def get_field_value(self, field: FieldInfo, field_name: str) -> tuple[Any, str, bool]:
        for name in self._env_names(field_name, field):
            value = secret_from_file(name)
            if value is not None:
                return value, self._data_key(field_name, field), False
        return None, field_name, False

    def __call__(self) -> dict[str, Any]:
        data: dict[str, Any] = {}
        for field_name, field in self.settings_cls.model_fields.items():
            if not _is_secret(field.annotation):
                continue
            value, key, _ = self.get_field_value(field, field_name)
            if value is not None:
                data[key] = value
        return data


__all__ = ["SecretFileSettingsSource"]

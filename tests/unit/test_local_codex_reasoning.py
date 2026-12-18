import pytest

from scripts.windows.local_codex_profile import reasoning_controls


@pytest.mark.parametrize(('thinking', 'efforts', 'default'), [
    ({'values': [False, True], 'default': True}, ['none', 'medium'], 'medium'),
    ({'values': ['low', 'medium', 'high'], 'default': 'medium'}, ['low', 'medium', 'high'], 'medium'),
    ({'values': ['minimal', 'unknown', 'high'], 'default': 'unknown'}, ['minimal', 'high'], None),
    ({'values': [False]}, [], None),
    (None, [], None),
])
def test_only_exposes_supported_selectable_efforts(thinking, efforts, default):
    presets, default_effort = reasoning_controls(thinking)

    assert [preset['effort'] for preset in presets] == efforts
    assert default_effort == default

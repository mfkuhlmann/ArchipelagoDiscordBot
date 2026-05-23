from archibot.persistence.channel_event_prefs import (
    OPTIONAL_EVENT_KINDS,
    ChannelEventPrefs,
)


async def test_absent_row_is_disabled(db):
    prefs = ChannelEventPrefs(db)
    for kind in OPTIONAL_EVENT_KINDS:
        assert await prefs.is_enabled(100, kind) is False


async def test_enable_then_disable_round_trip(db):
    prefs = ChannelEventPrefs(db)
    await prefs.enable(100, "hint")
    assert await prefs.is_enabled(100, "hint") is True
    await prefs.disable(100, "hint")
    assert await prefs.is_enabled(100, "hint") is False


async def test_enable_is_idempotent(db):
    prefs = ChannelEventPrefs(db)
    await prefs.enable(100, "goal")
    await prefs.enable(100, "goal")
    assert await prefs.is_enabled(100, "goal") is True


async def test_list_for_channel(db):
    prefs = ChannelEventPrefs(db)
    await prefs.enable(100, "hint")
    await prefs.disable(100, "goal")
    listing = await prefs.list_for_channel(100)
    assert listing == {"hint": True, "goal": False}


async def test_channels_are_independent(db):
    prefs = ChannelEventPrefs(db)
    await prefs.enable(100, "hint")
    assert await prefs.is_enabled(100, "hint") is True
    assert await prefs.is_enabled(200, "hint") is False

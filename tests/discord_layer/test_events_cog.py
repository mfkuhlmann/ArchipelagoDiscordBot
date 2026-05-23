from archibot.discord_layer.cogs.events import EventsCog
from archibot.events import HintEvent
from tests.conftest import make_interaction


async def test_events_enable_requires_mod_role(cogs_setup):
    bot, _, _ = cogs_setup
    cog = EventsCog(bot)
    interaction = make_interaction(is_mod=False)
    await cog.events_enable.callback(cog, interaction, kind="hint")
    assert not await bot.session_manager.channel_event_prefs.is_enabled(100, "hint")


async def test_events_enable_then_disable(cogs_setup):
    bot, _, _ = cogs_setup
    cog = EventsCog(bot)
    await cog.events_enable.callback(cog, make_interaction(), kind="hint")
    assert await bot.session_manager.channel_event_prefs.is_enabled(100, "hint")
    await cog.events_disable.callback(cog, make_interaction(), kind="hint")
    assert not await bot.session_manager.channel_event_prefs.is_enabled(100, "hint")


async def test_events_list_reports_all_kinds(cogs_setup):
    bot, _, _ = cogs_setup
    cog = EventsCog(bot)
    interaction = make_interaction()
    await cog.events_list.callback(cog, interaction)
    sent = interaction.response.send_message
    sent.assert_awaited()
    embed = sent.await_args.kwargs["embed"]
    description = embed.description
    for kind in ("goal", "release", "collect", "hint"):
        assert kind in description


async def test_hints_requires_session(cogs_setup):
    bot, _, _ = cogs_setup
    cog = EventsCog(bot)
    interaction = make_interaction()
    await cog.hints.callback(cog, interaction)
    sent = interaction.response.send_message
    sent.assert_awaited()
    args, kwargs = sent.await_args
    text = (args[0] if args else None) or kwargs.get("content")
    assert "No active session" in str(text)


async def test_hints_lists_open_rows_after_track(cogs_setup):
    bot, _, _ = cogs_setup
    manager = bot.session_manager
    await manager.track(
        channel_id=100,
        guild_id=10,
        host="localhost",
        port=38281,
        slot_name="Meow",
    )
    room_key = manager.room_key_for_channel(100)
    await manager.hints.add(
        100, room_key, HintEvent("Bork", "Meow", "Bow", "Hyrule", "Game", 1, False)
    )

    cog = EventsCog(bot)
    interaction = make_interaction()
    await cog.hints.callback(cog, interaction)
    embed = interaction.response.send_message.await_args.kwargs["embed"]
    assert "Bork" in embed.description
    assert "Bow" in embed.description


async def test_myhints_filters_by_linked_slots(cogs_setup):
    bot, _, _ = cogs_setup
    manager = bot.session_manager
    await manager.track(
        channel_id=100,
        guild_id=10,
        host="localhost",
        port=38281,
        slot_name="Meow",
    )
    room_key = manager.room_key_for_channel(100)
    await manager.slot_links.upsert(10, "Bork", 42)
    await manager.hints.add(
        100, room_key, HintEvent("Bork", "Meow", "Bow", "Hyrule", "Game", 1, False)
    )
    await manager.hints.add(
        100, room_key, HintEvent("Zed", "Meow", "Sword", "Tower", "Game", 1, False)
    )

    cog = EventsCog(bot)
    interaction = make_interaction(user_id=42)
    await cog.myhints.callback(cog, interaction)
    embed = interaction.response.send_message.await_args.kwargs["embed"]
    assert "Bow" in embed.description
    assert "Sword" not in embed.description


async def test_myhints_with_no_links(cogs_setup):
    bot, _, _ = cogs_setup
    manager = bot.session_manager
    await manager.track(
        channel_id=100,
        guild_id=10,
        host="localhost",
        port=38281,
        slot_name="Meow",
    )
    cog = EventsCog(bot)
    interaction = make_interaction(user_id=999)
    await cog.myhints.callback(cog, interaction)
    sent = interaction.response.send_message
    args, kwargs = sent.await_args
    text = (args[0] if args else None) or kwargs.get("content")
    assert "no linked slots" in str(text).lower()

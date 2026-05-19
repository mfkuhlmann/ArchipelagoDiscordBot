import pytest
from archibot.discord_layer.cogs.linking import LinkingCog
from archibot.discord_layer.cogs.moderation import ModerationCog
from tests.conftest import make_interaction


async def test_link_autocomplete(cogs_setup):
    bot, _, _ = cogs_setup
    cog = LinkingCog(bot)

    interaction = make_interaction(channel_id=100, guild_id=10)
    choices = await cog.link_slot_autocomplete(interaction, current="")
    assert choices == []

    await bot.session_manager.track(
        channel_id=100,
        guild_id=10,
        host="localhost",
        port=38281,
        slot_name="Meow",
    )
    choices = await cog.link_slot_autocomplete(interaction, current="")
    assert [c.name for c in choices] == ["Meow", "Bork", "Zed"]

    choices_filter = await cog.link_slot_autocomplete(interaction, current="e")
    assert [c.name for c in choices_filter] == ["Meow", "Zed"]


async def test_unlink_autocomplete(cogs_setup):
    bot, _, _ = cogs_setup
    cog = LinkingCog(bot)

    await bot.session_manager.slot_links.upsert(guild_id=10, slot_name="Meow", discord_user_id=42)
    await bot.session_manager.slot_links.upsert(guild_id=10, slot_name="Bork", discord_user_id=42)
    await bot.session_manager.slot_links.upsert(guild_id=10, slot_name="Zed", discord_user_id=99)

    interaction = make_interaction(user_id=42, guild_id=10)
    choices = await cog.unlink_slot_autocomplete(interaction, current="")
    assert sorted([c.name for c in choices]) == ["Bork", "Meow"]

    choices_filter = await cog.unlink_slot_autocomplete(interaction, current="me")
    assert [c.name for c in choices_filter] == ["Meow"]


async def test_mute_autocomplete(cogs_setup):
    bot, _, _ = cogs_setup
    cog = ModerationCog(bot)

    await bot.session_manager.track(
        channel_id=100,
        guild_id=10,
        host="localhost",
        port=38281,
        slot_name="Meow",
    )

    await bot.session_manager.muted_slots.mute(channel_id=100, slot_name="Bork")

    interaction = make_interaction(channel_id=100)
    choices = await cog.mute_slot_autocomplete(interaction, current="")
    assert sorted([c.name for c in choices]) == ["Meow", "Zed"]


async def test_unmute_autocomplete(cogs_setup):
    bot, _, _ = cogs_setup
    cog = ModerationCog(bot)

    await bot.session_manager.muted_slots.mute(channel_id=100, slot_name="Bork")
    await bot.session_manager.muted_slots.mute(channel_id=100, slot_name="Zed")

    interaction = make_interaction(channel_id=100)
    choices = await cog.unmute_slot_autocomplete(interaction, current="")
    assert sorted([c.name for c in choices]) == ["Bork", "Zed"]

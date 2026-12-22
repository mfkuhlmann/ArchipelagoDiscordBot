from unittest.mock import AsyncMock

from archibot.discord_layer.cogs.tracking import TrackingCog
from archibot.persistence.crypto import CryptoUnavailableError
from tests.conftest import make_interaction


async def test_track_rejects_non_moderator(cogs_setup):
    bot, _, _ = cogs_setup
    cog = TrackingCog(bot)
    interaction = make_interaction(is_mod=False)
    await cog.track.callback(
        cog,
        interaction,
        slot="Meow",
        host="localhost",
        port=38281,
        message_style="embed",
        password="",
    )
    assert not bot.session_manager.has_session(100)


async def test_track_starts_session(cogs_setup):
    bot, _, _ = cogs_setup
    cog = TrackingCog(bot)
    interaction = make_interaction()
    await cog.track.callback(
        cog,
        interaction,
        slot="Meow",
        host="localhost",
        port=38281,
        message_style="embed",
        password="",
    )
    assert bot.session_manager.has_session(100)


async def test_status_returns_embed(cogs_setup):
    bot, _, _ = cogs_setup
    cog = TrackingCog(bot)
    interaction = make_interaction()
    await cog.status.callback(cog, interaction)
    assert interaction.response.send_message.await_count == 1
    assert (
        interaction.response.send_message.await_args.kwargs["embed"].title
        == "Archipelago Tracker Status"
    )


async def test_raspberry_returns_embed(cogs_setup):
    bot, _, _ = cogs_setup
    cog = TrackingCog(bot)
    await bot.session_manager.track(
        channel_id=100,
        guild_id=10,
        host="localhost",
        port=38281,
        slot_name="Meow",
    )
    room_key = bot.session_manager.raspberry_counts.room_key("localhost", 38281)
    await bot.session_manager.raspberry_counts.increment(room_key, "Meow")
    await bot.session_manager.raspberry_counts.increment(room_key, "Meow")
    await bot.session_manager.raspberry_counts.increment(room_key, "Bork")
    interaction = make_interaction()
    await cog.raspberry.callback(cog, interaction)
    embed = interaction.response.send_message.await_args.kwargs["embed"]
    assert embed.title == "Raspberry Counter"
    assert embed.fields[0].value == "3"
    assert "Meow: 2" in embed.fields[1].value
    assert "Bork: 1" in embed.fields[1].value


async def test_track_handles_crypto_error(cogs_setup):
    bot, _, _ = cogs_setup

    async def boom(**_kwargs):
        raise CryptoUnavailableError("missing")

    bot.session_manager.track = boom
    cog = TrackingCog(bot)
    interaction = make_interaction()
    await cog.track.callback(
        cog,
        interaction,
        slot="Meow",
        host="localhost",
        port=38281,
        message_style="embed",
        password="secret",
    )
    assert interaction.followup.send.await_args.kwargs["ephemeral"] is True


async def test_track_persists_plain_message_style(cogs_setup):
    bot, _, _ = cogs_setup
    cog = TrackingCog(bot)
    interaction = make_interaction()
    await cog.track.callback(
        cog,
        interaction,
        slot="Meow",
        host="localhost",
        port=38281,
        message_style="plain",
        password="",
    )
    record, _ = await bot.session_manager.sessions.get(100)
    assert record.message_style == "plain"


async def test_testunlock_rejects_non_moderator(cogs_setup):
    bot, _, _ = cogs_setup
    cog = TrackingCog(bot)
    interaction = make_interaction(is_mod=False)
    await cog.testunlock.callback(cog, interaction)
    assert interaction.response.send_message.await_count == 1
    assert "moderator role" in interaction.response.send_message.await_args.args[0]
    assert interaction.response.send_message.await_args.kwargs.get("ephemeral") is True


async def test_testunlock_default_fallback(cogs_setup):
    bot, _, _ = cogs_setup
    cog = TrackingCog(bot)
    interaction = make_interaction()
    await cog.testunlock.callback(cog, interaction)
    assert interaction.response.send_message.await_count == 1
    kwargs = interaction.response.send_message.await_args.kwargs
    assert kwargs.get("embed") is not None
    embed = kwargs["embed"]
    assert "Bork got" in embed.description
    assert "Meow's" in embed.description
    assert kwargs.get("content") is None


async def test_testunlock_plain_style(cogs_setup):
    bot, _, _ = cogs_setup
    cog = TrackingCog(bot)
    await bot.session_manager.track(
        channel_id=100,
        guild_id=10,
        host="localhost",
        port=38281,
        slot_name="Meow",
        message_style="plain",
    )
    interaction = make_interaction(channel_id=100)
    await cog.testunlock.callback(cog, interaction)
    assert interaction.response.send_message.await_count == 1
    args = interaction.response.send_message.await_args.args
    assert len(args) > 0
    assert "Meow got" in args[0]
    assert "Bork's" in args[0]


async def test_testunlock_embed_style_with_links(cogs_setup):
    bot, _, _ = cogs_setup
    cog = TrackingCog(bot)
    await bot.session_manager.track(
        channel_id=100,
        guild_id=10,
        host="localhost",
        port=38281,
        slot_name="Meow",
        message_style="embed",
    )
    await bot.session_manager.slot_links.upsert(guild_id=10, slot_name="Meow", discord_user_id=12345)

    interaction = make_interaction(channel_id=100, guild_id=10)
    await cog.testunlock.callback(cog, interaction)
    assert interaction.response.send_message.await_count == 1
    kwargs = interaction.response.send_message.await_args.kwargs
    assert kwargs.get("embed") is not None
    assert "<@12345>" in kwargs.get("content", "")


async def test_reconnect_rejects_non_moderator(cogs_setup):
    bot, _, _ = cogs_setup
    cog = TrackingCog(bot)
    interaction = make_interaction(is_mod=False)
    await cog.reconnect.callback(cog, interaction)
    assert interaction.response.send_message.await_count == 1
    assert "moderator role" in interaction.response.send_message.await_args.args[0]
    assert interaction.response.send_message.await_args.kwargs.get("ephemeral") is True


async def test_reconnect_untracked_channel(cogs_setup):
    bot, _, _ = cogs_setup
    cog = TrackingCog(bot)
    interaction = make_interaction(channel_id=100)
    await cog.reconnect.callback(cog, interaction)
    assert interaction.response.defer.await_count == 1
    assert interaction.followup.send.await_count == 1
    assert "Error: No session is tracked in this channel" in interaction.followup.send.await_args.args[0]


async def test_reconnect_success(cogs_setup):
    bot, _, _ = cogs_setup
    cog = TrackingCog(bot)
    await bot.session_manager.track(
        channel_id=100,
        guild_id=10,
        host="localhost",
        port=38281,
        slot_name="Meow",
    )
    interaction = make_interaction(channel_id=100)
    await cog.reconnect.callback(cog, interaction)
    assert interaction.response.defer.await_count == 1
    assert interaction.followup.send.await_count == 1
    assert "Successfully restarted tracker connection" in interaction.followup.send.await_args.args[0]


async def test_track_by_host_and_port_points_to_roomlink(cogs_setup):
    bot, _, _ = cogs_setup
    cog = TrackingCog(bot)
    interaction = make_interaction()
    await cog.track.callback(cog, interaction, slot="Meow", host="localhost", port=38281)
    assert "/roomlink" in interaction.followup.send.await_args.args[0]


async def test_track_by_url_does_not_mention_roomlink(cogs_setup):
    bot, _, _ = cogs_setup
    bot.session_manager.track = AsyncMock()
    cog = TrackingCog(bot)
    interaction = make_interaction()
    await cog.track.callback(cog, interaction, slot="Meow", url="https://archipelago.gg/room/abc")
    message = interaction.followup.send.await_args.args[0]
    assert "Started tracking" in message
    assert "/roomlink" not in message


async def test_roomlink_rejects_non_moderator(cogs_setup):
    bot, _, _ = cogs_setup
    bot.session_manager.set_room_link = AsyncMock()
    cog = TrackingCog(bot)
    interaction = make_interaction(is_mod=False)
    await cog.roomlink.callback(cog, interaction, url="https://archipelago.gg/room/abc")
    assert "moderator role" in interaction.response.send_message.await_args.args[0]
    assert interaction.response.send_message.await_args.kwargs.get("ephemeral") is True
    bot.session_manager.set_room_link.assert_not_awaited()


async def test_roomlink_reports_untracked_channel(cogs_setup):
    bot, _, _ = cogs_setup
    cog = TrackingCog(bot)
    interaction = make_interaction()
    await cog.roomlink.callback(cog, interaction, url="https://archipelago.gg/room/abc")
    assert "No session is tracked" in interaction.followup.send.await_args.args[0]


async def test_roomlink_confirms_address(cogs_setup):
    bot, _, _ = cogs_setup
    bot.session_manager.set_room_link = AsyncMock(return_value=("archipelago.gg", 38281))
    cog = TrackingCog(bot)
    interaction = make_interaction()
    await cog.roomlink.callback(cog, interaction, url="https://archipelago.gg/room/abc")
    bot.session_manager.set_room_link.assert_awaited_once_with(100, "https://archipelago.gg/room/abc")
    assert "archipelago.gg:38281" in interaction.followup.send.await_args.args[0]

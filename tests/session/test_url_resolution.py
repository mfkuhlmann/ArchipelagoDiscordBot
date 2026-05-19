import asyncio
from unittest.mock import AsyncMock, MagicMock, patch
import pytest

from archibot.persistence.sessions import SessionRecord
from archibot.session.tracker_session import (
    TrackerSession,
    parse_room_url,
    resolve_room_url,
)


def test_parse_room_url():
    # HTTPS URL -> wss
    assert parse_room_url("https://archipelago.gg/room/a47738f6-df32-4749-a352-086482b2e7f8") == (
        "wss",
        "archipelago.gg",
        "a47738f6-df32-4749-a352-086482b2e7f8",
    )
    # HTTP URL -> ws
    assert parse_room_url("http://localhost:5000/room/a47738f6-df32-4749-a352-086482b2e7f8") == (
        "ws",
        "localhost:5000",
        "a47738f6-df32-4749-a352-086482b2e7f8",
    )
    # Custom alphanumeric base64 room ID
    assert parse_room_url("http://archipelago.vitja.ddns.net/room/MoW8Yi9NSfKkQDWqNUhTLQ") == (
        "ws",
        "archipelago.vitja.ddns.net",
        "MoW8Yi9NSfKkQDWqNUhTLQ",
    )
    # Invalid URLs
    assert parse_room_url("https://archipelago.gg/invalid/a47738f6-df32-4749-a352-086482b2e7f8") is None
    assert parse_room_url("invalid_url") is None


@pytest.mark.asyncio
async def test_resolve_room_url_success():
    mock_resp = AsyncMock()
    mock_resp.status = 200
    mock_resp.read = AsyncMock(return_value=b"")
    mock_resp.json = AsyncMock(return_value={"last_port": 38281})

    mock_session = MagicMock()
    mock_session.__aenter__ = AsyncMock(return_value=mock_session)
    mock_session.__aexit__ = AsyncMock()

    mock_get_ctx = MagicMock()
    mock_get_ctx.__aenter__ = AsyncMock(return_value=mock_resp)
    mock_get_ctx.__aexit__ = AsyncMock()
    mock_session.get.return_value = mock_get_ctx

    with patch("aiohttp.ClientSession", return_value=mock_session):
        scheme, host, port = await resolve_room_url(
            "https://archipelago.gg/room/a47738f6-df32-4749-a352-086482b2e7f8"
        )
        assert scheme == "wss"
        assert host == "archipelago.gg"
        assert port == 38281


@pytest.mark.asyncio
async def test_resolve_room_url_retry_and_success():
    # First get() is the wake up request (returns whatever)
    # Second get() is the status API request: first call returns port 0, second call returns port 38281
    mock_resp_wakeup = AsyncMock()
    mock_resp_wakeup.status = 200
    mock_resp_wakeup.read = AsyncMock(return_value=b"")

    mock_resp_status1 = AsyncMock()
    mock_resp_status1.status = 200
    mock_resp_status1.json = AsyncMock(return_value={"last_port": 0})

    mock_resp_status2 = AsyncMock()
    mock_resp_status2.status = 200
    mock_resp_status2.json = AsyncMock(return_value={"last_port": 38281})

    mock_session = MagicMock()
    mock_session.__aenter__ = AsyncMock(return_value=mock_session)
    mock_session.__aexit__ = AsyncMock()

    mock_get_ctx_wakeup = MagicMock()
    mock_get_ctx_wakeup.__aenter__ = AsyncMock(return_value=mock_resp_wakeup)
    mock_get_ctx_wakeup.__aexit__ = AsyncMock()

    mock_get_ctx_status1 = MagicMock()
    mock_get_ctx_status1.__aenter__ = AsyncMock(return_value=mock_resp_status1)
    mock_get_ctx_status1.__aexit__ = AsyncMock()

    mock_get_ctx_status2 = MagicMock()
    mock_get_ctx_status2.__aenter__ = AsyncMock(return_value=mock_resp_status2)
    mock_get_ctx_status2.__aexit__ = AsyncMock()

    mock_session.get.side_effect = [
        mock_get_ctx_wakeup,   # Wake up request
        mock_get_ctx_status1,  # First status poll -> 0
        mock_get_ctx_status2,  # Second status poll -> 38281
    ]

    with patch("aiohttp.ClientSession", return_value=mock_session):
        scheme, host, port = await resolve_room_url(
            "https://archipelago.gg/room/a47738f6-df32-4749-a352-086482b2e7f8"
        )
        assert scheme == "wss"
        assert host == "archipelago.gg"
        assert port == 38281


@pytest.mark.asyncio
async def test_tracker_session_resolves_url_and_connects():
    record = SessionRecord(
        channel_id=100,
        guild_id=10,
        host="",
        port=0,
        slot_name="Meow",
        message_style="embed",
        created_at="now",
        room_url="https://archipelago.gg/room/a47738f6-df32-4749-a352-086482b2e7f8",
    )

    on_resolved = AsyncMock()
    on_unlock = AsyncMock()
    on_failure = AsyncMock()

    class MockClient:
        def __init__(self, host, port, slot_name, scheme="ws", **kwargs):
            self.host = host
            self.port = port
            self.slot_name = slot_name
            self.scheme = scheme
            self.players = ["Meow"]

        async def run(self, password=""):
            return None

        async def close(self):
            return None

    # Mock resolve_room_url to return simulated port
    with patch(
        "archibot.session.tracker_session.resolve_room_url",
        AsyncMock(return_value=("wss", "archipelago.gg", 38281)),
    ) as mock_resolve:
        session = TrackerSession(
            record=record,
            password="",
            on_unlock=on_unlock,
            on_failure=on_failure,
            on_resolved=on_resolved,
            client_factory=MockClient,
        )
        task = session.start()
        await asyncio.sleep(0.05)
        await session.stop()

        mock_resolve.assert_called_once_with(record.room_url)
        on_resolved.assert_called_once_with("archipelago.gg", 38281)
        assert session.record.host == "archipelago.gg"
        assert session.record.port == 38281
        assert session._client.scheme == "wss"

from archibot.events import HintEvent
from archibot.persistence.hints import Hints


def _ev(receiver="Bork", sender="Meow", item="Bow", location="Hyrule"):
    return HintEvent(
        receiver_slot=receiver,
        sender_slot=sender,
        item_name=item,
        location_name=location,
        game="A Link to the Past",
        flags=1,
        found=False,
    )


async def test_add_is_idempotent(db):
    hints = Hints(db)
    ev = _ev()
    await hints.add(100, "ap://localhost:1", ev)
    await hints.add(100, "ap://localhost:1", ev)
    rows = await hints.open_for_channel(100, "ap://localhost:1")
    assert len(rows) == 1
    assert rows[0].receiver_slot == "Bork"


async def test_mark_resolved_returns_rowcount(db):
    hints = Hints(db)
    await hints.add(100, "ap://h:1", _ev())
    n = await hints.mark_resolved(100, "ap://h:1", "Bork", "Meow", "Bow", "Hyrule")
    assert n == 1
    # second call is a no-op (already resolved).
    n = await hints.mark_resolved(100, "ap://h:1", "Bork", "Meow", "Bow", "Hyrule")
    assert n == 0


async def test_open_for_channel_excludes_resolved(db):
    hints = Hints(db)
    await hints.add(100, "ap://h:1", _ev(item="Bow"))
    await hints.add(100, "ap://h:1", _ev(item="Sword"))
    await hints.mark_resolved(100, "ap://h:1", "Bork", "Meow", "Bow", "Hyrule")
    rows = await hints.open_for_channel(100, "ap://h:1")
    assert {r.item_name for r in rows} == {"Sword"}


async def test_open_for_slots_filters_receiver(db):
    hints = Hints(db)
    await hints.add(100, "ap://h:1", _ev(receiver="Bork", item="Bow"))
    await hints.add(100, "ap://h:1", _ev(receiver="Zed", item="Sword"))
    rows = await hints.open_for_slots(100, "ap://h:1", ["Bork"])
    assert {r.item_name for r in rows} == {"Bow"}
    assert await hints.open_for_slots(100, "ap://h:1", []) == []


async def test_open_for_channel_scopes_room_key_and_channel(db):
    hints = Hints(db)
    await hints.add(100, "ap://h:1", _ev())
    await hints.add(101, "ap://h:1", _ev())
    await hints.add(100, "ap://h:2", _ev())
    rows = await hints.open_for_channel(100, "ap://h:1")
    assert len(rows) == 1


async def test_purge_resolved_only_old_rows(db):
    hints = Hints(db)
    await hints.add(100, "ap://h:1", _ev(item="Bow"))
    await hints.add(100, "ap://h:1", _ev(item="Sword"))
    await hints.mark_resolved(100, "ap://h:1", "Bork", "Meow", "Bow", "Hyrule")
    # resolved_at is "now"; 14-day cutoff excludes it.
    assert await hints.purge_resolved(14) == 0

    # Force-age the resolved row to simulate retention expiry.
    await db.execute(
        "UPDATE hints SET resolved_at = '1999-01-01T00:00:00+00:00' "
        "WHERE item_name = ?",
        ("Bow",),
    )
    assert await hints.purge_resolved(14) == 1
    remaining = await hints.open_for_channel(100, "ap://h:1")
    assert {r.item_name for r in remaining} == {"Sword"}

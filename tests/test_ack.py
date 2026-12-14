"""Immediate 👀 ack: sent on acceptance, short NIP-40 expiry, never fatal."""

from __future__ import annotations

import asyncio

from nostr_sdk import Keys, Timestamp, UnwrappedGift

from .fakes import FakeCtx, make_harness


def _unwrap(owner: Keys, event):
    return UnwrappedGift.from_gift_wrap(owner, event)


def _tag_value(tags, name: str) -> int | None:
    for tag in tags:
        values = tag.to_vec()
        if len(values) >= 2 and values[0] == name:
            return int(values[1])
    return None


async def test_non_command_dm_sends_one_ack_before_submit():
    owner = Keys.generate()
    harness = make_harness(allow_hex=owner.public_key().to_hex())
    await harness.runtime.handle_dm(harness.ctx, "hello")

    # The ack and the reply are both gift wraps now; the ack is first.
    assert len(harness.bot.sent_events) == 2
    assert harness.activity == ["send", "submit", "send"]

    sent = harness.bot.sent_events[0]
    assert sent.kind == 1059  # NIP-17 gift wrap
    unwrapped = _unwrap(owner, sent.event)
    rumor = unwrapped.rumor()
    assert rumor.content() == "👀"

    owner_hex = owner.public_key().to_hex()
    rumor_tags = rumor.tags()
    assert any(
        tag.to_vec()[0] == "p" and tag.to_vec()[1] == owner_hex
        for tag in rumor_tags
    )
    rumor_exp = _tag_value(rumor_tags, "expiration")
    wrap_exp = sent.expiration()
    now = Timestamp.now().as_secs()
    assert rumor_exp is not None and wrap_exp is not None
    assert rumor_exp == wrap_exp
    assert 1190 <= wrap_exp - now <= 1210  # ~20 minutes


async def test_ack_is_sent_before_the_turn_lock_is_acquired(test_hex):
    """The ack must not wait for a queued turn behind an in-flight run."""
    harness = make_harness()
    harness.hermes.gate.clear()

    first = asyncio.create_task(harness.runtime.handle_dm(harness.ctx, "one"))
    await harness.hermes.entered.wait()

    second_ctx = FakeCtx(sender_hex=harness.ctx.sender_hex, event_id="event-2")
    second = asyncio.create_task(
        harness.runtime.handle_dm(second_ctx, "two"),
    )
    # The steered DM's ack lands while the first turn is still in flight.
    for _ in range(50):
        if len(harness.bot.sent_events) == 2:
            break
        await asyncio.sleep(0)
    assert len(harness.bot.sent_events) == 2

    harness.hermes.gate.set()
    await asyncio.gather(first, second)
    # Two accepted non-command DMs, two acks, then the first turn's reply;
    # the second ack preceded its steer.
    assert harness.activity == ["send", "submit", "send", "steer", "send"]


async def test_steered_dm_gets_an_ack():
    owner = Keys.generate()
    harness = make_harness(allow_hex=owner.public_key().to_hex())
    harness.hermes.gate.clear()

    first = asyncio.create_task(harness.runtime.handle_dm(harness.ctx, "one"))
    await harness.hermes.entered.wait()

    second_ctx = FakeCtx(
        sender_hex=owner.public_key().to_hex(), event_id="event-2",
    )
    await harness.runtime.handle_dm(second_ctx, "two")

    assert harness.hermes.steer_calls == [("run-1", "two")]
    assert len(harness.bot.sent_events) == 2
    for sent in harness.bot.sent_events:
        assert _unwrap(owner, sent.event).rumor().content() == "👀"

    harness.hermes.gate.set()
    await first


async def test_pre_handler_acks_and_handle_dm_does_not_double_ack():
    """The SDK hook acks; the turn handler must not ack a second time."""
    owner = Keys.generate()
    harness = make_harness(
        allow_hex=owner.public_key().to_hex(), decrypt_keys=[owner],
    )

    await harness.runtime.handle_dm_received(harness.ctx, "hello")
    assert [text for _, text in harness.bot.sent] == ["👀"]

    await harness.runtime.handle_dm(harness.ctx, "hello")
    # Still exactly one ack, plus the turn's reply (the fake echoes the text).
    assert [text for _, text in harness.bot.sent] == ["👀", "hello"]


async def test_pre_handler_acks_while_a_turn_is_in_flight():
    """The ack lands even though the sender's turn lock is held."""
    owner = Keys.generate()
    harness = make_harness(
        allow_hex=owner.public_key().to_hex(), decrypt_keys=[owner],
    )
    harness.hermes.gate.clear()

    first = asyncio.create_task(harness.runtime.handle_dm(harness.ctx, "one"))
    await harness.hermes.entered.wait()
    baseline = len(harness.bot.sent)  # turn one is still blocked in submit

    second_ctx = FakeCtx(sender_hex=owner.public_key().to_hex(), event_id="event-2")
    await harness.runtime.handle_dm_received(second_ctx, "two")

    # The ack went out while turn one was still blocked.
    assert len(harness.bot.sent) == baseline + 1
    assert harness.bot.sent[-1][1] == "👀"

    harness.hermes.gate.set()
    await first


async def test_commands_get_no_ack(test_hex):
    harness = make_harness()
    await harness.runtime.handle_dm(harness.ctx, "/status")
    await harness.runtime.handle_dm(harness.ctx, "/help")
    # Command replies are sent, but none of them is the 👀 ack.
    assert len(harness.bot.sent_events) == 2
    assert all(text != "👀" for _, text in harness.bot.sent)


async def test_ack_send_failure_does_not_break_the_turn(test_hex):
    harness = make_harness(
        send_error=RuntimeError("relay down"),
    )
    await harness.runtime.handle_dm(harness.ctx, "hello")
    # The ack (and, with relays down, the reply) fail without aborting the turn.
    assert harness.hermes.submit_calls == [
        ("atlas", "hello", "event-1"),
    ]
    assert harness.bot.sent == []
    assert harness.bot.sent_events == []


async def test_nip04_sender_gets_a_kind4_ack():
    owner = Keys.generate()
    harness = make_harness(
        allow_hex=owner.public_key().to_hex(), protocol="nip04",
    )
    await harness.runtime.handle_dm(harness.ctx, "hello")

    # Ack first, then the reply; both are kind-4 for a NIP-04 correspondent.
    assert len(harness.bot.sent_events) == 2
    sent = harness.bot.sent_events[0]
    assert sent.kind == 4
    plaintext = owner.nip04_decrypt(
        harness.bot.keys.public_key(), sent.event.content(),
    )
    assert plaintext == "👀"
    owner_hex = owner.public_key().to_hex()
    assert any(
        tag.to_vec()[0] == "p" and tag.to_vec()[1] == owner_hex
        for tag in sent.event.tags()
    )
    now = Timestamp.now().as_secs()
    exp = sent.expiration()
    assert exp is not None and 1190 <= exp - now <= 1210


async def test_config_knobs_are_honored():
    owner = Keys.generate()
    harness = make_harness(
        allow_hex=owner.public_key().to_hex(),
        ack_text="✅",
        ack_ttl_seconds=90,
    )
    await harness.runtime.handle_dm(harness.ctx, "hello")

    sent = harness.bot.sent_events[0]
    assert _unwrap(owner, sent.event).rumor().content() == "✅"
    now = Timestamp.now().as_secs()
    exp = sent.expiration()
    assert exp is not None and 85 <= exp - now <= 95


async def test_ack_uses_sender_inbox_relays_when_published(test_hex):
    harness = make_harness(
        nip17_relays=["wss://inbox.example", "wss://nos.lol"],
    )
    await harness.runtime.handle_dm(harness.ctx, "hello")

    # Ack and reply each publish to the two inbox relays; dedupe the urls.
    urls = {str(relay) for relay in harness.bot.client.added_relays}
    assert len(urls) == 2
    assert harness.bot.client.connect_calls >= 1
    assert all("inbox.example" in url or "nos.lol" in url for url in urls)


async def test_ack_without_inbox_relays_broadcasts(test_hex):
    harness = make_harness()
    await harness.runtime.handle_dm(harness.ctx, "hello")

    sent = harness.bot.sent_events[0]
    assert harness.bot.client.added_relays == []
    assert harness.bot.client.connect_calls == 0
    assert sent.target is not None

import asyncio
import contextlib
import json
import logging
import random
import uuid
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, status
from fastapi.responses import StreamingResponse
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm.attributes import flag_modified

from app.api.deps import CurrentUser, DbSession
from app.config import get_settings
from app.db import SessionLocal
from app.game import llm_settings, memory
from app.game.engine import TurnInput, generate_card, run_turn
from app.game.god import AutoInput, npc_history_text, run_auto
from app.llm.adapter import LLMError
from app.models import Campaign, Message, UserSettings, World
from app.schemas_game import (
    AutoRequest,
    CampaignOut,
    Character,
    CompanionRequest,
    GenerateCharacterRequest,
    MessageEdit,
    MessageOut,
    TurnRequest,
    WorldDraft,
    WorldOut,
)

log = logging.getLogger(__name__)
router = APIRouter(tags=["worlds"])

SAMPLE_WORLD = json.loads(
    (Path(__file__).parent.parent / "game" / "sample_world.json").read_text(encoding="utf-8")
)


def _world_dict(w: World) -> dict[str, Any]:
    return WorldOut.model_validate(w).model_dump(mode="json", by_alias=True)


async def _own_world(db: AsyncSession, user_id: uuid.UUID, world_id: uuid.UUID) -> World:
    w = await db.get(World, world_id)
    if w is None or w.user_id != user_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "World not found")
    return w


def _new_world(user_id: uuid.UUID, draft: WorldDraft) -> World:
    w = World(user_id=user_id)
    _apply_draft(w, draft)
    return w


def _apply_draft(w: World, draft: WorldDraft) -> None:
    d = draft.model_dump(mode="json", by_alias=True)
    for field in ("title", "tone", "description", "opening", "lorebook", "persona", "companions"):
        setattr(w, field, d[field])
    w.god_mode = draft.god_mode
    w.god_reply_limit = draft.god_reply_limit


# ---------- Worlds ----------


@router.get("/worlds", response_model=list[WorldOut])
async def list_worlds(user: CurrentUser, db: DbSession) -> list[World]:
    us = await llm_settings.load(db, user.id)
    if not us.sample_seeded:
        # Every new account gets one ready-made world to try.
        us.sample_seeded = True
        db.add(_new_world(user.id, WorldDraft.model_validate(SAMPLE_WORLD)))
        await db.commit()
    rows = await db.scalars(
        select(World).where(World.user_id == user.id).order_by(World.created_at.desc())
    )
    return list(rows)


@router.post("/worlds", response_model=WorldOut, status_code=status.HTTP_201_CREATED)
async def create_world(draft: WorldDraft, user: CurrentUser, db: DbSession) -> World:
    w = _new_world(user.id, draft)
    db.add(w)
    await db.commit()
    await db.refresh(w)
    return w


@router.get("/worlds/{world_id}", response_model=WorldOut)
async def get_world(world_id: uuid.UUID, user: CurrentUser, db: DbSession) -> World:
    return await _own_world(db, user.id, world_id)


@router.put("/worlds/{world_id}", response_model=WorldOut)
async def update_world(
    world_id: uuid.UUID, draft: WorldDraft, user: CurrentUser, db: DbSession
) -> World:
    """Edits a world, also one that is being played.

    Persona, description and lorebook are read from the world on every turn, so they apply
    from the next turn on. The initial companions are copied into the playthrough when it
    starts, so their changes are carried over here: an edited card is updated wherever the
    character is now, a new companion joins the party, a removed one leaves the story.
    The opening scene changes only after a restart; the chronicle is never rewritten.
    """
    w = await _own_world(db, user.id, world_id)
    old_ids = {c["id"] for c in w.companions}
    _apply_draft(w, draft)
    c = await db.scalar(select(Campaign).where(Campaign.world_id == w.id))
    if c is not None:
        notes = _sync_companions(c, old_ids, w.companions)
        seq = await _next_seq(db, c.id)
        for i, text in enumerate(notes):
            db.add(Message(campaign_id=c.id, seq=seq + i, role="system", text=text))
    await db.commit()
    await db.refresh(w)
    return w


def _sync_companions(c: Campaign, old_ids: set[str], cards: list[dict[str, Any]]) -> list[str]:
    """Carries edited initial companions into a playthrough. Returns notes for the chronicle."""
    state = dict(c.state)
    party: list[dict[str, Any]] = list(state.get("companions", []))
    met: list[dict[str, Any]] = list(state.get("encountered", []))
    by_id = {x["id"]: x for x in cards}
    notes: list[str] = []

    def refresh(xs: list[dict[str, Any]]) -> list[dict[str, Any]]:
        return [{**x, **by_id[x["id"]]} if x["id"] in by_id else x for x in xs]

    party, met = refresh(party), refresh(met)
    removed = old_ids - by_id.keys()
    for x in party:
        if x["id"] in removed:
            notes.append(f"{x['name']} покидает отряд.")
    party = [x for x in party if x["id"] not in removed]
    met = [x for x in met if x["id"] not in removed]

    present = {x["id"] for x in party} | {x["id"] for x in met}
    for card in cards:
        if card["id"] not in present and card["id"] not in old_ids:
            party.append(card)
            notes.append(f"{card['name']} теперь идёт с тобой.")

    c.state = {**state, "companions": party, "encountered": met}
    flag_modified(c, "state")
    return notes


@router.delete("/worlds/{world_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_world(world_id: uuid.UUID, user: CurrentUser, db: DbSession) -> None:
    w = await _own_world(db, user.id, world_id)
    await db.delete(w)
    await db.commit()


# ---------- Campaign ----------


async def _campaign(db: AsyncSession, world: World) -> Campaign:
    c = await db.scalar(select(Campaign).where(Campaign.world_id == world.id))
    if c is None:
        c = Campaign(
            world_id=world.id,
            state={"companions": world.companions, "encountered": [], "lastSpawnTurn": 0},
        )
        db.add(c)
        await db.flush()
        if world.opening.strip():
            db.add(Message(campaign_id=c.id, seq=1, role="narrator", text=world.opening))
            await db.flush()
    return c


async def _messages(db: AsyncSession, campaign_id: uuid.UUID) -> list[Message]:
    rows = await db.scalars(
        select(Message).where(Message.campaign_id == campaign_id).order_by(Message.seq)
    )
    return list(rows)


async def _campaign_out(db: AsyncSession, c: Campaign) -> CampaignOut:
    # Written by the memory in its own session, so not taken from the loaded campaign.
    error = await db.scalar(select(Campaign.memory_error).where(Campaign.id == c.id))
    return CampaignOut(
        world_id=c.world_id,
        messages=[MessageOut.model_validate(m) for m in await _messages(db, c.id)],
        companions=[Character.model_validate(x) for x in c.state.get("companions", [])],
        encountered=[Character.model_validate(x) for x in c.state.get("encountered", [])],
        memory_error=error,
    )


@router.get("/worlds/{world_id}/campaign", response_model=CampaignOut)
async def get_campaign(world_id: uuid.UUID, user: CurrentUser, db: DbSession) -> CampaignOut:
    c = await _campaign(db, await _own_world(db, user.id, world_id))
    await db.commit()
    return await _campaign_out(db, c)


@router.post("/worlds/{world_id}/campaign/restart", response_model=CampaignOut)
async def restart_campaign(world_id: uuid.UUID, user: CurrentUser, db: DbSession) -> CampaignOut:
    w = await _own_world(db, user.id, world_id)
    await db.execute(delete(Campaign).where(Campaign.world_id == w.id))
    c = await _campaign(db, w)
    await db.commit()
    return await _campaign_out(db, c)


@router.post("/worlds/{world_id}/campaign/companions", response_model=CampaignOut)
async def set_companion(
    world_id: uuid.UUID, data: CompanionRequest, user: CurrentUser, db: DbSession
) -> CampaignOut:
    c = await _campaign(db, await _own_world(db, user.id, world_id))
    src, dst = ("encountered", "companions") if data.join else ("companions", "encountered")
    state = dict(c.state)
    moved = next((x for x in state.get(src, []) if x["id"] == data.character_id), None)
    if moved is not None:
        state[src] = [x for x in state[src] if x["id"] != data.character_id]
        state[dst] = [*state.get(dst, []), moved]
        c.state = state
        name = moved["name"]
        text = f"{name} теперь идёт с тобой." if data.join else f"{name} покидает отряд."
        # Recorded so that deleting this part of the chronicle can undo the move.
        meta = {"party": {"id": data.character_id, "join": data.join}}
        seq = await _next_seq(db, c.id)
        db.add(Message(campaign_id=c.id, seq=seq, role="system", text=text, meta=meta))
    await db.commit()
    return await _campaign_out(db, c)


@router.put("/worlds/{world_id}/campaign/characters/{character_id}", response_model=CampaignOut)
async def update_character(
    world_id: uuid.UUID, character_id: str, card: Character, user: CurrentUser, db: DbSession
) -> CampaignOut:
    """Edits the card of a companion or of a character met on the way.

    The new card is used from the next turn. For an initial companion the world's own
    card is updated too, so the edit survives later edits of the world.
    """
    w = await _own_world(db, user.id, world_id)
    c = await _campaign(db, w)
    data = card.model_dump(mode="json", by_alias=True)
    found = False
    state = dict(c.state)
    for key in ("companions", "encountered"):
        xs = []
        for x in state.get(key, []):
            if x["id"] == character_id:
                x = {**data, "id": character_id, "origin": x.get("origin", "initial")}
                found = True
            xs.append(x)
        state[key] = xs
    if not found:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Character not found")
    c.state = state
    flag_modified(c, "state")
    if any(x["id"] == character_id for x in w.companions):
        w.companions = [
            {**data, "id": character_id, "origin": "initial"} if x["id"] == character_id else x
            for x in w.companions
        ]
    await db.commit()
    return await _campaign_out(db, c)


@router.delete("/worlds/{world_id}/campaign/characters/{character_id}", response_model=CampaignOut)
async def delete_character(
    world_id: uuid.UUID, character_id: str, user: CurrentUser, db: DbSession
) -> CampaignOut:
    """Removes a companion or a character met on the way from this playthrough.

    The card is gone from the next turn on; lines the character already said stay in the
    chronicle. The world's own list of initial companions is not touched, so a restart
    brings an initial companion back (to remove one for good, edit the world).
    """
    c = await _campaign(db, await _own_world(db, user.id, world_id))
    state = dict(c.state)
    found = False
    for key in ("companions", "encountered"):
        xs = state.get(key, [])
        kept = [x for x in xs if x["id"] != character_id]
        found = found or len(kept) != len(xs)
        state[key] = kept
    if not found:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Character not found")
    state["born"] = {k: v for k, v in state.get("born", {}).items() if k != character_id}
    c.state = state
    flag_modified(c, "state")
    await db.commit()
    return await _campaign_out(db, c)


@router.put("/worlds/{world_id}/campaign/messages/{message_id}", response_model=CampaignOut)
async def edit_message(
    world_id: uuid.UUID, message_id: uuid.UUID, data: MessageEdit, user: CurrentUser, db: DbSession
) -> CampaignOut:
    """Corrects a player's line in the chronicle.

    Only the text changes: the answers written after it stay as they are, and the models
    see the corrected line from the next turn on; what the book of facts took from it is
    dropped and read again. To get a new answer to the last line,
    edit it and then call /regenerate, which reads the line from the chronicle.
    """
    c = await _campaign(db, await _own_world(db, user.id, world_id))
    m = await db.get(Message, message_id)
    if m is None or m.campaign_id != c.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Message not found")
    if m.role != "player":
        raise HTTPException(status.HTTP_409_CONFLICT, "Править можно только свои реплики")
    text = data.text.strip()
    if not text:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Реплика не может быть пустой")
    if text != m.text:
        m.text = text
        m.meta = {**(m.meta or {}), "edited": True}
        await memory.forget_line(db, m)
    await db.commit()
    return await _campaign_out(db, c)


def _deletable(m: Message) -> bool:
    """The player's own lines: what the persona said, and the will of the gods."""
    return m.role == "player" or (m.role == "system" and bool((m.meta or {}).get("god")))


@router.delete("/worlds/{world_id}/campaign/messages/{message_id}", response_model=CampaignOut)
async def delete_message(
    world_id: uuid.UUID, message_id: uuid.UUID, user: CurrentUser, db: DbSession
) -> CampaignOut:
    """Deletes a player's line and everything written after it, the chronicle rolls back.

    What those messages brought into the playthrough goes with them: characters whose
    cards were made there, party joins and departures, the encounter counters, and the
    facts read from them, while the facts those had replaced become true again.
    Card edits made by hand are kept, since they are not part of the chronicle.
    """
    w = await _own_world(db, user.id, world_id)
    c = await _campaign(db, w)
    m = await db.get(Message, message_id)
    if m is None or m.campaign_id != c.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Message not found")
    if not _deletable(m):
        raise HTTPException(status.HTTP_409_CONFLICT, "Удалить можно только свои реплики")
    msgs = await _messages(db, c.id)
    gone = [x for x in msgs if x.seq >= m.seq]
    kept = [x for x in msgs if x.seq < m.seq]
    c.state = rollback_state(c.state, gone, kept, m.seq, god=w.god_mode)
    flag_modified(c, "state")
    await memory.forget_from(db, c.id, m.seq)
    await db.execute(delete(Message).where(Message.campaign_id == c.id, Message.seq >= m.seq))
    await db.commit()
    return await _campaign_out(db, c)


def rollback_state(
    state: dict[str, Any], gone: list[Message], kept: list[Message], from_seq: int, *, god: bool
) -> dict[str, Any]:
    """The campaign state as it was before the message at from_seq was written."""
    state = dict(state)
    born: dict[str, int] = dict(state.get("born", {}))
    dropped = {cid for cid, seq in born.items() if seq >= from_seq}
    for x in gone:  # cards made before "born" was recorded
        meta = x.meta or {}
        dropped.update(meta.get("newcomerIds") or [])
        if meta.get("newcomerId"):
            dropped.add(meta["newcomerId"])
        if meta.get("newcomer") and meta.get("characterId"):
            dropped.add(meta["characterId"])

    party: list[dict[str, Any]] = list(state.get("companions", []))
    met: list[dict[str, Any]] = list(state.get("encountered", []))

    def keep(x: dict[str, Any]) -> bool:
        return not (x["id"] in dropped and x.get("origin") == "generated")

    party, met = [x for x in party if keep(x)], [x for x in met if keep(x)]

    # Undo party moves, the latest first.
    for x in sorted(gone, key=lambda x: x.seq, reverse=True):
        move = (x.meta or {}).get("party")
        if not isinstance(move, dict):
            continue
        src, dst = (party, met) if move.get("join") else (met, party)
        card = next((y for y in src if y["id"] == move.get("id")), None)
        if card is not None:
            src.remove(card)
            dst.append(card)

    state["companions"], state["encountered"] = party, met
    state["born"] = {k: v for k, v in born.items() if v < from_seq}

    # Encounter counters: random strangers keep their pace after the rollback.
    if god:
        rounds = [int(x.meta["round"]) for x in kept if x.meta and "round" in x.meta]
        if any(x.meta and "round" in x.meta for x in gone):
            r = max(rounds, default=0)
            state["godRounds"] = r
            state["lastSpawnTurn"] = min(int(state.get("lastSpawnTurn", 0)), r)
    else:
        prev = [
            int(x.meta["prevLastSpawnTurn"])
            for x in sorted(gone, key=lambda x: x.seq)
            if x.role in ANSWER_ROLES and x.meta and "prevLastSpawnTurn" in x.meta
        ]
        if prev:
            state["lastSpawnTurn"] = prev[0]
    return state


async def _next_seq(db: AsyncSession, campaign_id: uuid.UUID) -> int:
    current = await db.scalar(
        select(func.max(Message.seq)).where(Message.campaign_id == campaign_id)
    )
    return (current or 0) + 1


def _history(msgs: list[Message]) -> list[tuple[str, str]]:
    """The recent chronicle as the LLM roles read it."""
    limit = get_settings().history_messages
    out = []
    for m in msgs[-limit:]:
        if m.role == "npc":
            out.append(("npc", npc_history_text(str((m.meta or {}).get("speaker", "?")), m.text)))
        else:
            out.append((m.role, m.text))
    return out


ANSWER_ROLES = ("narrator", "npc")


def _last_answer(msgs: list[Message]) -> tuple[Message, list[Message]] | None:
    """The player's last line and the answer written to it (narration and characters'
    lines), if the chronicle ends with one."""
    for i in range(len(msgs) - 1, -1, -1):
        if msgs[i].role == "player":
            after = msgs[i + 1 :]
            if after and all(m.role in ANSWER_ROLES for m in after):
                return msgs[i], after
            return None
        if msgs[i].role not in ANSWER_ROLES:
            return None
    return None


def _turn_meta(answer: list[Message]) -> dict[str, Any]:
    """The notes of a whole answer: on its first line (or on the single narrator
    message of answers written before characters spoke for themselves)."""
    for m in answer:
        if m.meta and "prevLastSpawnTurn" in m.meta:
            return m.meta
    return (answer[0].meta or {}) if answer else {}


def _sse(event: str, data: Any) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False, default=str)}\n\n"


KEEPALIVE_SECONDS = 15.0


async def _with_keepalive(
    source: AsyncIterator[str], interval: float = KEEPALIVE_SECONDS
) -> AsyncIterator[str]:
    """Sends an SSE comment while a slow model thinks, so that nginx and the browser
    do not take the silence for a dead connection (a local model can be quiet for minutes)."""
    it = aiter(source)
    pending: asyncio.Task[str] | None = None
    try:
        while True:
            if pending is None:
                pending = asyncio.ensure_future(anext(it))
            done, _ = await asyncio.wait({pending}, timeout=interval)
            if not done:
                yield ": ping\n\n"
                continue
            task, pending = pending, None
            try:
                yield task.result()
            except StopAsyncIteration:
                return
    finally:
        if pending is not None:
            pending.cancel()
            with contextlib.suppress(BaseException):
                await pending
        aclose = getattr(it, "aclose", None)
        if aclose is not None:
            await aclose()


def _sse_response(source: AsyncIterator[str]) -> StreamingResponse:
    return StreamingResponse(
        _with_keepalive(source),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


def _stream(user_id: uuid.UUID, world_id: uuid.UUID, action: str | None) -> StreamingResponse:
    """Runs one turn and streams it. action=None rewrites the last narrator answer."""

    async def events() -> AsyncIterator[str]:
        try:
            async with SessionLocal() as db:
                world = await _own_world(db, user_id, world_id)
                c = await _campaign(db, world)
                await db.commit()
                msgs = await _messages(db, c.id)
                us = await llm_settings.load(db, user_id)
                await db.commit()

                state = c.state
                last_spawn = int(state.get("lastSpawnTurn", 0))
                replaced: list[Message] = []
                if action is None:
                    answer = _last_answer(msgs)
                    if answer is None:
                        msg = "Переписать можно только ответ на твой ход"
                        yield _sse("error", {"message": msg})
                        return
                    player, replaced = answer
                    turn_action = player.text
                    history_msgs = msgs[: msgs.index(player)]
                    meta = _turn_meta(replaced)
                    last_spawn = int(meta.get("prevLastSpawnTurn", last_spawn))
                    dropped = set(meta.get("newcomerIds") or [])
                    if meta.get("newcomerId"):  # answers written before several newcomers
                        dropped.add(meta["newcomerId"])
                    companions = [x for x in state.get("companions", []) if x["id"] not in dropped]
                    encountered = [
                        x for x in state.get("encountered", []) if x["id"] not in dropped
                    ]
                else:
                    turn_action = action
                    history_msgs = msgs
                    companions = state.get("companions", [])
                    encountered = state.get("encountered", [])

                if world.god_mode:
                    yield _sse("error", {"message": "В режиме Бога героем управляет ИИ"})
                    return
                turn = sum(1 for m in history_msgs if m.role == "player") + 1
                history = _history(history_msgs)
                inp = TurnInput(
                    world=_world_dict(world),
                    companions=companions,
                    encountered=encountered,
                    history=history,
                    action=turn_action,
                    turn=turn,
                    last_spawn_turn=last_spawn,
                    # An answer being rewritten must not remember its former self.
                    memory=memory.Memory(c.id, before_seq=replaced[0].seq if replaced else None),
                )

                def llms(role: Any) -> Any:
                    return llm_settings.llm_for(us, role)

                result: dict[str, Any] | None = None
                async for ev in run_turn(inp, llms, random.Random()):  # noqa: S311
                    if ev.kind == "result":
                        result = ev.data
                    elif ev.kind == "line_skip":
                        continue
                    else:
                        yield _sse(ev.kind, ev.data)
                assert result is not None

                # Persist the turn only once it has fully succeeded.
                seq = await _next_seq(db, c.id)
                if replaced:
                    seq = replaced[0].seq
                    await memory.forget_from(db, c.id, seq)
                    for old in replaced:
                        await db.delete(old)
                    await db.flush()
                else:
                    db.add(Message(campaign_id=c.id, seq=seq, role="player", text=turn_action))
                    seq += 1
                newcomers = result["newcomers"]
                born = {
                    k: v
                    for k, v in state.get("born", {}).items()
                    if not replaced or v < replaced[0].seq
                }
                if newcomers:
                    encountered = [*encountered, *newcomers]
                    last_spawn = turn
                    born |= {x["id"]: seq for x in newcomers}
                # The turn's own notes (plan, dice, newcomers) ride on its first line.
                for i, line in enumerate(result["lines"]):
                    meta = {**line["meta"], **result["meta"]} if i == 0 else line["meta"]
                    db.add(
                        Message(
                            campaign_id=c.id,
                            seq=seq + i,
                            role=line["role"],
                            text=line["text"],
                            meta=meta,
                        )
                    )
                c.state = {
                    **state,
                    "companions": companions,
                    "encountered": encountered,
                    "lastSpawnTurn": last_spawn,
                    "born": born,
                }
                flag_modified(c, "state")
                await db.commit()

                # The answer is saved; now its facts go into the book.
                if get_settings().facts:
                    yield _sse("status", {"text": "Летописец записывает факты…"})
                    await memory.Memory(c.id, lambda: llms("fact_keeper")).remember()
                out = await _campaign_out(db, c)
                yield _sse("done", out.model_dump(mode="json", by_alias=True))
        except HTTPException as exc:
            yield _sse("error", {"message": str(exc.detail)})
        except LLMError as exc:
            yield _sse("error", {"message": f"LLM: {exc}"})
        except Exception:
            log.exception("turn failed")
            yield _sse("error", {"message": "Сбой на сервере, подробности в логе бэкенда"})

    return _sse_response(events())


@router.post(
    "/worlds/{world_id}/campaign/turn",
    response_class=StreamingResponse,
    responses={200: {"content": {"text/event-stream": {}}}},
)
async def play_turn(world_id: uuid.UUID, data: TurnRequest, user: CurrentUser) -> StreamingResponse:
    """Server-sent events: status, npc (a new card), then for every line of the answer
    line_start {role, name, characterId}, delta (its text as written) and line
    {role, text, meta}; then done (the saved campaign) or error. Nothing is saved
    until the whole answer is written."""
    return _stream(user.id, world_id, data.action.strip())


@router.post(
    "/worlds/{world_id}/campaign/regenerate",
    response_class=StreamingResponse,
    responses={200: {"content": {"text/event-stream": {}}}},
)
async def regenerate(world_id: uuid.UUID, user: CurrentUser) -> StreamingResponse:
    """Rewrites the whole answer to the player's last line. Same events as /turn."""
    return _stream(user.id, world_id, None)


@router.post(
    "/worlds/{world_id}/campaign/auto",
    response_class=StreamingResponse,
    responses={200: {"content": {"text/event-stream": {}}}},
)
async def auto_scene(
    world_id: uuid.UUID, data: AutoRequest, user: CurrentUser
) -> StreamingResponse:
    """God mode: the characters talk among themselves for up to `limit` lines.

    Server-sent events: status, npc (a newcomer), line_start {role, name, characterId},
    delta (text of the line being written), line (a saved message: the will of the gods,
    if one was sent, then every finished line), then done (campaign)
    or error. Every line is saved as soon as it is written, so closing the connection
    stops the scene and keeps what was said.
    """
    return _sse_response(_auto_events(user.id, world_id, data))


async def _auto_events(
    user_id: uuid.UUID, world_id: uuid.UUID, data: AutoRequest
) -> AsyncIterator[str]:
    try:
        async with SessionLocal() as db:
            world = await _own_world(db, user_id, world_id)
            if not world.god_mode:
                yield _sse("error", {"message": "Режим Бога в этом мире выключен"})
                return
            c = await _campaign(db, world)
            us = await llm_settings.load(db, user_id)
            direction = data.direction.strip()
            will: Message | None = None
            if direction:
                will = Message(
                    campaign_id=c.id,
                    seq=await _next_seq(db, c.id),
                    role="system",
                    text=f"Воля богов: {direction}",
                    meta={"god": True},
                )
                db.add(will)
            await db.commit()
            if will is not None:
                await db.refresh(will)
                note = MessageOut.model_validate(will).model_dump(mode="json", by_alias=True)
                yield _sse("line", note)
            msgs = await _messages(db, c.id)
            state = c.state

            def llms(role: Any) -> Any:
                return llm_settings.llm_for(us, role)

            book = memory.Memory(c.id, lambda: llms("fact_keeper"))
            inp = AutoInput(
                world=_world_dict(world),
                companions=state.get("companions", []),
                encountered=state.get("encountered", []),
                history=_history(msgs),
                limit=data.limit or world.god_reply_limit,
                rounds=int(state.get("godRounds", 0)),
                last_spawn_round=int(state.get("lastSpawnTurn", 0)),
                memory=book,
            )

            seq = await _next_seq(db, c.id)
            async for ev in run_auto(inp, llms, random.Random()):  # noqa: S311
                if ev.kind == "npc":
                    st = dict(c.state)
                    st["encountered"] = [*st.get("encountered", []), ev.data]
                    # The line that follows gets this seq; deleting from there drops the card.
                    st["born"] = {**st.get("born", {}), ev.data["id"]: seq}
                    c.state = st
                    flag_modified(c, "state")
                    await db.commit()
                    yield _sse("npc", ev.data)
                elif ev.kind == "round":
                    c.state = {
                        **c.state,
                        "godRounds": ev.data["rounds"],
                        "lastSpawnTurn": ev.data["lastSpawnRound"],
                    }
                    flag_modified(c, "state")
                    await db.commit()
                elif ev.kind == "line":
                    m = Message(
                        campaign_id=c.id,
                        seq=seq,
                        role=ev.data["role"],
                        text=ev.data["text"],
                        meta=ev.data["meta"],
                    )
                    seq += 1
                    db.add(m)
                    await db.commit()
                    await db.refresh(m)
                    out = MessageOut.model_validate(m).model_dump(mode="json", by_alias=True)
                    yield _sse("line", out)
                else:
                    yield _sse(ev.kind, ev.data)
            if get_settings().facts:
                yield _sse("status", {"text": "Летописец записывает факты…"})
                await book.remember()
            out_c = await _campaign_out(db, c)
            yield _sse("done", out_c.model_dump(mode="json", by_alias=True))
    except HTTPException as exc:
        yield _sse("error", {"message": str(exc.detail)})
    except LLMError as exc:
        yield _sse("error", {"message": f"LLM: {exc}"})
    except Exception:
        log.exception("god-mode scene failed")
        yield _sse("error", {"message": "Сбой на сервере, подробности в логе бэкенда"})


# ---------- Characters ----------


@router.post("/characters/generate", response_model=Character)
async def generate_character(
    data: GenerateCharacterRequest, user: CurrentUser, db: DbSession
) -> Character:
    us: UserSettings = await llm_settings.load(db, user.id)
    await db.commit()
    world = {
        "title": data.world_title,
        "tone": data.world_tone,
        "description": data.world_description,
    }
    try:
        card = await generate_card(
            llm_settings.llm_for(us, "npc_cards"), world, data.hint, "", data.existing_names
        )
    except LLMError as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, f"LLM: {exc}") from exc
    card["origin"] = "initial"
    return Character.model_validate(card)

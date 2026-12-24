"""The book of facts of a playthrough: read it, correct it by hand, catch up on old lines."""

import uuid

from fastapi import APIRouter, HTTPException, status
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import CurrentUser, DbSession
from app.api.worlds import _campaign, _own_world
from app.config import get_settings
from app.game import llm_settings, memory
from app.llm.adapter import LLMError
from app.models import Campaign, Fact, FactKnower, Message, World
from app.schemas_game import FactBook, FactCharacter, FactIn, FactOut

router = APIRouter(prefix="/worlds/{world_id}/campaign/facts", tags=["facts"])


async def _open(
    db: AsyncSession, user_id: uuid.UUID, world_id: uuid.UUID
) -> tuple[World, Campaign, memory.Book]:
    w = await _own_world(db, user_id, world_id)
    c = await _campaign(db, w)
    book = await memory.load(db, c.id)
    await memory.sync_characters(db, book, memory.cards_of(w, c))
    return w, c, book


async def _out(db: AsyncSession, c: Campaign) -> FactBook:
    book = await memory.load(db, c.id)
    rows = await db.execute(
        select(Message.id, func.left(Message.text, 160)).where(
            Message.id.in_({f.source_message_id for f in book.facts if f.source_message_id})
        )
    )
    sources = {mid: str(text) for mid, text in rows}
    people = [e for e in book.entities.values() if e.kind == "character"]
    ids = {e.id for e in people}
    return FactBook.model_validate(
        {
            "facts": [
                FactOut.model_validate(
                    {
                        "id": f.id,
                        "kind": f.kind,
                        "subject": book.name(f.subject_id),
                        "object": book.name(f.object_id),
                        "state": f.value,
                        "text": f.text,
                        "pinned": f.pinned,
                        "manual": f.source_message_id is None,
                        "known_by": [k for k in book.knowers.get(f.id, {}) if k in ids],
                        "source": sources.get(f.source_message_id) if f.source_message_id else None,
                        "superseded_by": f.superseded_by,
                    }
                )
                for f in sorted(book.facts, key=lambda f: (f.seq, f.num))
            ],
            "characters": [
                FactCharacter(id=e.id, name=e.name)
                # Characters with a card first: they are the ones who can speak.
                for e in sorted(people, key=lambda e: (e.character_id is None, e.name))
            ],
            "names": sorted(e.name for e in book.entities.values()),
            "pending": await memory.pending_count(db, c.id),
            "error": await db.scalar(select(Campaign.memory_error).where(Campaign.id == c.id)),
            "enabled": get_settings().facts,
        }
    )


@router.get("", response_model=FactBook)
async def get_facts(world_id: uuid.UUID, user: CurrentUser, db: DbSession) -> FactBook:
    _, c, _ = await _open(db, user.id, world_id)
    await db.commit()
    return await _out(db, c)


async def _fill(db: AsyncSession, w: World, book: memory.Book, f: Fact, data: FactIn) -> None:
    """Writes the form into a fact and decides again what stands."""
    text, subject = data.text.strip(), data.subject.strip()
    if not text or not subject:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, "Нужны и сам факт, и о ком или о чём он"
        )
    f.subject_id = (await memory.resolve_entity(db, book, subject, "other", god_mode=w.god_mode)).id
    f.object_id = None
    if data.object.strip():
        kind = "place" if data.kind == "location" else "other"
        obj = await memory.resolve_entity(db, book, data.object, kind, god_mode=w.god_mode)
        f.object_id = obj.id
    f.kind, f.text, f.pinned = data.kind, text, data.pinned
    f.value = data.state if data.kind == "status" else None


async def _set_knowers(db: AsyncSession, book: memory.Book, f: Fact, who: set[uuid.UUID]) -> None:
    old = book.knowers.get(f.id, {})
    who &= book.entities.keys()
    gone = old.keys() - who
    if gone:
        await db.execute(
            delete(FactKnower).where(FactKnower.fact_id == f.id, FactKnower.entity_id.in_(gone))
        )
    for eid in who - old.keys():
        db.add(FactKnower(fact_id=f.id, entity_id=eid, seq=None))


@router.post("", response_model=FactBook, status_code=status.HTTP_201_CREATED)
async def add_fact(world_id: uuid.UUID, data: FactIn, user: CurrentUser, db: DbSession) -> FactBook:
    """Writes a fact by hand. It is true from now on and stays when lines are deleted."""
    w, c, book = await _open(db, user.id, world_id)
    seq = await db.scalar(select(func.max(Message.seq)).where(Message.campaign_id == c.id))
    f = Fact(
        id=uuid.uuid4(),
        campaign_id=c.id,
        num=max((x.num for x in book.facts), default=0) + 1,
        seq=seq or 0,
        source_message_id=None,
        superseded_by=None,
    )
    await _fill(db, w, book, f, data)
    db.add(f)
    await db.flush()
    book.facts.append(f)
    memory.settle(book)
    await _set_knowers(db, book, f, set(data.known_by))
    await db.commit()
    return await _out(db, c)


def _find(book: memory.Book, fact_id: uuid.UUID) -> Fact:
    f = next((x for x in book.facts if x.id == fact_id), None)
    if f is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Fact not found")
    return f


@router.put("/{fact_id}", response_model=FactBook)
async def edit_fact(
    world_id: uuid.UUID, fact_id: uuid.UUID, data: FactIn, user: CurrentUser, db: DbSession
) -> FactBook:
    """Corrects a fact. One read from a line still goes away together with that line."""
    w, c, book = await _open(db, user.id, world_id)
    f = _find(book, fact_id)
    before = memory.slot(f)
    await _fill(db, w, book, f, data)
    if memory.slot(f) != before:
        # It no longer speaks of the same thing, so what it had replaced stands again.
        for x in book.facts:
            if x.superseded_by == f.id:
                x.superseded_by = None
    memory.settle(book)
    await _set_knowers(db, book, f, set(data.known_by))
    await db.flush()
    await memory.prune_entities(db, book)
    await db.commit()
    return await _out(db, c)


@router.delete("/{fact_id}", response_model=FactBook)
async def delete_fact(
    world_id: uuid.UUID, fact_id: uuid.UUID, user: CurrentUser, db: DbSession
) -> FactBook:
    """Strikes a fact out. What it had replaced becomes true again."""
    _, c, book = await _open(db, user.id, world_id)
    await memory.remove_facts(db, book, {_find(book, fact_id).id})
    await memory.prune_entities(db, book)
    await db.commit()
    return await _out(db, c)


@router.post("/read", response_model=FactBook)
async def read_chronicle(world_id: uuid.UUID, user: CurrentUser, db: DbSession) -> FactBook:
    """Reads the oldest unread lines into the book, one batch per call: for playthroughs
    that began before the book existed, and for lines whose reading failed."""
    _, c, _ = await _open(db, user.id, world_id)
    us = await llm_settings.load(db, user.id)
    await db.commit()
    try:
        await memory.read_lines(c.id, llm_settings.llm_for(us, "fact_keeper"), newest=False)
    except LLMError as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, f"LLM: {exc}") from exc
    return await _out(db, c)

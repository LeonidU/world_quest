"""The book of facts: what is true in a playthrough, and who knows it.

After every answer one LLM call (role "fact_keeper") reads the new lines and returns the
facts they establish and the older facts they cancel. Code, not the model, decides what
stands: a character is in one place at a time and is either alive or dead, and a pinned
fact is never replaced. Before every line the facts about the scene are put into the prompt.

Every fact keeps the seq of the line it came from, so cutting the chronicle at a line cuts
the book at the same place, and what the cut facts had replaced becomes true again.

Works in its own short database sessions: no transaction is held while a model writes,
and a failure here never costs the player the answer.
"""

import logging
import re
import uuid
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from typing import Any, Literal, Protocol, cast, get_args

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator
from sqlalchemy import delete, func, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm.attributes import flag_modified

from app.config import get_settings
from app.db import SessionLocal
from app.game import prompts
from app.llm.adapter import LLM, LLMError
from app.models import Campaign, Entity, Fact, FactKnower, Message, World

log = logging.getLogger(__name__)

EntityKind = Literal["character", "place", "item", "other"]
FactKind = Literal["status", "location", "possession", "relation", "promise", "event"]
ENTITY_KINDS: tuple[str, ...] = get_args(EntityKind)
FACT_KINDS: tuple[str, ...] = get_args(FactKind)
PERSONA_ID = "persona"
MAX_ALIASES = 12


def norm(name: str) -> str:
    """A name as it is compared: no case, no "ё", no quotes or extra spaces."""
    name = name.casefold().replace("ё", "е")
    return re.sub(r"\s+", " ", re.sub(r"[«»\"“”'.,!?]", " ", name)).strip()


# ---------- What stands ----------


def slot(f: Fact) -> tuple[str, uuid.UUID] | None:
    """Facts in the same slot cannot be true together: one place, one of alive and dead."""
    if f.kind == "location":
        return ("location", f.subject_id)
    if f.kind == "status" and f.value in ("alive", "dead"):
        return ("life", f.subject_id)
    return None


def beaten(facts: Iterable[Fact]) -> dict[uuid.UUID, uuid.UUID]:
    """{loser: winner} for facts that share a slot. A pinned fact wins, then the latest."""
    slots: dict[tuple[str, uuid.UUID], list[Fact]] = {}
    for f in facts:
        key = slot(f)
        if key is not None:
            slots.setdefault(key, []).append(f)
    out: dict[uuid.UUID, uuid.UUID] = {}
    for rivals in slots.values():
        winner = max(rivals, key=lambda f: (f.pinned, f.seq, f.num))
        out |= {f.id: winner.id for f in rivals if f is not winner}
    return out


def standing(facts: Sequence[Fact], before_seq: int | None = None) -> list[Fact]:
    """The facts that are true now, or were before the line at before_seq was written."""
    by_id = {
        f.id: f
        for f in facts
        if before_seq is None or f.source_message_id is None or f.seq < before_seq
    }
    successor = {f.id: f.superseded_by for f in facts}

    def replaced(f: Fact) -> bool:
        nxt, seen = f.superseded_by, {f.id}
        while nxt is not None and nxt not in seen:
            if nxt in by_id:
                return True
            seen.add(nxt)
            nxt = successor.get(nxt)
        return False

    current = [f for f in by_id.values() if not replaced(f)]
    losers = beaten(current)
    return sorted((f for f in current if f.id not in losers), key=lambda f: (f.seq, f.num))


# ---------- The book ----------


@dataclass
class Book:
    campaign_id: uuid.UUID
    entities: dict[uuid.UUID, Entity] = field(default_factory=dict)
    facts: list[Fact] = field(default_factory=list)
    knowers: dict[uuid.UUID, dict[uuid.UUID, int | None]] = field(default_factory=dict)

    def by_character(self, character_id: str) -> Entity | None:
        return next((e for e in self.entities.values() if e.character_id == character_id), None)

    def name(self, entity_id: uuid.UUID | None) -> str:
        e = self.entities.get(entity_id) if entity_id else None
        return e.name if e else ""


async def load(db: AsyncSession, campaign_id: uuid.UUID) -> Book:
    book = Book(campaign_id)
    rows = await db.scalars(select(Entity).where(Entity.campaign_id == campaign_id))
    book.entities = {e.id: e for e in rows}
    facts = await db.scalars(select(Fact).where(Fact.campaign_id == campaign_id).order_by(Fact.num))
    book.facts = list(facts)
    known = await db.scalars(
        select(FactKnower)
        .join(Fact, Fact.id == FactKnower.fact_id)
        .where(Fact.campaign_id == campaign_id)
    )
    for k in known:
        book.knowers.setdefault(k.fact_id, {})[k.entity_id] = k.seq
    return book


def cards_of(world: World, campaign: Campaign) -> list[dict[str, Any]]:
    persona = prompts.persona_character({"persona": world.persona})
    state = campaign.state
    return [persona, *state.get("companions", []), *state.get("encountered", [])]


def _aliases(e: Entity) -> list[str]:
    return [str(a.get("text", "")) for a in e.aliases]


def _add_alias(book: Book, e: Entity, alias: str, seq: int | None) -> None:
    alias = alias.strip()[:80]
    key = norm(alias)
    if len(key) < 3 or len(e.aliases) >= MAX_ALIASES:
        return
    # A name that already means somebody ("стражник") must not start to mean two.
    if any(key == norm(n) for x in book.entities.values() for n in (x.name, *_aliases(x))):
        return
    e.aliases = [*e.aliases, {"text": alias, "seq": seq}]
    flag_modified(e, "aliases")


async def sync_characters(db: AsyncSession, book: Book, cards: list[dict[str, Any]]) -> None:
    """Every character with a card is in the book under the card's current name."""
    ids = {c["id"] for c in cards}
    for e in book.entities.values():
        if e.character_id is not None and e.character_id not in ids:
            e.character_id = None
    for c in cards:
        name = str(c.get("name") or "?")[:200]
        found = book.by_character(c["id"])
        if found is None:
            # Talked about before they appeared and got a card.
            found = next(
                (
                    e
                    for e in book.entities.values()
                    if e.character_id is None and norm(name) in map(norm, (e.name, *_aliases(e)))
                ),
                None,
            )
            if found is None:
                found = Entity(
                    id=uuid.uuid4(),
                    campaign_id=book.campaign_id,
                    kind="character",
                    name=name,
                    aliases=[],
                )
                db.add(found)
                book.entities[found.id] = found
            found.character_id, found.kind = c["id"], "character"
        if found.name != name:
            old, found.name = found.name, name
            _add_alias(book, found, old, None)
    await db.flush()


# ---------- Finding who is meant ----------


async def mentioned(db: AsyncSession, campaign_id: uuid.UUID, words: str) -> set[uuid.UUID]:
    """Entities named in the text, in any case form and with small typos (pg_trgm).

    A character is found by any word of the name ("Амвросия" for "Брат Амвросий"), anything
    else by all of them ("северной башне" for "Северная башня"), short ones aside."""
    if not words.strip():
        return set()
    rows = await db.execute(
        text(
            """
            SELECT e.id FROM entities e
            WHERE e.campaign_id = :campaign AND EXISTS (
                SELECT 1 FROM (
                    SELECT e.name AS n
                    UNION ALL SELECT a->>'text' FROM jsonb_array_elements(e.aliases) a
                ) names
                WHERE length(n) >= 2 AND (
                    word_similarity(lower(n), lower(:words)) >= 0.6
                    OR (
                        SELECT CASE WHEN e.kind = 'character' THEN bool_or(hit AND len >= 4)
                                    ELSE bool_and(hit) END
                        FROM (
                            SELECT length(w) AS len,
                                   word_similarity(lower(w), lower(:words)) >= 0.6 AS hit
                            FROM regexp_split_to_table(n, '\\s+') w
                            WHERE length(w) >= 3
                        ) parts
                    )
                )
            )
            """
        ),
        {"campaign": campaign_id, "words": words},
    )
    return set(rows.scalars())


def find_entity(
    book: Book, name: str, *, god_mode: bool = True, characters_only: bool = False
) -> Entity | None:
    key = norm(name)
    if not key:
        return None
    if not god_mode and key in ("герой", "игрок", "ты", "главный герой"):
        return book.by_character(PERSONA_ID)
    pool = [e for e in book.entities.values() if not characters_only or e.kind == "character"]
    for e in pool:
        if norm(e.name) == key:
            return e
    for e in pool:
        if key in map(norm, _aliases(e)):
            return e
    # "Амвросий" for "Брат Амвросий", if only one character fits.
    words = set(key.split())
    fits = [e for e in pool if e.kind == "character" and words <= set(norm(e.name).split())]
    return fits[0] if len(fits) == 1 else None


async def _similar(db: AsyncSession, book: Book, name: str, kind: str) -> Entity | None:
    """A place or an item under a slightly different name ("ключ от крипт"). Characters are
    left out: Александр and Александра are more alike than two forms of one name."""
    if kind == "character":
        return None
    rows = await db.scalars(
        select(Entity)
        .where(
            Entity.campaign_id == book.campaign_id,
            Entity.kind != "character",
            func.similarity(func.lower(Entity.name), name.lower()) >= 0.6,
        )
        .order_by(func.similarity(func.lower(Entity.name), name.lower()).desc())
    )
    digits = re.findall(r"\d+", name)
    return next((e for e in rows if re.findall(r"\d+", e.name) == digits), None)


async def resolve_entity(
    db: AsyncSession, book: Book, name: str, kind: str, *, god_mode: bool
) -> Entity:
    """The entity with this name; a new one if nobody and nothing is called so."""
    name = name.strip()[:200]
    e = find_entity(book, name, god_mode=god_mode) or await _similar(db, book, name, kind)
    if e is None:
        e = Entity(id=uuid.uuid4(), campaign_id=book.campaign_id, kind=kind, name=name, aliases=[])
        db.add(e)
        book.entities[e.id] = e
        await db.flush()
    elif e.kind == "other" and kind != "other":
        e.kind = kind
    return e


# ---------- Into the prompts ----------


@dataclass
class Recalled:
    text: str
    knowers: list[str]
    hero_knows: bool


def pick(
    book: Book, facts: list[Fact], scene: set[uuid.UUID], limit: int, hero: uuid.UUID | None
) -> list[Fact]:
    """The facts that touch the scene, at most `limit`, in the order they became true.

    Where the hero and the others are matters too, so the facts about those places are
    taken as well. When there are too many, pinned ones go first, then who is alive and
    where they are, then the facts with both sides in the scene, then the latest."""
    places = {f.object_id for f in facts if f.kind == "location" and f.subject_id == hero}
    wide = scene | {p for p in places if p}
    touching = [f for f in facts if f.subject_id in wide or f.object_id in wide]
    touching += [f for f in facts if f.pinned and f not in touching]

    def weight(f: Fact) -> tuple[bool, bool, bool, int, int]:
        both = f.subject_id in wide and f.object_id in wide
        return (f.pinned, slot(f) is not None, both, f.seq, f.num)

    best = sorted(touching, key=weight, reverse=True)[:limit]
    return sorted(best, key=lambda f: (f.seq, f.num))


class Recall(Protocol):
    """What the turn engine needs from the memory."""

    async def recall(
        self, words: str, cast: Iterable[str], knower: str | None = None
    ) -> list[Recalled]: ...

    async def due(self) -> bool: ...

    async def remember(self) -> None: ...


class Memory:
    """The memory of one playthrough, as the turn engine uses it.

    llm: gives the fact keeper's model; asked for late, so that a role left without a model
    is a note in the book and not a failed turn.
    before_seq: ignore what the lines from there on established (they are being rewritten).
    """

    def __init__(
        self,
        campaign_id: uuid.UUID,
        llm: Callable[[], LLM] | None = None,
        before_seq: int | None = None,
    ) -> None:
        self.campaign_id, self.llm, self.before_seq = campaign_id, llm, before_seq

    async def recall(
        self, words: str, cast: Iterable[str], knower: str | None = None
    ) -> list[Recalled]:
        """The facts about a scene: everything, or only what one character knows.

        words: the text of the scene; cast: ids of the characters in it."""
        s = get_settings()
        if not s.facts:
            return []
        async with SessionLocal() as db:
            book = await load(db, self.campaign_id)
            if not book.facts:
                return []
            scene = await mentioned(db, self.campaign_id, words)
        hero = book.by_character(PERSONA_ID)
        ids = {*cast, *([knower] if knower else [])}
        scene |= {e.id for e in book.entities.values() if e.character_id in ids}
        facts = standing(book.facts, self.before_seq)

        def knows(f: Fact, e: Entity | None) -> bool:
            known = book.knowers.get(f.id, {})
            if e is None or e.id not in known:
                return False
            seq = known[e.id]
            return self.before_seq is None or seq is None or seq < self.before_seq

        limit = s.facts_in_prompt
        center = hero
        if knower is not None:
            center = book.by_character(knower)
            facts = [f for f in facts if knows(f, center)]
            limit = s.facts_in_voice_prompt
        return [
            Recalled(
                text=f.text,
                knowers=[e.name for e in book.entities.values() if knows(f, e)],
                hero_knows=knows(f, hero),
            )
            for f in pick(book, facts, scene, limit, center.id if center else None)
        ]

    async def due(self) -> bool:
        """God mode writes many lines in one run: the book is filled in every few lines."""
        s = get_settings()
        if not s.facts or self.llm is None:
            return False
        async with SessionLocal() as db:
            return await pending_count(db, self.campaign_id) >= s.facts_every_lines

    async def remember(self) -> None:
        """Reads the latest unread lines into the book. Never raises: a failure is noted
        in the campaign and the lines are read again next time."""
        if not get_settings().facts or self.llm is None:
            return
        try:
            await read_lines(self.campaign_id, self.llm(), newest=True)
        except LLMError as exc:
            log.warning("fact extraction failed: %s", exc)
            await _note_error(self.campaign_id, str(exc))
        except Exception:
            log.exception("fact extraction failed")
            await _note_error(self.campaign_id, "сбой на сервере, подробности в логе бэкенда")


async def _note_error(campaign_id: uuid.UUID, message: str) -> None:
    async with SessionLocal() as db:
        await db.execute(
            update(Campaign).where(Campaign.id == campaign_id).values(memory_error=message)
        )
        await db.commit()


# ---------- Reading the chronicle ----------


def _as_list(v: Any) -> Any:
    if v is None or v == "":
        return []
    return v if isinstance(v, list) else [v]


def _as_number(v: Any) -> int | None:
    """3, "3" and "F3" alike: models copy the numbers in every way."""
    m = re.search(r"\d+", str(v)) if v is not None else None
    return int(m.group()) if m else None


class _Out(BaseModel):
    model_config = ConfigDict(extra="ignore", coerce_numbers_to_str=True)


class ReadEntity(_Out):
    name: str = Field(min_length=1)
    kind: str = "other"
    aliases: list[str] = []

    _lists = field_validator("aliases", mode="before")(_as_list)


class ReadFact(_Out):
    line: int | None = None
    subject: str = Field(min_length=1)
    kind: str = "event"
    object: str | None = None
    state: str | None = None
    text: str = Field(min_length=1)
    replaces: list[int] = []
    known_by: list[str] = []

    _numbers = field_validator("line", mode="before")(_as_number)
    _names = field_validator("known_by", mode="before")(_as_list)

    @field_validator("replaces", mode="before")
    @classmethod
    def _nums(cls, v: Any) -> list[int]:
        return [n for n in map(_as_number, _as_list(v)) if n is not None]


class Learned(_Out):
    line: int | None = None
    fact: int
    who: list[str] = []

    _numbers = field_validator("line", "fact", mode="before")(_as_number)
    _names = field_validator("who", mode="before")(_as_list)


@dataclass
class Reading:
    """The keeper's answer. One malformed item is dropped, the rest is kept."""

    entities: list[ReadEntity]
    facts: list[ReadFact]
    learned: list[Learned]


def parse_reading(raw: dict[str, Any]) -> Reading:
    if not isinstance(raw.get("facts"), list):
        raise LLMError("летописец фактов вернул JSON без списка facts")

    def items[T: BaseModel](key: str, model: type[T]) -> list[T]:
        out = []
        value = raw.get(key)
        for x in value if isinstance(value, list) else []:
            try:
                out.append(model.model_validate(x))
            except ValidationError as exc:
                log.warning("dropped a malformed item of %s: %s", key, exc.errors()[:1])
        return out

    return Reading(
        entities=items("entities", ReadEntity),
        facts=items("facts", ReadFact),
        learned=items("learned", Learned),
    )


async def pending_count(db: AsyncSession, campaign_id: uuid.UUID) -> int:
    n = await db.scalar(
        select(func.count())
        .select_from(Message)
        .where(Message.campaign_id == campaign_id, Message.remembered.is_(False))
    )
    return n or 0


async def read_lines(campaign_id: uuid.UUID, llm: LLM, *, newest: bool) -> None:
    """Reads one batch of unread lines: the latest ones after an answer, the oldest ones
    when the player asks to catch up on a chronicle that began before the book."""
    size = get_settings().facts_batch_lines
    async with SessionLocal() as db:
        order = Message.seq.desc() if newest else Message.seq.asc()
        rows = await db.scalars(
            select(Message.id)
            .where(Message.campaign_id == campaign_id, Message.remembered.is_(False))
            .order_by(order)
            .limit(size)
        )
        todo = list(rows)
    if newest:
        todo.reverse()
    failures = 0
    while todo:
        batch = todo[:size]
        try:
            await _read_batch(campaign_id, llm, batch)
        except LLMError as exc:
            # An answer cut off in the middle is bad JSON too: ask about fewer lines.
            failures += 1
            if "JSON" not in str(exc) or failures > 2:
                raise
            size = max(1, len(batch) // 2)
            continue
        todo = todo[len(batch) :]


async def _read_batch(campaign_id: uuid.UUID, llm: LLM, ids: list[uuid.UUID]) -> None:
    async with SessionLocal() as db:
        c = await db.get(Campaign, campaign_id)
        world = await db.get(World, c.world_id) if c else None
        if c is None or world is None:
            return
        lines = await _lines(db, ids)
        if not lines:
            return
        book = await load(db, campaign_id)
        cards = cards_of(world, c)
        await sync_characters(db, book, cards)
        await db.commit()

        words = "\n".join(m.text for m in lines)
        scene = await mentioned(db, campaign_id, words)
        present = _present(lines, c, book)
        hero = book.by_character(PERSONA_ID)
        near = scene | present | ({hero.id} if hero else set())
        known = pick(
            book,
            standing(book.facts),
            near,
            get_settings().facts_in_keeper_prompt,
            hero.id if hero else None,
        )
        about = near | {f.subject_id for f in known} | {f.object_id for f in known if f.object_id}
        entities = [
            (e.name, e.kind, _aliases(e))
            for e in book.entities.values()
            if e.id in about or e.character_id is not None
        ]
        system, msgs = prompts.fact_keeper_messages(
            {"persona": world.persona, "godMode": world.god_mode, "title": world.title},
            cards,
            entities,
            [(f.num, f.text, [book.name(k) for k in book.knowers.get(f.id, {})]) for f in known],
            [(m.role, _speaker(m), m.text, str((m.meta or {}).get("intent", ""))) for m in lines],
            [book.name(p) for p in present],
        )
        shown = {f.num for f in known}
        texts = {m.id: m.text for m in lines}

    reading = parse_reading(await llm.complete_json(system, msgs, max_tokens=3000))

    async with SessionLocal() as db:
        # One writer at a time; the chronicle may have been cut or edited meanwhile.
        locked = select(Campaign).where(Campaign.id == campaign_id).with_for_update()
        c = await db.scalar(locked)
        if c is None:
            return
        lines = [m for m in await _lines(db, ids) if not m.remembered]
        if [(m.id, m.text) for m in lines] != list(texts.items()):
            log.info("the chronicle changed while its facts were being read; skipped")
            return
        book = await load(db, campaign_id)
        await write_reading(
            db, book, reading, lines, _present(lines, c, book), shown, god_mode=world.god_mode
        )
        for m in lines:
            m.remembered = True
        c.memory_error = None
        await db.commit()


async def _lines(db: AsyncSession, ids: list[uuid.UUID]) -> list[Message]:
    rows = await db.scalars(select(Message).where(Message.id.in_(ids)).order_by(Message.seq))
    return list(rows)


def _speaker(m: Message) -> str:
    return str((m.meta or {}).get("speaker", "?")) if m.role == "npc" else ""


def _present(lines: list[Message], c: Campaign, book: Book) -> set[uuid.UUID]:
    """Who was there: the hero and companions, whoever spoke, and whom the director placed."""
    ids = {PERSONA_ID, *(x["id"] for x in c.state.get("companions", []))}
    names: list[str] = []
    for m in lines:
        meta = m.meta or {}
        if meta.get("characterId"):
            ids.add(str(meta["characterId"]))
        plan = meta.get("director")
        if isinstance(plan, dict) and isinstance(plan.get("present"), list):
            names += [str(n) for n in plan["present"]]
    out = {e.id for e in book.entities.values() if e.character_id in ids}
    found = (find_entity(book, n, characters_only=True) for n in names)
    return out | {e.id for e in found if e is not None}


async def write_reading(
    db: AsyncSession,
    book: Book,
    reading: Reading,
    lines: list[Message],
    present: set[uuid.UUID],
    shown: set[int],
    *,
    god_mode: bool,
) -> None:
    """Puts what the keeper read into the book. `shown`: numbers of the facts it was given."""
    hero = book.by_character(PERSONA_ID)
    kinds: dict[str, str] = {}

    def line_of(n: int | None) -> Message:
        return lines[n - 1] if n is not None and 1 <= n <= len(lines) else lines[-1]

    for re_ in reading.entities:
        kind = re_.kind if re_.kind in ENTITY_KINDS else "other"
        for title in (re_.name, *re_.aliases):
            kinds[norm(title)] = kind

    def people(names: list[str]) -> set[uuid.UUID]:
        out: set[uuid.UUID] = set()
        for n in names:
            if norm(n) in ("все", "все присутствующие"):
                out |= present
            elif e := find_entity(book, n, god_mode=god_mode, characters_only=True):
                out.add(e.id)
        return out

    def tell(f: Fact, who: set[uuid.UUID], seq: int) -> None:
        known = book.knowers.setdefault(f.id, {})
        for eid in who - known.keys():
            known[eid] = seq
            db.add(FactKnower(fact_id=f.id, entity_id=eid, seq=seq))

    num = max((f.num for f in book.facts), default=0)
    by_num = {f.num: f for f in book.facts if f.num in shown}
    for rf in reading.facts[: 4 * len(lines) + 8]:
        m = line_of(rf.line)
        kind = rf.kind if rf.kind in FACT_KINDS else "event"
        subject = await resolve_entity(
            db, book, rf.subject, kinds.get(norm(rf.subject), "other"), god_mode=god_mode
        )
        obj = None
        if rf.object and norm(rf.object):
            guess = kinds.get(norm(rf.object), "place" if kind == "location" else "other")
            obj = await resolve_entity(db, book, rf.object, guess, god_mode=god_mode)
        value = rf.state if kind == "status" and rf.state in ("alive", "dead") else None

        who = people(rf.known_by) or set(present)
        speaker = (m.meta or {}).get("characterId") if m.role == "npc" else None
        if speaker and (e := book.by_character(str(speaker))):
            who.add(e.id)
        if hero is not None and not god_mode:
            who.add(hero.id)  # the player has read the line

        new = Fact(
            id=uuid.uuid4(),
            campaign_id=book.campaign_id,
            num=num + 1,
            kind=kind,
            subject_id=subject.id,
            object_id=obj.id if obj else None,
            value=value,
            text=rf.text.strip()[:500],
            source_message_id=m.id,
            seq=m.seq,
            superseded_by=None,
            pinned=False,
        )
        same = next((f for f in standing(book.facts) if _restates(new, f)), None)
        if same is not None:
            tell(same, who, m.seq)
            continue
        num += 1
        db.add(new)
        await db.flush()
        book.facts.append(new)
        tell(new, who, m.seq)
        for n in rf.replaces:
            old = by_num.get(n)
            # A weak model may cancel anything: only an older fact about the same matter.
            if (
                old is not None
                and not old.pinned
                and old.superseded_by is None
                and old.seq <= new.seq
                and {old.subject_id, old.object_id} & ({new.subject_id, new.object_id} - {None})
            ):
                old.superseded_by = new.id
        settle(book)
        await db.flush()

    # Other names last: by now the entities they belong to exist.
    for re_ in reading.entities:
        e = find_entity(book, re_.name, god_mode=god_mode)
        for alias in re_.aliases if e else []:
            _add_alias(book, cast(Entity, e), alias, lines[-1].seq)

    for ln in reading.learned:
        heard = by_num.get(ln.fact)
        if heard is not None:
            tell(heard, people(ln.who), line_of(ln.line).seq)
    await db.flush()


def _restates(new: Fact, old: Fact) -> bool:
    """The same thing said again; it teaches nothing except to those who hear it."""
    if old.seq > new.seq or old.subject_id != new.subject_id or old.kind != new.kind:
        return False
    if norm(old.text) == norm(new.text):
        return True
    if new.kind == "location":
        return new.object_id is not None and old.object_id == new.object_id
    return new.value is not None and old.value == new.value


def settle(book: Book) -> None:
    """Leaves one standing fact in every slot."""
    for loser, winner in beaten([f for f in book.facts if f.superseded_by is None]).items():
        next(f for f in book.facts if f.id == loser).superseded_by = winner


# ---------- Rolling back ----------


async def remove_facts(db: AsyncSession, book: Book, gone: set[uuid.UUID]) -> None:
    """Takes facts out of the book; what they had replaced stands again, unless something
    later that stays has replaced it too."""
    successor = {f.id: f.superseded_by for f in book.facts}
    kept = [f for f in book.facts if f.id not in gone]
    for f in kept:
        nxt = f.superseded_by
        while nxt is not None and nxt in gone:
            nxt = successor[nxt]
        f.superseded_by = nxt
    book.facts = kept
    settle(book)
    await db.flush()
    if gone:
        await db.execute(delete(Fact).where(Fact.id.in_(gone)))


async def forget_from(db: AsyncSession, campaign_id: uuid.UUID, seq: int) -> None:
    """The book as it was before the line at seq: call before those lines are deleted.

    Facts written by hand stay, like hand-made edits of the cards."""
    book = await load(db, campaign_id)
    for f in book.facts:
        if f.source_message_id is None and f.seq >= seq:
            f.seq = seq - 1
    gone = {f.id for f in book.facts if f.source_message_id is not None and f.seq >= seq}
    await remove_facts(db, book, gone)
    fact_ids = select(Fact.id).where(Fact.campaign_id == campaign_id)
    await db.execute(
        delete(FactKnower).where(FactKnower.fact_id.in_(fact_ids), FactKnower.seq >= seq)
    )
    for e in book.entities.values():
        kept = [a for a in e.aliases if a.get("seq") is None or a["seq"] < seq]
        if len(kept) != len(e.aliases):
            e.aliases = kept
            flag_modified(e, "aliases")
    await prune_entities(db, book)


async def forget_line(db: AsyncSession, m: Message) -> None:
    """A line was edited: its facts go, and it will be read again."""
    book = await load(db, m.campaign_id)
    await remove_facts(db, book, {f.id for f in book.facts if f.source_message_id == m.id})
    await prune_entities(db, book)
    m.remembered = False


async def prune_entities(db: AsyncSession, book: Book) -> None:
    """Forgets places, items and people without a card that no fact mentions any more."""
    used = {f.subject_id for f in book.facts} | {f.object_id for f in book.facts}
    used |= {k for f in book.facts for k in book.knowers.get(f.id, {})}
    idle = [e.id for e in book.entities.values() if e.character_id is None and e.id not in used]
    if idle:
        await db.flush()
        await db.execute(delete(Entity).where(Entity.id.in_(idle)))

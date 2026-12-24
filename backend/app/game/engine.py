"""One turn of the story: director -> (card generator) -> NPC voices -> narrator.

The engine works on plain dicts and yields events; the API layer persists the result.
Whether a new NPC appears is rolled here, in code; the director only shapes the encounter.
"""

import asyncio
import logging
import random
import re
import uuid
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass, field
from typing import Any

from app.config import get_settings
from app.game import prompts
from app.game.memory import PERSONA_ID, Recall, Recalled
from app.llm.adapter import LLM, LLMError
from app.schemas_game import RoleKey

log = logging.getLogger(__name__)


def strip_speaker(text: str, name: str) -> str:
    """Drop a leading "Name:" (or "**Name:**") that models like to put before a line."""
    names = "|".join(re.escape(n) for n in {name, *name.split()[:1]} if n)
    if not names:
        return text.strip()
    pattern = rf"^\s*(\*{{1,2}})?\s*(?:{names})\s*:\s*(?(1)\1)"
    return re.sub(pattern, "", text, count=1, flags=re.IGNORECASE).strip()


Char = dict[str, Any]
LLMFactory = Callable[[RoleKey], LLM]


def new_char_id() -> str:
    return uuid.uuid4().hex[:10]


@dataclass
class TurnInput:
    world: Char
    companions: list[Char]
    encountered: list[Char]
    history: list[tuple[str, str]]  # (role, text), oldest first, without the current action
    action: str
    turn: int  # number of this player turn, from 1
    last_spawn_turn: int
    memory: Recall | None = None  # the book of facts


@dataclass
class Event:
    kind: str  # status | npc | delta | result
    data: dict[str, Any] = field(default_factory=dict)


def matching_lore(world: Char, history: list[tuple[str, str]], action: str) -> list[Char]:
    recent = " ".join(t for _, t in history[-4:]) + " " + action
    haystack = recent.casefold()
    return [
        e
        for e in world.get("lorebook", [])
        if any(k.strip() and k.strip().casefold() in haystack for k in e.get("keys", []))
    ]


async def recall(
    memory: Recall | None,
    history: list[tuple[str, str]],
    cast: list[Char],
    extra: str = "",
    knower: str | None = None,
) -> list[Recalled]:
    """Facts about whoever is in the scene and whatever the last lines mention."""
    if memory is None:
        return []
    words = "\n".join([*(t for _, t in history[-4:]), extra])
    return await memory.recall(words, [PERSONA_ID, *(c["id"] for c in cast)], knower)


def truth(facts: list[Recalled], *, player_reads: bool = False) -> str:
    rows = [(f.text, f.knowers, f.hero_knows) for f in facts]
    return prompts.truth_block(rows, player_reads=player_reads)


def roll_encounter(turn: int, last_spawn_turn: int, rng: random.Random) -> bool:
    s = get_settings()
    if turn - last_spawn_turn < s.encounter_cooldown_turns:
        return False
    return rng.random() < s.encounter_chance


def _find(chars: list[Char], name: str) -> Char | None:
    key = name.strip().casefold()
    for c in chars:
        n = c.get("name", "").casefold()
        if n == key or (key and (key in n or n in key)):
            return c
    return None


async def generate_card(
    llm: LLM, world: Char, concept: str, role: str, existing: list[str], name: str = ""
) -> Char:
    system, msgs = prompts.card_messages(world, concept, role, existing, name)
    raw = await llm.complete_json(system, msgs, max_tokens=800)
    card_name = str(raw.get("name") or "").strip() or name.strip()
    if not card_name:
        raise LLMError("генератор карточек не дал персонажу имени")
    return {
        "id": new_char_id(),
        "name": card_name[:120],
        "role": str(raw.get("role") or "")[:200],
        "description": str(raw.get("description") or "")[:4000],
        "personality": str(raw.get("personality") or "")[:4000],
        "origin": "generated",
    }


# Names the director uses for "nobody in particular", not for a character.
NOT_A_CHARACTER = {"", "NEW", "NARRATOR", "РАССКАЗЧИК"}


def newcomer_requests(plan: Char, speakers: list[tuple[str, str]], known: list[Char]) -> list[Char]:
    """Who needs a new card: everyone the director declared, and, as a safety net, every
    speaker the plan names who has no card yet. Speakers are (name, intent) pairs."""
    raw: list[Any] = []
    if isinstance(plan.get("new_npcs"), list):
        raw += plan["new_npcs"]
    if isinstance(plan.get("new_npc"), dict):  # the older single-newcomer shape
        raw.append(plan["new_npc"])
    out: list[Char] = []
    seen: set[str] = set()

    def add(name: str, concept: str, role: str) -> None:
        key = name.strip().casefold()
        if key.upper() in NOT_A_CHARACTER:
            key = ""
        if key and (key in seen or _find(known, name)):
            return
        if not key and not concept:
            return
        seen.add(key)
        out.append({"name": name.strip() if key else "", "concept": concept, "role": role})

    for r in raw:
        if isinstance(r, dict):
            add(str(r.get("name") or ""), str(r.get("concept") or ""), str(r.get("role") or ""))
    for name, intent in speakers:
        if name.strip().upper() not in NOT_A_CHARACTER:
            add(name, f"{name.strip()}: {intent}".rstrip(": "), "")
    return out[: get_settings().max_new_npcs]


async def create_cards(
    llm: LLM, world: Char, requests: list[Char], known: list[Char]
) -> tuple[list[tuple[Char, Char]], list[str]]:
    """Generates cards for the requests in parallel. Returns (request, card) pairs and
    errors; a card that repeats a known character or another new card is dropped."""
    names = [c.get("name", "") for c in known]
    results = await asyncio.gather(
        *(generate_card(llm, world, r["concept"], r["role"], names, r["name"]) for r in requests),
        return_exceptions=True,
    )
    made: list[tuple[Char, Char]] = []
    errors: list[str] = []
    taken = {n.casefold() for n in names}
    for req, res in zip(requests, results, strict=True):
        if isinstance(res, BaseException):
            if not isinstance(res, LLMError):
                raise res
            log.warning("card generation failed: %s", res)
            errors.append(str(res))
        elif res["name"].casefold() in taken:
            errors.append(f"генератор повторил известного персонажа: {res['name']}")
        else:
            taken.add(res["name"].casefold())
            made.append((req, res))
    return made, errors


def resolve(name: str, cast: list[Char], made: list[tuple[Char, Char]]) -> Char | None:
    """Finds a speaker among known characters and this round's newcomers, who may be
    named as the director called them ("стражник") or by their new card name."""
    if name.strip().upper() == "NEW":
        return made[0][1] if made else None
    key = name.strip().casefold()
    for req, card in made:
        if key and req["name"].casefold() == key:
            return card
    return _find(cast, name) or _find([c for _, c in made], name)


async def scan_newcomers(
    llms: LLMFactory, world: Char, known: list[Char], text: str
) -> tuple[list[Char], list[str]]:
    """Safety net after the narrator: anyone who spoke or acted in the text without a
    card gets one, even if the director forgot to declare them."""
    system, msgs = prompts.scan_messages(world, known, text)
    llm = llms("npc_cards")
    try:
        raw = await llm.complete_json(system, msgs, max_tokens=500)
    except LLMError as exc:
        log.warning("newcomer scan failed: %s", exc)
        return [], [f"проверка новых лиц: {exc}"]
    found = raw.get("characters")
    if not isinstance(found, list):
        return [], []
    persona = prompts.persona_character(world)
    requests = newcomer_requests(
        {"new_npcs": [f for f in found if isinstance(f, dict) and f.get("name")]},
        [],
        [*known, persona],
    )
    made, errors = await create_cards(llm, world, requests, [*known, persona])
    return [c for _, c in made], errors


NARRATOR_NAMES = {"NARRATOR", "РАССКАЗЧИК"}


def planned_lines(plan: Char, limit: int) -> list[tuple[str, str]]:
    """The director's lines as (speaker, intent), in order. Older plans listed only
    "speakers": then the narrator opens the answer and the speakers follow."""
    raw = plan.get("lines")
    out: list[tuple[str, str]] = []
    if isinstance(raw, list):
        for ln in raw:
            if isinstance(ln, dict):
                name = str(ln.get("speaker") or ln.get("name") or "").strip()
                out.append((name or "NARRATOR", str(ln.get("intent") or "")))
    elif isinstance(plan.get("speakers"), list):
        out.append(("NARRATOR", str(plan.get("scene") or "")))
        for sp in plan["speakers"]:
            if isinstance(sp, dict) and str(sp.get("name") or "").strip():
                out.append((str(sp["name"]).strip(), str(sp.get("intent") or "")))
    return out[:limit]


def is_narrator(name: str) -> bool:
    return name.strip().upper() in NARRATOR_NAMES


def clean_voice(text: str, name: str) -> str:
    """A character's line without the name or quotes that models like to add around it."""
    text = strip_speaker(text, name)
    if len(text) > 1 and text[0] in '"«“' and text[-1] in '"»”' and text.count(text[0]) <= 2:
        text = text[1:-1].strip()
    return text


def clean_narration(text: str) -> str:
    """Narration is plain prose: no "Рассказчик:" in front, no roleplay asterisks."""
    text = re.sub(r"^\s*\**\s*(?:Рассказчик|Narrator)\s*:\s*\**", "", text, flags=re.IGNORECASE)
    return re.sub(r"\*+", "", text).strip()


def _same(a: Char | None, b: Char | None) -> bool:
    return (a and a["id"]) == (b and b["id"])


async def run_turn(
    inp: TurnInput, llms: LLMFactory, rng: random.Random | None = None
) -> AsyncIterator[Event]:
    """One answer to the player's action, staged by the director as separate lines.

    Yields status, npc (a new card), line_start {role, name, characterId}, delta, line
    {role, text, meta} for each finished line (not saved yet), then result
    {lines, meta, newcomers}. The caller saves the turn only once it has fully succeeded.
    """
    s = get_settings()
    rng = rng or random.Random()  # noqa: S311 (story dice, not crypto)
    lore = matching_lore(inp.world, inp.history, inp.action)
    encounter = roll_encounter(inp.turn, inp.last_spawn_turn, rng)

    # 1. Director stages the answer: who speaks, in which order, and narration between.
    yield Event("status", {"text": "Режиссёр обдумывает сцену…"})
    facts = await recall(inp.memory, inp.history, inp.companions, inp.action)
    system, msgs = prompts.director_messages(
        inp.world,
        inp.companions,
        inp.encountered,
        lore,
        inp.history,
        inp.action,
        encounter,
        s.turn_lines,
        truth(facts),
    )
    plan: Char
    try:
        plan = await llms("director").complete_json(system, msgs, max_tokens=900)
    except LLMError as exc:
        # A broken plan should not cost the player the turn: narrate without one.
        if "JSON" not in str(exc):
            raise
        log.warning("director returned bad JSON: %s", exc)
        plan = {"scene": "", "error": str(exc)}

    # 2. Card generator: everyone who enters the scene gets a card, declared or not.
    cast = inp.companions + inp.encountered
    persona = prompts.persona_character(inp.world)
    planned = planned_lines(plan, s.turn_lines)
    speakers = [(n, i) for n, i in planned if not is_narrator(n)]
    newcomers: list[Char] = []
    made: list[tuple[Char, Char]] = []
    card_errors: list[str] = []
    requests = newcomer_requests(plan, speakers, [*cast, persona])
    if requests:
        yield Event("status", {"text": "Из полумрака кто-то выступает…"})
        made, card_errors = await create_cards(
            llms("npc_cards"), inp.world, requests, [*cast, persona]
        )
        newcomers = [c for _, c in made]
        for c in newcomers:
            yield Event("npc", c)

    # 3. Who speaks: the narrator, or a character with a card. Nobody speaks for the hero,
    # and nobody twice in a row.
    lines: list[tuple[Char | None, str]] = []
    for name, intent in planned:
        who = None if is_narrator(name) else resolve(name, [*cast, *newcomers], made)
        if who is None and not is_narrator(name):
            continue
        if who is not None and who["id"] == persona["id"]:
            continue
        if lines and _same(lines[-1][0], who):
            if who is None:  # two narrations in a row: one description
                lines[-1] = (None, f"{lines[-1][1]} {intent}".strip())
            continue
        lines.append((who, intent))
    if not lines:
        lines.append((None, str(plan.get("scene") or "")))

    # 4. Each line is its own call: the narrator describes, every character speaks for
    # itself from its own card and hears what was said before it.
    scene, hook = str(plan.get("scene") or ""), str(plan.get("hook") or "")
    history = [*inp.history, ("player", inp.action)]
    present = [*inp.companions, *newcomers]
    present += [c for c, _ in lines if c is not None and all(c["id"] != p["id"] for p in present)]
    newcomer_ids = {c["id"] for c in newcomers}
    out: list[Char] = []
    narrated = False
    for who, intent in lines:
        about = f"{scene}\n{intent}"
        if who is None:
            role, name = "narrator", "Рассказчик"
            facts = await recall(inp.memory, history, present, about)
            system, msgs = prompts.narrator_messages(
                inp.world,
                inp.companions,
                inp.encountered,
                newcomers,
                lore,
                history,
                scene,
                intent,
                "" if narrated else hook,
                truth(facts, player_reads=True),
            )
            llm, max_tokens = llms("narrator"), 700
            narrated = True
        else:
            role, name = "npc", who["name"]
            facts = await recall(inp.memory, history, present, about, knower=who["id"])
            known = prompts.known_block([f.text for f in facts])
            system, msgs = prompts.voice_messages(
                inp.world, who, present, history, scene, intent, known
            )
            llm, max_tokens = llms("npc_voice"), 300
        yield Event("line_start", {"role": role, "name": name, "characterId": who and who["id"]})
        chunks: list[str] = []
        try:
            async for delta in llm.stream(system, msgs, max_tokens=max_tokens):
                chunks.append(delta)
                yield Event("delta", {"text": delta})
        except LLMError as exc:
            if who is None:
                raise
            # One silent character must not cost the whole answer.
            log.warning("npc voice failed: %s", exc)
            yield Event("line_skip", {"name": name, "error": str(exc)})
            continue
        raw = "".join(chunks).strip()
        text = clean_narration(raw) if who is None else clean_voice(raw, name)
        if not text:
            log.warning("empty line from %s", name)
            yield Event("line_skip", {"name": name})
            continue
        meta: Char = {"intent": intent, "scene": scene}
        if facts:
            meta["facts"] = [f.text for f in facts]
        if who is not None:
            meta |= {"speaker": name, "characterId": who["id"]}
            if who["id"] in newcomer_ids:
                meta["newcomer"] = True
            history.append(("npc", f"{name}: {text}"))
        else:
            history.append(("narrator", text))
        line = {"role": role, "text": text, "meta": meta}
        out.append(line)
        yield Event("line", line)
    if not out:
        raise LLMError("модели вернули пустой ответ")

    # 5. Safety net: whoever the narration brought in without a card gets one now.
    narration = "\n\n".join(ln["text"] for ln in out if ln["role"] == "narrator")
    if s.npc_scan and narration:
        yield Event("status", {"text": "Летописец вносит в хронику новые лица…"})
        found, errors = await scan_newcomers(llms, inp.world, [*cast, *newcomers], narration)
        card_errors += errors
        for c in found:
            yield Event("npc", c)
        newcomers += found

    if card_errors:
        plan["new_npc_error"] = "; ".join(card_errors)
    meta = {
        "director": plan,
        "encounterRolled": encounter,
        "lore": [e.get("id") for e in lore],
        "newcomerIds": [c["id"] for c in newcomers],
        "prevLastSpawnTurn": inp.last_spawn_turn,
    }
    yield Event("result", {"lines": out, "meta": meta, "newcomers": newcomers})

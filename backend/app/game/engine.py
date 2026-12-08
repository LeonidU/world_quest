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


async def run_turn(
    inp: TurnInput, llms: LLMFactory, rng: random.Random | None = None
) -> AsyncIterator[Event]:
    s = get_settings()
    rng = rng or random.Random()  # noqa: S311 (story dice, not crypto)
    lore = matching_lore(inp.world, inp.history, inp.action)
    encounter = roll_encounter(inp.turn, inp.last_spawn_turn, rng)

    # 1. Director plans the scene.
    yield Event("status", {"text": "Режиссёр обдумывает сцену…"})
    system, msgs = prompts.director_messages(
        inp.world,
        inp.companions,
        inp.encountered,
        lore,
        inp.history,
        inp.action,
        encounter,
        s.max_npc_speakers,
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
    planned = [
        (str(sp.get("name", "")), str(sp.get("intent", "")))
        for sp in plan.get("speakers") or []
        if isinstance(sp, dict)
    ]
    newcomers: list[Char] = []
    made: list[tuple[Char, Char]] = []
    card_errors: list[str] = []
    requests = newcomer_requests(plan, planned[: s.max_npc_speakers], [*cast, persona])
    if requests:
        yield Event("status", {"text": "Из полумрака кто-то выступает…"})
        made, card_errors = await create_cards(
            llms("npc_cards"), inp.world, requests, [*cast, persona]
        )
        newcomers = [c for _, c in made]
        for c in newcomers:
            yield Event("npc", c)

    # 3. NPC voices, in parallel.
    speakers: list[tuple[Char, str]] = []
    for name, intent in planned:
        if len(speakers) >= s.max_npc_speakers:
            break
        who = resolve(name, cast, made)
        if who is not None and all(w["id"] != who["id"] for w, _ in speakers):
            speakers.append((who, intent))

    voices: list[tuple[str, str]] = []
    if speakers:
        names = ", ".join(c["name"] for c, _ in speakers)
        yield Event("status", {"text": f"Слово берут: {names}…"})
        llm = llms("npc_voice")

        async def speak(c: Char, intent: str) -> tuple[str, str]:
            system, msgs = prompts.voice_messages(
                inp.world, c, inp.history, inp.action, str(plan.get("scene", "")), intent
            )
            text = await llm.complete(system, msgs, max_tokens=300)
            return c["name"], strip_speaker(text, c["name"])

        results = await asyncio.gather(*(speak(c, i) for c, i in speakers), return_exceptions=True)
        for r in results:
            if isinstance(r, BaseException):
                if not isinstance(r, LLMError):
                    raise r
                log.warning("npc voice failed: %s", r)
            elif r[1]:
                voices.append(r)

    # 4. Narrator writes the answer, streamed.
    yield Event("status", {"text": "Перо скрипит по пергаменту…"})
    system, msgs = prompts.narrator_messages(
        inp.world,
        inp.companions,
        inp.encountered,
        newcomers,
        lore,
        inp.history,
        inp.action,
        plan,
        voices,
    )
    chunks: list[str] = []
    async for delta in llms("narrator").stream(system, msgs, max_tokens=1500):
        chunks.append(delta)
        yield Event("delta", {"text": delta})
    text = "".join(chunks).strip()
    if not text:
        raise LLMError("рассказчик вернул пустой ответ")

    # 5. Safety net: whoever spoke or acted in the answer without a card gets one now.
    if s.npc_scan:
        yield Event("status", {"text": "Летописец вносит в хронику новые лица…"})
        found, errors = await scan_newcomers(llms, inp.world, [*cast, *newcomers], text)
        card_errors += errors
        for c in found:
            yield Event("npc", c)
        newcomers += found

    if card_errors:
        plan["new_npc_error"] = "; ".join(card_errors)
    meta = {
        "director": plan,
        "voices": [{"name": n, "text": t} for n, t in voices],
        "encounterRolled": encounter,
        "lore": [e.get("id") for e in lore],
        "newcomerIds": [c["id"] for c in newcomers],
        "prevLastSpawnTurn": inp.last_spawn_turn,
    }
    yield Event("result", {"text": text, "meta": meta, "newcomers": newcomers})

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
    llm: LLM, world: Char, concept: str, role: str, existing: list[str]
) -> Char:
    system, msgs = prompts.card_messages(world, concept, role, existing)
    raw = await llm.complete_json(system, msgs, max_tokens=800)
    name = str(raw.get("name") or "").strip()
    if not name:
        raise LLMError("генератор карточек не дал персонажу имени")
    return {
        "id": new_char_id(),
        "name": name[:120],
        "role": str(raw.get("role") or "")[:200],
        "description": str(raw.get("description") or "")[:4000],
        "personality": str(raw.get("personality") or "")[:4000],
        "origin": "generated",
    }


async def run_turn(
    inp: TurnInput, llms: LLMFactory, rng: random.Random | None = None
) -> AsyncIterator[Event]:
    s = get_settings()
    rng = rng or random.Random()  # noqa: S311 (story dice, not crypto)
    persona_name = inp.world.get("persona", {}).get("name", "Герой")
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

    # 2. Card generator, if a newcomer enters.
    newcomer: Char | None = None
    new_npc = plan.get("new_npc")
    if isinstance(new_npc, dict) and new_npc.get("concept"):
        yield Event("status", {"text": "Из полумрака кто-то выступает…"})
        known = [c["name"] for c in inp.companions + inp.encountered]
        try:
            newcomer = await generate_card(
                llms("npc_cards"),
                inp.world,
                str(new_npc.get("concept", "")),
                str(new_npc.get("role", "")),
                known + [persona_name],
            )
        except LLMError as exc:
            log.warning("card generation failed: %s", exc)
            plan["new_npc_error"] = str(exc)
        known_keys = {n.casefold() for n in known}
        if newcomer and newcomer["name"].casefold() in known_keys:
            # The model reinvented someone the hero already knows: keep the known one.
            plan["new_npc_error"] = f"генератор повторил известного персонажа: {newcomer['name']}"
            newcomer = None
        if newcomer:
            yield Event("npc", newcomer)

    # 3. NPC voices, in parallel.
    cast = inp.companions + inp.encountered
    speakers: list[tuple[Char, str]] = []
    for sp in plan.get("speakers") or []:
        if not isinstance(sp, dict) or len(speakers) >= s.max_npc_speakers:
            continue
        name = str(sp.get("name", ""))
        who = newcomer if name.strip().upper() == "NEW" else _find(cast, name)
        if who is None and newcomer and _find([newcomer], name):
            who = newcomer
        if who is not None and all(w["id"] != who["id"] for w, _ in speakers):
            speakers.append((who, str(sp.get("intent", ""))))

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
        newcomer,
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

    meta = {
        "director": plan,
        "voices": [{"name": n, "text": t} for n, t in voices],
        "encounterRolled": encounter,
        "lore": [e.get("id") for e in lore],
        "newcomerId": newcomer["id"] if newcomer else None,
        "prevLastSpawnTurn": inp.last_spawn_turn,
    }
    yield Event("result", {"text": text, "meta": meta, "newcomer": newcomer})

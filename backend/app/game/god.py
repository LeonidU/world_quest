"""God mode: the characters, the persona among them, talk to each other on their own.

The director plans a short exchange (a "round"); each line is then written by the NPC
voice of its speaker, or by the narrator for a short description of events, and streamed.
The API layer saves every finished line at once, so stopping the run keeps what was said.
"""

import logging
import random
from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Any

from app.config import get_settings
from app.game import prompts
from app.game.engine import (
    Char,
    Event,
    LLMFactory,
    _find,
    generate_card,
    matching_lore,
    roll_encounter,
    strip_speaker,
)
from app.llm.adapter import LLMError

log = logging.getLogger(__name__)

NARRATOR = "NARRATOR"


@dataclass
class AutoInput:
    world: Char
    companions: list[Char]
    encountered: list[Char]
    history: list[tuple[str, str]]  # (role, text), oldest first; npc text is "Name: line"
    limit: int  # lines to write in this run
    rounds: int  # director rounds played in this campaign so far
    last_spawn_round: int


def npc_history_text(name: str, text: str) -> str:
    return f"{name}: {text}"


async def run_auto(
    inp: AutoInput, llms: LLMFactory, rng: random.Random | None = None
) -> AsyncIterator[Event]:
    """Yields status, npc (a newcomer), line_start, delta and line events.

    A "line" event carries {role: npc|narrator, text, meta}; the caller persists it.
    A "round" event after every director round carries {rounds, lastSpawnRound}.
    """
    s = get_settings()
    rng = rng or random.Random()  # noqa: S311 (story dice, not crypto)
    persona = prompts.persona_character(inp.world)
    companions = list(inp.companions)
    encountered = list(inp.encountered)
    history = list(inp.history)
    rounds, last_spawn = inp.rounds, inp.last_spawn_round
    written = 0
    idle_rounds = 0  # rounds in a row that produced no line at all
    last_speaker = next(
        (t.split(":", 1)[0].strip() for r, t in reversed(history) if r == "npc"), ""
    )

    while written < inp.limit:
        rounds += 1
        cast = [persona, *companions]
        lore = matching_lore(inp.world, history, "")
        encounter = roll_encounter(rounds, last_spawn, rng)

        yield Event("status", {"text": "Режиссёр обдумывает сцену…"})
        system, msgs = prompts.god_director_messages(
            inp.world, cast, encountered, lore, history, encounter, s.god_lines_per_round
        )
        try:
            plan: Char = await llms("director").complete_json(system, msgs, max_tokens=900)
        except LLMError as exc:
            if "JSON" not in str(exc):
                raise
            log.warning("god director returned bad JSON: %s", exc)
            plan = {"scene": "", "error": str(exc)}

        newcomer: Char | None = None
        new_npc = plan.get("new_npc")
        if isinstance(new_npc, dict) and new_npc.get("concept"):
            yield Event("status", {"text": "Из полумрака кто-то выступает…"})
            known = [c["name"] for c in cast + encountered]
            try:
                newcomer = await generate_card(
                    llms("npc_cards"),
                    inp.world,
                    str(new_npc.get("concept", "")),
                    str(new_npc.get("role", "")),
                    known,
                )
            except LLMError as exc:
                log.warning("card generation failed: %s", exc)
                plan["new_npc_error"] = str(exc)
            if newcomer and newcomer["name"].casefold() in {n.casefold() for n in known}:
                plan["new_npc_error"] = (
                    f"генератор повторил известного персонажа: {newcomer['name']}"
                )
                newcomer = None
            if newcomer:
                encountered.append(newcomer)
                last_spawn = rounds
                yield Event("npc", newcomer)
        yield Event("round", {"rounds": rounds, "lastSpawnRound": last_spawn})

        # Who speaks: known characters, the newcomer as "NEW", or the narrator.
        everyone = cast + encountered
        lines: list[tuple[Char | None, str]] = []
        for ln in plan.get("lines") or []:
            if not isinstance(ln, dict) or len(lines) >= s.god_lines_per_round:
                continue
            name = str(ln.get("speaker", "")).strip()
            intent = str(ln.get("intent", ""))
            if name.upper() in (NARRATOR, "РАССКАЗЧИК"):
                lines.append((None, intent))
                continue
            who = newcomer if name.upper() == "NEW" else _find(everyone, name)
            if who is not None:
                lines.append((who, intent))
        if not any(w is not None for w, _ in lines):
            # A broken or empty plan must not stall the scene: let someone else speak.
            others = [c for c in cast if c["name"] != last_speaker] or cast
            lines.append((rng.choice(others), "продолжи разговор по характеру"))

        scene = str(plan.get("scene", ""))
        before = written
        for who, intent in lines:
            if written >= inp.limit:
                break
            if who is None:
                role, name = "narrator", "Рассказчик"
                system, msgs = prompts.god_narrator_messages(
                    inp.world, cast, lore, history, scene, intent
                )
                llm, max_tokens = llms("narrator"), 400
            else:
                role, name = "npc", who["name"]
                system, msgs = prompts.god_voice_messages(inp.world, who, history, scene, intent)
                llm, max_tokens = llms("npc_voice"), 300
            yield Event(
                "line_start",
                {"role": role, "name": name, "characterId": who["id"] if who else None},
            )
            chunks: list[str] = []
            async for delta in llm.stream(system, msgs, max_tokens=max_tokens):
                chunks.append(delta)
                yield Event("delta", {"text": delta})
            text = "".join(chunks).strip()
            if who is not None:
                text = strip_speaker(text, name)
            if not text:
                log.warning("empty god-mode line from %s", name)
                continue
            meta: dict[str, Any] = {"intent": intent, "scene": scene}
            if who is not None:
                meta |= {"speaker": name, "characterId": who["id"]}
                history.append(("npc", npc_history_text(name, text)))
                last_speaker = name
            else:
                history.append(("narrator", text))
            if plan.get("error") or plan.get("new_npc_error"):
                meta["director"] = {k: plan[k] for k in ("error", "new_npc_error") if plan.get(k)}
            if newcomer and who is not None and who["id"] == newcomer["id"]:
                meta["newcomer"] = True
            written += 1
            yield Event("line", {"role": role, "text": text, "meta": meta})
        idle_rounds = idle_rounds + 1 if written == before else 0
        if idle_rounds >= 2:
            raise LLMError("модели вернули пустые реплики два раза подряд")

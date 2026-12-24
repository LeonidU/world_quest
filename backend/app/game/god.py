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
    clean_narration,
    clean_voice,
    create_cards,
    matching_lore,
    newcomer_requests,
    recall,
    resolve,
    roll_encounter,
    truth,
)
from app.game.memory import Recall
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
    memory: Recall | None = None  # the book of facts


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
        if inp.memory is not None and await inp.memory.due():
            yield Event("status", {"text": "Летописец сверяет факты…"})
            await inp.memory.remember()
        encounter = roll_encounter(rounds, last_spawn, rng)

        yield Event("status", {"text": "Режиссёр обдумывает сцену…"})
        facts = await recall(inp.memory, history, companions)
        system, msgs = prompts.god_director_messages(
            inp.world,
            cast,
            encountered,
            lore,
            history,
            encounter,
            s.god_lines_per_round,
            truth(facts),
        )
        try:
            plan: Char = await llms("director").complete_json(system, msgs, max_tokens=900)
        except LLMError as exc:
            if "JSON" not in str(exc):
                raise
            log.warning("god director returned bad JSON: %s", exc)
            plan = {"scene": "", "error": str(exc)}

        # Everyone who enters gets a card: declared newcomers and unknown speakers alike.
        planned = [
            (str(ln.get("speaker", "")).strip(), str(ln.get("intent", "")))
            for ln in plan.get("lines") or []
            if isinstance(ln, dict)
        ][: s.god_lines_per_round]
        made: list[tuple[Char, Char]] = []
        requests = newcomer_requests(plan, planned, cast + encountered)
        if requests:
            yield Event("status", {"text": "Из полумрака кто-то выступает…"})
            made, errors = await create_cards(
                llms("npc_cards"), inp.world, requests, cast + encountered
            )
            if errors:
                plan["new_npc_error"] = "; ".join(errors)
            for _, card in made:
                encountered.append(card)
                yield Event("npc", card)
            if made:
                last_spawn = rounds
        newcomer_ids = {c["id"] for _, c in made}
        yield Event("round", {"rounds": rounds, "lastSpawnRound": last_spawn})

        # Who speaks: known characters, newcomers, or the narrator.
        everyone = cast + encountered
        lines: list[tuple[Char | None, str]] = []
        for name, intent in planned:
            if name.upper() in (NARRATOR, "РАССКАЗЧИК"):
                lines.append((None, intent))
                continue
            who = resolve(name, everyone, made)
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
                facts = await recall(inp.memory, history, companions, f"{scene}\n{intent}")
                system, msgs = prompts.god_narrator_messages(
                    inp.world, cast, lore, history, scene, intent, truth(facts)
                )
                llm, max_tokens = llms("narrator"), 400
            else:
                role, name = "npc", who["name"]
                facts = await recall(
                    inp.memory, history, companions, f"{scene}\n{intent}", knower=who["id"]
                )
                known = prompts.known_block([f.text for f in facts])
                system, msgs = prompts.god_voice_messages(
                    inp.world, who, history, scene, intent, known
                )
                llm, max_tokens = llms("npc_voice"), 300
            yield Event(
                "line_start",
                {"role": role, "name": name, "characterId": who["id"] if who else None},
            )
            chunks: list[str] = []
            async for delta in llm.stream(system, msgs, max_tokens=max_tokens):
                chunks.append(delta)
                yield Event("delta", {"text": delta})
            raw = "".join(chunks).strip()
            text = clean_narration(raw) if who is None else clean_voice(raw, name)
            if not text:
                log.warning("empty god-mode line from %s", name)
                continue
            meta: dict[str, Any] = {"intent": intent, "scene": scene, "round": rounds}
            if facts:
                meta["facts"] = [f.text for f in facts]
            if who is not None:
                meta |= {"speaker": name, "characterId": who["id"]}
                history.append(("npc", npc_history_text(name, text)))
                last_speaker = name
            else:
                history.append(("narrator", text))
            if plan.get("error") or plan.get("new_npc_error"):
                meta["director"] = {k: plan[k] for k in ("error", "new_npc_error") if plan.get(k)}
            if who is not None and who["id"] in newcomer_ids:
                meta["newcomer"] = True
            written += 1
            yield Event("line", {"role": role, "text": text, "meta": meta})
        idle_rounds = idle_rounds + 1 if written == before else 0
        if idle_rounds >= 2:
            raise LLMError("модели вернули пустые реплики два раза подряд")

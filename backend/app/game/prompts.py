"""Prompts for the four LLM roles. Plain f-strings for the draft; templates in the DB later."""

import json
from typing import Any

from app.llm.adapter import ChatMessage

Char = dict[str, Any]

LANGUAGE = "Пиши на том же языке, на котором написано описание мира (если не ясно, то по-русски)."

# Roleplay markup shared by the player and every model, as on janitorai.
PLAYER_MARKUP = (
    "Ходы игрока размечены так: в *звёздочках* то, что герой делает (действия, жесты, "
    "взгляды), а текст без звёздочек герой произносит вслух. Если звёздочек нет совсем и "
    "текст явно не реплика (например «иду к двери»), считай его действием героя."
)
OUTPUT_MARKUP = (
    "Разметка обязательна: всё, что не произносится вслух (действия, жесты, описания, "
    "обстановка, звуки), пиши внутри *звёздочек*; прямую речь пиши без звёздочек, "
    "с тире или в кавычках «». Каждый фрагмент действия открывай и закрывай звёздочкой, "
    "не используй **двойные** звёздочки и другую разметку."
)


def character_line(c: Char) -> str:
    parts = [c.get("name", "?")]
    if c.get("role"):
        parts.append(c["role"])
    text = ", ".join(parts)
    if c.get("description"):
        text += f". {c['description']}"
    if c.get("personality"):
        text += f" Характер: {c['personality']}"
    return text


def world_block(world: Char) -> str:
    persona = world.get("persona", {})
    lines = [f"# Мир: {world.get('title', '')}"]
    if world.get("tone"):
        lines.append(f"Жанр и тон: {world['tone']}")
    if world.get("description"):
        lines.append(world["description"])
    lines.append(f"\n# Герой игрока: {persona.get('name', 'странник')}")
    for key, label in (
        ("summary", "Кто это"),
        ("appearance", "Внешность"),
        ("backstory", "Предыстория"),
    ):
        if persona.get(key):
            lines.append(f"{label}: {persona[key]}")
    return "\n".join(lines)


def cast_block(companions: list[Char], encountered: list[Char]) -> str:
    lines = ["# Спутники героя (идут с ним)"]
    lines += [f"- {character_line(c)}" for c in companions] or ["- никого"]
    lines.append("\n# Встреченные ранее персонажи (не обязательно рядом)")
    lines += [f"- {character_line(c)}" for c in encountered] or ["- никого"]
    return "\n".join(lines)


def lore_block(entries: list[Char]) -> str:
    if not entries:
        return ""
    return "# Сведения из лорбука\n" + "\n".join(f"- {e['content']}" for e in entries)


def transcript(history: list[tuple[str, str]], persona_name: str, limit: int = 12) -> str:
    who = {"narrator": "Рассказчик", "player": persona_name, "system": "Событие"}
    return "\n\n".join(f"{who.get(r, r)}: {t}" for r, t in history[-limit:]) or "(история пуста)"


# ---------- Director ----------

DIRECTOR_SYSTEM = """Ты режиссёр интерактивной истории. Ты не пишешь художественный текст: \
ты решаешь, что произойдёт в следующем ответе рассказчика, кто из персонажей заговорит \
и появится ли новый персонаж. Игрок управляет только своим героем; не решай за героя.
{player_markup}

Ответь строго одним объектом JSON такого вида:
{
  "scene": "2-4 предложения: что происходит в ответ на действие игрока и к чему ведёт сцена",
  "present": ["имена уже известных персонажей, которые сейчас рядом"],
  "speakers": [{"name": "имя", "intent": "что персонаж хочет сказать или сделать"}],
  "new_npc": null или {"concept": "кто это и зачем появляется", "role": "занятие или роль"},
  "hook": "необязательная зацепка или напряжение, которое стоит посеять"
}
В speakers не больше {max_speakers} персонажей и только те, кому есть что сказать. \
Если появляется новый персонаж и он говорит, укажи его в speakers под именем "NEW"."""


def director_messages(
    world: Char,
    companions: list[Char],
    encountered: list[Char],
    lore: list[Char],
    history: list[tuple[str, str]],
    action: str,
    encounter: bool,
    max_speakers: int,
) -> tuple[str, list[ChatMessage]]:
    persona_name = world.get("persona", {}).get("name", "Герой")
    if encounter:
        spawn = (
            "Броском судьбы решено: в этой сцене должен появиться НОВЫЙ персонаж, "
            "которого герой ещё не встречал. Заполни new_npc так, чтобы появление было "
            "естественным для сцены. Отказаться (null) можно, только если это совсем невозможно."
        )
    else:
        spawn = (
            "Новых персонажей сейчас не вводи (new_npc: null), кроме случая, когда игрок прямо "
            "ищет или зовёт кого-то, кого ещё нет в списках."
        )
    system = DIRECTOR_SYSTEM.replace("{max_speakers}", str(max_speakers)).replace(
        "{player_markup}", PLAYER_MARKUP
    )
    user = "\n\n".join(
        x
        for x in (
            world_block(world),
            cast_block(companions, encountered),
            lore_block(lore),
            "# Недавние события\n" + transcript(history, persona_name),
            f"# Действие игрока ({persona_name})\n{action}",
            f"# Появление персонажей\n{spawn}",
            "Верни только JSON.",
        )
        if x
    )
    return system, [ChatMessage("user", user)]


# ---------- Card generator ----------

CARDS_SYSTEM = (
    """Ты придумываешь персонажей для интерактивной истории. Персонаж должен \
вписываться в мир и его тон, быть живым и запоминающимся, иметь свою цель или тайну. \
"""
    + LANGUAGE
    + """

Ответь строго одним объектом JSON:
{
  "name": "имя (и прозвище, если есть)",
  "role": "занятие или место в мире, 2-5 слов",
  "description": "внешность и то, что сразу бросается в глаза, плюс цель или тайна; 2-4 предложения",
  "personality": "характер и манера речи; 1-2 предложения"
}"""
)


def card_messages(
    world: Char, concept: str, role: str, existing_names: list[str]
) -> tuple[str, list[ChatMessage]]:
    parts = [world_block(world) if world.get("persona") else _world_only(world)]
    parts.append(f"# Задумка персонажа\n{concept or 'на твой выбор'}")
    if role:
        parts.append(f"Роль: {role}")
    if existing_names:
        parts.append("Не повторяй этих персонажей: " + ", ".join(existing_names))
    parts.append("Верни только JSON.")
    return CARDS_SYSTEM, [ChatMessage("user", "\n\n".join(parts))]


def _world_only(world: Char) -> str:
    lines = [f"# Мир: {world.get('title') or 'без названия'}"]
    if world.get("tone"):
        lines.append(f"Жанр и тон: {world['tone']}")
    if world.get("description"):
        lines.append(world["description"])
    return "\n".join(lines)


# ---------- NPC voice ----------


def voice_messages(
    world: Char,
    character: Char,
    history: list[tuple[str, str]],
    action: str,
    scene: str,
    intent: str,
) -> tuple[str, list[ChatMessage]]:
    persona_name = world.get("persona", {}).get("name", "Герой")
    system = (
        f"Ты играешь роль персонажа по имени {character.get('name')} в интерактивной истории. "
        "Говори только за этого персонажа: его реплика и, если нужно, короткое действие. "
        "1-3 предложения, без описаний от автора и без реплик и действий за других. "
        "Держи характер и манеру речи. Персонаж знает только то, что мог узнать сам. "
        + OUTPUT_MARKUP
        + " Пример: *Щурится и откладывает прялку.* Поздно ты, путник. "
        "Имя персонажа перед репликой не пиши. " + PLAYER_MARKUP + " " + LANGUAGE + "\n\n"
        f"# Карточка персонажа\n{character_line(character)}\n\n{_world_only(world)}"
    )
    user = "\n\n".join(
        (
            "# Недавние события\n" + transcript(history, persona_name, limit=8),
            f"# Сейчас {persona_name} делает\n{action}",
            f"# Сцена\n{scene}",
            f"# Что ты хочешь сказать или сделать\n{intent or 'отреагируй по характеру'}",
            "Ответь репликой персонажа.",
        )
    )
    return system, [ChatMessage("user", user)]


# ---------- Narrator ----------


def narrator_messages(
    world: Char,
    companions: list[Char],
    encountered: list[Char],
    newcomer: Char | None,
    lore: list[Char],
    history: list[tuple[str, str]],
    action: str,
    plan: Char,
    voices: list[tuple[str, str]],
) -> tuple[str, list[ChatMessage]]:
    persona_name = world.get("persona", {}).get("name", "Герой")
    system = "\n\n".join(
        x
        for x in (
            "Ты рассказчик интерактивной истории. Описывай мир, сцены и последствия поступков "
            f"героя по имени {persona_name}, обращаясь к игроку на «ты» во втором лице. "
            "Никогда не решай за героя, что он говорит, думает или делает дальше: заканчивай ответ "
            "так, чтобы игроку было что сделать; не повторяй и не пересказывай реплики героя. "
            "Пиши живо и конкретно, 2-4 абзаца, без списков, без заголовков и без пометок вне текста. "
            + OUTPUT_MARKUP
            + " Речь персонажей ставь отдельно от действий и ясно показывай, кто говорит, через "
            "действие рядом. Пример:\n*Дверь со скрипом поддаётся. За столом сидит старуха и, не "
            "поднимая глаз, мотает пряжу.*\n— Поздно ты, путник, — *говорит она.* — Садись.\n"
            + PLAYER_MARKUP
            + " "
            + LANGUAGE,
            world_block(world),
            cast_block(companions, encountered),
            lore_block(lore),
        )
        if x
    )
    msgs: list[ChatMessage] = []
    for role, text in history:
        if role == "narrator":
            msgs.append(ChatMessage("assistant", text))
        elif role == "player":
            msgs.append(ChatMessage("user", text))
        else:
            msgs.append(ChatMessage("user", f"[Событие: {text}]"))
    notes = [f"[Указания режиссёра, игроку не показывать]\n{plan.get('scene', '')}"]
    if plan.get("hook"):
        notes.append(f"Зацепка: {plan['hook']}")
    if newcomer:
        notes.append(
            "В сцене впервые появляется новый персонаж, представь его через то, что видит герой: "
            + character_line(newcomer)
        )
    if voices:
        lines = "\n".join(f"{name}: {text}" for name, text in voices)
        notes.append(
            "Реплики и действия персонажей. Вплети их в повествование, сохраняя слова, смысл "
            "и разметку (действия в *звёздочках*, речь без них):\n" + lines
        )
    msgs.append(ChatMessage("user", action + "\n\n" + "\n\n".join(notes)))
    return system, msgs


def dump(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False)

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
# Every character speaks for itself, in its own message: "Ассасин: (выкрикивая) Я пришёл..."
VOICE_MARKUP = (
    "Пиши только то, что персонаж произносит вслух, от первого лица. Как он это говорит "
    "или что делает в этот миг (интонация, короткий жест) можно указать одной короткой "
    "ремаркой в круглых скобках в самом начале, например: (выкрикивая) Я пришёл убить "
    "твоего короля! Других скобок, звёздочек, кавычек вокруг реплики и описаний от автора "
    "не используй: обстановку и события опишет рассказчик. Имя персонажа перед репликой не пиши."
)
# The narrator only describes; the characters speak in their own messages.
NARRATION_MARKUP = (
    "Ты пишешь только описание: обстановку, события, действия и движения персонажей, "
    "последствия поступков. Никакой прямой речи: ни реплик в кавычках или через тире, ни "
    "пересказа чужих слов («он сказал, что...»), ни фраз вроде «спросил стражник»; персонажи "
    "говорят сами, отдельными репликами, до или после тебя. Пиши обычной прозой без звёздочек, "
    "без списков, заголовков и пометок вне текста."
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
    if world.get("godMode"):
        lines.append(f"\n# Главный герой: {persona.get('name', 'странник')} (его тоже играет ИИ)")
    else:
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
    # An NPC line (god mode) already starts with the speaker's name.
    who = {"narrator": "Рассказчик", "player": persona_name, "system": "Событие"}
    return (
        "\n\n".join(t if r == "npc" else f"{who.get(r, r)}: {t}" for r, t in history[-limit:])
        or "(история пуста)"
    )


# ---------- Director ----------

# Every character who enters the scene needs a card; the director must declare them.
NEW_NPC_RULE = (
    "Правило карточек: у каждого, кто в этой сцене появляется рядом с героем, говорит или "
    "действует, должна быть карточка. Персонажи из списков выше её уже имеют. Всех остальных "
    "(кого позвали и он пришёл, кто откликнулся, вошёл, подошёл, заговорил, даже если это "
    "безымянный стражник или трактирщик) обязательно перечисли в new_npcs, а говорящих из них "
    "укажи в lines под тем же именем, что в new_npcs. Если персонажа ещё никак не назвали, "
    "дай ему имя сам. Пустой список new_npcs означает, что новых лиц в сцене нет."
)

DIRECTOR_SYSTEM = """Ты режиссёр интерактивной истории. Ты не пишешь художественный текст: \
ты решаешь, что произойдёт в ответ на ход игрока, и ставишь сцену как пьесу: кто и в каком \
порядке берёт слово. Каждый персонаж самостоятельный актёр: он сам пишет свою реплику по \
своей карточке, а ты только даёшь ему повод и намерение. Описание мира и событий (без прямой \
речи) пишет рассказчик, он обозначается как NARRATOR. Игрок управляет только своим героем; не \
решай за героя и не давай ему реплик.
{player_markup}

Ответь строго одним объектом JSON такого вида:
{
  "scene": "2-4 предложения: что происходит в ответ на действие игрока и к чему ведёт сцена",
  "present": ["имена уже известных персонажей, которые сейчас рядом"],
  "lines": [{"speaker": "NARRATOR или имя персонажа", "intent": "что он хочет сказать или \
что должно быть описано"}],
  "new_npcs": [{"name": "имя или как его называют", "concept": "кто это и зачем появляется", \
"role": "занятие или роль"}],
  "hook": "необязательная зацепка или напряжение, которое стоит посеять"
}
В lines от 1 до {max_lines} шагов в том порядке, в каком они прозвучат. Обычно первым идёт \
NARRATOR: последствия действия героя и что он видит. Дальше персонажи, которые рядом, \
отвечают герою и друг другу; между репликами можно вставить NARRATOR, если что-то \
происходит (кто-то метнулся, дверь распахнулась). Персонаж может говорить в ответе больше \
одного раза, но не два шага подряд. Говорят только те, кто рядом и кому есть что сказать; \
если сказать некому, достаточно одного NARRATOR. Закончи так, чтобы герою было на что ответить.
NEW_NPC_RULE"""


def director_messages(
    world: Char,
    companions: list[Char],
    encountered: list[Char],
    lore: list[Char],
    history: list[tuple[str, str]],
    action: str,
    encounter: bool,
    max_lines: int,
) -> tuple[str, list[ChatMessage]]:
    persona_name = world.get("persona", {}).get("name", "Герой")
    if encounter:
        spawn = (
            "Броском судьбы решено: в этой сцене должен появиться НОВЫЙ персонаж, "
            "которого герой ещё не встречал. Добавь его в new_npcs так, чтобы появление было "
            "естественным для сцены. Отказаться можно, только если это совсем невозможно."
        )
    else:
        spawn = (
            "Случайных незнакомцев без причины сейчас не вводи. Но всех, кого приводит сам "
            "ход истории (позвали, пришли на зов, откликнулись, вошли, заговорили), "
            "обязательно перечисли в new_npcs."
        )
    system = (
        DIRECTOR_SYSTEM.replace("{max_lines}", str(max_lines))
        .replace("{player_markup}", PLAYER_MARKUP)
        .replace("NEW_NPC_RULE", NEW_NPC_RULE)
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
    world: Char, concept: str, role: str, existing_names: list[str], name: str = ""
) -> tuple[str, list[ChatMessage]]:
    parts = [world_block(world) if world.get("persona") else _world_only(world)]
    parts.append(f"# Задумка персонажа\n{concept or 'на твой выбор'}")
    if name:
        parts.append(
            f"В истории этого персонажа уже называют «{name}». Если это имя, оставь его в name "
            "как есть; если это только звание или занятие, дай имя, а звание добавь к нему."
        )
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


# ---------- Newcomer scan ----------
# After the narrator has written the answer: did anyone without a card speak or act?

SCAN_SYSTEM = """Ты летописец интерактивной истории и ведёшь список персонажей. Тебе дают \
список персонажей, у которых уже есть карточки, и только что написанный фрагмент истории. \
Найди в фрагменте всех, у кого карточки нет и кто в этой сцене присутствует и говорит или \
действует: обращается к герою или к другим, отвечает, приходит на зов, вмешивается. \
Безымянных («стражник», «старуха за прилавком») тоже включай, если они говорят или действуют. \
Не включай тех, о ком только упоминают, кто лишь стоит в толпе фоном, а также самого героя \
и персонажей из списка (даже если их назвали иначе: по прозвищу, по званию, только по имени).

Ответь строго одним объектом JSON:
{"characters": [{"name": "имя или как его называют в тексте", \
"concept": "кто это и что он делает в сцене, 1 предложение", "role": "занятие или роль"}]}
Если таких нет, верни {"characters": []}."""


def scan_messages(world: Char, known: list[Char], text: str) -> tuple[str, list[ChatMessage]]:
    persona_name = world.get("persona", {}).get("name", "Герой")
    cast = [f"- {c.get('name', '?')}" + (f" ({c['role']})" if c.get("role") else "") for c in known]
    user = "\n\n".join(
        (
            f"# Герой\n{persona_name}",
            "# Персонажи с карточками\n" + ("\n".join(cast) or "- никого"),
            f"# Фрагмент истории\n{text}",
            "Верни только JSON.",
        )
    )
    return SCAN_SYSTEM, [ChatMessage("user", user)]


# ---------- NPC voice (each character is its own agent) ----------


def voice_messages(
    world: Char,
    character: Char,
    present: list[Char],
    history: list[tuple[str, str]],
    scene: str,
    intent: str,
) -> tuple[str, list[ChatMessage]]:
    """One line of one character, written by its own call from its own card. The history
    already holds the player's action and the lines said before it in this answer."""
    persona_name = world.get("persona", {}).get("name", "Герой")
    others = [c.get("name", "?") for c in present if c.get("id") != character.get("id")]
    system = (
        f"Ты играешь персонажа по имени {character.get('name')} в интерактивной истории. "
        f"Ты самостоятельный участник сцены, как ещё один игрок: героя ({persona_name}) "
        "ведёт человек, остальных персонажей играют другие, события описывает рассказчик. "
        "Режиссёр подсказывает, зачем ты сейчас берёшь слово, но говоришь ты сам, по своему "
        "характеру, целям и манере речи. Отвечай на то, что прозвучало последним, обращайся "
        "к герою или к другим персонажам. Говори только за себя, 1-3 предложения; не повторяй "
        "уже сказанное. Персонаж знает только то, что мог узнать сам. "
        + VOICE_MARKUP
        + " "
        + PLAYER_MARKUP
        + " "
        + LANGUAGE
        + "\n\n"
        f"# Твоя карточка\n{character_line(character)}\n\n{_world_only(world)}"
    )
    user = "\n\n".join(
        x
        for x in (
            "# Недавние события\n" + transcript(history, persona_name, limit=12),
            "# Рядом с тобой\n" + ", ".join([persona_name, *others]),
            f"# Сцена\n{scene or 'продолжается'}",
            f"# Подсказка режиссёра\n{intent or 'отреагируй по характеру'}",
            "Ответь своей репликой.",
        )
        if x
    )
    return system, [ChatMessage("user", user)]


# ---------- Narrator (description between the lines) ----------


def narrator_messages(
    world: Char,
    companions: list[Char],
    encountered: list[Char],
    newcomers: list[Char],
    lore: list[Char],
    history: list[tuple[str, str]],
    scene: str,
    intent: str,
    hook: str = "",
) -> tuple[str, list[ChatMessage]]:
    """One description of the world in a player's turn. The history holds the player's
    action and the lines already said in this answer."""
    persona_name = world.get("persona", {}).get("name", "Герой")
    system = "\n\n".join(
        x
        for x in (
            "Ты рассказчик интерактивной истории. Описывай мир, сцены и последствия поступков "
            f"героя по имени {persona_name}, обращаясь к игроку на «ты» во втором лице. "
            "Никогда не решай за героя, что он говорит, думает или делает дальше; не повторяй и "
            "не пересказывай его слова и уже прозвучавшие реплики. Один-два абзаца, живо и "
            "конкретно, только то, что нужно сейчас. "
            + NARRATION_MARKUP
            + " "
            + PLAYER_MARKUP
            + " "
            + LANGUAGE,
            world_block(world),
            cast_block(companions, encountered),
            lore_block(lore),
        )
        if x
    )
    notes = [f"# Сцена (указания режиссёра, игроку не показывать)\n{scene or 'продолжается'}"]
    if hook:
        notes.append(f"Зацепка: {hook}")
    for c in newcomers:
        notes.append(
            "В сцене впервые появляется новый персонаж; если он ещё не описан, представь его "
            "через то, что видит герой: " + character_line(c)
        )
    user = "\n\n".join(
        (
            "# Недавние события\n" + transcript(history, persona_name, limit=16),
            *notes,
            f"# Что нужно описать сейчас\n{intent or 'последствия действия героя'}",
            "Напиши описание без прямой речи.",
        )
    )
    return system, [ChatMessage("user", user)]


# ---------- God mode ----------
# Every character, the persona included, is played by the LLM; the user only watches
# (and may send a "will of the gods" between runs).

GOD_DIRECTOR_SYSTEM = """Ты режиссёр истории, которая разворачивается сама: всеми персонажами, \
включая главного героя, управляет ИИ, а человек только наблюдает, как бог. Ты не пишешь \
художественный текст: ты решаешь, кто говорит следующим, чего он хочет и куда движется сцена.

Ответь строго одним объектом JSON такого вида:
{
  "scene": "1-3 предложения: что сейчас происходит и к чему ведёт этот отрезок сцены",
  "lines": [{"speaker": "имя персонажа или NARRATOR", "intent": "что он хочет сказать или сделать"}],
  "new_npcs": [{"name": "имя или как его называют", "concept": "кто это и зачем появляется", \
"role": "занятие или роль"}],
  "hook": "необязательная зацепка или напряжение, которое стоит посеять"
}
В lines от 2 до {max_lines} реплик подряд. Персонажи отвечают друг другу; один и тот же \
персонаж не говорит дважды подряд. Говорят только те, кто сейчас рядом. NARRATOR — это \
короткое описание событий и обстановки от автора; вставляй его, когда сцене нужно движение \
(кто-то пришёл, что-то случилось, герои куда-то перешли), но не чаще одного раза за отрезок. \
Сцена должна развиваться: споры, решения, тайны, перемещения; не топчись на месте и не \
повторяй уже сказанное. Если в недавних событиях есть «Воля богов», события должны \
немедленно ей подчиниться.
NEW_NPC_RULE"""


def god_director_messages(
    world: Char,
    cast: list[Char],
    encountered: list[Char],
    lore: list[Char],
    history: list[tuple[str, str]],
    encounter: bool,
    max_lines: int,
) -> tuple[str, list[ChatMessage]]:
    persona_name = world.get("persona", {}).get("name", "Герой")
    if encounter:
        spawn = (
            "Броском судьбы решено: в этом отрезке должен появиться НОВЫЙ персонаж, "
            "которого герои ещё не встречали. Добавь его в new_npcs и дай ему слово или появление."
        )
    else:
        spawn = (
            "Случайных незнакомцев без причины сейчас не вводи. Но если в недавних событиях "
            "кого-то позвали, упомянули как идущего сюда или он уже пришёл, а карточки у него нет, "
            "введи его сейчас через new_npcs."
        )
    lines = ["# Действующие лица (рядом друг с другом)"]
    lines += [f"- {character_line(c)}" for c in cast]
    lines.append("\n# Встреченные ранее персонажи (не обязательно рядом)")
    lines += [f"- {character_line(c)}" for c in encountered] or ["- никого"]
    last = next((t.split(":", 1)[0] for r, t in reversed(history) if r == "npc"), "")
    user = "\n\n".join(
        x
        for x in (
            _world_only(world),
            "\n".join(lines),
            lore_block(lore),
            "# Недавние события\n" + transcript(history, persona_name, limit=20),
            f"Последним говорил: {last}. Начни с другого персонажа." if last else "",
            f"# Появление персонажей\n{spawn}",
            "Верни только JSON.",
        )
        if x
    )
    system = GOD_DIRECTOR_SYSTEM.replace("{max_lines}", str(max_lines)).replace(
        "NEW_NPC_RULE", NEW_NPC_RULE
    )
    return system, [ChatMessage("user", user)]


def god_voice_messages(
    world: Char,
    character: Char,
    history: list[tuple[str, str]],
    scene: str,
    intent: str,
) -> tuple[str, list[ChatMessage]]:
    persona_name = world.get("persona", {}).get("name", "Герой")
    system = (
        f"Ты играешь роль персонажа по имени {character.get('name')} в истории, которая "
        "разворачивается сама: остальных персонажей играют другие. "
        "Говори только за этого персонажа: его реплика и, если нужно, короткое действие. "
        "1-3 предложения, без описаний от автора и без реплик и действий за других. "
        "Отвечай на то, что сказали последним, держи характер и манеру речи, двигай разговор "
        "вперёд и не повторяй уже сказанное. Персонаж знает только то, что мог узнать сам. "
        + VOICE_MARKUP
        + " "
        + LANGUAGE
        + "\n\n"
        f"# Карточка персонажа\n{character_line(character)}\n\n{_world_only(world)}"
    )
    user = "\n\n".join(
        (
            "# Недавние события\n" + transcript(history, persona_name, limit=12),
            f"# Сцена\n{scene or 'продолжается'}",
            f"# Что ты хочешь сказать или сделать\n{intent or 'отреагируй по характеру'}",
            "Ответь репликой персонажа.",
        )
    )
    return system, [ChatMessage("user", user)]


def god_narrator_messages(
    world: Char,
    cast: list[Char],
    lore: list[Char],
    history: list[tuple[str, str]],
    scene: str,
    intent: str,
) -> tuple[str, list[ChatMessage]]:
    persona_name = world.get("persona", {}).get("name", "Герой")
    system = "\n\n".join(
        x
        for x in (
            "Ты рассказчик истории, которая разворачивается сама: за персонажей говорят другие, "
            "а ты коротко описываешь события и обстановку в третьем лице. Один абзац, 1-4 "
            "предложения. Не решай за персонажей, что они скажут. Пиши живо и конкретно. "
            + NARRATION_MARKUP
            + " "
            + LANGUAGE,
            _world_only(world),
            "# Действующие лица\n" + "\n".join(f"- {character_line(c)}" for c in cast),
            lore_block(lore),
        )
        if x
    )
    user = "\n\n".join(
        (
            "# Недавние события\n" + transcript(history, persona_name, limit=12),
            f"# Сцена\n{scene or 'продолжается'}",
            f"# Что должно произойти сейчас\n{intent or 'сдвинь сцену вперёд'}",
            "Напиши описание.",
        )
    )
    return system, [ChatMessage("user", user)]


def persona_character(world: Char) -> Char:
    """The persona as a character card, for god mode where the LLM plays it."""
    p = world.get("persona", {})
    description = " ".join(x for x in (p.get("appearance", ""), p.get("backstory", "")) if x)
    return {
        "id": "persona",
        "name": p.get("name") or "Герой",
        "role": p.get("summary", ""),
        "description": description,
        "personality": "",
        "origin": "initial",
    }


def dump(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False)

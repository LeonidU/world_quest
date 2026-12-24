"""Prompts for the LLM roles. Plain f-strings for the draft; templates in the DB later."""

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


def truth_block(facts: list[tuple[str, list[str], bool]], *, player_reads: bool = False) -> str:
    """The book of facts for the director and the narrator: (text, who knows, hero knows)."""
    if not facts:
        return ""
    lines = [
        "# Книга фактов",
        "Это истина мира на сейчас. Не противоречь ей: мёртвые мертвы, каждый там, где указано, "
        "вещи у тех, у кого указано, обещания и события были такими. Менять положение дел можно "
        "только событием в самой сцене. Если недавние события ниже что-то уже изменили, верь им.",
    ]
    if player_reads:
        lines.append(
            "Факты с пометкой [тайна] герою неизвестны: учитывай их, но прямо не раскрывай."
        )
    else:
        lines.append(
            "В скобках указано, кто знает факт. Не давай персонажу говорить о том, чего он не знает."
        )
    for text, knowers, hero_knows in facts:
        if player_reads:
            lines.append(f"- {text}" + ("" if hero_knows else " [тайна]"))
        else:
            lines.append(f"- {text} (знают: {', '.join(knowers) or 'никто'})")
    return "\n".join(lines)


def known_block(facts: list[str]) -> str:
    """The part of the book that one character knows."""
    if not facts:
        return ""
    return (
        "# Что ты знаешь наверняка\n"
        "Это правда, и она тебе известна: не путайся в ней и не противоречь ей (солгать можно "
        "только намеренно, если это в твоём характере и интересах). Чего нет ни здесь, ни в "
        "твоей карточке, ни в недавних событиях, ты можешь не знать, и это нормально.\n"
        + "\n".join(f"- {t}" for t in facts)
    )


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
    truth: str = "",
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
            truth,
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
    known: str = "",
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
            known,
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
    truth: str = "",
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
            truth,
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
    truth: str = "",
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
            truth,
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
    known: str = "",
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
        x
        for x in (
            known,
            "# Недавние события\n" + transcript(history, persona_name, limit=12),
            f"# Сцена\n{scene or 'продолжается'}",
            f"# Что ты хочешь сказать или сделать\n{intent or 'отреагируй по характеру'}",
            "Ответь репликой персонажа.",
        )
        if x
    )
    return system, [ChatMessage("user", user)]


def god_narrator_messages(
    world: Char,
    cast: list[Char],
    lore: list[Char],
    history: list[tuple[str, str]],
    scene: str,
    intent: str,
    truth: str = "",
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
            truth,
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


# ---------- Fact keeper ----------
# After an answer: which facts did the new lines establish, and which did they cancel?

FACT_KEEPER_SYSTEM = """Ты летописец фактов интерактивной истории. Ты не пишешь историю, а ведёшь \
книгу фактов: что в этом мире истинно на сейчас. По ней другие модели следят, чтобы мир не \
противоречил сам себе. Тебе дают известные имена, уже записанные факты с номерами и новые \
строки летописи с номерами. Выпиши только то новое, что эти строки установили.

Что записывать (kind):
- status: состояние персонажа или вещи (жив, мёртв, ранен, в плену, сломано, заперто). Если \
факт о том, жив персонаж или мёртв, поставь state "alive" или "dead", иначе null;
- location: где subject находится сейчас; object это место. Записывай, когда кто-то пришёл, \
ушёл или вещь перенесли. На каждого отдельный факт: если пришли двое, это два факта;
- possession: у кого вещь; subject это вещь, object это владелец;
- relation: кто кому кем приходится, кто как к кому относится;
- promise: обещание, договор, долг, угроза, назначенная встреча;
- event: важное событие или сведение о мире, о котором потом будет ошибкой забыть.

Правила:
- Один факт это одна короткая фраза в text, понятная без контекста: с именами, без «он», «там», \
«сейчас». Пиши на языке истории.
- Не записывай погоду, жесты, интонации, настроение на минуту, пересказ разговора и то, что уже \
записано. Если нового нет, верни пустой список. Обычно в ответе 0-6 фактов.
- Истину устанавливает рассказчик. Действие героя это попытка: удалась ли она, видно из строк \
рассказчика. Слова персонажа о мире и о себе считай правдой, если ничто не указывает на ложь, \
слух или догадку; иначе пиши «Имя утверждает, что…» с kind event. Пометка «замысел» помогает \
понять, лжёт ли персонаж; сама по себе она не факт.
- Называй всех и всё ровно так, как в списке известных имён, в именительном падеже. Новое имя \
заводи только для того, чего в списке нет. Если известного персонажа в тексте назвали \
по-новому, добавь это имя ему в aliases.
- Если новый факт отменяет записанный (вещь сменила владельца, обещание исполнено, рана \
зажила), укажи номер старого в replaces.
- known_by: имена персонажей, которые теперь это знают, то есть видели или слышали. Если \
знают все присутствующие, напиши ["все"]. Сказанное шёпотом или сделанное тайком знают не все.
- learned: если кто-то в новых строках узнал уже записанный факт, укажи номер и кто узнал.
{narration}

Ответь строго одним объектом JSON:
{"entities": [{"name": "новое или известное имя", "kind": "character | place | item | other", \
"aliases": ["другие имена"]}],
 "facts": [{"line": 1, "kind": "location", "subject": "имя", "object": "имя или null", \
"state": null, "text": "факт одной фразой", "replaces": [], "known_by": ["все"]}],
 "learned": [{"fact": 7, "who": ["имя"], "line": 1}]}"""

ENTITY_KIND_LABELS = {
    "character": "персонаж",
    "place": "место",
    "item": "предмет",
    "other": "прочее",
}


def fact_keeper_messages(
    world: Char,
    cards: list[Char],
    entities: list[tuple[str, str, list[str]]],
    known: list[tuple[int, str, list[str]]],
    lines: list[tuple[str, str, str, str]],
    present: list[str],
) -> tuple[str, list[ChatMessage]]:
    """entities: (name, kind, aliases); known: (number, text, who knows);
    lines: (role, speaker, text, the director's intent)."""
    persona_name = world.get("persona", {}).get("name") or "Герой"
    narration = (
        f"- Главный герой: {persona_name}."
        if world.get("godMode")
        else f"- Героя зовут {persona_name}; «ты» в строках рассказчика это он."
    )
    roles = {c.get("name"): c.get("role") for c in cards}
    names = []
    for name, kind, aliases in entities:
        note = ENTITY_KIND_LABELS.get(kind, kind)
        if roles.get(name):
            note += f", {roles[name]}"
        if aliases:
            note += "; ещё его называют: " + ", ".join(aliases)
        names.append(f"- {name} ({note})")
    facts = [f"[{n}] {t} (знают: {', '.join(who) or 'никто'})" for n, t, who in known]
    who = {"narrator": "Рассказчик", "player": f"{persona_name} (герой)", "system": "Событие"}
    chronicle = []
    for i, (role, speaker, text, intent) in enumerate(lines, 1):
        hint = f" (замысел: {intent})" if role == "npc" and intent else ""
        chronicle.append(f"{i}. {speaker or who.get(role, role)}{hint}: {text}")
    user = "\n\n".join(
        (
            "# Известные имена\n" + ("\n".join(names) or "- пока никого"),
            "# Уже записано\n" + ("\n".join(facts) or "(пока ничего)"),
            "# Присутствуют\n" + (", ".join(present) or persona_name),
            "# Новые строки летописи\n" + "\n\n".join(chronicle),
            "Верни только JSON.",
        )
    )
    return FACT_KEEPER_SYSTEM.replace("{narration}", narration), [ChatMessage("user", user)]


def dump(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False)

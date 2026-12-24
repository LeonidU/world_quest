import json
from collections.abc import AsyncIterator
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from app.db import SessionLocal
from app.game import llm_settings, prompts
from app.game.engine import clean_narration, clean_voice, planned_lines, strip_speaker
from app.llm.adapter import ChatMessage, parse_json_object
from app.models import UserSettings
from tests.test_auth import register


class FakeLLM:
    """Stands in for every role; records what each role was asked."""

    def __init__(self, role: str, calls: list[tuple[str, str]], box: dict[str, Any]) -> None:
        self.role, self.calls, self.box = role, calls, box
        self.spawn = box["spawn"]

    async def complete(self, system: str, messages: list[ChatMessage], **_: Any) -> str:
        self.calls.append((self.role, messages[-1].content))
        return "*хмурится* Не здесь, странник."

    async def complete_json(
        self, system: str, messages: list[ChatMessage], **_: Any
    ) -> dict[str, Any]:
        if self.role == "fact_keeper":  # see test_facts.py
            self.box["keeper_calls"].append(messages[-1].content)
            answer = self.box["keeper"]
            if isinstance(answer, Exception):
                raise answer
            return dict(answer)
        self.calls.append((self.role, messages[-1].content))
        if self.role == "director" and self.box.get("plan"):
            return dict(self.box["plan"])
        if "Фрагмент истории" in messages[-1].content:  # the newcomer scan
            return {"characters": self.box.get("scan", [])}
        if self.role == "npc_cards" and "Задумка персонажа" in messages[-1].content:
            names = self.box.get("names")
            if names:
                return {"name": names.pop(0), "role": "r", "description": "d"}
        if self.role == "director":
            return {
                "scene": "Амвросий прячет кодекс.",
                "speakers": [{"name": "Брат Амвросий", "intent": "предостеречь"}],
                "new_npc": {"concept": "слепой звонарь", "role": "звонарь"} if self.spawn else None,
            }
        return {
            "name": "Звонарь Хуго",
            "role": "звонарь",
            "description": "Слеп.",
            "personality": "Тих.",
        }

    async def stream(
        self, system: str, messages: list[ChatMessage], **_: Any
    ) -> AsyncIterator[str]:
        self.calls.append((self.role, messages[-1].content))
        if self.role == "npc_voice":
            parts = ["(хмурясь) ", "Не здесь, ", "странник."]
        else:
            parts = ["Свеча ", "гаснет."]
        for part in parts:
            yield part


@pytest.fixture
def fake_llm(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    box: dict[str, Any] = {
        "calls": [],
        "spawn": False,
        "keeper": {"facts": []},
        "keeper_calls": [],
    }

    def llm_for(us: UserSettings, role: str) -> FakeLLM:
        return FakeLLM(role, box["calls"], box)

    monkeypatch.setattr(llm_settings, "llm_for", llm_for)
    return box


def sse(body: str) -> list[tuple[str, Any]]:
    events = []
    for block in body.strip().split("\n\n"):
        lines = dict(line.split(": ", 1) for line in block.splitlines())
        events.append((lines["event"], json.loads(lines["data"])))
    return events


async def test_settings_keep_only_encrypted_key(client: AsyncClient) -> None:
    await register(client)
    r = await client.get("/api/settings")
    assert r.status_code == 200
    assert r.json()["roles"]["director"]["providerId"] is None

    provider: dict[str, str] = {
        "id": "ds",
        "name": "DeepSeek",
        "kind": "openai-compatible",
        "baseUrl": "https://api.deepseek.com",
        "apiKey": "sk-secret-1234",
    }
    body: dict[str, Any] = {
        "providers": [provider],
        "roles": {"narrator": {"providerId": "ds", "model": "deepseek-flash", "temperature": 1}},
    }
    r = await client.put("/api/settings", json=body)
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["providers"][0]["apiKeyHint"] == "…1234"
    assert "apiKey" not in out["providers"][0]
    assert out["roles"]["narrator"]["model"] == "deepseek-flash"

    async with SessionLocal() as db:
        us = (await db.execute(select(UserSettings))).scalar_one()
        assert "sk-secret" not in json.dumps(us.providers)
        assert llm_settings.stored_key(us, "ds") == "sk-secret-1234"
        # Roles without their own provider use the narrator's.
        llm = llm_settings.llm_for(us, "director")
        assert llm.model == "deepseek-flash"

    # Saving without a key keeps the stored one.
    provider.pop("apiKey")
    r = await client.put("/api/settings", json=body)
    assert r.json()["providers"][0]["apiKeyHint"] == "…1234"


async def test_sample_world_and_crud(client: AsyncClient) -> None:
    await register(client)
    worlds = (await client.get("/api/worlds")).json()
    assert [w["title"] for w in worlds] == ["Обитель Святого Мавра"]
    wid = worlds[0]["id"]
    await client.delete(f"/api/worlds/{wid}")
    # The sample is seeded only once.
    assert (await client.get("/api/worlds")).json() == []

    r = await client.post(
        "/api/worlds",
        json={"title": "Копи", "persona": {"name": "Ганс"}, "opening": "Темно."},
    )
    assert r.status_code == 201, r.text
    camp = (await client.get(f"/api/worlds/{r.json()['id']}/campaign")).json()
    assert [m["text"] for m in camp["messages"]] == ["Темно."]


async def test_turn_streams_and_persists(client: AsyncClient, fake_llm: dict[str, Any]) -> None:
    await register(client)
    wid = (await client.get("/api/worlds")).json()[0]["id"]
    r = await client.post(
        f"/api/worlds/{wid}/campaign/turn", json={"action": "Спрашиваю о кодексе"}
    )
    assert r.status_code == 200
    events = sse(r.text)
    kinds = [k for k, _ in events]
    assert kinds[-1] == "done", events
    # Every line of the answer streams on its own: the narrator, then the character.
    starts = [d for k, d in events if k == "line_start"]
    assert [(d["role"], d["name"]) for d in starts] == [
        ("narrator", "Рассказчик"),
        ("npc", "Брат Амвросий"),
    ]
    assert [d["text"] for k, d in events if k == "line"] == [
        "Свеча гаснет.",
        "(хмурясь) Не здесь, странник.",
    ]
    roles = [role for role, _ in fake_llm["calls"]]
    # The card model checks the narration for newcomers last.
    assert roles == ["director", "narrator", "npc_voice", "npc_cards"]
    # The character speaks for itself, from its own card, and hears the narration before it.
    voice_prompt = fake_llm["calls"][2][1]
    assert "Свеча гаснет" in voice_prompt and "Спрашиваю о кодексе" in voice_prompt
    assert "предостеречь" in voice_prompt

    camp = events[-1][1]
    msgs = camp["messages"]
    assert [m["role"] for m in msgs] == ["narrator", "player", "narrator", "npc"]
    assert msgs[-1]["meta"]["speaker"] == "Брат Амвросий"
    assert msgs[-1]["text"] == "(хмурясь) Не здесь, странник."
    # The turn's notes ride on the first line of the answer.
    assert msgs[2]["meta"]["director"]["scene"] == "Амвросий прячет кодекс."
    assert "director" not in msgs[3]["meta"]


async def test_director_stages_lines(client: AsyncClient, fake_llm: dict[str, Any]) -> None:
    """The director sets the order: characters answer each other with narration between,
    nobody speaks twice in a row, the hero never gets a line, the narrator never speaks."""
    await register(client)
    wid = (await client.get("/api/worlds")).json()[0]["id"]
    fake_llm["plan"] = {
        "scene": "Стражник окликает, ассасин бросается вперёд.",
        "lines": [
            {"speaker": "стражник", "intent": "окликнуть"},
            {"speaker": "NARRATOR", "intent": "тёмная фигура метнулась в сторону"},
            {"speaker": "ассасин", "intent": "выкрикнуть угрозу королю"},
            {"speaker": "ассасин", "intent": "ещё раз"},
            {"speaker": "Ада", "intent": "герой отвечает"},
            {"speaker": "стражник", "intent": "поднять тревогу"},
        ],
        "new_npcs": [
            {"name": "стражник", "concept": "страж у ворот"},
            {"name": "ассасин", "concept": "убийца"},
        ],
    }
    world = (await client.get(f"/api/worlds/{wid}")).json()
    world["persona"]["name"] = "Ада"
    draft = {k: v for k, v in world.items() if k not in ("id", "createdAt")}
    assert (await client.put(f"/api/worlds/{wid}", json=draft)).status_code == 200
    fake_llm["names"] = ["Стражник Ганс", "Ассасин"]
    events = sse(
        (await client.post(f"/api/worlds/{wid}/campaign/turn", json={"action": "Иду"})).text
    )
    assert events[-1][0] == "done", events
    msgs = events[-1][1]["messages"]
    answer = [(m["role"], (m["meta"] or {}).get("speaker")) for m in msgs[2:]]
    assert answer == [
        ("npc", "Стражник Ганс"),
        ("narrator", None),
        ("npc", "Ассасин"),
        ("npc", "Стражник Ганс"),
    ]
    # The second guard's line hears the assassin's one.
    voices = [p for r, p in fake_llm["calls"] if r == "npc_voice"]
    assert "Ассасин: (хмурясь)" in voices[-1] and "поднять тревогу" in voices[-1]
    newcomers = {c["id"] for c in events[-1][1]["encountered"]}
    assert {m["meta"]["characterId"] for m in msgs if m["role"] == "npc"} == newcomers

    # Regenerate replaces the whole answer.
    fake_llm.update(plan=None, names=[])
    events = sse((await client.post(f"/api/worlds/{wid}/campaign/regenerate")).text)
    camp = events[-1][1]
    assert [m["role"] for m in camp["messages"]] == ["narrator", "player", "narrator", "npc"]
    assert camp["encountered"] == []


async def test_new_npc_and_regenerate(client: AsyncClient, fake_llm: dict[str, Any]) -> None:
    await register(client)
    wid = (await client.get("/api/worlds")).json()[0]["id"]
    fake_llm["spawn"] = True
    events = sse(
        (await client.post(f"/api/worlds/{wid}/campaign/turn", json={"action": "Жду"})).text
    )
    assert any(k == "npc" and d["name"] == "Звонарь Хуго" for k, d in events)
    camp = events[-1][1]
    assert [c["name"] for c in camp["encountered"]] == ["Звонарь Хуго"]

    # Rewriting the answer drops the newcomer of the old answer and keeps one player message.
    fake_llm["spawn"] = False
    events = sse((await client.post(f"/api/worlds/{wid}/campaign/regenerate")).text)
    camp = events[-1][1]
    assert camp["encountered"] == []
    assert [m["role"] for m in camp["messages"]] == ["narrator", "player", "narrator", "npc"]


async def test_turn_without_provider_reports_error(client: AsyncClient) -> None:
    await register(client)
    wid = (await client.get("/api/worlds")).json()[0]["id"]
    r = await client.post(f"/api/worlds/{wid}/campaign/turn", json={"action": "Иду"})
    kind, data = sse(r.text)[-1]
    assert kind == "error" and "провайдер" in data["message"]
    camp = (await client.get(f"/api/worlds/{wid}/campaign")).json()
    assert len(camp["messages"]) == 1  # nothing saved


async def test_generate_character(client: AsyncClient, fake_llm: dict[str, Any]) -> None:
    await register(client)
    r = await client.post("/api/characters/generate", json={"hint": "звонарь"})
    assert r.status_code == 200, r.text
    assert r.json()["name"] == "Звонарь Хуго" and r.json()["origin"] == "initial"


def test_parse_json_object_tolerates_fences() -> None:
    assert parse_json_object('Вот:\n```json\n{"a": 1}\n```') == {"a": 1}


def test_strip_speaker_and_markup_in_prompts() -> None:
    assert strip_speaker("Грета: *Кивает.* Да.", "Грета") == "*Кивает.* Да."
    assert strip_speaker("**Старый Ян:** Ну?", "Старый Ян") == "Ну?"
    assert strip_speaker("*Кивает.* Грета знает.", "Грета") == "*Кивает.* Грета знает."
    assert clean_voice("Грета: «Да, сударь.»", "Грета") == "Да, сударь."
    assert clean_voice("(тихо) «Да», — «нет».", "Грета") == "(тихо) «Да», — «нет»."
    assert clean_narration("Рассказчик: *Дверь скрипит.*") == "Дверь скрипит."
    world = {"title": "Т", "persona": {"name": "Ада"}}
    hist = [("player", "*Сажусь.* Привет")]
    system, _ = prompts.narrator_messages(world, [], [], [], [], hist, "s", "i")
    assert prompts.NARRATION_MARKUP in system and prompts.PLAYER_MARKUP in system
    system, _ = prompts.director_messages(world, [], [], [], [], "x", False, 6)
    assert prompts.PLAYER_MARKUP in system and "NARRATOR" in system and "lines" in system
    system, msgs = prompts.voice_messages(world, {"name": "Грета"}, [], hist, "s", "i")
    assert prompts.VOICE_MARKUP in system and "Ада: *Сажусь.* Привет" in msgs[0].content


def test_planned_lines() -> None:
    plan = {"lines": [{"speaker": "Ян", "intent": "a"}, {"intent": "b"}, "x"]}
    assert planned_lines(plan, 6) == [("Ян", "a"), ("NARRATOR", "b")]
    # Plans in the older shape: narration first, then the speakers.
    old = {"scene": "s", "speakers": [{"name": "Ян", "intent": "a"}]}
    assert planned_lines(old, 6) == [("NARRATOR", "s"), ("Ян", "a")]
    assert planned_lines({"lines": [{"speaker": "Ян"}] * 9}, 3) == [("Ян", "")] * 3


async def test_edit_world_mid_game(client: AsyncClient, fake_llm: dict[str, Any]) -> None:
    await register(client)
    world = (await client.get("/api/worlds")).json()[0]
    wid = world["id"]
    await client.post(f"/api/worlds/{wid}/campaign/turn", json={"action": "Жду"})
    before = (await client.get(f"/api/worlds/{wid}/campaign")).json()
    first, *rest = world["companions"]

    edited = {
        **world,
        "description": "Монастырь на краю ледника.",
        "lorebook": [{"id": "l1", "keys": ["ледник"], "content": "Лёд помнит всё."}],
        "persona": {**world["persona"], "backstory": "Ищет брата."},
        "companions": [
            {**first, "personality": "Шепчет."},
            {"id": "new1", "name": "Сестра Агнес", "role": "Послушница"},
        ],
    }
    r = await client.put(f"/api/worlds/{wid}", json=edited)
    assert r.status_code == 200, r.text
    assert r.json()["description"] == "Монастырь на краю ледника."

    camp = (await client.get(f"/api/worlds/{wid}/campaign")).json()
    # The chronicle is kept, only notes about the party are added.
    assert camp["messages"][: len(before["messages"])] == before["messages"]
    notes = [m["text"] for m in camp["messages"][len(before["messages"]) :]]
    assert notes == [f"{x['name']} покидает отряд." for x in rest] + [
        "Сестра Агнес теперь идёт с тобой."
    ]
    party = {c["name"]: c for c in camp["companions"]}
    assert set(party) == {first["name"], "Сестра Агнес"}
    assert party[first["name"]]["personality"] == "Шепчет."

    # The next turn sees the new world.
    fake_llm["calls"].clear()
    await client.post(f"/api/worlds/{wid}/campaign/turn", json={"action": "Иду к леднику"})
    assert any("Лёд помнит всё" in prompt for _, prompt in fake_llm["calls"])


async def test_edit_character_card(client: AsyncClient, fake_llm: dict[str, Any]) -> None:
    await register(client)
    world = (await client.get("/api/worlds")).json()[0]
    wid = world["id"]
    fake_llm["spawn"] = True
    events = sse(
        (await client.post(f"/api/worlds/{wid}/campaign/turn", json={"action": "Жду"})).text
    )
    hugo = events[-1][1]["encountered"][0]

    r = await client.put(
        f"/api/worlds/{wid}/campaign/characters/{hugo['id']}",
        json={**hugo, "name": "Хуго Слепой", "origin": "initial"},
    )
    assert r.status_code == 200, r.text
    assert r.json()["encountered"][0]["name"] == "Хуго Слепой"
    assert r.json()["encountered"][0]["origin"] == "generated"

    # An initial companion's card is also updated in the world itself.
    first = world["companions"][0]
    await client.put(
        f"/api/worlds/{wid}/campaign/characters/{first['id']}", json={**first, "role": "Аббат"}
    )
    w = (await client.get(f"/api/worlds/{wid}")).json()
    assert w["companions"][0]["role"] == "Аббат"

    r = await client.put(f"/api/worlds/{wid}/campaign/characters/nope", json=first)
    assert r.status_code == 404


async def test_edit_player_line(client: AsyncClient, fake_llm: dict[str, Any]) -> None:
    await register(client)
    wid = (await client.get("/api/worlds")).json()[0]["id"]
    await client.post(f"/api/worlds/{wid}/campaign/turn", json={"action": "Жду у ворот"})
    await client.post(f"/api/worlds/{wid}/campaign/turn", json={"action": "Стучу"})
    msgs = (await client.get(f"/api/worlds/{wid}/campaign")).json()["messages"]
    first, last = [m for m in msgs if m["role"] == "player"]

    # An older line: only its text changes, the answers after it stay.
    r = await client.put(
        f"/api/worlds/{wid}/campaign/messages/{first['id']}",
        json={"text": "  *Жду у ворот* Откройте!  "},
    )
    assert r.status_code == 200, r.text
    after = r.json()["messages"]
    assert [m["id"] for m in after] == [m["id"] for m in msgs]
    edited = next(m for m in after if m["id"] == first["id"])
    assert edited["text"] == "*Жду у ворот* Откройте!"
    assert edited["meta"] == {"edited": True}
    assert [m["text"] for m in after if m["id"] != first["id"]] == [
        m["text"] for m in msgs if m["id"] != first["id"]
    ]

    # The last line, then a rewrite: the narrator answers the corrected line.
    await client.put(
        f"/api/worlds/{wid}/campaign/messages/{last['id']}", json={"text": "Стучу трижды"}
    )
    fake_llm["calls"].clear()
    events = sse((await client.post(f"/api/worlds/{wid}/campaign/regenerate")).text)
    assert events[-1][0] == "done", events
    assert all("Стучу трижды" in prompt for _, prompt in fake_llm["calls"][:-1])
    assert any("Откройте!" in prompt for _, prompt in fake_llm["calls"])
    roles = [m["role"] for m in events[-1][1]["messages"]]
    assert roles == ["narrator", "player", "narrator", "npc", "player", "narrator", "npc"]

    # Not the player's line, empty text, someone else's id.
    narrator = after[0]
    r = await client.put(
        f"/api/worlds/{wid}/campaign/messages/{narrator['id']}", json={"text": "x"}
    )
    assert r.status_code == 409
    r = await client.put(f"/api/worlds/{wid}/campaign/messages/{last['id']}", json={"text": "  "})
    assert r.status_code == 422
    r = await client.put(
        f"/api/worlds/{wid}/campaign/messages/00000000-0000-0000-0000-000000000000",
        json={"text": "x"},
    )
    assert r.status_code == 404


async def test_called_character_gets_a_card(client: AsyncClient, fake_llm: dict[str, Any]) -> None:
    """One character calls another, who comes and speaks: the director forgot to declare
    him, but a speaker without a card still gets one and his voice is heard."""
    await register(client)
    wid = (await client.get("/api/worlds")).json()[0]["id"]
    fake_llm["plan"] = {
        "scene": "Амвросий зовёт привратника, тот приходит.",
        "speakers": [
            {"name": "Брат Амвросий", "intent": "позвать привратника"},
            {"name": "Привратник Ульрих", "intent": "ворчит, что его разбудили"},
        ],
        "new_npcs": [],
    }
    fake_llm["names"] = ["Привратник Ульрих"]
    events = sse(
        (await client.post(f"/api/worlds/{wid}/campaign/turn", json={"action": "Жду"})).text
    )
    assert events[-1][0] == "done", events
    assert [d["name"] for k, d in events if k == "npc"] == ["Привратник Ульрих"]
    camp = events[-1][1]
    assert [c["name"] for c in camp["encountered"]] == ["Привратник Ульрих"]
    assert [m["meta"]["speaker"] for m in camp["messages"] if m["role"] == "npc"] == [
        "Брат Амвросий",
        "Привратник Ульрих",
    ]
    card_prompt = next(p for r, p in fake_llm["calls"] if r == "npc_cards")
    assert "«Привратник Ульрих»" in card_prompt and "ворчит" in card_prompt


async def test_declared_and_scanned_newcomers(
    client: AsyncClient, fake_llm: dict[str, Any]
) -> None:
    """Several newcomers in one turn: one declared by the director under a title, one that
    only the narrator brought in. Known characters found by the scan are not duplicated."""
    await register(client)
    wid = (await client.get("/api/worlds")).json()[0]["id"]
    fake_llm["plan"] = {
        "scene": "Стражник окликает героя.",
        "speakers": [{"name": "стражник", "intent": "потребовать пропуск"}],
        "new_npcs": [{"name": "стражник", "concept": "стражник у ворот", "role": "страж"}],
    }
    fake_llm["names"] = ["Ганс", "Старуха Марта"]
    fake_llm["scan"] = [
        {"name": "Ганс", "concept": "страж"},  # already got a card this turn
        {"name": "Амвросий", "concept": "библиотекарь"},  # a companion, by first name
        {"name": "старуха", "concept": "кричит из окна", "role": "горожанка"},
    ]
    events = sse(
        (await client.post(f"/api/worlds/{wid}/campaign/turn", json={"action": "Иду"})).text
    )
    assert events[-1][0] == "done", events
    camp = events[-1][1]
    assert [c["name"] for c in camp["encountered"]] == ["Ганс", "Старуха Марта"]
    # The guard, named "стражник" by the director, speaks with his new card.
    assert [m["meta"]["speaker"] for m in camp["messages"] if m["role"] == "npc"] == ["Ганс"]
    assert len(camp["messages"][2]["meta"]["newcomerIds"]) == 2

    # Rewriting the answer forgets both newcomers.
    fake_llm.update(plan=None, scan=[], names=[])
    events = sse((await client.post(f"/api/worlds/{wid}/campaign/regenerate")).text)
    assert events[-1][1]["encountered"] == []


def test_card_rule_in_director_prompts() -> None:
    world = {"title": "Т", "persona": {"name": "Ада"}}
    system, msgs = prompts.director_messages(world, [], [], [], [], "x", False, 2)
    assert prompts.NEW_NPC_RULE in system and "new_npcs" in system
    assert "позвали" in msgs[0].content
    system, _ = prompts.god_director_messages(world, [], [], [], [], False, 4)
    assert "new_npcs" in system and "укажи в lines" in system
    assert "укажи в lines" in prompts.director_messages(world, [], [], [], [], "x", False, 6)[0]


async def test_delete_player_line_rolls_back(client: AsyncClient, fake_llm: dict[str, Any]) -> None:
    """Deleting a line removes it and everything after it, and what those turns brought:
    the cards made there, party moves, the encounter counter."""
    await register(client)
    wid = (await client.get("/api/worlds")).json()[0]["id"]
    await client.post(f"/api/worlds/{wid}/campaign/turn", json={"action": "Жду у ворот"})
    fake_llm["spawn"] = True
    events = sse(
        (await client.post(f"/api/worlds/{wid}/campaign/turn", json={"action": "Стучу"})).text
    )
    camp0 = events[-1][1]
    hugo = camp0["encountered"][0]
    r = await client.post(
        f"/api/worlds/{wid}/campaign/companions", json={"characterId": hugo["id"], "join": True}
    )
    initial = [c["id"] for c in camp0["companions"]]
    amb = next(c for c in r.json()["companions"] if c["id"] != hugo["id"])
    await client.post(
        f"/api/worlds/{wid}/campaign/companions", json={"characterId": amb["id"], "join": False}
    )
    fake_llm["spawn"] = False
    await client.post(f"/api/worlds/{wid}/campaign/turn", json={"action": "Иду дальше"})
    camp = (await client.get(f"/api/worlds/{wid}/campaign")).json()
    roles = [m["role"] for m in camp["messages"]]
    assert roles == [
        "narrator",
        "player",
        "narrator",
        "npc",
        "player",
        "narrator",
        "npc",
        "system",
        "system",
        "player",
        "narrator",
        "npc",
    ]
    second = camp["messages"][4]

    # Only the player's own lines can be deleted.
    r = await client.delete(f"/api/worlds/{wid}/campaign/messages/{camp['messages'][2]['id']}")
    assert r.status_code == 409
    r = await client.delete(f"/api/worlds/{wid}/campaign/messages/{camp['messages'][3]['id']}")
    assert r.status_code == 409
    r = await client.delete(f"/api/worlds/{wid}/campaign/messages/{camp['messages'][7]['id']}")
    assert r.status_code == 409

    # The last line: only it and its answer go, the party moves stay.
    r = await client.delete(f"/api/worlds/{wid}/campaign/messages/{camp['messages'][9]['id']}")
    assert r.status_code == 200, r.text
    assert [m["id"] for m in r.json()["messages"]] == [m["id"] for m in camp["messages"][:9]]
    party = [x for x in initial if x != amb["id"]] + [hugo["id"]]
    assert [c["id"] for c in r.json()["companions"]] == party

    # The line that brought Hugo: he and both party moves are undone.
    r = await client.delete(f"/api/worlds/{wid}/campaign/messages/{second['id']}")
    assert r.status_code == 200, r.text
    after = r.json()
    assert [m["id"] for m in after["messages"]] == [m["id"] for m in camp["messages"][:4]]
    assert after["encountered"] == []
    assert sorted(c["id"] for c in after["companions"]) == sorted(initial)
    async with SessionLocal() as db:
        from app.models import Campaign

        c = await db.scalar(select(Campaign))
        assert c is not None
        assert c.state["lastSpawnTurn"] == 0
        assert c.state["born"] == {}

    # The game goes on from there.
    events = sse(
        (await client.post(f"/api/worlds/{wid}/campaign/turn", json={"action": "Снова"})).text
    )
    assert events[-1][0] == "done"
    assert [m["role"] for m in events[-1][1]["messages"]][-3:] == ["player", "narrator", "npc"]
    r = await client.delete(
        f"/api/worlds/{wid}/campaign/messages/00000000-0000-0000-0000-000000000000"
    )
    assert r.status_code == 404


async def test_delete_character(client: AsyncClient, fake_llm: dict[str, Any]) -> None:
    await register(client)
    world = (await client.get("/api/worlds")).json()[0]
    wid = world["id"]
    fake_llm["spawn"] = True
    events = sse(
        (await client.post(f"/api/worlds/{wid}/campaign/turn", json={"action": "Жду"})).text
    )
    camp = events[-1][1]
    hugo, first = camp["encountered"][0], camp["companions"][0]
    msgs_before = camp["messages"]

    r = await client.delete(f"/api/worlds/{wid}/campaign/characters/{hugo['id']}")
    assert r.status_code == 200, r.text
    assert r.json()["encountered"] == []
    # What was said stays in the chronicle.
    assert [m["id"] for m in r.json()["messages"]] == [m["id"] for m in msgs_before]

    # An initial companion leaves this playthrough; the world keeps the card.
    r = await client.delete(f"/api/worlds/{wid}/campaign/characters/{first['id']}")
    assert all(c["id"] != first["id"] for c in r.json()["companions"])
    w = (await client.get(f"/api/worlds/{wid}")).json()
    assert any(c["id"] == first["id"] for c in w["companions"])
    # ...and is not brought back by an edit of the world.
    draft = {k: v for k, v in w.items() if k not in ("id", "createdAt")}
    r = await client.put(f"/api/worlds/{wid}", json=draft)
    assert r.status_code == 200
    camp = (await client.get(f"/api/worlds/{wid}/campaign")).json()
    assert all(c["id"] != first["id"] for c in camp["companions"])

    fake_llm["spawn"] = False
    events = sse(
        (await client.post(f"/api/worlds/{wid}/campaign/turn", json={"action": "Дальше"})).text
    )
    assert events[-1][0] == "done"
    r = await client.delete(f"/api/worlds/{wid}/campaign/characters/{hugo['id']}")
    assert r.status_code == 404

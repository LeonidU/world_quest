"""God mode: the persona and the NPCs talk among themselves."""

from collections.abc import AsyncIterator
from typing import Any

import pytest
from httpx import AsyncClient

from app.game import llm_settings
from app.llm.adapter import ChatMessage
from tests.test_auth import register
from tests.test_game import sse

WORLD = {
    "title": "Обитель",
    "description": "Монастырь в горах.",
    "persona": {"name": "Мартин", "summary": "клирик", "backstory": "Ищет кодекс."},
    "companions": [{"id": "amb", "name": "Брат Амвросий", "role": "библиотекарь"}],
    "godMode": True,
    "godReplyLimit": 3,
}


class GodLLM:
    def __init__(self, role: str, box: dict[str, Any]) -> None:
        self.role, self.box = role, box

    async def complete(self, system: str, messages: list[ChatMessage], **_: Any) -> str:
        raise AssertionError("god mode streams every line")

    async def complete_json(
        self, system: str, messages: list[ChatMessage], **_: Any
    ) -> dict[str, Any]:
        if self.role == "fact_keeper":
            self.box["keeper_calls"].append(messages[-1].content)
            return {"facts": self.box.get("facts", [])}
        self.box["calls"].append((self.role, system, messages[-1].content))
        if self.role == "director" and self.box.get("lines"):
            return {"scene": "s", "lines": self.box["lines"], "new_npcs": []}
        if self.role == "director":
            return {
                "scene": "Спор о кодексе.",
                "lines": [
                    {"speaker": "Мартин", "intent": "спросить о кодексе"},
                    {"speaker": "Брат Амвросий", "intent": "уйти от ответа"},
                    {"speaker": "NARRATOR", "intent": "бьёт колокол"},
                    {"speaker": "NEW", "intent": "вмешаться"},
                ],
                "new_npc": {"concept": "звонарь", "role": "звонарь"} if self.box["spawn"] else None,
            }
        return {"name": "Звонарь Хуго", "role": "звонарь", "description": "Слеп."}

    async def stream(
        self, system: str, messages: list[ChatMessage], **_: Any
    ) -> AsyncIterator[str]:
        self.box["calls"].append((self.role, system, messages[-1].content))
        n = sum(1 for c in self.box["calls"] if c[0] in ("npc_voice", "narrator"))
        for part in ["Реплика ", f"{n}."]:
            yield part


@pytest.fixture
def god_llm(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    box: dict[str, Any] = {"calls": [], "spawn": False, "keeper_calls": []}
    monkeypatch.setattr(llm_settings, "llm_for", lambda us, role: GodLLM(role, box))
    return box


async def _world(client: AsyncClient, **extra: Any) -> str:
    await register(client)
    r = await client.post("/api/worlds", json={**WORLD, **extra})
    assert r.status_code == 201, r.text
    assert r.json()["godMode"] is (extra.get("godMode", True))
    return str(r.json()["id"])


async def test_auto_scene_writes_lines_up_to_world_limit(
    client: AsyncClient, god_llm: dict[str, Any]
) -> None:
    wid = await _world(client)
    r = await client.post(f"/api/worlds/{wid}/campaign/auto", json={})
    events = sse(r.text)
    assert events[-1][0] == "done", events
    lines = [d for k, d in events if k == "line"]
    assert [(m["role"], (m["meta"] or {}).get("speaker")) for m in lines] == [
        ("npc", "Мартин"),
        ("npc", "Брат Амвросий"),
        ("narrator", None),
    ]
    starts = [d for k, d in events if k == "line_start"]
    assert starts[0] == {"role": "npc", "name": "Мартин", "characterId": "persona"}
    # Lines are saved as they come and show up in the campaign.
    camp = events[-1][1]
    assert [m["text"] for m in camp["messages"]] == ["Реплика 1.", "Реплика 2.", "Реплика 3."]
    # The persona is voiced from its own card, with its backstory.
    persona_call = next(c for c in god_llm["calls"] if c[0] == "npc_voice")
    assert "Мартин" in persona_call[1] and "Ищет кодекс." in persona_call[1]
    # The second voice sees what the first one said.
    amb_call = [c for c in god_llm["calls"] if c[0] == "npc_voice"][1]
    assert "Мартин: Реплика 1." in amb_call[2]


async def test_auto_scene_limit_direction_and_newcomer(
    client: AsyncClient, god_llm: dict[str, Any]
) -> None:
    wid = await _world(client)
    god_llm["spawn"] = True
    r = await client.post(
        f"/api/worlds/{wid}/campaign/auto",
        json={"limit": 6, "direction": "В ворота стучат"},
    )
    events = sse(r.text)
    assert events[-1][0] == "done", events
    camp = events[-1][1]
    assert camp["messages"][0]["role"] == "system"
    assert camp["messages"][0]["text"] == "Воля богов: В ворота стучат"
    saved = [d for k, d in events if k == "line"]
    # The will of the gods is sent back first, so the screen shows it at once.
    assert saved[0]["role"] == "system"
    assert sum(1 for d in saved if d["role"] != "system") == 6
    # The director saw the will of the gods.
    director = next(c for c in god_llm["calls"] if c[0] == "director")
    assert "Воля богов: В ворота стучат" in director[2]
    # The newcomer was generated once, joined the encountered and spoke as NEW.
    assert [d["name"] for k, d in events if k == "npc"] == ["Звонарь Хуго"]
    assert [c["name"] for c in camp["encountered"]] == ["Звонарь Хуго"]
    speakers = [(m["meta"] or {}).get("speaker") for m in camp["messages"] if m["role"] == "npc"]
    assert "Звонарь Хуго" in speakers


async def test_god_mode_guards(client: AsyncClient, god_llm: dict[str, Any]) -> None:
    wid = await _world(client)
    r = await client.post(f"/api/worlds/{wid}/campaign/turn", json={"action": "Иду"})
    assert sse(r.text)[-1] == ("error", {"message": "В режиме Бога героем управляет ИИ"})
    r = await client.post(f"/api/worlds/{wid}/campaign/auto", json={"limit": 0})
    assert r.status_code == 422

    plain = (await client.post("/api/worlds", json={**WORLD, "godMode": False})).json()["id"]
    r = await client.post(f"/api/worlds/{plain}/campaign/auto", json={})
    assert sse(r.text)[-1][0] == "error"


async def test_god_mode_survives_edit(client: AsyncClient) -> None:
    wid = await _world(client)
    w = (await client.get(f"/api/worlds/{wid}")).json()
    r = await client.put(f"/api/worlds/{wid}", json={**w, "godReplyLimit": 20})
    assert r.json()["godMode"] is True and r.json()["godReplyLimit"] == 20


async def test_called_character_speaks_with_a_card(
    client: AsyncClient, god_llm: dict[str, Any]
) -> None:
    """The director lets someone answer a call without declaring him: he still gets a
    card, joins the encountered and speaks; in later rounds he is not created again."""
    wid = await _world(client)
    god_llm["lines"] = [
        {"speaker": "Брат Амвросий", "intent": "позвать звонаря"},
        {"speaker": "Звонарь Хуго", "intent": "откликнуться"},
    ]
    r = await client.post(f"/api/worlds/{wid}/campaign/auto", json={"limit": 4})
    events = sse(r.text)
    assert events[-1][0] == "done", events
    assert [d["name"] for k, d in events if k == "npc"] == ["Звонарь Хуго"]
    camp = events[-1][1]
    assert [c["name"] for c in camp["encountered"]] == ["Звонарь Хуго"]
    speakers = [(m["meta"] or {}).get("speaker") for m in camp["messages"]]
    assert speakers == ["Брат Амвросий", "Звонарь Хуго"] * 2


async def test_delete_will_of_gods_rolls_back(client: AsyncClient, god_llm: dict[str, Any]) -> None:
    wid = await _world(client)
    sse((await client.post(f"/api/worlds/{wid}/campaign/auto", json={"limit": 2})).text)
    god_llm["spawn"] = True
    events = sse(
        (
            await client.post(
                f"/api/worlds/{wid}/campaign/auto", json={"limit": 4, "direction": "Гроза"}
            )
        ).text
    )
    camp = events[-1][1]
    assert [c["name"] for c in camp["encountered"]] == ["Звонарь Хуго"]
    will = next(m for m in camp["messages"] if m["role"] == "system")
    # A character's line is not the player's.
    line = camp["messages"][0]
    r = await client.delete(f"/api/worlds/{wid}/campaign/messages/{line['id']}")
    assert r.status_code == 409

    r = await client.delete(f"/api/worlds/{wid}/campaign/messages/{will['id']}")
    assert r.status_code == 200, r.text
    after = r.json()
    assert [m["id"] for m in after["messages"]] == [m["id"] for m in camp["messages"][:2]]
    assert after["encountered"] == []
    from sqlalchemy import select

    from app.db import SessionLocal
    from app.models import Campaign

    async with SessionLocal() as db:
        c = await db.scalar(select(Campaign))
        assert c is not None
        assert c.state["godRounds"] == 1
        assert c.state["lastSpawnTurn"] <= 1


async def test_facts_are_read_during_a_long_scene(
    client: AsyncClient, god_llm: dict[str, Any]
) -> None:
    wid = await _world(client)
    god_llm["facts"] = [
        {
            "line": 3,  # the narrator's: a speaker knows what they say
            "kind": "possession",
            "subject": "Кодекс",
            "object": "Амвросий",
            "text": "Кодекс спрятан у Амвросия",
            "known_by": ["Брат Амвросий"],
        }
    ]
    r = await client.post(f"/api/worlds/{wid}/campaign/auto", json={"limit": 9})
    assert sse(r.text)[-1][0] == "done"
    # Once on the way (after 6 lines), once for the rest.
    assert len(god_llm["keeper_calls"]) == 2
    voices = [(s, u) for role, s, u in god_llm["calls"] if role == "npc_voice"]
    told = [s for s, u in voices if "Кодекс спрятан у Амвросия" in u]
    assert told and all("по имени Брат Амвросий" in s for s in told)  # Мартин does not know
    # The director sees the whole truth and who knows it.
    directors = [u for role, _, u in god_llm["calls"] if role == "director"]
    assert "Кодекс спрятан у Амвросия (знают: Брат Амвросий)" in directors[-1]

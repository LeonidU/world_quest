"""The book of facts: reading, prompts, who knows what, rollback, hand-made corrections."""

import uuid
from typing import Any

import pytest
from httpx import AsyncClient

from app.db import SessionLocal
from app.game import memory
from app.llm.adapter import LLMError
from app.models import Fact
from tests.test_auth import register
from tests.test_game import fake_llm, sse  # noqa: F401 (a fixture)

AMB, ILSE = "Брат Амвросий", "Ильза"


def fact(text: str, subject: str, kind: str = "event", **extra: Any) -> dict[str, Any]:
    return {"line": 1, "kind": kind, "subject": subject, "text": text, "known_by": ["все"], **extra}


async def _world(client: AsyncClient) -> str:
    await register(client)
    r = await client.post(
        "/api/worlds",
        json={
            "title": "Обитель",
            "persona": {"name": "Мартин"},
            "companions": [{"id": "amb", "name": AMB}, {"id": "ilse", "name": ILSE}],
        },
    )
    return str(r.json()["id"])


async def _turn(client: AsyncClient, wid: str, action: str) -> dict[str, Any]:
    r = await client.post(f"/api/worlds/{wid}/campaign/turn", json={"action": action})
    events = sse(r.text)
    assert events[-1][0] == "done", events
    return dict(events[-1][1])


async def _book(client: AsyncClient, wid: str) -> dict[str, Any]:
    r = await client.get(f"/api/worlds/{wid}/campaign/facts")
    assert r.status_code == 200, r.text
    return dict(r.json())


def _standing(book: dict[str, Any]) -> list[str]:
    return [f["text"] for f in book["facts"] if f["supersededBy"] is None]


async def test_facts_reach_the_prompts_of_those_who_know(
    client: AsyncClient,
    fake_llm: dict[str, Any],  # noqa: F811
) -> None:
    wid = await _world(client)
    fake_llm["keeper"] = {
        "entities": [{"name": "Ключ", "kind": "item"}, {"name": AMB, "aliases": ["старик"]}],
        "facts": [
            fact("Ключ от крипты у Ильзы", "Ключ", "possession", object=ILSE, known_by=[ILSE]),
            fact("Амвросий пообещал открыть крипту", "Амвросий", "promise", line="2"),
            {"kind": "event"},  # malformed: dropped, the rest is kept
        ],
    }
    out = await _turn(client, wid, "Осматриваюсь")
    assert out["memoryError"] is None
    assert "Мартин (герой): Осматриваюсь" in fake_llm["keeper_calls"][0]

    book = await _book(client, wid)
    names = {c["id"]: c["name"] for c in book["characters"]}
    known = {f["text"]: {names[k] for k in f["knownBy"]} for f in book["facts"]}
    # The hero has read the line; Амвросий has not heard of the key.
    assert known["Ключ от крипты у Ильзы"] == {ILSE, "Мартин"}
    assert known["Амвросий пообещал открыть крипту"] == {AMB, ILSE, "Мартин"}
    assert book["pending"] == 0
    assert "Ключ" in book["names"]

    fake_llm["keeper"] = {"facts": []}
    fake_llm["calls"].clear()
    await _turn(client, wid, "Спрашиваю о ключе")
    prompts = dict(fake_llm["calls"])
    assert "Ключ от крипты у Ильзы (знают: " in prompts["director"]
    # Амвросий speaks: he remembers his promise and does not know who has the key.
    assert "Амвросий пообещал открыть крипту" in prompts["npc_voice"]
    assert "у Ильзы" not in prompts["npc_voice"]
    # The keeper sees what is already written, with numbers, and the new name.
    assert "[1] Ключ от крипты у Ильзы" in fake_llm["keeper_calls"][1]
    assert "ещё его называют: старик" in fake_llm["keeper_calls"][1]
    # What was in the prompt is shown behind the scenes.
    last = (await client.get(f"/api/worlds/{wid}/campaign")).json()["messages"][-1]
    assert last["meta"]["facts"] == ["Амвросий пообещал открыть крипту"]


async def test_one_place_at_a_time_and_rollback(
    client: AsyncClient,
    fake_llm: dict[str, Any],  # noqa: F811
) -> None:
    wid = await _world(client)
    fake_llm["keeper"] = {
        "facts": [
            fact("Ильза в саду", ILSE, "location", object="сад"),
            fact("Ильза обещала вернуться", ILSE, "promise"),
        ]
    }
    await _turn(client, wid, "Раз")
    # No "replaces": the code itself knows that nobody is in two places.
    fake_llm["keeper"] = {
        "facts": [
            fact("Ильза в крипте", ILSE, "location", object="крипта", line=2),
            fact("Ильза вернулась", ILSE, replaces=["F2"], line=2),
            fact("Амвросий мёртв", AMB, "status", state="dead", replaces=[2, 99], line=2),
        ]
    }
    out = await _turn(client, wid, "Два")
    assert _standing(await _book(client, wid)) == [
        "Ильза в крипте",
        "Ильза вернулась",
        "Амвросий мёртв",
    ]

    # Rewriting the answer: its own facts are out of the prompts, the old ones are back.
    fake_llm["calls"].clear()
    fake_llm["keeper"] = {"facts": [fact("Ильза в башне", ILSE, "location", object="башня")]}
    r = await client.post(f"/api/worlds/{wid}/campaign/regenerate")
    assert sse(r.text)[-1][0] == "done"
    director = dict(fake_llm["calls"])["director"]
    assert "Ильза в саду" in director and "Ильза в крипте" not in director
    book = await _book(client, wid)
    assert _standing(book) == ["Ильза обещала вернуться", "Ильза в башне"]
    assert len(book["facts"]) == 3  # nothing is left of the rewritten answer

    # Deleting the second line brings the first turn's truth back.
    second = [m for m in out["messages"] if m["role"] == "player"][1]
    await client.delete(f"/api/worlds/{wid}/campaign/messages/{second['id']}")
    book = await _book(client, wid)
    assert _standing(book) == ["Ильза в саду", "Ильза обещала вернуться"]
    assert "крипта" not in book["names"] and "башня" not in book["names"]


async def test_restatement_only_teaches(
    client: AsyncClient,
    fake_llm: dict[str, Any],  # noqa: F811
) -> None:
    wid = await _world(client)
    fake_llm["keeper"] = {"facts": [fact("Крипта заперта", "Крипта", known_by=[ILSE])]}
    await _turn(client, wid, "Раз")
    fake_llm["keeper"] = {
        "facts": [fact("крипта заперта.", "Крипта", known_by=[AMB])],
    }
    out = await _turn(client, wid, "Два")
    book = await _book(client, wid)
    assert len(book["facts"]) == 1
    assert len(book["facts"][0]["knownBy"]) == 3
    # What was learned in deleted lines is unlearned.
    second = [m for m in out["messages"] if m["role"] == "player"][1]
    await client.delete(f"/api/worlds/{wid}/campaign/messages/{second['id']}")
    assert len((await _book(client, wid))["facts"][0]["knownBy"]) == 2


async def test_failure_keeps_the_answer_and_is_read_later(
    client: AsyncClient,
    fake_llm: dict[str, Any],  # noqa: F811
) -> None:
    wid = await _world(client)
    fake_llm["keeper"] = LLMError("модель вернула не JSON")
    out = await _turn(client, wid, "Раз")
    assert out["messages"][-1]["role"] == "npc"
    assert "не JSON" in out["memoryError"]
    assert len(fake_llm["keeper_calls"]) == 3  # smaller and smaller batches
    assert (await _book(client, wid))["pending"] == 3

    r = await client.post(f"/api/worlds/{wid}/campaign/facts/read")
    assert r.status_code == 502
    fake_llm["keeper"] = {"facts": [fact("Раз случилось", "Мартин")]}
    r = await client.post(f"/api/worlds/{wid}/campaign/facts/read")
    assert r.json()["pending"] == 0 and r.json()["error"] is None
    assert _standing(r.json()) == ["Раз случилось"]


async def test_editing_a_line_reads_it_again(
    client: AsyncClient,
    fake_llm: dict[str, Any],  # noqa: F811
) -> None:
    wid = await _world(client)
    fake_llm["keeper"] = {"facts": [fact("Мартин граф", "Мартин")]}
    out = await _turn(client, wid, "Я граф")
    line = next(m for m in out["messages"] if m["role"] == "player")
    await client.put(f"/api/worlds/{wid}/campaign/messages/{line['id']}", json={"text": "Я монах"})
    book = await _book(client, wid)
    assert book["facts"] == [] and book["pending"] == 1


async def test_corrections_by_hand(
    client: AsyncClient,
    fake_llm: dict[str, Any],  # noqa: F811
) -> None:
    wid = await _world(client)
    url = f"/api/worlds/{wid}/campaign/facts"
    fake_llm["keeper"] = {"facts": [fact("Ильза в саду", ILSE, "location", object="сад")]}
    out = await _turn(client, wid, "Раз")
    book = await _book(client, wid)
    ids = {c["name"]: c["id"] for c in book["characters"]}

    # A pinned fact by hand replaces the read one and cannot be replaced by the model.
    body = {
        "kind": "location",
        "subject": "Ильза",
        "object": "крипта",
        "text": "Ильза заперта в крипте",
        "pinned": True,
        "knownBy": [ids[ILSE]],
    }
    r = await client.post(url, json=body)
    assert r.status_code == 201, r.text
    assert _standing(r.json()) == ["Ильза заперта в крипте"]
    fake_llm["keeper"] = {
        "facts": [fact("Ильза у ворот", ILSE, "location", object="ворота", replaces=[1, 2])]
    }
    fake_llm["calls"].clear()
    await _turn(client, wid, "Два")
    book = await _book(client, wid)
    assert _standing(book) == ["Ильза заперта в крипте"]
    # The hero does not know it: the narrator is told to keep it a secret.
    async with SessionLocal() as db:
        c = await db.get(Fact, uuid.UUID(book["facts"][0]["id"]))
        assert c is not None
        mem = memory.Memory(c.campaign_id)
    assert [f.hero_knows for f in await mem.recall("об Ильзе", [])] == [False]
    assert await mem.recall("об Ильзе", [], knower="amb") == []

    # Hand-made facts survive a rollback; deleting them brings the older truth back.
    first = next(m for m in out["messages"] if m["role"] == "player")
    second = (await client.get(f"/api/worlds/{wid}/campaign")).json()["messages"]
    second = [m for m in second if m["role"] == "player"][1]
    await client.delete(f"/api/worlds/{wid}/campaign/messages/{second['id']}")
    book = await _book(client, wid)
    assert [f["text"] for f in book["facts"]] == ["Ильза в саду", "Ильза заперта в крипте"]
    hand = book["facts"][1]
    assert hand["manual"] and hand["source"] is None and book["facts"][0]["source"] == "Раз"

    # Turned into another kind of fact, it no longer replaces the place.
    r = await client.put(f"{url}/{hand['id']}", json={**body, "kind": "event"})
    assert _standing(r.json()) == ["Ильза в саду", "Ильза заперта в крипте"]
    r = await client.put(f"{url}/{hand['id']}", json=body)
    assert _standing(r.json()) == ["Ильза заперта в крипте"]
    r = await client.delete(f"{url}/{hand['id']}")
    assert _standing(r.json()) == ["Ильза в саду"]
    assert (await client.delete(f"{url}/{hand['id']}")).status_code == 404
    await client.delete(f"/api/worlds/{wid}/campaign/messages/{first['id']}")
    assert (await _book(client, wid))["facts"] == []


async def test_names_in_any_case_form(client: AsyncClient) -> None:
    wid = await _world(client)
    url = f"/api/worlds/{wid}/campaign/facts"
    for subject, text in (
        (AMB, "Амвросий слеп"),
        ("Северная башня", "Башня сгорела"),
        ("Старая мельница", "Мельница заброшена"),
    ):
        r = await client.post(url, json={"subject": subject, "text": text})
    assert len(r.json()["facts"]) == 3
    async with SessionLocal() as db:
        f = await db.get(Fact, uuid.UUID(r.json()["facts"][0]["id"]))
        assert f is not None
        campaign_id = f.campaign_id
        book = await memory.load(db, campaign_id)
        for words, expected in (
            ("Иду к Амвросию за советом", {AMB}),
            ("Поднимаюсь по северной башне", {"Северная башня"}),
            ("Молча жду", set()),
        ):
            found = await memory.mentioned(db, campaign_id, words)
            assert {book.name(e) for e in found} == expected, words


async def test_facts_belong_to_their_owner(client: AsyncClient) -> None:
    wid = await _world(client)
    await client.post("/api/auth/logout")
    await register(client, username="other", email="other@example.com")
    assert (await client.get(f"/api/worlds/{wid}/campaign/facts")).status_code == 404


def _loc(num: int, seq: int, **extra: Any) -> Fact:
    base: dict[str, Any] = {
        "id": uuid.UUID(int=num),
        "num": num,
        "seq": seq,
        "kind": "location",
        "subject_id": uuid.UUID(int=100),
        "source_message_id": uuid.UUID(int=1000 + seq),
        "superseded_by": None,
        "pinned": False,
    }
    return Fact(**{**base, **extra})


@pytest.mark.parametrize(("before", "expected"), [(None, 3), (9, 2), (5, 1)])
def test_standing_follows_the_chain(before: int | None, expected: int) -> None:
    facts = [_loc(1, 3), _loc(2, 5), _loc(3, 9)]
    facts[0].superseded_by, facts[1].superseded_by = facts[1].id, facts[2].id
    assert [f.num for f in memory.standing(facts, before)] == [expected]


def test_an_older_line_read_later_does_not_win() -> None:
    assert [f.num for f in memory.standing([_loc(1, 9), _loc(2, 3)])] == [1]
    assert [f.num for f in memory.standing([_loc(1, 9), _loc(2, 3, pinned=True)])] == [2]

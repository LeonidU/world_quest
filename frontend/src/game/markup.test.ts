import { describe, expect, it } from "vitest";
import { parseLine, parseMarkup, splitRemark, wrapAction } from "./markup";

describe("roleplay markup", () => {
  it("splits actions and speech", () => {
    expect(parseLine("*Открываю дверь.* Есть кто живой?")).toEqual([
      { kind: "act", text: "Открываю дверь." },
      { kind: "say", text: " Есть кто живой?" },
    ]);
  });

  it("treats double asterisks and an unclosed asterisk as actions", () => {
    expect(parseLine("— Стой! **Он хватает меня за рукав")).toEqual([
      { kind: "say", text: "— Стой! " },
      { kind: "act", text: "Он хватает меня за рукав" },
    ]);
  });

  it("keeps plain text as speech and splits lines into paragraphs", () => {
    expect(parseMarkup("Привет.\n\n*Кивает.*")).toEqual([
      [{ kind: "say", text: "Привет." }],
      [{ kind: "act", text: "Кивает." }],
    ]);
  });

  it("wraps a selection or inserts a pair of asterisks", () => {
    expect(wrapAction("Я сажусь. Привет", 0, 9)).toEqual({ value: "*Я сажусь.* Привет", caret: 11 });
    expect(wrapAction("Привет ", 7, 7)).toEqual({ value: "Привет **", caret: 8 });
  });

  it("finds a stage remark at the start of a character's line", () => {
    expect(splitRemark("(выкрикивая) Я пришёл убить твоего короля!")).toEqual({
      remark: "выкрикивая",
      rest: "Я пришёл убить твоего короля!",
    });
    expect(splitRemark("Стой, кто идёт? (тихо)")).toEqual({ remark: "", rest: "Стой, кто идёт? (тихо)" });
  });
});

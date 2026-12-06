import { Brand, Ornament, Panel } from "../ui";

/**
 * Living reference of the theme: palette, type, controls and a mock of the
 * future game screen. Not linked from the app; open /styleguide directly.
 */
const SWATCHES = [
  ["--c-night", "Ночь"],
  ["--c-stone", "Камень"],
  ["--c-stone-2", "Плита"],
  ["--c-mortar", "Раствор"],
  ["--c-vellum", "Пергамент"],
  ["--c-vellum-dim", "Выцветшие чернила"],
  ["--c-gold", "Позолота"],
  ["--c-crimson", "Сургуч"],
] as const;

const COMPANIONS = [
  { name: "Брат Амвросий", role: "Хранитель библиотеки", note: "Знает больше, чем говорит" },
  { name: "Ильза", role: "Травница из деревни", note: "Не доверяет монахам" },
  { name: "Безымянный", role: "Паломник", note: "Появился на рассвете" },
];

export function StyleguidePage() {
  return (
    <div className="app">
      <header className="topbar">
        <Brand />
        <span className="spacer" />
        <span className="user">образец стиля</span>
      </header>
      <main className="content">
        <h1>Образец стиля</h1>
        <Ornament />

        <h2>Палитра</h2>
        <div className="swatches">
          {SWATCHES.map(([v, label]) => (
            <div key={v} className="swatch">
              <span style={{ background: `var(${v})` }} />
              <small>{label}</small>
              <code>{v}</code>
            </div>
          ))}
        </div>

        <h2>Элементы</h2>
        <Panel>
          <form onSubmit={(e) => e.preventDefault()}>
            <label>
              Имя странника
              <input placeholder="Например, Мартин из Вормса" />
            </label>
            <div className="row">
              <button type="submit">Отправиться</button>
              <button type="button" className="ghost">Отмена</button>
              <button type="button" className="link">Ссылка-кнопка</button>
            </div>
            <p className="error">Так выглядит ошибка.</p>
          </form>
        </Panel>

        <h2>Главный экран (набросок)</h2>
        <div className="game">
          <Panel className="story">
            <div className="manuscript">
              <p>
                Колокол отзвонил к повечерию, и монастырский двор опустел. Ты стоишь у ворот скриптория,
                где ещё теплится одинокая свеча. Дверь не заперта, хотя брат-ключник клялся, что запирал её
                собственноручно.
              </p>
              <p>
                Брат Амвросий поднимает глаза от раскрытого кодекса и долго смотрит на тебя, словно
                припоминая лицо. <span className="speech">«Ты пришёл раньше, чем я ждал, — говорит он
                наконец. — Закрой дверь. Эти страницы не любят сквозняков»</span>.
              </p>
              <p>
                На пергаменте перед ним нет ни строчки текста, только поля, плотно исписанные мелкими
                пометками на языке, которого ты <em>не знаешь, но почему-то понимаешь</em>.
              </p>
            </div>
            <form className="turn" onSubmit={(e) => e.preventDefault()}>
              <textarea rows={2} placeholder="Что ты делаешь?" />
              <button type="submit">Действовать</button>
            </form>
          </Panel>
          <aside>
            <h3>Спутники</h3>
            <ul className="companions">
              {COMPANIONS.map((c) => (
                <li key={c.name} className="companion">
                  <span className="sigil" aria-hidden="true">{c.name[0]}</span>
                  <div>
                    <strong>{c.name}</strong>
                    <small>{c.role}</small>
                    <em>{c.note}</em>
                  </div>
                </li>
              ))}
            </ul>
          </aside>
        </div>
      </main>
    </div>
  );
}

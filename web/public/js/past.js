// The past: a column of money for every event, a line that goes back to any moment, and the log itself
import { ask } from "./api.js";
import { EMPTY, add, same, total } from "./count.js";
import { line, money, plural } from "./words.js";

const WIDEST = 34, EDGE = 8; // of one column, and beside the columns, in pixels
const clock = new Intl.DateTimeFormat("en-GB", { hour: "2-digit", minute: "2-digit", second: "2-digit", fractionalSecondDigits: 3 });
const made = (tag, className, text) => Object.assign(document.createElement(tag), { className, textContent: text });

export class Past {
  events = [];
  states = [EMPTY]; // counted in this browser: before everything, after the first event, after the second...
  at = 0; //           how many events are counted at the chosen moment
  live = true; //      the line stands at the end and moves on with every new event
  answers = new Map(); // moment -> what the Portfolio service says about it. The past never changes, so one question is enough

  constructor(root, names) {
    this.root = root;
    this.names = names;
    this.$ = (name) => root.querySelector(`[data-${name}]`);
    this.$("moment").oninput = (e) => this.go(Number(e.target.value));
    this.$("back").onclick = () => this.go(this.events.length);
    this.$("log").onclick = (e) => { const row = e.target.closest("li"); if (row) this.go([...row.parentNode.children].indexOf(row) + 1); };
    new ResizeObserver(() => this.columns()).observe(this.$("chart"));
  }

  /** Shows one event more, or starts again with a new list. */
  show(events) {
    if (events.length < this.events.length || events[0] !== this.events[0]) {
      Object.assign(this, { events: [], states: [EMPTY], at: 0, live: true });
      this.answers.clear();
      this.$("log").replaceChildren();
    }
    for (const event of events.slice(this.events.length)) {
      this.events.push(event);
      this.states.push(add(this.states.at(-1), event));
      const row = document.createElement("li");
      row.append(made("time", "", clock.format(new Date(event.happened_at))), made("span", `who ${event.source}`, event.source === "wallet" ? "Wallet" : "Orders"), made("span", "what", line(event, this.names)));
      this.$("log").append(row);
    }
    if (this.live) this.at = this.events.length;
    this.render();
  }

  go(moment) {
    this.at = moment;
    this.live = moment === this.events.length;
    this.render();
  }

  render() {
    const { at, events } = this, state = this.states[at], event = events[at - 1];
    this.root.classList.toggle("empty", !events.length);
    this.$("back").hidden = this.live;
    this.$("which").textContent = at ? `After event ${at} of ${events.length}, ${clock.format(new Date(event.happened_at))}` : "Before the first event";
    this.$("event").textContent = event ? line(event, this.names) : "Nothing has happened yet";
    this.$("free").textContent = money(state.free);
    this.$("held").textContent = money(state.held);
    this.$("spent").textContent = money(state.spent);
    const owned = Object.entries(state.shares).map(([company, n]) => `${n.toLocaleString("en-US")} ${this.names[company] ?? company}`);
    this.$("shares").textContent = owned.join(", ") || "None";
    const slider = this.$("moment");
    slider.max = events.length;
    slider.value = at;
    slider.setAttribute("aria-valuetext", `${this.$("which").textContent}. ${this.$("event").textContent}`);
    this.columns();
    this.follow();
    this.compare();
    this.check();
  }

  /** The chosen event stays in sight, and the page itself does not move. */
  follow() {
    const log = this.$("log"), rows = log.children;
    log.querySelector(".chosen")?.classList.remove("chosen");
    for (let i = 0; i < rows.length; i++) rows[i].classList.toggle("later", i >= this.at);
    const row = rows[this.at - 1];
    if (!row) return void (log.scrollTop = 0);
    row.classList.add("chosen");
    const top = row.offsetTop - log.offsetTop;
    if (top < log.scrollTop) log.scrollTop = top;
    else if (top + row.offsetHeight > log.scrollTop + log.clientHeight) log.scrollTop = top + row.offsetHeight - log.clientHeight;
  }

  columns() {
    const chart = this.$("chart"), width = chart.clientWidth, height = chart.clientHeight, n = this.events.length;
    const slot = Math.min(WIDEST, (width - 2 * EDGE) / Math.max(n, 1)), gap = slot > 9 ? 3 : slot > 4 ? 1 : 0;
    const most = Math.max(...this.states.map(total), 1), high = height - 14;
    const paths = { spent: "", held: "", free: "" };
    this.states.slice(1).forEach((state, i) => {
      let y = height;
      for (const part of ["spent", "held", "free"]) {
        const h = (state[part] / most) * high;
        if (h) paths[part] += `M${EDGE + i * slot + gap / 2} ${y}v${-h}h${slot - gap}v${h}z`;
        y -= h;
      }
    });
    const x = EDGE + this.at * slot, svg = this.$("columns");
    svg.setAttribute("viewBox", `0 0 ${width} ${height}`);
    for (const [part, d] of Object.entries(paths)) svg.querySelector(`.${part}`).setAttribute("d", d);
    const later = svg.querySelector(".later");
    later.setAttribute("x", x);
    later.setAttribute("width", Math.max(0, width - x));
    later.setAttribute("height", height);
    svg.querySelector(".moment").setAttribute("d", `M${x} 0V${height}`);
    this.$("moment").style.width = `${n * slot + 12}px`; // the handle is 12 pixels wide
  }

  /** Asks the Portfolio service about the chosen moment. One question at a time: the next one goes out after the answer. */
  async check() {
    if (this.asking) return;
    this.asking = true;
    while (this.events.length && !this.answers.has(this.at) && !this.off) {
      const { at, events } = this, answer = await ask("portfolio", `?at=${events[at - 1]?.position ?? 0}`);
      if (events !== this.events) continue; // another account
      if (answer.status !== 200) break;
      this.answers.set(at, answer.body);
    }
    this.asking = false;
    this.compare();
  }

  compare() {
    const { at, events } = this, answer = this.answers.get(at), note = this.$("same");
    const agree = answer && same(answer, this.states[at]);
    note.classList.toggle("wrong", Boolean(answer) && !agree);
    if (this.off) note.textContent = "The portfolio is off, so nobody can be asked about the past.";
    else if (!events.length || !answer) note.textContent = "";
    else if (agree) note.textContent = at ? `The Portfolio service counted this from ${at === 1 ? "the first event" : `the first ${plural(at, "event")}`}. Your browser counted it too and got the same.` : "The Portfolio service says the same: an empty account.";
    else note.textContent = "The Portfolio service and your browser do not agree. This should never happen.";
  }
}

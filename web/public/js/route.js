// The picture: the way of one purchase between the services, and the crosses where a visitor can break it
import { BREAKS, STEPS, isOver, way } from "./words.js";

const LANES = [["orders", "Orders", "Go"], ["wallet", "Wallet", "Django"], ["portfolio", "Portfolio", "FastAPI"]];
const calm = matchMedia("(prefers-reduced-motion: reduce)");
const sleep = (ms) => new Promise((done) => setTimeout(done, ms));

function draw(tag, attributes = {}, ...children) {
  const node = document.createElementNS("http://www.w3.org/2000/svg", tag);
  for (const [name, value] of Object.entries(attributes)) node.setAttribute(name, value);
  node.append(...children);
  return node;
}

export class Route {
  /** What the picture shows. The page changes these and calls show(). */
  done = []; //    steps of the purchase that are drawn as done
  notes = {}; //   step -> the small line under its name
  heard = []; //   steps that the portfolio knows about
  off = {}; //     service -> its fault
  plan = null; //  the break that is chosen for the next purchase

  constructor(box, choose) {
    this.box = box;
    this.svg = draw("svg", { role: "img" });
    this.dot = Object.assign(document.createElement("i"), { className: "dot", hidden: true });
    this.crosses = BREAKS.map((one) => {
      const cross = Object.assign(document.createElement("button"), { type: "button", className: "cross" });
      cross.onclick = () => choose(one.id);
      return cross;
    });
    box.append(this.svg, this.dot, ...this.crosses);
    new ResizeObserver(() => this.show()).observe(box);
  }

  /** On a wide screen the services lie under each other and the steps go to the right. On a phone the picture is turned. */
  measure() {
    const width = this.box.clientWidth;
    this.wide = width >= 620;
    if (this.wide) {
      const first = 182, gap = (width - first - 66) / 4, row = { orders: 66, wallet: 126, portfolio: 231 };
      this.size = [width, 260];
      this.lanes = { orders: [0, 0, width, 90], wallet: [0, 102, width, 90], portfolio: [0, 204, width, 56] };
      this.spot = (i, lane) => [first + i * gap, row[lane]];
    } else {
      const column = { orders: 30, wallet: 96, portfolio: 162 }, height = 380;
      this.size = [width, height];
      this.lanes = { orders: [0, 0, 60, height], wallet: [66, 0, 60, height], portfolio: [132, 0, 60, height] };
      this.spot = (i, lane) => [column[lane], 106 + i * 60];
    }
  }

  /** The place of step number i. Orders and the wallet always take turns. */
  at(i) { return this.spot(i, i % 2 ? "wallet" : "orders"); }
  middle(i) { const [a, b] = [this.at(i), this.at(i + 1)]; return [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2]; }
  /** The cross of the portfolio stands in its own lane, before the first step. */
  place({ link }) { const [x, y] = this.spot(0, "portfolio"); return link !== null ? this.middle(link) : this.wide ? [x - 42, y] : [x, y - 41]; }

  show() {
    this.measure();
    const { done, off, wide } = this, steps = way(done), [width, height] = this.size;
    // The wallet has taken the money, but nobody knows about it yet
    const secret = off.wallet?.step === "charge" && off.wallet.moment === "after" && done.at(-1) === "SharesIssued";
    const chosen = BREAKS.find((one) => one.id === this.plan);

    const lanes = LANES.map(([service, name, made]) => {
      const [x, y, w, h] = this.lanes[service], isOff = service in off, planned = chosen?.service === service;
      const state = isOff ? "off" : planned ? (wide ? "will go off" : "goes off") : made;
      const [tx, ty] = wide ? [20, y + h / 2 - 3] : [x + w / 2, 22];
      return draw("g", { class: `lane${isOff ? " off" : planned ? " planned" : ""}`, "text-anchor": wide ? "start" : "middle" },
        draw("rect", { x, y, width: w, height: h, rx: 12 }),
        draw("text", { class: "name", x: tx, y: ty }, name),
        draw("text", { class: "made", x: tx, y: ty + (wide ? 19 : 16) }, state));
    });

    const links = steps.slice(1).map((_, i) => {
      const [[x1, y1], [x2, y2]] = [this.at(i), this.at(i + 1)];
      return draw("line", { class: i + 1 < done.length ? "link done" : "link", x1, y1, x2, y2 });
    });

    const stations = steps.flatMap((kind, i) => {
      const [x, y] = this.at(i), [lane, name] = STEPS[kind], [px, py] = this.spot(i, "portfolio");
      const isDone = i < done.length, last = i === steps.length - 1, heard = this.heard.includes(kind);
      const state = isDone ? "done" : secret && kind === "MoneyCharged" ? "secret" : "next";
      const [lx, ly] = !wide ? [204, y + (this.notes[kind] ? -2 : 5)] : [x, lane === "orders" ? (this.notes[kind] ? 26 : 38) : y + 30];
      const drop = wide ? { x1: x, y1: lane === "orders" ? y + 12 : y + 56, x2: px, y2: py - 8 } : { x1: x + 12, y1: y, x2: px - 8, y2: py };
      return [
        draw("line", { class: heard ? "drop done" : "drop", ...drop }),
        draw("circle", { class: heard ? "heard done" : "heard", cx: px, cy: py, r: 4.5 }),
        draw("circle", { class: `station ${state}`, cx: x, cy: y, r: last ? 11 : 8 }),
        ...(last && isDone ? [draw("path", { class: "sign", d: kind === "OrderFilled" ? `M${x - 4.5} ${y + 0.5}l3 3 6-6.5` : `M${x - 4} ${y - 4}l8 8m0-8l-8 8` })] : []),
        draw("text", { class: `label ${state}`, x: lx, y: ly, "text-anchor": wide ? "middle" : "start" }, name),
        ...(this.notes[kind] ? [draw("text", { class: "note", x: lx, y: ly + 17, "text-anchor": wide ? "middle" : "start" }, this.notes[kind])] : []),
      ];
    });

    this.svg.setAttribute("viewBox", `0 0 ${width} ${height}`);
    this.svg.classList.toggle("narrow", !wide);
    this.svg.setAttribute("aria-label", `The way of a purchase. ${steps.map((kind, i) => `${STEPS[kind][1]}: ${i < done.length ? "done" : "not yet"}`).join(", ")}.`);
    this.box.style.height = `${height}px`;
    this.svg.replaceChildren(...lanes, ...links, ...stations);

    // While a service is off, only the cross that broke it stays
    const broken = Object.keys(off).length > 0;
    BREAKS.forEach((one, i) => {
      const cross = this.crosses[i], fault = off[one.service], hit = fault?.step === one.step && fault.moment === one.moment;
      cross.hidden = broken && !hit;
      if (cross.hidden) return;
      const [x, y] = this.place(one);
      cross.style.left = `${x}px`;
      cross.style.top = `${y}px`;
      cross.classList.toggle("hit", Boolean(hit));
      cross.disabled = Boolean(hit);
      cross.setAttribute("aria-pressed", one.id === this.plan);
      cross.setAttribute("aria-label", `Break the next purchase here. ${one.plan || "The portfolio goes off."}`);
      cross.title = one.plan || "The portfolio goes off.";
    });
  }

  async move(points, ms) {
    if (calm.matches || document.hidden) return;
    const frames = points.map(([x, y]) => ({ transform: `translate(${x}px, ${y}px)` }));
    this.dot.hidden = false;
    await Promise.race([this.dot.animate(frames, { duration: ms, easing: "ease-in-out" }).finished, sleep(ms + 200)]);
    this.dot.hidden = true;
  }

  /** The message goes to step number i. */
  async travel(i) { if (i > 0) await this.move([this.at(i - 1), this.at(i)], 460); }

  /** The queue comes to a service that is off, and goes back. */
  async knock(service) {
    if (this.dot.hidden === false || isOver(this.done) && service !== "portfolio" || !this.done.length) return;
    const last = this.done.length - 1, from = this.at(last), [x, y] = this.spot(last, "portfolio");
    const wall = service !== "portfolio" ? this.middle(last) : this.wide ? [x, y - 34] : [x - 36, y];
    await this.move([from, wall, from], 560);
  }
}

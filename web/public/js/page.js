// The page: asks the services how things are, plays the news step by step and passes on what the visitor does
import { ask, companies, renew } from "./api.js";
import { EMPTY, add, total } from "./count.js";
import { Past } from "./past.js";
import { Route } from "./route.js";
import { BREAKS, SERVICES, after, broken, findBreak, inVain, isOver, money, plural, time } from "./words.js";

const $ = (name) => document.querySelector(`[data-${name}]`);
const sleep = (ms) => new Promise((done) => setTimeout(done, ms));

const goods = {}; //   company id -> { name, price, supply }
const names = {}; //   company id -> name
let wallet, orders; // the last answers of these services
let events; //         the history, as the Portfolio service tells it
let shown; //          how many of these events are on the screen already
let now; //            money and shares, counted from the shown events
let off; //            service -> its fault, for the services that are broken
let silent; //         services that do not answer at all
let order; //          the purchase in the picture
let behind; //         the portfolio is off or still reads what it has missed: until then the wallet tells about the money
let repaired; //       { service, id, knocks }: a service was broken and repaired during this purchase
let tried = false; //  the visitor has broken something already
let refusal = ""; //   why the last click did nothing

const picture = new Route($("picture"), choose);
const past = new Past($("past"), names);

function reset() {
  [wallet, orders, events, shown, now, off, silent, order, behind, repaired, refusal] = [null, null, [], null, EMPTY, {}, [], null, false, null, ""];
  Object.assign(picture, { done: [], notes: {}, heard: [], off, plan: null });
  past.show([]);
}

// ---------------------------------------------------------------- asking

let clicks = 0; // an answer that was asked for before a click may be out of date

async function look() {
  const before = clicks;
  const [w, o, p] = await Promise.all([ask("wallet"), ask("orders"), ask("portfolio", "/events")]);
  if (before !== clicks) return look();
  const answers = { wallet: w, orders: o, portfolio: p }, were = off;
  off = {};
  silent = [];
  picture.plan = null;
  for (const [service, { status, body }] of Object.entries(answers)) {
    const fault = body?.fault;
    if (fault?.broken) off[service] = fault;
    else if (status !== 200) silent.push(service);
    else if (fault) picture.plan = findBreak(service, fault)?.id ?? null;
  }
  for (const service in were) if (!off[service] && !silent.includes(service) && !repaired) repaired = { service, id: findBreak(service, were[service])?.id };
  picture.off = off;
  past.off = "portfolio" in off;
  if (w.status === 200) wallet = w.body;
  if (o.status === 200) orders = o.body;
  if (p.status === 200) events = p.body;
  behind ||= Boolean(off.portfolio);
}

const find = (id) => orders?.orders.find((one) => one.order === id);
/** The page has shown every event that the wallet and Orders have written down. */
const upToDate = () => wallet && orders && shown === wallet.version + orders.version;

/** Something is going on, or a service has not told everything yet: the page has to ask again soon. */
const news = () => silent.length || Object.keys(off).length || !upToDate() || orders.orders.some((one) => !["filled", "rejected"].includes(one.step));

let wake = () => {};
async function live() {
  for (;;) {
    await look();
    if (shown === null) begin();
    render();
    await play();
    if (!off.portfolio && upToDate()) behind = false;
    render();
    const [service] = Object.keys(off);
    if (service) picture.knock(service);
    const pause = !news() || document.hidden ? [] : [sleep(service || silent.length ? 500 : 120)];
    await Promise.race([...pause, new Promise((done) => { wake = done; })]);
  }
}
document.addEventListener("visibilitychange", () => wake());

// ---------------------------------------------------------------- playing the news

/** The first look: everything that has happened before is shown at once. */
function begin() {
  shown = events.length;
  now = events.reduce(add, EMPTY);
  past.show(events);
  order = orders?.orders.at(-1)?.order ?? events.findLast((event) => event.data.order)?.data.order ?? null;
  picture.done = off.portfolio ? told() : events.filter((event) => event.data.order === order).map((event) => event.kind);
}

/** The steps of the purchase in the picture as Orders knows them: for the time when the portfolio is off. */
function told() {
  const one = find(order);
  if (!one) return [];
  const start = ["OrderPlaced", "MoneyHeld"];
  switch (one.step) {
    case "issued": return [...start, "SharesIssued"];
    case "refused": return [...start, "SharesRefused"];
    case "filled": return [...start, "SharesIssued", "MoneyCharged", "OrderFilled"];
    case "rejected": return one.reason === "not enough money" ? ["OrderPlaced", "HoldRefused", "OrderRejected"] : [...start, "SharesRefused", "MoneyReleased", "OrderRejected"];
  }
  return ["OrderPlaced"];
}

async function reach(kind) {
  const { done } = picture; // a new purchase starts with a new list
  if (done.includes(kind)) return sleep(120); // it was shown while the portfolio was off
  await picture.travel(done.length);
  done.push(kind);
}

/** Shows the news one by one. The real purchase is over long before that. */
async function play() {
  if (off.portfolio) for (const kind of told()) if (!picture.done.includes(kind)) { await reach(kind); render(); }
  while (shown < events.length) {
    const event = events[shown];
    if (event.data.order && event.data.order === order) await reach(event.kind);
    if (shown >= events.length) return; // the visitor has started again with an empty account
    now = add(now, event);
    shown += 1;
    past.show(events.slice(0, shown));
    render();
  }
}

// ---------------------------------------------------------------- showing

const chosen = () => goods[$("form").elements.company?.value];
const count = () => Math.min(1000, Math.max(1, Math.trunc(Number($("shares").value)) || 1));

function render() {
  const have = behind && wallet ? { ...now, ...wallet } : now, put = total(have);
  $("free").textContent = money(have.free);
  $("put").textContent = money(put);
  for (const part of ["free", "held", "spent"]) {
    $(`part-${part}`).textContent = money(have[part]);
    $(`bar-${part}`).style.flexGrow = put ? have[part] / put : 0;
  }
  $("deposit").classList.toggle("main", !put);
  $("buy").classList.toggle("main", Boolean(put));
  for (const row of document.querySelectorAll("[data-company]")) {
    const id = row.dataset.company, left = orders?.left[id] ?? goods[id].supply;
    const mine = behind ? goods[id].supply - left : now.shares[id] ?? 0;
    row.querySelector(".left").textContent = `${left.toLocaleString("en-US")} left`;
    row.querySelector(".mine").textContent = mine.toLocaleString("en-US");
  }
  const one = find(order) ?? events.find((event) => event.kind === "OrderPlaced" && event.data.order === order)?.data;
  if (one) {
    const shares = plural(one.shares, "share"), sum = money(one.amount);
    picture.notes = { OrderPlaced: shares, MoneyHeld: sum, SharesIssued: shares, MoneyCharged: sum, MoneyReleased: sum };
  } else picture.notes = {};
  picture.heard = events.slice(0, shown ?? 0).filter((event) => event.data.order === order).map((event) => event.kind);
  picture.show();

  const [service, fault] = Object.entries(off)[0] ?? [];
  $("said").textContent = say(service, fault, one);
  $("in-vain").textContent = service ? inVain(fault) : "";
  $("hint").textContent = service ? "The cross shows where it broke." : "Choose a cross to break the next purchase there.";
  $("repair").hidden = !service;
  if (service) $("repair").textContent = `Repair ${SERVICES[service]}`;
  $("buy-here").hidden = !picture.plan || Boolean(service);
  $("checked").textContent = checked();
}

function say(service, fault, one) {
  if (refusal) return refusal;
  if (silent.length) return "Some services do not answer. The page keeps asking.";
  if (service) return broken(service, fault, one && !isOver(picture.done) ? one.amount : 0);
  const { done, plan } = picture;
  if (done.length && !isOver(done)) return repaired ? "Repaired. The queue will come again within a second." : `${plural(one.shares, "share")} of ${names[one.company]} for ${money(one.amount)}: on the way.`;
  if (repaired && done.length) return after(repaired);
  if (plan) return `The next purchase breaks at the cross. ${BREAKS.find((b) => b.id === plan).plan} Now buy something.`;
  if (done.length) {
    const mine = events.filter((event) => event.data.order === order), took = new Date(mine.at(-1)?.happened_at) - new Date(mine[0]?.happened_at);
    const lasted = took > 1500 ? ` All this took ${time(took)} with the waiting.` : took >= 0 ? ` All this took ${time(took)}, the picture is slower.` : "";
    if (done.at(-1) === "OrderFilled") return `Done.${lasted}${tried || took > 1500 ? "" : " Now choose a cross and buy again."}`;
    const reason = find(order)?.reason ?? mine.at(-1)?.data.reason;
    return `Rejected: ${reason}. No money was taken.${lasted}${reason === "not enough money" ? " Add play money and buy again." : ""}`;
  }
  return total(now) ? "Buy something and see its way. Or choose a cross first, and the purchase will break there." : "Add play money first. Then every purchase takes this way.";
}

/** The wallet is asked about the same money that the page has counted from the events of the portfolio. */
function checked() {
  if (off.wallet) return "The wallet is off, so nobody can ask it now.";
  if (!shown || off.orders || off.portfolio || !upToDate()) return "";
  const agree = ["free", "held", "spent"].every((part) => wallet[part] === now[part]);
  return agree ? "The wallet and the portfolio agree to the cent." : "The wallet and the portfolio do not agree. This should never happen.";
}

// ---------------------------------------------------------------- the visitor

function price() { for (const button of [$("buy"), $("buy-here")]) button.textContent = `Buy for ${money(chosen().price * count())}`; }

async function act(what) {
  clicks += 1;
  refusal = "";
  const answer = await what();
  clicks += 1;
  if (answer?.status === 503) refusal = "This service is off, so nobody can take that. Repair it first.";
  else if (answer && ![200, 201].includes(answer.status)) refusal = answer.body?.error ?? "The service does not answer. Try again.";
  render();
  wake();
  return answer;
}

$("deposit").onclick = () => act(() => ask("wallet", "/deposits", "POST", { deposit: crypto.randomUUID(), amount: 1000_00 }));

$("form").onsubmit = (e) => {
  e.preventDefault();
  const id = crypto.randomUUID(), body = { order: id, company: $("form").elements.company.value, shares: count() };
  act(async () => {
    const answer = await ask("orders", "/orders", "POST", body);
    if (answer.status === 201) {
      [order, repaired, orders] = [id, null, answer.body];
      picture.done = [];
      tried ||= Boolean(picture.plan);
      if ($("picture").getBoundingClientRect().bottom > innerHeight) $("picture").scrollIntoView({ block: "center" });
    }
    return answer;
  });
};

/** A click on a cross. The second click takes it back. */
function choose(id) {
  const next = BREAKS.find((one) => one.id === id), old = BREAKS.find((one) => one.id === picture.plan);
  act(async () => {
    picture.plan = id === picture.plan ? null : id;
    if (isOver(picture.done)) [picture.done, order, repaired] = [[], null, null]; // the picture is about the next purchase now
    render();
    if (old) await ask(old.service, "/fault", "DELETE");
    return old === next ? null : ask(next.service, "/fault", "PUT", { step: next.step, moment: next.moment });
  });
}

$("repair").onclick = () => {
  const [service, fault] = Object.entries(off)[0];
  act(async () => {
    const answer = await ask(service, "/fault", "DELETE");
    if (answer.status === 200) {
      repaired = { service, id: findBreak(service, fault)?.id, knocks: answer.body.knocks };
      off = picture.off = {};
      past.off = false;
    }
    return answer;
  });
};

$("again").onclick = () => { clicks += 1; renew(); reset(); render(); wake(); };
$("shares").oninput = price;
$("shares").onchange = () => { $("shares").value = count(); price(); };
$("less").onclick = () => { $("shares").value = Math.max(1, count() - 1); price(); };
$("more").onclick = () => { $("shares").value = Math.min(1000, count() + 1); price(); };
$("companies").onchange = price;

async function start() {
  let list = await companies();
  while (list.status !== 200) {
    $("said").textContent = "The services do not answer. The page keeps asking.";
    await sleep(1000);
    list = await companies();
  }
  list.body.forEach((one, i) => {
    goods[one.id] = one;
    names[one.id] = one.name;
    const row = $("company-row").content.firstElementChild.cloneNode(true);
    row.dataset.company = one.id;
    row.querySelector("input").value = one.id;
    row.querySelector("input").checked = i === 0;
    row.querySelector(".name").textContent = one.name;
    row.querySelector(".price").textContent = money(one.price);
    $("companies").append(row);
  });
  price();
  live();
}

reset();
start();

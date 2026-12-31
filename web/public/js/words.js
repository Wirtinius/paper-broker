// Everything the page says about money, events and broken services

const dollars = new Intl.NumberFormat("en-US", { style: "currency", currency: "USD" });
export const money = (cents) => dollars.format(cents / 100);
export const plural = (n, word) => `${n.toLocaleString("en-US")} ${word}${n === 1 ? "" : "s"}`;
export const time = (ms) => (ms < 1000 ? `${Math.max(1, Math.round(ms))} ms` : `${(ms / 1000).toFixed(1)} s`);

/** The steps of a purchase: who does it and what the picture calls it. */
export const STEPS = {
  OrderPlaced: ["orders", "Order placed"],
  MoneyHeld: ["wallet", "Money held"],
  HoldRefused: ["wallet", "Not enough money"],
  SharesIssued: ["orders", "Shares issued"],
  SharesRefused: ["orders", "Too few shares"],
  MoneyCharged: ["wallet", "Money taken"],
  MoneyReleased: ["wallet", "Money given back"],
  OrderFilled: ["orders", "Done"],
  OrderRejected: ["orders", "Rejected"],
};

/** What comes after a step. The picture draws the rest of the way by this list. */
const NEXT = {
  OrderPlaced: "MoneyHeld",
  MoneyHeld: "SharesIssued",
  SharesIssued: "MoneyCharged",
  MoneyCharged: "OrderFilled",
  HoldRefused: "OrderRejected",
  SharesRefused: "MoneyReleased",
  MoneyReleased: "OrderRejected",
};

/** The whole way of a purchase: the steps that are done and the steps that are still to come. */
export function way(done) {
  const steps = done.length ? [...done] : ["OrderPlaced"];
  while (NEXT[steps.at(-1)]) steps.push(NEXT[steps.at(-1)]);
  return steps;
}

export const isOver = (done) => done.length > 0 && !NEXT[done.at(-1)];

/** Where a visitor can break the next purchase. `link` is the line of the picture with the cross: 0 is the first one. */
export const BREAKS = [
  { id: "hold", link: 0, service: "wallet", step: "hold", moment: "before", plan: "The wallet goes off before it holds the money." },
  { id: "issue", link: 1, service: "orders", step: "issue", moment: "before", plan: "Orders goes off before it issues the shares." },
  { id: "charge", link: 2, service: "wallet", step: "charge", moment: "before", plan: "The wallet goes off before it takes the money." },
  { id: "told", link: 3, service: "wallet", step: "charge", moment: "after", plan: "The wallet takes the money and goes off before it can tell anybody. This is the worst moment." },
  { id: "read", link: null, service: "portfolio", step: "now", moment: "before", plan: "" },
];
export const findBreak = (service, fault) =>
  BREAKS.find((b) => b.service === service && b.step === fault.step && b.moment === fault.moment);

export const SERVICES = { wallet: "the wallet", orders: "Orders", portfolio: "the portfolio" };

/** What is true while a service is off. `amount` is the price of the stuck purchase in cents. */
export function broken(service, fault, amount) {
  const sum = amount ? money(amount) : "the money";
  const at = findBreak(service, fault)?.id;
  if (at === "hold") return `The wallet is off. The order is written down, and no money has moved.`;
  if (at === "issue") return `Orders is off. The wallet holds ${sum} for this purchase, and nobody can spend it twice.`;
  if (at === "charge") return `The wallet is off. The shares are issued, and ${sum} is still held, not taken.`;
  if (at === "told") return `The wallet has taken ${sum} and went off before it could tell anybody. So the queue asks for the same money again.`;
  if (service === "portfolio") return `The portfolio is off. You can still buy: a purchase does not need it, and the news waits in the queue.`;
  return `${service === "orders" ? "Orders" : "The wallet"} is off.`;
}

const times = (n) => (n === 1 ? "once" : `${n} times`);
export const inVain = ({ knocks }) => (knocks ? `The queue came ${times(knocks)} in vain so far.` : "");

/** What there is to say when a purchase is over although a service was broken on the way. */
export function after({ service, id, knocks }) {
  if (knocks === undefined) return "Done. The service had repaired itself after three minutes.";
  if (id === "told") return `Done. The queue came back ${times(knocks)} for the same money, and the wallet took it once.`;
  if (service === "portfolio") return `Repaired. The queue came ${times(knocks)} in vain, and now the portfolio has read everything it missed.`;
  return `Done. The queue came back ${times(knocks)} until ${service === "orders" ? "Orders" : "the wallet"} was there again. Nothing was lost.`;
}

const shares = (data, names) => `${plural(data.shares, "share")} of ${names[data.company] ?? data.company}`;

/** One line of the log. */
export function line({ kind, data }, names) {
  switch (kind) {
    case "MoneyDeposited": return `Added ${money(data.amount)}`;
    case "OrderPlaced": return `Order placed: ${shares(data, names)} for ${money(data.amount)}`;
    case "MoneyHeld": return `Held ${money(data.amount)}`;
    case "HoldRefused": return `Refused to hold ${money(data.amount)}: ${data.reason}`;
    case "SharesIssued": return `Issued ${shares(data, names)}`;
    case "SharesRefused": return `Refused to issue the shares: ${data.reason}`;
    case "MoneyCharged": return `Took ${money(data.amount)}`;
    case "MoneyReleased": return `Gave back ${money(data.amount)}`;
    case "OrderFilled": return "Order done";
    case "OrderRejected": return `Order rejected: ${data.reason}`;
  }
  return kind;
}

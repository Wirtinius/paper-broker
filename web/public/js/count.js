// The same count that the Portfolio service makes, done once more in the browser from the same list of events

export const EMPTY = { free: 0, held: 0, spent: 0, shares: {} };

export function add(now, { kind, data }) {
  const { free, held, spent, shares } = now;
  switch (kind) {
    case "MoneyDeposited": return { ...now, free: free + data.amount };
    case "MoneyHeld": return { ...now, free: free - data.amount, held: held + data.amount };
    case "MoneyCharged": return { ...now, held: held - data.amount, spent: spent + data.amount };
    case "MoneyReleased": return { ...now, free: free + data.amount, held: held - data.amount };
    case "SharesIssued": return { ...now, shares: { ...shares, [data.company]: (shares[data.company] ?? 0) + data.shares } };
  }
  return now;
}

export const total = ({ free, held, spent }) => free + held + spent;
export const same = (a, b) =>
  a.free === b.free && a.held === b.held && a.spent === b.spent &&
  Object.keys({ ...a.shares, ...b.shares }).every((company) => (a.shares[company] ?? 0) === (b.shares[company] ?? 0));

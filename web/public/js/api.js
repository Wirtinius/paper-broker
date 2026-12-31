// Requests to the three services. An account is a random number that this browser has made: there is no sign-in

const KEY = "broker-account";
const stored = () => { try { return localStorage.getItem(KEY); } catch { return null; } };

function make() {
  const id = crypto.randomUUID();
  try { localStorage.setItem(KEY, id); } catch { /* without storage the account lives until the page is closed */ }
  return id;
}

export let account = stored() ?? make();
export const renew = () => { account = make(); };

async function request(address, method, body) {
  try {
    const answer = await fetch(address, { method, headers: body && { "Content-Type": "application/json" }, body: body && JSON.stringify(body) });
    return { status: answer.status, body: await answer.json() };
  } catch {
    return { status: 0, body: null }; // no connection, or something that is not JSON
  }
}

export const ask = (service, path = "", method = "GET", body) => request(`/api/${service}/accounts/${account}${path}`, method, body);
export const companies = () => request("/api/orders/companies", "GET");

let account;
export function bindAccount(id) {
  account = id;
}
export function destination() {
  const q = new URLSearchParams(location.search),
    safe = new URLSearchParams();
  for (const key of ["study", "sid", "subject", "revision"])
    if (/^\d{1,12}$/.test(q.get(key))) safe.set(key, q.get(key));
  if (
    /^(overview|upload|worklist|subjects|activity|settings|help)$/.test(
      q.get("page"),
    )
  )
    safe.set("page", q.get("page"));
  if (
    /^(draft|processing|reviewed|finalized|failed|all)$/.test(q.get("status"))
  )
    safe.set("status", q.get("status"));
  if (/^[a-f0-9]{32}$/i.test(q.get("job") || "")) safe.set("job", q.get("job"));
  if (q.get("exports") === "1") safe.set("exports", "1");
  return safe;
}
export const tabId = Math.random().toString(36);
export function announce() {
  if (typeof BroadcastChannel !== "undefined") {
    const channel = new BroadcastChannel("upstream-session");
    channel.postMessage(tabId);
    channel.close();
  }
}
export async function signOut(expired = false) {
  if (!expired) {
    const r = await fetch("/auth/logout", {
      method: "POST",
      body: "",
      headers: {
        "X-Upstream": "portal",
        "X-Workspace-Account": String(account),
      },
    });
    if (!r.ok && r.status !== 401)
      throw Error("Sign out failed. Check your connection and retry.");
    announce();
  }
  sessionStorage.removeItem("doctor");
  sessionStorage.removeItem("token");
  const q = destination();
  q.set("expired", "1");
  location.replace(expired ? "/portal/sign-in/?" + q : "/portal/");
}
export async function api(
  path,
  data,
  method,
  raw = false,
  signal,
  background = false,
) {
  const form = data instanceof FormData;
  const r = await fetch(path, {
    method: method || (data ? "POST" : "GET"),
    cache: "no-store",
    signal,
    headers: {
      ...(account && !path.startsWith("/auth/")
        ? { "X-Workspace-Account": String(account) }
        : {}),
      ...(method === "DELETE"
        ? { "X-Confirm-Delete": "DELETE " + path.split("/").pop() }
        : {}),
      "X-Upstream": "portal",
      ...(background ? { "X-Background": "1" } : {}),
      ...(!form && data ? { "Content-Type": "application/json" } : {}),
    },
    body: form ? data : JSON.stringify(data),
  });
  if (r.status === 401 && !path.startsWith("/auth/")) signOut(true);
  if (!r.ok) {
    const info = await r.json().catch(() => ({}));
    throw Object.assign(
      Error(
        typeof info.detail === "string"
          ? info.detail
          : "Request failed. Check the input or retry.",
      ),
      { status: r.status },
    );
  }
  return raw ? r : r.json();
}
export async function download(path, name) {
  const r = await api(path, undefined, "GET", true);
  const link = document.createElement("a");
  link.href = URL.createObjectURL(await r.blob());
  link.download = name;
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 30000);
}
export const date = (value) =>
  value
    ? new Date(value + "Z").toLocaleString("en-GB", {
        day: "numeric",
        month: "short",
        year: "numeric",
        hour: "2-digit",
        minute: "2-digit",
      })
    : "—";

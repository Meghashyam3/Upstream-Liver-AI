"use client";
import { useEffect, useState } from "react";
import { Activity, Eye, EyeOff, ArrowRight } from "lucide-react";
import { api, bindAccount, announce, destination, tabId } from "./api";
import "./dashboard.css";

export default function Access({ workspace: Workspace, publicHome }) {
  const [session, setSession] = useState(),
    [status, setStatus] = useState("checking"),
    [retry, recheck] = useState(0);
  useEffect(() => {
    let active = true;
    const channel =
      typeof BroadcastChannel === "undefined"
        ? null
        : new BroadcastChannel("upstream-session");
    const invalidate = () => {
      document.documentElement.style.visibility = "hidden";
      location.reload();
    };
    const restore = (e) => {
      if (e.persisted) invalidate();
    };
    const hide = () => {
      if (sessionStorage.getItem("doctor"))
        document.documentElement.style.visibility = "hidden";
    };
    if (channel)
      channel.onmessage = (e) => {
        if (e.data !== tabId) invalidate();
      };
    window.addEventListener("pageshow", restore);
    window.addEventListener("pagehide", hide);
    api("/auth/session", undefined, "GET", false, undefined, true)
      .then((r) => {
        if (!active) return;
        if (!Number.isInteger(r.id) || !r.doctor_name)
          throw Error("Invalid session");
        bindAccount(r.id);
        sessionStorage.setItem("doctor", "active");
        if (
          location.pathname !== "/portal/" ||
          new URLSearchParams(location.search).has("expired")
        ) {
          const q = destination();
          location.replace("/portal/?" + (q.size ? q : "page=worklist"));
          return;
        }
        setSession(r);
        setStatus("ready");
      })
      .catch((e) => {
        if (!active) return;
        // An offline static preview may share a hostname with the API on another port.
        if (e.status === 404 && !location.search && publicHome) {
          setStatus("static");
          return;
        }
        if (e.status === 401) {
          document.cookie = "upstream_active=; Max-Age=0; Path=/; SameSite=Lax";
          const stale = sessionStorage.getItem("doctor");
          sessionStorage.removeItem("doctor");
          sessionStorage.removeItem("token");
          setStatus(
            stale || new URLSearchParams(location.search).has("expired")
              ? "expired"
              : "guest",
          );
        } else setStatus(e.status === 403 ? "denied" : "offline");
      });
    return () => {
      active = false;
      channel?.close();
      window.removeEventListener("pageshow", restore);
      window.removeEventListener("pagehide", hide);
    };
  }, [retry]);
  if (status === "static") return publicHome;
  if (session) return <Workspace key={session.id} account={session} />;
  if (status === "guest" || status === "expired")
    return <Auth expired={status === "expired"} />;
  return (
    <main className="empty" role="status">
      {status === "checking" ? (
        "Checking your session…"
      ) : (
        <div>
          <h1>
            {status === "denied"
              ? "Access denied"
              : "Cannot reach the workspace"}
          </h1>
          <p>
            {status === "denied"
              ? "Ask your workspace owner to check your access."
              : "Check your connection and try again."}
          </p>
          <button
            onClick={() => {
              setStatus("checking");
              recheck((n) => n + 1);
            }}
          >
            Retry
          </button>
          <a href="/portal/trial/">Try demo</a>
        </div>
      )}
    </main>
  );
}
function Auth({ expired }) {
  const create = location.pathname.includes("/register/");
  const [allowed, allow] = useState(null),
    [visible, show] = useState(false),
    [busy, setBusy] = useState(false),
    [error, setError] = useState("");
  const q = destination(),
    suffix = q.size ? "?" + q : "";
  useEffect(() => {
    api("/workspace/config")
      .then((r) => allow(r.registration === true))
      .catch(() => allow("offline"));
  }, []);
  async function submit(e) {
    e.preventDefault();
    if (busy || (create && allowed !== true)) return;
    const { email, password, full_name } = Object.fromEntries(
      new FormData(e.currentTarget),
    );
    const bytes = new TextEncoder().encode(password).length;
    if (create && (!full_name.trim() || bytes < 12 || bytes > 72)) {
      setError(
        "Enter a name and a password of 12 to 72 bytes. Some characters use more than one byte.",
      );
      return;
    }
    setError("");
    setBusy(true);
    let registered = false;
    try {
      const fields = { email: email.trim(), password };
      if (create) {
        await api("/auth/register", { ...fields, full_name: full_name.trim() });
        registered = true;
      }
      await api("/auth/login", fields);
      sessionStorage.setItem("doctor", "active");
      announce();
      location.replace("/portal/" + (suffix || "?page=worklist"));
    } catch (e) {
      setError(
        registered
          ? "Account created. Please sign in to continue."
          : e.status
            ? e.message
            : "Cannot connect. Check your network and retry.",
      );
      setBusy(false);
    }
  }
  return (
    <main className="access">
      <section>
        <nav>
          <a href="/portal/">
            <Activity /> Upstream
          </a>
          <a href="/portal/trial/">
            Try demo <ArrowRight size={16} />
          </a>
        </nav>
        <div className="accessForm">
          <small>RESEARCH WORKSPACE</small>
          <h1>{create ? "Create account" : "Welcome back"}</h1>
          <p>
            {create
              ? "Set up your research workspace."
              : "Sign in to review your CT studies."}
          </p>
          {expired && (
            <p role="status">Session expired. Sign in again to continue.</p>
          )}
          {allowed === "offline" && (
            <p role="alert">
              Registration settings unavailable.{" "}
              <button onClick={() => location.reload()}>Retry</button>
            </p>
          )}
          {create && allowed !== true ? (
            <p role="status">
              {allowed === false
                ? "Registration is disabled. Contact your workspace owner."
                : allowed === null
                  ? "Checking registration…"
                  : ""}
            </p>
          ) : (
            <form onSubmit={submit}>
              {create && (
                <label>
                  Reviewer name
                  <input required name="full_name" autoComplete="name" />
                </label>
              )}
              <label>
                Email address
                <input
                  required
                  type="email"
                  name="email"
                  autoComplete="username"
                />
              </label>
              <label htmlFor="secret">Password</label>
              <div className="secret">
                <input
                  id="secret"
                  required
                  name="password"
                  autoComplete={create ? "new-password" : "current-password"}
                  type={visible ? "text" : "password"}
                />
                <button
                  type="button"
                  onClick={() => show(!visible)}
                  aria-label={visible ? "Hide password" : "Show password"}
                >
                  {visible ? <EyeOff /> : <Eye />}
                </button>
              </div>
              {create && (
                <p>Use 12–72 bytes. Most English letters use one byte each.</p>
              )}
              {error && <p role="alert">{error}</p>}
              <button className="proceed" disabled={busy}>
                {busy ? "Please wait…" : create ? "Register" : "Sign in"}
                <ArrowRight size={18} />
              </button>
            </form>
          )}
          {!create && (
            <details>
              <summary>Trouble signing in?</summary>
              <p>
                Check your email and password. If you have lost access, contact
                your workspace owner. Self-service password reset is
                unavailable.
              </p>
            </details>
          )}
          {create ? (
            <a href={"/portal/sign-in/" + suffix}>Back to sign in</a>
          ) : (
            allowed === true && (
              <a href={"/portal/register/" + suffix}>
                Create a research account
              </a>
            )
          )}
        </div>
        <a href="/portal/">Back to home</a>
      </section>
      <aside>
        <div>
          <img src="/portal/ct-illustration.webp" alt="" />
          <small>SYNTHETIC CT ILLUSTRATION</small>
          <h2>From slice to study.</h2>
          <p>
            Explore the liver in 2D and 3D, review possible lesions and keep
            track of your corrections.
          </p>
        </div>
      </aside>
    </main>
  );
}

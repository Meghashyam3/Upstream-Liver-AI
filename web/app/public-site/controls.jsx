"use client";
import { useState, useEffect, useRef } from "react";
import {
  Activity,
  ArrowRight,
  Menu,
  X,
  MoveHorizontal,
  Maximize,
  Minimize,
  Search,
  ScanLine,
  Check,
  Sun,
  Moon,
} from "lucide-react";

export const demo = "/portal/trial/";
export const login = "/portal/sign-in/";
export function Logo() {
  return (
    <a className="us-logo" href="/portal/" aria-label="Upstream home">
      <span>
        <Activity />
      </span>
      Upstream
    </a>
  );
}
export function Action({ href, children, secondary = false }) {
  return (
    <a className={secondary ? "us-btn secondary" : "us-btn"} href={href}>
      {children}
      {!secondary && <ArrowRight />}
    </a>
  );
}
export function Nav({ section, links }) {
  const [open, toggle] = useState(false);
  const trigger = useRef(null);
  return (
    <div
      className="us-nav"
      onKeyDown={(e) => {
        if (open && e.key === "Escape") {
          toggle(false);
          trigger.current.focus();
        }
      }}
    >
      <div className="us-wrap">
        <Logo />
        <nav
          id="us-pages"
          aria-label="Public pages"
          className={open ? "expanded" : ""}
        >
          {Object.entries(links).map(([id, name]) => (
            <a
              key={id}
              href={id === "home" ? "/portal/" : "/portal/" + id + "/"}
              aria-current={section === id ? "page" : undefined}
            >
              {name}
            </a>
          ))}
          <a className="us-mobile" href={login}>
            Sign in
          </a>
        </nav>
        <div className="us-actions">
          <a href={login}>Sign in</a>
          <Action href={demo}>Try demo</Action>
          <button
            className="us-mobile"
            ref={trigger}
            aria-label={open ? "Close navigation" : "Open navigation"}
            aria-controls="us-pages"
            aria-expanded={open}
            onClick={() => toggle(!open)}
          >
            {open ? <X /> : <Menu />}
          </button>
        </div>
      </div>
    </div>
  );
}
export function Preview() {
  const [split, set] = useState(48),
    [liver, outline] = useState(true),
    [spot, mark] = useState(true),
    [large, expand] = useState(false);
  const modal = useRef(null);
  function toggle() {
    if (large) modal.current.close();
    else {
      modal.current.showModal();
      expand(true);
    }
  }
  const viewer = (
    <div className="us-console">
      <div className="us-bar">
        <ScanLine />
        <b>CT preview</b>
        <span>Axial view</span>
        <button
          aria-label={large ? "Close enlarged preview" : "Enlarge preview"}
          onClick={toggle}
        >
          {large ? <Minimize /> : <Maximize />}
        </button>
      </div>
      <div className="us-screen">
        <div className="us-image">
          <img
            width="1200"
            height="800"
            src="/portal/ct-illustration.webp"
            fetchPriority="high"
            alt="Synthetic abdominal cross section. The liver appears on the left of the image."
          />
          <svg
            className="us-mask"
            aria-hidden="true"
            viewBox="0 0 1536 1024"
            style={{ clipPath: "inset(0 " + (100 - split) + "% 0 0)" }}
          >
            {liver && (
              <path
                fill="#10baa7"
                fillOpacity=".46"
                stroke="#4ff4d7"
                strokeWidth="4"
                d="M153 407 Q169 295 267 227 Q373 158 515 134 Q699 88 861 111 Q954 106 927 156 C863 200 830 255 784 307 Q748 360 647 335 L626 360 Q580 354 575 404 Q558 450 581 469 Q642 488 606 556 C617 632 558 719 478 778 Q377 872 250 756 Q120 628 153 407Z"
              />
            )}
            {spot && (
              <g>
                <circle
                  cx="330"
                  cy="428"
                  r="27"
                  fill="#ffab45"
                  stroke="#ffe4a9"
                  strokeWidth="4"
                />
                <circle
                  cx="330"
                  cy="428"
                  r="43"
                  fill="none"
                  stroke="#ffbc5b"
                  strokeWidth="3"
                />
              </g>
            )}
          </svg>
        </div>
        <span className="us-label">Overlay</span>
        <span className="us-label us-right">Original</span>
        <div className="us-divider" style={{ left: split + "%" }}>
          <i>
            <MoveHorizontal />
          </i>
        </div>
        <input
          aria-label="Compare overlay with original illustration"
          type="range"
          min="0"
          max="100"
          value={split}
          aria-valuetext={split + "% overlay"}
          onChange={(e) => set(+e.target.value)}
        />
      </div>
      <div className="us-legend">
        {[
          [liver, outline, "Liver"],
          [spot, mark, "Possible lesion"],
        ].map(([on, change, text]) => (
          <button
            key={text}
            aria-pressed={on}
            onClick={() => {
              change(!on);
              if (!on && split < 35) set(35);
            }}
          >
            <i>{on && <Check />}</i>
            {text}
          </button>
        ))}
        <small>Synthetic image</small>
      </div>
    </div>
  );
  return (
    <div className="us-frame">
      {!large && viewer}
      <dialog
        ref={modal}
        onClose={() => expand(false)}
        aria-label="Enlarged CT illustration"
      >
        {large && viewer}
      </dialog>
    </div>
  );
}
export function Guide({ items }) {
  const [q, search] = useState(""),
    [light, theme] = useState(false);
  useEffect(() => {
    try {
      theme(localStorage.getItem("upstream-guide") === "light");
    } catch {}
  }, []);
  const results = items.filter((row) =>
    row.join(" ").toLowerCase().includes(q.trim().toLowerCase()),
  );
  return (
    <div className={"us-guide" + (light ? " light" : "")}>
      <div className="us-search">
        <label>
          <Search />
          <input
            type="search"
            value={q}
            placeholder="Search the guide"
            aria-label="Search the guide"
            onChange={(e) => search(e.target.value)}
          />
        </label>
        <button
          onClick={() => {
            theme(!light);
            try {
              localStorage.setItem("upstream-guide", light ? "dark" : "light");
            } catch {}
          }}
        >
          {light ? <Moon /> : <Sun />}
          {light ? "Dark" : "Light"}
        </button>
      </div>
      {!results.length && (
        <p role="status">No matches. Try “scan”, “overlay” or “upload”.</p>
      )}
      {results.map(([title, body]) => (
        <details key={title + q} open={q.trim() ? true : undefined}>
          <summary>{title}</summary>
          <p>{body}</p>
        </details>
      ))}
    </div>
  );
}

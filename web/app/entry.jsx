"use client";
import { useEffect, useState, lazy, Suspense } from "react";
const Workspace = lazy(() => import("./workspace"));
export default function Entry({ children }) {
  const [resume, setResume] = useState(false);
  useEffect(() => {
    const q = new URLSearchParams(location.search);
    let remembered = false;
    try {
      remembered =
        !!sessionStorage.getItem("doctor") ||
        document.cookie.split("; ").includes("upstream_active=1");
    } catch {}
    setResume(
      remembered ||
        [
          "expired",
          "status",
          "page",
          "study",
          "sid",
          "job",
          "subject",
          "revision",
        ].some((key) => q.has(key)),
    );
  }, []);
  return resume ? (
    <Suspense fallback={<p role="status">Opening workspace…</p>}>
      <Workspace publicHome={children} />
    </Suspense>
  ) : (
    children
  );
}

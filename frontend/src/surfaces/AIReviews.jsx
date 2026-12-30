import React from "react";

import { Icon, RepoIcon } from "../components/atoms.jsx";
import { AIReviewSettings } from "../features/AIReviewSettings.jsx";
import { ReviewDetail, ReviewStatus, Severity } from "../features/AIReviewDetail.jsx";
import {
  isTyping,
  listParams,
  neighbour,
  reference,
  relativeTime,
  topSeverity,
} from "../features/aiReviewTools.js";
import {
  useAIReviewSettings,
  useAIReviewStats,
  useAIReviews,
  useSyncAIReviews,
} from "../hooks/useAIReviews.js";

const TABS = [
  ["all", "All"],
  ["unread", "Unread"],
  ["reviewing", "Reviewing"],
  ["attention", "Needs attention"],
];
const NO_FILTERS = { repo: "", provider: "", status: "", severity: "", state: "open" };

export const InboxItem = ({ item, selected, onOpen }) => {
  const top = topSeverity(item.counts);
  return (
    <li>
      <button
        className={`air-item${selected ? " is-selected" : ""}${item.is_unread ? " is-unread" : ""}`}
        aria-current={selected || undefined}
        data-request={item.request_id}
        onClick={() => onOpen(item.id)}
      >
        <span className="air-item-top">
          <RepoIcon platform={item.provider} s={13} />
          <span className="air-item-repo">{item.repo}</span>
          <span className="mono">{reference(item)}</span>
          <time dateTime={item.updated_at}>{relativeTime(item.updated_at)}</time>
        </span>
        <span className="air-item-title">
          {item.is_unread && <span className="air-dot" role="img" aria-label="Unread" />}
          {item.title}
        </span>
        <span className="air-item-foot">
          <ReviewStatus review={item} />
          {top && <Severity level={top} />}
          {item.has_edited_draft && <span className="muted">Edited</span>}
        </span>
      </button>
    </li>
  );
};

const Select = ({ label, value, onChange, options }) => (
  <label className="air-filter">
    <span>{label}</span>
    <select className="input" value={value} onChange={(e) => onChange(e.target.value)}>
      {options.map(([id, text]) => <option key={id} value={id}>{text}</option>)}
    </select>
  </label>
);

function useDelayed(value, ms) {
  const [late, setLate] = React.useState(value);
  React.useEffect(() => {
    const timer = setTimeout(() => setLate(value), ms);
    return () => clearTimeout(timer);
  }, [value, ms]);
  return late;
}

export const AIReviews = ({ reviewId, onOpen, isAdmin }) => {
  const [tab, setTab] = React.useState("all");
  const [q, setQ] = React.useState("");
  const [filters, setFilters] = React.useState(NO_FILTERS);
  const [showFilters, setShowFilters] = React.useState(false);
  const [configure, setConfigure] = React.useState(false);
  const [notice, setNotice] = React.useState("");
  const search = useDelayed(q, 250);

  const settings = useAIReviewSettings();
  const stats = useAIReviewStats();
  const list = useAIReviews(listParams({ tab, q: search, ...filters }));
  const sync = useSyncAIReviews();
  const items = list.data?.pages.flatMap((page) => page.items) || [];
  // An older review of the same request keeps its row selected.
  const [request, setRequest] = React.useState(null);
  const openItem = items.find((i) => i.id === reviewId);
  React.useEffect(() => {
    if (openItem) setRequest(openItem.request_id);
  }, [openItem]);
  React.useEffect(() => {
    if (!reviewId) setRequest(null);
  }, [reviewId]);

  React.useEffect(() => {
    if (!notice) return undefined;
    const timer = setTimeout(() => setNotice(""), 6000);
    return () => clearTimeout(timer);
  }, [notice]);

  const copyRef = React.useRef(null);
  const openRef = React.useRef(null);
  const keys = React.useRef(null);
  keys.current = (event) => {
    if (event.ctrlKey || event.metaKey || event.altKey || configure || isTyping(event.target)) return;
    const key = event.key.toLowerCase();
    if (key === "j" || key === "k") {
      const next = neighbour(items, request, key === "j" ? 1 : -1);
      if (!next) return;
      event.preventDefault();
      if (next.request_id !== request) {
        setRequest(next.request_id);
        onOpen(next.id);
      }
      document.querySelector(`[data-request="${next.request_id}"]`)?.focus();
    } else if (key === "c" && reviewId) copyRef.current?.();
    else if (key === "o" && reviewId && openRef.current)
      window.open(openRef.current, "_blank", "noopener,noreferrer");
  };
  React.useEffect(() => {
    const onKey = (event) => keys.current(event);
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  const repos = settings.data?.repositories || [];
  const on = settings.data?.settings.enabled ? repos.filter((r) => r.enabled).length : 0;
  const filtered = Object.keys(NO_FILTERS).filter((k) => filters[k] !== NO_FILTERS[k]).length;
  const searching = Boolean(search || filtered || tab !== "all");
  const set = (name) => (value) => setFilters((f) => ({ ...f, [name]: value }));
  const refresh = async () => {
    try {
      await sync.mutateAsync();
      setNotice("Looking for new requests and commits.");
    } catch (problem) {
      setNotice(problem.detail || "The inbox couldn't be refreshed.");
    }
  };

  return (
    <div className={`air page-fade${reviewId ? " has-review" : ""}`}>
      <header className="air-title">
        <div>
          <h1>AI Reviews</h1>
          <p className="muted">Private reviews for pull and merge requests.</p>
        </div>
        <div className="air-title-actions">
          {settings.data && (
            <span className={`pill ${on ? "pill-ok" : ""}`} title={on ? `${on} of ${repos.length} repositories` : undefined}>
              <span className="pill-dot" /> Auto-review {on ? "on" : "off"}
            </span>
          )}
          {settings.data && stats.data && (
            <button className="btn btn-icon" aria-label="Refresh" title="Look for new requests" disabled={sync.isPending} onClick={refresh}>
              <Icon name="retry" s={14} />
            </button>
          )}
          <button className="btn btn-icon" aria-label="Auto-review settings" title="Auto-review settings" onClick={() => setConfigure(true)}>
            <Icon name="settings" s={14} />
          </button>
        </div>
      </header>

      <div className="air-panes">
        <section className="card air-inbox" aria-labelledby="air-inbox-title">
          <div className="air-inbox-head">
            <h2 id="air-inbox-title">Review inbox</h2>
            <div className="air-search">
              <Icon name="search" s={14} />
              <input className="input" type="search" placeholder="Search title, repo or number" aria-label="Search reviews" value={q} onChange={(e) => setQ(e.target.value)} />
              <button
                className={`btn btn-icon${filtered ? " is-on" : ""}`}
                aria-label={filtered ? `Filters, ${filtered} active` : "Filters"}
                title="Filters"
                aria-expanded={showFilters}
                onClick={() => setShowFilters((v) => !v)}
              >
                <Icon name="filter" s={14} />
              </button>
            </div>
            {showFilters && (
              <div className="air-filters">
                <Select label="Repository" value={filters.repo} onChange={set("repo")} options={[["", "All"], ...repos.map((r) => [r.id, r.full_name])]} />
                <Select label="Provider" value={filters.provider} onChange={set("provider")} options={[["", "All"], ["github", "GitHub"], ["gitlab", "GitLab"]]} />
                <Select label="Status" value={filters.status} onChange={set("status")} options={[["", "All"], ["complete", "Complete"], ["partial", "Partial"], ["failed", "Failed"], ["skipped", "Skipped"], ["cancelled", "Cancelled"], ["outdated", "Outdated"]]} />
                <Select label="Severity" value={filters.severity} onChange={set("severity")} options={[["", "All"], ["critical", "Critical"], ["warning", "Warning"], ["suggestion", "Suggestion"], ["none", "No findings"]]} />
                <Select label="Requests" value={filters.state} onChange={set("state")} options={[["open", "Open"], ["all", "Open and closed"]]} />
                <button className="btn btn-ghost" disabled={!filtered} onClick={() => setFilters(NO_FILTERS)}>Clear filters</button>
              </div>
            )}
            <div className="air-tabs" role="group" aria-label="Show">
              {TABS.map(([id, label]) => (
                <button key={id} aria-pressed={tab === id} className={tab === id ? "is-active" : ""} onClick={() => setTab(id)}>
                  {label} <span>{stats.data?.[id] ?? ""}</span>
                </button>
              ))}
            </div>
          </div>
          <div className="air-list">
            {list.isLoading && (
              <div className="air-skeleton" role="status" aria-label="Loading reviews">
                {[70, 90, 45, 70, 85, 40].map((width, i) => <span key={i} style={{ width: `${width}%` }} />)}
              </div>
            )}
            {list.isError && !list.data && (
              <div className="air-empty" role="alert">
                <strong>The inbox couldn't be loaded</strong>
                <button className="btn" onClick={() => list.refetch()}>Try again</button>
              </div>
            )}
            {list.data && items.length === 0 && (searching ? (
              <div className="air-empty"><strong>No matching reviews</strong><p>Try other words or filters.</p></div>
            ) : (
              <div className="air-empty">
                <Icon name="pullRequest" s={26} />
                <strong>No reviews yet</strong>
                <p>SelfRepair will automatically review new pull and merge requests from your enabled repositories.</p>
                {isAdmin && <button className="btn btn-primary" onClick={() => setConfigure(true)}>Configure auto-review</button>}
              </div>
            ))}
            <ul>
              {items.map((item) => (
                <InboxItem key={item.request_id} item={item} selected={item.id === reviewId || item.request_id === request} onOpen={onOpen} />
              ))}
            </ul>
            {list.hasNextPage && (
              <button className="btn air-load" disabled={list.isFetchingNextPage} onClick={() => list.fetchNextPage()}>
                {list.isFetchingNextPage ? "Loading…" : "Load more"}
              </button>
            )}
          </div>
        </section>

        <section className="card air-detail" aria-label="Review">
          {reviewId ? (
            <ReviewDetail
              key={reviewId}
              id={reviewId}
              onOpen={onOpen}
              onBack={() => onOpen(null)}
              onNotice={setNotice}
              onConfigure={() => setConfigure(true)}
              isAdmin={isAdmin}
              copyRef={copyRef}
              openRef={openRef}
            />
          ) : (
            <div className="air-empty">
              <Icon name="pullRequest" s={26} />
              <strong>Choose a review</strong>
              <p className="air-keys"><span className="kbd">J</span> <span className="kbd">K</span> move · <span className="kbd">C</span> copy · <span className="kbd">O</span> open</p>
            </div>
          )}
        </section>
      </div>

      <div className={`air-toast${notice ? " is-shown" : ""}`} role="status" aria-live="polite">{notice}</div>
      {configure && <AIReviewSettings onClose={() => setConfigure(false)} onNotice={setNotice} />}
    </div>
  );
};

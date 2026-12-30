import React from "react";

import { HealthBar, Icon, Pill, RepoIcon } from "../components/atoms.jsx";
import {
  isActiveJob,
  useLatestRepoJobs,
  useManageRepos,
  useRepoSources,
  useRepos,
} from "../hooks/useRepos.js";

const PROVIDERS = [
  { id: "all", label: "All" },
  { id: "github", label: "GitHub" },
  { id: "gitlab", label: "GitLab" },
  { id: "huggingface", label: "Hugging Face" },
  { id: "local", label: "Local" },
];

const FAILED = new Set(["escalated", "failed_validation"]);

function splitName(repo) {
  const at = repo.full_name.lastIndexOf("/");
  return {
    name: repo.full_name.slice(at + 1) || repo.full_name,
    where: at > 0 ? repo.full_name.slice(0, at) : "",
  };
}

function jobStatus(job) {
  if (!job) return { tone: "neutral", label: "Not scanned" };
  if (job.state === "queued") return { tone: "neutral", label: "Queued" };
  if (isActiveJob(job)) return { tone: "info", label: "Scanning…" };
  if (FAILED.has(job.state)) return { tone: "danger", label: "Scan failed" };
  if (job.state === "awaiting_review") return { tone: "warn", label: "Fix ready" };
  return { tone: "ok", label: "Scanned" };
}

export const Repos = ({ onNav, onConnect }) => {
  const [q, setQ] = React.useState("");
  const [provider, setProvider] = React.useState("all");
  const [removedView, setRemovedView] = React.useState(false);
  const [cursor, setCursor] = React.useState(undefined);
  const [picked, setPicked] = React.useState(() => new Set());
  const [notice, setNotice] = React.useState(null); // { text, undo?, error? }

  const sources = useRepoSources();
  const canManage = Boolean(sources.data?.can_manage);
  const jobs = useLatestRepoJobs();
  const manage = useManageRepos();
  const { data, isLoading, isError, error, refetch } = useRepos({
    q: q || undefined,
    provider: provider !== "all" ? provider : undefined,
    include_archived: removedView || undefined,
    limit: 50,
    cursor,
  });

  // Findings and health change when a scan ends.
  const running = Object.values(jobs.data || {}).filter(isActiveJob).length;
  React.useEffect(() => {
    refetch();
  }, [running, refetch]);

  const items = (data?.items || []).filter(
    (r) => Boolean(r.archived_at) === removedView,
  );
  const chosen = items.filter((r) => picked.has(r.id));
  const filtering = Boolean(q) || provider !== "all" || removedView;

  const change = (apply) => {
    apply();
    setCursor(undefined);
    setPicked(new Set());
  };

  const run = async (action, repos) => {
    const what =
      repos.length === 1 ? splitName(repos[0]).name : `${repos.length} repositories`;
    try {
      const ids = repos.map((r) => r.id);
      const res = await manage.mutateAsync({ ids, action });
      setPicked(new Set());
      if (action === "remove") setNotice({ text: `${what} removed.`, undo: repos });
      else if (action === "restore") setNotice({ text: `${what} restored.` });
      else if (res.queued) setNotice({ text: `Scan started for ${what}.` });
      else
        setNotice({
          error: true,
          text: "The scan couldn’t start: the background worker isn’t reachable.",
        });
    } catch (err) {
      setNotice({ error: true, text: String(err?.detail || "That didn’t work. Try again.") });
    }
  };

  const toggle = (id) =>
    setPicked((prev) => {
      const next = new Set(prev);
      if (!next.delete(id)) next.add(id);
      return next;
    });

  const connectButton = canManage && (
    <button className="btn btn-primary" onClick={onConnect}>
      <Icon name="plus" s={13} /> Connect repo
    </button>
  );

  return (
    <div className="page-fade" style={{ padding: "16px 20px" }}>
      <div className="row" style={{ justifyContent: "space-between", marginBottom: 14 }}>
        <div>
          <h1
            style={{
              margin: 0,
              fontSize: "var(--t-24)",
              letterSpacing: "-0.01em",
              fontWeight: 600,
            }}
          >
            Repos
          </h1>
          <p className="muted" style={{ margin: "2px 0 0", fontSize: "var(--t-13)" }}>
            The code SelfRepair looks after
            {running > 0 ? ` · ${running} scanning now` : ""}
          </p>
        </div>
        {connectButton}
      </div>

      <div className="row gap-2" style={{ marginBottom: 10, flexWrap: "wrap" }}>
        <div style={{ position: "relative" }}>
          <Icon
            name="search"
            s={13}
            style={{ position: "absolute", left: 9, top: 8, color: "var(--fg-faint)" }}
          />
          <input
            className="input"
            aria-label="Search repositories"
            placeholder="Search repos…"
            value={q}
            onChange={(e) => change(() => setQ(e.target.value))}
            style={{ paddingLeft: 28, width: 240 }}
          />
        </div>
        {PROVIDERS.map((p) => (
          <button
            key={p.id}
            className={`chip ${provider === p.id ? "is-active" : ""}`}
            aria-pressed={provider === p.id}
            onClick={() => change(() => setProvider(p.id))}
          >
            {p.id !== "all" && <RepoIcon platform={p.id} s={12} />} {p.label}
          </button>
        ))}
        <span className="grow" />
        <button
          className={`chip ${removedView ? "is-active" : ""}`}
          aria-pressed={removedView}
          onClick={() => change(() => setRemovedView(!removedView))}
        >
          <Icon name="trash" s={12} /> Removed
        </button>
      </div>

      {notice && (
        <div className={`repo-bar ${notice.error ? "is-error" : "is-notice"}`} role="status">
          <span className="grow">{notice.text}</span>
          {notice.undo && (
            <button
              className="btn btn-sm"
              disabled={manage.isPending}
              onClick={() => run("restore", notice.undo)}
            >
              Undo
            </button>
          )}
          <button
            className="btn btn-sm btn-ghost"
            aria-label="Dismiss"
            onClick={() => setNotice(null)}
          >
            ×
          </button>
        </div>
      )}
      {chosen.length > 0 && (
        <div className="repo-bar">
          <strong className="grow">{chosen.length} selected</strong>
          {removedView ? (
            <button
              className="btn btn-sm"
              disabled={manage.isPending}
              onClick={() => run("restore", chosen)}
            >
              <Icon name="retry" s={12} /> Restore
            </button>
          ) : (
            <>
              <button
                className="btn btn-sm"
                disabled={manage.isPending}
                onClick={() => run("scan", chosen)}
              >
                <Icon name="play" s={11} /> Scan
              </button>
              <button
                className="btn btn-sm"
                disabled={manage.isPending}
                onClick={() => run("remove", chosen)}
              >
                <Icon name="trash" s={12} /> Remove
              </button>
            </>
          )}
        </div>
      )}

      <div className="card" style={{ overflow: "hidden", padding: 0 }}>
        {isLoading && (
          <div className="muted" style={{ padding: 16 }}>
            Loading…
          </div>
        )}
        {isError && (
          <div style={{ padding: 16, color: "var(--danger)" }}>
            {error?.detail || "Could not load repos"}
          </div>
        )}
        {!isLoading && !isError && items.length === 0 && (
          <div className="repo-empty">
            {!filtering && (
              <span className="repo-empty-icon">
                <Icon name="repos" s={26} />
              </span>
            )}
            <h2>
              {removedView
                ? "Nothing removed"
                : filtering
                  ? "No matches"
                  : "Connect your first repository"}
            </h2>
            <p>
              {removedView
                ? "Repositories you remove wait here, with their history."
                : filtering
                  ? "Try another name or provider."
                  : canManage
                    ? "Bring in code from GitHub, GitLab or Hugging Face, or a project on this computer."
                    : "An admin can add repositories for your workspace."}
            </p>
            {!filtering && connectButton}
          </div>
        )}
        {items.length > 0 && (
          <div className="scroll-x-mobile">
            <table className="tbl repo-table">
              <thead>
                <tr>
                  {canManage && (
                    <th style={{ width: 36 }}>
                      <input
                        type="checkbox"
                        aria-label="Select all"
                        checked={chosen.length === items.length}
                        onChange={() =>
                          setPicked(
                            chosen.length === items.length
                              ? new Set()
                              : new Set(items.map((r) => r.id)),
                          )
                        }
                      />
                    </th>
                  )}
                  <th>Repository</th>
                  <th style={{ width: 84 }}>Branch</th>
                  <th style={{ width: 116 }}>Status</th>
                  <th style={{ width: 104 }}>Health</th>
                  <th style={{ width: 76 }}>Findings</th>
                  <th style={{ width: 112 }}>Last scan</th>
                  {canManage && <th style={{ width: 76 }}></th>}
                </tr>
              </thead>
              <tbody>
                {items.map((r) => {
                  const { name, where } = splitName(r);
                  const job = jobs.data?.[r.id];
                  const st = jobStatus(job);
                  // Without a finished scan, "0 findings" would read as healthy.
                  const known =
                    r.open_findings > 0 ||
                    (job ? !isActiveJob(job) && !FAILED.has(job.state) : r.last_job_at);
                  return (
                    <tr
                      key={r.id}
                      className={picked.has(r.id) ? "is-selected" : ""}
                      onClick={() => onNav("repo", r.id)}
                    >
                      {canManage && (
                        <td onClick={(e) => e.stopPropagation()}>
                          <input
                            type="checkbox"
                            aria-label={`Select ${name}`}
                            checked={picked.has(r.id)}
                            onChange={() => toggle(r.id)}
                          />
                        </td>
                      )}
                      <td>
                        <div className="repo-name">
                          <span className="repo-name-icon">
                            <RepoIcon platform={r.provider} s={15} />
                          </span>
                          <div>
                            <strong>{name}</strong>
                            <small title={r.full_name}>{where}</small>
                          </div>
                        </div>
                      </td>
                      <td className="mono muted truncate" title={r.default_branch}>
                        {r.default_branch}
                      </td>
                      <td>
                        {job ? (
                          <button
                            className="repo-status-link"
                            title="Open the latest job"
                            onClick={(e) => {
                              e.stopPropagation();
                              onNav("job", job.id);
                            }}
                          >
                            <Pill tone={st.tone} dot>
                              {st.label}
                            </Pill>
                          </button>
                        ) : (
                          <Pill tone={st.tone}>{st.label}</Pill>
                        )}
                      </td>
                      <td>
                        {known ? (
                          <HealthBar value={r.health_score} />
                        ) : (
                          <span className="faint">—</span>
                        )}
                      </td>
                      <td className="mono">
                        {known ? r.open_findings : <span className="faint">—</span>}
                      </td>
                      <td className="muted" style={{ fontSize: "var(--t-12)" }}>
                        {r.last_job_at ? new Date(r.last_job_at).toLocaleString([], {
                              month: "short",
                              day: "numeric",
                              hour: "2-digit",
                              minute: "2-digit",
                            }) : "—"}
                      </td>
                      {canManage && (
                        <td onClick={(e) => e.stopPropagation()}>
                          <div className="repo-actions">
                            {removedView ? (
                              <button
                                className="btn btn-sm"
                                disabled={manage.isPending}
                                onClick={() => run("restore", [r])}
                              >
                                Restore
                              </button>
                            ) : (
                              <>
                                <button
                                  className="btn btn-sm btn-ghost"
                                  title="Scan now"
                                  aria-label={`Scan ${name}`}
                                  disabled={manage.isPending || isActiveJob(job)}
                                  onClick={() => run("scan", [r])}
                                >
                                  <Icon name="play" s={12} />
                                </button>
                                <button
                                  className="btn btn-sm btn-ghost"
                                  title="Remove from SelfRepair"
                                  aria-label={`Remove ${name}`}
                                  disabled={manage.isPending}
                                  onClick={() => run("remove", [r])}
                                >
                                  <Icon name="trash" s={13} />
                                </button>
                              </>
                            )}
                          </div>
                        </td>
                      )}
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {(cursor || data?.next_cursor) && (
        <div className="row gap-2" style={{ marginTop: 10, justifyContent: "flex-end" }}>
          <button
            className="btn btn-sm"
            disabled={!cursor}
            onClick={() => setCursor(undefined)}
          >
            ← First page
          </button>
          <button
            className="btn btn-sm"
            disabled={!data?.next_cursor}
            onClick={() => setCursor(data?.next_cursor)}
          >
            Next →
          </button>
        </div>
      )}
    </div>
  );
};

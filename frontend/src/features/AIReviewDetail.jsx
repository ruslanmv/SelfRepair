import React from "react";

import { Icon, Pill, RepoIcon } from "../components/atoms.jsx";
import { useAIReview, useAIReviewAction, useAIReviewHistory } from "../hooks/useAIReviews.js";
import { DraftEditor, useDraft } from "./AIReviewDraft.jsx";
import {
  SKIPPED,
  STAGES,
  isActive,
  isDone,
  providerName,
  recentlyChecked,
  reference,
  relativeTime,
  safeUrl,
  statusView,
} from "./aiReviewTools.js";

export const ReviewStatus = ({ review }) => {
  const view = statusView(review);
  return (
    <span className={`pill pill-${view.tone}`}>
      <Icon name={view.icon} s={11} style={review.status === "reviewing" ? { animation: "air-spin 1.6s linear infinite" } : undefined} />
      {view.label}
    </span>
  );
};

const LABEL = { critical: "Critical", warning: "Warning", suggestion: "Suggestion" };
const ICON = { critical: "alert", warning: "alert", suggestion: "bulb" };

export const Severity = ({ level }) => (
  <span className={`air-severity is-${level}`}>
    <Icon name={ICON[level]} s={11} /> {LABEL[level]}
  </span>
);

const External = ({ url, children, className = "" }) => {
  const href = safeUrl(url);
  if (!href) return <span className={className}>{children}</span>;
  return <a className={className} href={href} target="_blank" rel="noopener noreferrer">{children}</a>;
};

/** Text with `code` in backticks. */
const Prose = ({ text }) =>
  (text || "").replaceAll("&lt;", "<").split(/(`[^`]+`)/).map((part, i) =>
    part.startsWith("`") && part.length > 2 ? <code key={i}>{part.slice(1, -1)}</code> : part);

const Finding = ({ item }) => (
  <article className={`air-finding is-${item.severity}`}>
    <header>
      <Severity level={item.severity} />
      <h4><Prose text={item.title} /></h4>
    </header>
    <External url={item.url} className="air-place mono">
      {item.file_path}:{item.line_start}
      {item.line_end > item.line_start ? `-${item.line_end}` : ""}
    </External>
    <p><Prose text={item.description} /></p>
    {item.impact && <p><b>Impact.</b> <Prose text={item.impact} /></p>}
    {item.recommendation && <p><b>Fix.</b> <Prose text={item.recommendation} /></p>}
    {item.suggested_code && <pre>{item.suggested_code}</pre>}
    <details>
      <summary>Show code · {item.confidence} confidence</summary>
      <pre>{item.context || "No code available."}</pre>
    </details>
  </article>
);

const Notice = ({ tone, title, children, actions }) => (
  <div className={`air-notice is-${tone}`} role={tone === "danger" ? "alert" : "status"}>
    <Icon name={tone === "info" ? "retry" : "alert"} s={16} />
    <div>
      <strong>{title}</strong>
      {children && <p>{children}</p>}
      {actions && <div className="air-actions">{actions}</div>}
    </div>
  </div>
);

export const DetailSkeleton = () => (
  <div className="air-skeleton" aria-label="Loading review" role="status">
    {[40, 75, 55, 95, 90, 60].map((width, i) => <span key={i} style={{ width: `${width}%` }} />)}
  </div>
);

const History = ({ review, onOpen }) => {
  const [open, setOpen] = React.useState(false);
  const { data, isLoading } = useAIReviewHistory(review.id, open);
  return (
    <details className="air-history" onToggle={(event) => setOpen(event.currentTarget.open)}>
      <summary>Review history</summary>
      {isLoading && <p className="muted">Loading…</p>}
      <ul>
        {(data?.items || []).map((item) => (
          <li key={item.id}>
            <button className="air-history-row" aria-current={item.id === review.id || undefined} onClick={() => onOpen(item.id)}>
              <code>{item.head_sha.slice(0, 7)}</code>
              <ReviewStatus review={item} />
              {item.has_edited_draft && <span className="muted">Edited draft</span>}
              <span className="muted air-push">{relativeTime(item.completed_at || item.created_at)}</span>
            </button>
          </li>
        ))}
      </ul>
    </details>
  );
};

export const ReviewDetail = ({ id, onOpen, onBack, onNotice, onConfigure, isAdmin, copyRef, openRef }) => {
  const { data: review, isLoading, error, refetch } = useAIReview(id);
  const action = useAIReviewAction();
  const { mutateAsync } = action;
  const latest = React.useRef(review);
  latest.current = review;

  const refresh = React.useCallback(async () => {
    const abort = new AbortController();
    const timer = setTimeout(() => abort.abort(), 4000);
    try {
      return await mutateAsync({ id, action: "refresh", signal: abort.signal });
    } catch {
      return { freshness: "unverified" };
    } finally {
      clearTimeout(timer);
    }
  }, [id, mutateAsync]);

  // Opening a finished review marks it as read, once, and checks for new commits.
  const ready = Boolean(review) && isDone(review.status);
  React.useEffect(() => {
    if (!ready) return;
    if (latest.current.is_unread) mutateAsync({ id, action: "read" }).catch(() => {});
    if (latest.current.request_state === "open" && !recentlyChecked(latest.current)) void refresh();
  }, [id, ready, mutateAsync, refresh]);

  React.useEffect(() => {
    openRef.current = review ? safeUrl(review.url) : null;
  });

  const back = (
    <button className="btn btn-ghost air-back" onClick={onBack}>
      <Icon name="caret" s={13} style={{ transform: "rotate(180deg)" }} /> Back to inbox
    </button>
  );
  if (isLoading) return <div className="air-scroll">{back}<DetailSkeleton /></div>;
  if (!review) {
    return (
      <div className="air-scroll">
        {back}
        <Notice
          tone="danger"
          title={error?.status === 404 ? "This review isn't available" : "SelfRepair couldn't load this review"}
          actions={error?.status !== 404 && <button className="btn" onClick={() => refetch()}>Try again</button>}
        >
          {error?.status === 404
            ? "It may belong to a repository that was disconnected, or to another workspace."
            : "Check your connection and try again."}
        </Notice>
      </div>
    );
  }

  const run = async (name) => {
    try {
      const result = await mutateAsync({ id, action: name });
      if (name === "retry" && result?.id && result.id !== id) onOpen(result.id);
    } catch (problem) {
      onNotice(problem.detail || "That didn't work. Try again.");
    }
  };

  return (
    <ReviewBody
      key={`${review.id}:${review.completed_at}`}
      {...{ review, back, run, refresh, onOpen, onNotice, onConfigure, isAdmin, copyRef }}
      busy={action.isPending}
    />
  );
};

const ReviewBody = ({ review, back, run, refresh, busy, onOpen, onNotice, onConfigure, isAdmin, copyRef }) => {
  const draft = useDraft(review);
  const done = isDone(review.status);
  const active = isActive(review.status);
  const newer = review.latest_review_id !== review.id;
  const url = safeUrl(review.url);
  const open = review.request_state === "open";
  const again = (label) =>
    open && review.can_edit
      ? <button className="btn btn-primary" disabled={busy} onClick={() => run("retry")}>{label}</button>
      : null;

  return (
    <>
      <div className="air-scroll">
        {back}
        <header className="air-head">
          <div className="air-repo">
            <RepoIcon platform={review.provider} s={15} />
            <span>{review.repo}</span>
            <span className="mono">{reference(review)}</span>
            {!open && <Pill>{review.request_state === "merged" ? "Merged" : "Closed"}</Pill>}
            {review.draft_request && <Pill>Draft</Pill>}
            {url && (
              <a className="btn air-push" href={url} target="_blank" rel="noopener noreferrer" title="Open in a new tab (O)">
                Open in {providerName(review.provider)} <Icon name="external" s={12} />
              </a>
            )}
          </div>
          <h2>{review.title}</h2>
          <p className="air-meta">
            {review.author && <span>{review.author}</span>}
            <span className="mono" title="Source and target branch">{review.source_branch} → {review.target_branch}</span>
            <span className="mono" title={`Reviewed commit ${review.head_sha}`}>{review.head_sha.slice(0, 7)}</span>
            <span>Updated {relativeTime(review.updated_at)}</span>
            {done && (
              <span>
                {review.changed_files} {review.changed_files === 1 ? "file" : "files"}{" "}
                <b className="air-add">+{review.additions}</b> <b className="air-del">−{review.deletions}</b>
              </span>
            )}
          </p>
        </header>

        {review.is_outdated && (
          <Notice
            tone="warn"
            title="This review was generated for an earlier commit."
            actions={newer
              ? <button className="btn" onClick={() => onOpen(review.latest_review_id)}>View latest review</button>
              : again("Review latest changes")}
          >
            New commits were pushed after this review.
            {isActive(review.latest_status) && " SelfRepair is reviewing the latest changes."}
            {newer && isDone(review.latest_status) && " A review of the latest changes is ready."}
            {draft.edited && " Your edited draft is kept here."}
          </Notice>
        )}
        {!review.auto_review && open && !active && (
          <Notice
            tone="info"
            title="Automatic reviews are disabled for this repository."
            actions={<>
              {isAdmin && <button className="btn" onClick={onConfigure}>Enable auto-review</button>}
              {!done && again("Review now")}
            </>}
          />
        )}

        <section className="air-review" aria-labelledby="air-review-title">
          <div className="air-review-head">
            <h3 id="air-review-title"><Icon name="sparkle" s={16} /> Review by SelfRepair</h3>
            <ReviewStatus review={review} />
            {done && (
              <button className="btn btn-ghost btn-sm air-push" onClick={() => run("unread")}>Mark as unread</button>
            )}
          </div>

          {active && (
            <Notice
              tone="info"
              title="SelfRepair is reviewing the latest changes..."
              actions={review.can_edit && <button className="btn btn-sm" disabled={busy} onClick={() => run("cancel")}>Stop</button>}
            >
              {review.status === "queued"
                ? review.error || "It starts in a moment."
                : `${STAGES[review.stage] || "Working"}. This page updates by itself.`}
            </Notice>
          )}
          {review.status === "failed" && (
            <Notice tone="danger" title="SelfRepair couldn't complete this review." actions={again("Retry review")}>
              {review.error}
            </Notice>
          )}
          {review.status === "skipped" && review.auto_review && (
            <Notice tone="info" title="Not reviewed automatically" actions={again("Review now")}>
              {SKIPPED[review.skip_reason] || review.error}
            </Notice>
          )}
          {review.status === "cancelled" && !newer && (
            <Notice tone="info" title="This review was stopped." actions={again("Review now")}>{review.error}</Notice>
          )}

          {done && (
            <>
              <p className="air-summary"><Prose text={review.summary} /></p>
              <p className="air-meta">
                <span>{RECOMMENDATION[review.recommendation]}</span>
                <span>Risk: {review.risk_level}</span>
                <span>{review.reviewed_files} of {review.changed_files} files reviewed</span>
                {(review.limitations || []).slice(0, 1).map((text) => <span key={text}>{text}</span>)}
              </p>
              {review.status === "partial" && (
                <Notice tone="warn" title="Some files could not be reviewed.">
                  {review.reviewed_files} reviewed, {review.skipped.length} skipped.{" "}
                  {review.limitations.slice(1).join(" ")}
                </Notice>
              )}
              {review.findings.length === 0 && (
                <p className="air-clear"><Icon name="check" s={15} /> No significant issues identified in the reviewed changes.</p>
              )}
              {review.findings.map((item) => <Finding key={item.id} item={item} />)}
              {review.suggested_tests.length > 0 && (
                <details className="air-more">
                  <summary>Suggested tests ({review.suggested_tests.length})</summary>
                  <ul>{review.suggested_tests.map((text) => <li key={text}><Prose text={text} /></li>)}</ul>
                </details>
              )}
              {review.skipped.length > 0 && (
                <details className="air-more">
                  <summary>Files not reviewed ({review.skipped.length})</summary>
                  <ul>{review.skipped.map((s) => <li key={s.path}><code>{s.path}</code> · {s.reason}</li>)}</ul>
                </details>
              )}
            </>
          )}
        </section>
        <History review={review} onOpen={onOpen} />
      </div>
      {done && review.comment && (
        <DraftEditor review={review} draft={draft} onCopyRef={copyRef} onNotice={onNotice} onRefresh={refresh} />
      )}
      {done && !review.comment && (
        <p className="air-viewer muted">Admins and reviewers can edit and copy the comment draft.</p>
      )}
    </>
  );
};

const RECOMMENDATION = {
  changes_recommended: "Changes recommended",
  minor_suggestions: "Minor suggestions",
  no_issues_found: "No issues found",
};

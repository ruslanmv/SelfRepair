/** AI Reviews: rules without React, so `npm test` can check them. */

export const SEVERITIES = ["critical", "warning", "suggestion"];

const STATUS = {
  queued: { label: "Queued", tone: "neutral", icon: "clock" },
  reviewing: { label: "Reviewing", tone: "info", icon: "retry" },
  complete: { label: "Complete", tone: "ok", icon: "check" },
  partial: { label: "Partial", tone: "warn", icon: "alert" },
  failed: { label: "Failed", tone: "danger", icon: "alert" },
  skipped: { label: "Skipped", tone: "neutral", icon: "pause" },
  cancelled: { label: "Cancelled", tone: "neutral", icon: "pause" },
};
const OUTDATED = { label: "Outdated", tone: "warn", icon: "clock" };

export const isActive = (status) => status === "queued" || status === "reviewing";
export const isDone = (status) => status === "complete" || status === "partial";

export function statusView(review) {
  return review.is_outdated ? OUTDATED : STATUS[review.status] || STATUS.queued;
}

export const reference = (r) => `${r.provider === "gitlab" ? "!" : "#"}${r.number}`;
export const providerName = (provider) => (provider === "gitlab" ? "GitLab" : "GitHub");
export const topSeverity = (counts) => SEVERITIES.find((level) => counts?.[level] > 0) || null;

export const SKIPPED = {
  draft: "This request is a draft. SelfRepair reviews it when it's ready.",
  bot: "A bot opened this request, and bot requests are turned off.",
  open_off: "Reviews of new requests are turned off.",
  push_off: "Reviews of new commits are turned off.",
  opened_before: "This request was opened before auto-review was turned on.",
  daily_limit: "This repository used its AI tokens for today.",
  disabled: "Automatic reviews are disabled for this repository.",
};

export const STAGES = {
  fetching_diff: "Reading the changes",
  analyzing: "Analyzing the changes",
  generating_comment: "Writing the comment",
};

export function relativeTime(iso, now = Date.now()) {
  const then = Date.parse(iso || "");
  if (Number.isNaN(then)) return "";
  const minutes = Math.floor((now - then) / 60_000);
  if (minutes < 1) return "now";
  if (minutes < 60) return `${minutes}m`;
  if (minutes < 1440) return `${Math.floor(minutes / 60)}h`;
  if (minutes < 43_200) return `${Math.floor(minutes / 1440)}d`;
  return new Date(then).toLocaleDateString([], { month: "short", day: "numeric", year: "numeric" });
}

/** An https (or local http) link, or null. Never `javascript:` or similar. */
export function safeUrl(url) {
  try {
    const parsed = new URL(url);
    return ["https:", "http:"].includes(parsed.protocol) ? parsed.href : null;
  } catch {
    return null;
  }
}

/** Why this review's comment must not be copied, or null when it may be. */
export function copyBlock(review, text) {
  if (review.is_outdated) return "This review was generated for an earlier commit.";
  if (!isDone(review.status) || !review.comment) return "The review isn't ready yet.";
  if (!text.trim()) return "The comment is empty.";
  return null;
}

/** True when the provider was asked recently enough to trust `is_outdated`. */
export function recentlyChecked(review, now = Date.now()) {
  return now - Date.parse(review.checked_at || 0) < 60_000;
}

/**
 * Copy text. Returns "copied", or "manual" when the browser refused and the
 * text is selected for the person to copy.
 */
export async function copyText(text, field, env = globalThis) {
  try {
    await env.navigator.clipboard.writeText(text);
    return "copied";
  } catch {
    // No clipboard access, for example on plain http.
  }
  field?.focus();
  field?.select();
  try {
    if (field && env.document.execCommand("copy")) return "copied";
  } catch {
    // Leave it selected.
  }
  return "manual";
}

/** Where J and K go from the current row. */
export function neighbour(items, requestId, step) {
  if (!items.length) return null;
  const at = items.findIndex((i) => i.request_id === requestId);
  if (at < 0) return items[0];
  return items[Math.min(items.length - 1, Math.max(0, at + step))];
}

/** Shortcuts stay off while someone types or a dialog is open. */
export function isTyping(target) {
  return Boolean(
    target?.isContentEditable ||
      target?.closest?.("input, textarea, select, [contenteditable='true'], [role='dialog']"),
  );
}

export const listParams = ({ tab, q, repo, provider, status, severity, state }) => ({
  q,
  repo_id: repo,
  provider,
  severity,
  state: state === "all" ? "all" : undefined,
  status: { reviewing: "active", attention: "attention" }[tab] || status,
  unread: tab === "unread" || undefined,
});

// ── links ────────────────────────────────────────────────────────────────────

const ID = "[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}";

/** `#/reviews` and `#/reviews/<id>` open AI Reviews. */
export function routeFromHash(hash) {
  const found = new RegExp(`^#/reviews(?:/(${ID}))?$`, "i").exec(hash || "");
  return found ? { name: "ai-reviews", payload: found[1] || null } : null;
}

export const hashFor = (name, payload) =>
  name === "ai-reviews" ? `#/reviews${payload ? `/${payload}` : ""}` : "";

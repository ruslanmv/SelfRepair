/**
 * AI Reviews without a browser: rules as plain functions, and screens rendered
 * to HTML by Vite and React. Uses only packages the app already has.
 */
import assert from "node:assert/strict";
import { after, before, test } from "node:test";
import { fileURLToPath } from "node:url";

import { createServer } from "vite";

const ROOT = fileURLToPath(new URL("..", import.meta.url));
const ID = "0b9f3a52-6c1d-4e7f-8a90-123456789abc";
const SHA = "a".repeat(40);

let vite, React, render, Query, tools, load;
before(async () => {
  vite = await createServer({
    root: ROOT, logLevel: "error", appType: "custom",
    server: { middlewareMode: true, hmr: false, watch: null }, optimizeDeps: { noDiscovery: true },
  });
  load = (path) => vite.ssrLoadModule(path);
  React = (await import("react")).default;
  render = (await import("react-dom/server")).renderToStaticMarkup;
  Query = await import("@tanstack/react-query");
  tools = await load("/src/features/aiReviewTools.js");
});
after(() => vite.close());

const item = (over = {}) => ({
  id: ID, request_id: "r1", repo_id: "repo", repo: "acme/api", provider: "github", number: 284,
  title: "Retry failed requests", author: "ana", url: "https://github.com/acme/api/pull/284",
  request_state: "open", head_sha: SHA, status: "complete", is_outdated: false,
  counts: { critical: 1, warning: 1, suggestion: 1 }, is_unread: true, has_edited_draft: false,
  updated_at: new Date().toISOString(), completed_at: new Date().toISOString(), ...over,
});
const finding = (severity) => ({
  id: severity, severity, category: "correctness", title: `A ${severity}`, file_path: "client/retry.py",
  line_start: 41, line_end: 42, description: "The counter `n` resets.", impact: "It never stops.",
  recommendation: "Move it.", suggested_code: null, confidence: "high", context: "   41 +n = 0",
  url: `https://github.com/acme/api/blob/${SHA}/client/retry.py#L41-L42`,
});
const review = (over = {}) => ({
  ...item(), source_branch: "feat/retries", target_branch: "main", draft_request: false,
  checked_at: new Date().toISOString(), latest_review_id: ID, current_sha: SHA, auto_review: true,
  can_edit: true, stage: null, skip_reason: null, error: null, summary: "Adds retries.",
  risk_level: "medium", recommendation: "changes_recommended", suggested_tests: [],
  limitations: ["Tests were not run."], changed_files: 3, reviewed_files: 2, additions: 40, deletions: 5,
  skipped: [{ path: "logo.png", reason: "binary or no text" }],
  findings: ["critical", "warning", "suggestion"].map(finding),
  comment: { original: "### Review by SelfRepair", edited: null }, ...over,
});
const settings = (enabled = true) => ({
  settings: {
    enabled, review_on_open: true, review_on_push: true, include_drafts: false, include_bots: false,
    model: null, max_files: 100, max_diff_chars: 200000, language: "English", verbosity: "concise",
    min_severity: "suggestion", instructions: "", daily_token_limit: 500000,
  },
  can_edit: true,
  repositories: [{ id: "repo", full_name: "acme/api", provider: "github", enabled }],
});

async function show(path, name, props, data = []) {
  const client = new Query.QueryClient({ defaultOptions: { queries: { gcTime: Infinity } } });
  for (const [key, value] of data) client.setQueryData(key, value);
  const Component = (await load(path))[name];
  const html = render(
    React.createElement(Query.QueryClientProvider, { client }, React.createElement(Component, props)));
  client.clear();
  return html;
}
const detail = (over) =>
  show("/src/features/AIReviewDetail.jsx", "ReviewDetail",
    { id: ID, copyRef: {}, openRef: {}, isAdmin: true, onOpen() {}, onBack() {}, onNotice() {} },
    [[["ai-review", ID], review(over)]]);
const copyButton = (html) => /<button class="btn btn-primary air-copy"[^>]*>/.exec(html)?.[0];

const params = { state: undefined, status: undefined, unread: undefined, q: "", repo_id: "", provider: "", severity: "" };
async function page(items, { props = {}, on = true } = {}) {
  const key = tools.listParams({
    tab: "all", q: "", repo: "", provider: "", status: "", severity: "", state: "open" });
  return show("/src/surfaces/AIReviews.jsx", "AIReviews", { isAdmin: true, onOpen() {}, ...props }, [
    [["ai-reviews", "list", key], { pages: [{ items, next_cursor: null }], pageParams: [null] }],
    [["ai-reviews", "stats"], { all: items.length, unread: 1, reviewing: 0, attention: 1 }],
    [["ai-review-settings"], settings(on)],
  ]);
}

// ── navigation ───────────────────────────────────────────────────────────────

test("the sidebar has AI Reviews between Open Issues and Jobs, with an unread badge", async () => {
  const html = await show("/src/components/Shell.jsx", "Sidebar",
    { route: "ai-reviews", onNav() {}, counts: { "ai-reviews": 4 } });
  const at = (text) => html.indexOf(`>${text}<`);
  assert.ok(at("Open Issues") < at("AI Reviews") && at("AI Reviews") < at("Jobs"));
  assert.match(html, /aria-label="4 unread">4</);
  assert.match(html, /is-active"[^>]*aria-current="page"[\s\S]*?AI Reviews/);
});

test("no badge without unread reviews", async () => {
  const html = await show("/src/components/Shell.jsx", "Sidebar",
    { route: "jobs", onNav() {}, counts: { "ai-reviews": 0 } });
  assert.doesNotMatch(html, /nav-unread/);
});

test("links to a review survive a reload and reject anything else", () => {
  assert.deepEqual(tools.routeFromHash(`#/reviews/${ID}`), { name: "ai-reviews", payload: ID });
  assert.deepEqual(tools.routeFromHash("#/reviews"), { name: "ai-reviews", payload: null });
  assert.equal(tools.routeFromHash("#/reviews/../admin"), null);
  assert.equal(tools.hashFor("ai-reviews", ID), `#/reviews/${ID}`);
  assert.equal(tools.hashFor("jobs", ID), "");
});

// ── inbox ────────────────────────────────────────────────────────────────────

test("the inbox shows reference, status, severity in words and unread", async () => {
  const html = await page([
    item(), item({ id: "2", request_id: "r2", provider: "gitlab", number: 91, status: "reviewing", counts: {}, is_unread: false })]);
  for (const text of ["#284", "!91", "acme/api", "Complete", "Reviewing", "Critical", "Auto-review on",
    "Private reviews for pull and merge requests.", "Needs attention"]) assert.ok(html.includes(text), text);
  assert.equal(html.match(/aria-label="Unread"/g).length, 1);
});

test("the open review is marked in the list, and phones show one pane", async () => {
  const html = await page([item()], { props: { reviewId: ID } });
  assert.match(html, /air-item is-selected is-unread" aria-current="true"/);
  assert.match(html, /class="air page-fade has-review"/);
  assert.match(html, /Back to inbox/);
});

test("the empty inbox explains itself", async () => {
  const html = await page([], { on: false });
  assert.match(html, /No reviews yet/);
  assert.match(html, /SelfRepair will automatically review new pull and merge requests from your enabled repositories\./);
  assert.match(html, /Configure auto-review/);
  assert.match(html, /Auto-review off/);
});

test("tabs and filters become API parameters", () => {
  const none = { q: "", repo: "", provider: "", status: "", severity: "", state: "open" };
  assert.deepEqual(tools.listParams({ tab: "all", ...none }), { ...params, status: "" });
  assert.equal(tools.listParams({ tab: "unread", ...none }).unread, true);
  assert.equal(tools.listParams({ tab: "reviewing", ...none }).status, "active");
  assert.equal(tools.listParams({ tab: "attention", ...none }).status, "attention");
  assert.equal(tools.listParams({ tab: "all", ...none, state: "all" }).state, "all");
});

// ── one review ───────────────────────────────────────────────────────────────

test("a finished review shows its details, findings and comment", async () => {
  const html = await detail();
  for (const text of ["feat/retries → main", "aaaaaaa", "3 files", "+40", "−5", "Open in GitHub",
    "Review by SelfRepair", "Critical", "Warning", "Suggestion", "client/retry.py:41-42",
    "It never stops.", "Tests were not run.", "2 of 3 files reviewed", "Comment draft", "Reset draft",
    "Preview", "Private · Nothing is posted automatically"]) assert.ok(html.includes(text), text);
  assert.match(html, /href="https:\/\/github\.com\/acme\/api\/pull\/284" target="_blank" rel="noopener noreferrer"/);
  assert.doesNotMatch(copyButton(html), /disabled=""/);
});

test("your saved edit is shown instead of the original", async () => {
  const html = await detail({ comment: { original: "Original", edited: "My words" } });
  assert.match(html, /<textarea[^>]*>My words<\/textarea>/);
});

test("an outdated review can't be copied or edited", async () => {
  const html = await detail({ is_outdated: true, latest_review_id: "new", latest_status: "queued" });
  assert.match(html, /This review was generated for an earlier commit\./);
  assert.match(html, /New commits were pushed after this review\. SelfRepair is reviewing the latest changes\./);
  assert.match(html, /View latest review/);
  assert.match(copyButton(html), /disabled=""/);
  assert.match(html, /<textarea[^>]*readonly=""/);
});

test("every state has its message and next step", async () => {
  const blank = { findings: [], comment: null, summary: null };
  const cases = [
    [{ ...blank, status: "reviewing", stage: "analyzing" }, "SelfRepair is reviewing the latest changes...", "Stop"],
    [{ ...blank, status: "failed", error: "GitHub has a problem." }, "SelfRepair couldn&#x27;t complete this review.", "Retry review"],
    [{ ...blank, status: "skipped", skip_reason: "draft" }, "This request is a draft.", "Review now"],
    [{ findings: [] }, "No significant issues identified in the reviewed changes.", "Copy review"],
    [{ status: "partial" }, "Some files could not be reviewed.", "Copy review"],
    [{ is_outdated: true }, "This review was generated for an earlier commit.", "Review latest changes"],
    [{ ...blank, status: "skipped", auto_review: false }, "Automatic reviews are disabled for this repository.", "Enable auto-review"],
  ];
  for (const [over, message, button] of cases) {
    const html = await detail(over);
    assert.ok(html.includes(message), message);
    assert.ok(html.includes(button), button);
  }
});

test("viewers see findings but no draft or actions", async () => {
  const html = await detail({ can_edit: false, comment: null });
  assert.match(html, /client\/retry\.py/);
  assert.doesNotMatch(html, /Copy review|<textarea/);
});

test("a dangerous link is never rendered", async () => {
  const html = await detail({ url: "javascript:alert(1)" });
  assert.doesNotMatch(html, /javascript:/);
});

// ── copying ──────────────────────────────────────────────────────────────────

test("copy writes the exact Markdown", async () => {
  const written = [];
  const env = { navigator: { clipboard: { writeText: async (t) => written.push(t) } } };
  assert.equal(await tools.copyText("**hi**", null, env), "copied");
  assert.deepEqual(written, ["**hi**"]);
});

test("copy falls back to a selection when the browser refuses", async () => {
  const done = [];
  const field = { focus: () => done.push("focus"), select: () => done.push("select") };
  const env = (ok) => ({ navigator: {}, document: { execCommand: () => ok } });
  assert.equal(await tools.copyText("x", field, env(true)), "copied");
  assert.equal(await tools.copyText("x", field, env(false)), "manual");
  assert.deepEqual(done, ["focus", "select", "focus", "select"]);
});

test("only a finished, current, non-empty comment may be copied", () => {
  assert.equal(tools.copyBlock(review(), "text"), null);
  assert.ok(tools.copyBlock(review({ is_outdated: true }), "text"));
  assert.ok(tools.copyBlock(review({ status: "reviewing" }), "text"));
  assert.ok(tools.copyBlock(review(), "  "));
});

test("a check older than a minute is repeated before copying", () => {
  const now = Date.now();
  assert.ok(tools.recentlyChecked({ checked_at: new Date(now - 30_000).toISOString() }, now));
  assert.ok(!tools.recentlyChecked({ checked_at: new Date(now - 90_000).toISOString() }, now));
  assert.ok(!tools.recentlyChecked({ checked_at: null }, now));
});

// ── keyboard and preview ─────────────────────────────────────────────────────

test("J and K move through the list, and stop while typing", () => {
  const items = [{ request_id: "a" }, { request_id: "b" }];
  assert.equal(tools.neighbour(items, null, 1).request_id, "a");
  assert.equal(tools.neighbour(items, "a", 1).request_id, "b");
  assert.equal(tools.neighbour(items, "b", 1).request_id, "b");
  assert.equal(tools.neighbour([], "b", 1), null);
  assert.ok(tools.isTyping({ closest: (s) => s.includes("textarea") }));
  assert.ok(!tools.isTyping({ closest: () => null }));
});

test("the preview renders Markdown and never HTML", async () => {
  const html = await show("/src/components/Markdown.jsx", "Markdown", {
    text: "### Title\n\nSome **bold** `code` <img src=x onerror=alert(1)>\n\n- one\n- [ ] two\n\n"
      + "[ok](https://a.test) [bad](javascript:alert(1)) ![pic](https://a.test/p.png)\n\n```\na < b\n```",
  });
  for (const text of ["<h5>Title</h5>", "<strong>bold</strong>", "<code>code</code>", "<li>one</li>", "☐ two",
    'href="https://a.test/"', "&lt;img src=x", "<pre><code>a &lt; b</code></pre>"]) assert.ok(html.includes(text), text);
  assert.doesNotMatch(html, /<img|javascript:/);
});

test("the settings fix publication to copy and paste", async () => {
  const html = await show("/src/features/AIReviewSettings.jsx", "AIReviewSettings", { onClose() {} },
    [[["ai-review-settings"], settings()],
      [["ai-review-settings", "ai"], { source: "local", model: "m", models: ["m"], detail: "Running" }]]);
  assert.match(html, /<option value="m">/);
  assert.match(html, /value="Manual copy and paste"/);
  assert.doesNotMatch(html, /auto-?publish|post automatically/i);
});

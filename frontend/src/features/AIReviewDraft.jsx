import React from "react";
import { useQueryClient } from "@tanstack/react-query";

import * as api from "../api/aiReviews.js";
import { Icon } from "../components/atoms.jsx";
import { Markdown } from "../components/Markdown.jsx";
import { copyBlock, copyText, providerName, recentlyChecked } from "./aiReviewTools.js";

const SAVE_AFTER = 700;

/**
 * The comment a person can edit and copy. Edits are saved for this person only
 * and are never replaced by a refresh, or by a newer review.
 */
export function useDraft(review) {
  const qc = useQueryClient();
  const original = review.comment?.original || "";
  const [text, setText] = React.useState(review.comment?.edited ?? original);
  const [state, setState] = React.useState("saved"); // saved, waiting, failed
  const timer = React.useRef(null);
  const pending = React.useRef(null);
  const id = review.id;

  const remember = React.useCallback(
    (edited) =>
      qc.setQueryData(["ai-review", id], (old) =>
        old?.comment ? { ...old, comment: { ...old.comment, edited } } : old),
    [qc, id],
  );

  const flush = React.useCallback(async () => {
    clearTimeout(timer.current);
    const value = pending.current;
    if (value === null) return;
    pending.current = null;
    try {
      await api.saveDraft(id, value);
      if (pending.current === null) setState("saved");
    } catch {
      if (pending.current === null) pending.current = value;
      setState("failed");
    }
  }, [id]);

  // Save what is left when another review is opened.
  React.useEffect(() => () => void flush(), [flush]);
  React.useEffect(() => {
    const warn = (event) => {
      if (pending.current !== null) event.preventDefault();
    };
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, []);

  const change = (value) => {
    setText(value);
    clearTimeout(timer.current);
    if (!value.trim()) {
      // An empty comment is not worth keeping: the last saved text stays.
      pending.current = null;
      setState("saved");
      return;
    }
    pending.current = value;
    remember(value);
    setState("waiting");
    timer.current = setTimeout(flush, SAVE_AFTER);
  };

  const reset = async () => {
    clearTimeout(timer.current);
    pending.current = null;
    try {
      await api.resetDraft(id);
      setText(original);
      remember(null);
      setState("saved");
    } catch {
      setState("failed");
    }
  };

  return { text, change, reset, flush, state, edited: text !== original };
}

export const DraftEditor = ({ review, draft, onCopyRef, onNotice, onRefresh }) => {
  const [preview, setPreview] = React.useState(false);
  const [copied, setCopied] = React.useState(false);
  const [busy, setBusy] = React.useState(false);
  const field = React.useRef(null);
  const blocked = copyBlock(review, draft.text);

  const copy = async () => {
    if (blocked || busy) return;
    setBusy(true);
    let note = "";
    try {
      if (!recentlyChecked(review)) {
        const checked = await onRefresh();
        if (checked.freshness === "outdated") {
          onNotice("New commits were pushed after this review. It wasn't copied.");
          return;
        }
        if (checked.freshness === "unverified")
          note = ` ${providerName(review.provider)} couldn't confirm that this is the latest commit.`;
      }
      if ((await copyText(draft.text, field.current)) === "copied") {
        setCopied(true);
        setTimeout(() => setCopied(false), 2500);
        onNotice(`✓ Review copied to clipboard.${note}`);
      } else {
        setPreview(false);
        setTimeout(() => field.current?.select(), 0);
        onNotice(`Your browser blocked copying. The text is selected: press Ctrl+C or ⌘C.${note}`);
      }
      void draft.flush();
    } finally {
      setBusy(false);
    }
  };
  React.useEffect(() => {
    onCopyRef.current = copy;
    return () => {
      onCopyRef.current = null;
    };
  });

  const reset = () => {
    if (window.confirm("Replace your edits with the original comment?")) draft.reset();
  };

  return (
    <section className="air-draft" aria-labelledby="air-draft-title">
      <div className="air-draft-head">
        <h3 id="air-draft-title">Comment draft</h3>
        <span className="air-save" aria-live="polite">
          {draft.state === "failed" ? (
            <button className="air-link is-danger" onClick={draft.flush}>Not saved. Try again</button>
          ) : draft.state === "waiting" ? "Saving…" : draft.edited ? "Edits saved" : ""}
        </span>
        <div className="seg" role="group" aria-label="Comment view">
          <button className={preview ? "" : "is-active"} aria-pressed={!preview} onClick={() => setPreview(false)}>Edit</button>
          <button className={preview ? "is-active" : ""} aria-pressed={preview} onClick={() => setPreview(true)}>Preview</button>
        </div>
        <button className="btn btn-ghost btn-sm" onClick={reset} disabled={!draft.edited}>Reset draft</button>
      </div>
      {preview && <div className="air-preview"><Markdown text={draft.text} /></div>}
      {/* Kept in the page while previewing, for browsers that copy by selection. */}
      <textarea
        ref={field}
        className={`air-text${preview ? " is-hidden" : ""}`}
        aria-label="Comment draft, in Markdown"
        value={draft.text}
        maxLength={60000}
        readOnly={review.is_outdated}
        tabIndex={preview ? -1 : 0}
        onChange={(event) => draft.change(event.target.value)}
        rows={9}
      />
      <div className="air-copybar">
        <span className="air-private"><Icon name="lock" s={13} /> Private · Nothing is posted automatically</span>
        <button
          className="btn btn-primary air-copy"
          onClick={copy}
          disabled={Boolean(blocked) || busy}
          title={blocked || "Copy the Markdown (C)"}
        >
          <Icon name={copied ? "check" : "copy"} s={14} />
          {copied ? "Copied" : busy ? "Checking…" : "Copy review"}
        </button>
      </div>
    </section>
  );
};

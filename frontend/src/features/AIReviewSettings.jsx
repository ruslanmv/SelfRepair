import React from "react";

import { RepoIcon } from "../components/atoms.jsx";
import { useDialog } from "../hooks/useDialog.js";
import { useAIModels, useAIReviewSettings, useSaveAIReviewSettings } from "../hooks/useAIReviews.js";

const LANGUAGES = ["English", "Italian", "Spanish", "French", "German", "Dutch", "Danish"];

const Switch = ({ label, hint, ...props }) => (
  <label className="air-switch">
    <span>{label}{hint && <small>{hint}</small>}</span>
    <input type="checkbox" role="switch" {...props} />
  </label>
);

const Field = ({ label, hint, children }) => (
  <label className="air-field"><span>{label}</span>{children}{hint && <small>{hint}</small>}</label>
);

export const AIReviewSettings = ({ onClose, onNotice }) => {
  const dialog = useDialog(onClose);
  const { data, isLoading, isError } = useAIReviewSettings();
  return (
    <div className="connector-overlay" onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <div className="connector-dialog air-settings" ref={dialog} role="dialog" aria-modal="true" aria-labelledby="air-settings-title" tabIndex={-1}>
        <div className="connector-dialog-head">
          <div>
            <h2 id="air-settings-title">Auto-review settings</h2>
            <p className="muted">Reviews stay private. You decide what to send, and send it yourself.</p>
          </div>
          <button className="connector-icon-btn" aria-label="Close" onClick={onClose}>×</button>
        </div>
        {isLoading && <div className="connector-dialog-body muted">Loading…</div>}
        {isError && <div className="connector-dialog-body" role="alert">The settings couldn't be loaded. Close this and try again.</div>}
        {data && <Form data={data} onClose={onClose} onNotice={onNotice} />}
      </div>
    </div>
  );
};

const Form = ({ data, onClose, onNotice }) => {
  const save = useSaveAIReviewSettings();
  const [form, setForm] = React.useState(data.settings);
  const [repos, setRepos] = React.useState(
    Object.fromEntries(data.repositories.map((r) => [r.id, r.enabled])));
  const locked = !data.can_edit;
  const set = (name) => (event) => {
    const { type, checked, value } = event.target;
    setForm((f) => ({
      ...f, [name]: type === "checkbox" ? checked : type === "number" ? Number(value) : value,
    }));
  };
  const check = (name) => ({ checked: form[name], onChange: set(name), disabled: locked });
  const value = (name) => ({ value: form[name] ?? "", onChange: set(name), disabled: locked });

  const submit = async (event) => {
    event.preventDefault();
    // Only what changed, so two admins don't undo each other's work.
    const settings = Object.fromEntries(
      Object.entries({ ...form, model: form.model || null })
        .filter(([key, v]) => v !== data.settings[key]));
    const repositories = Object.fromEntries(
      data.repositories.filter((r) => repos[r.id] !== r.enabled).map((r) => [r.id, repos[r.id]]));
    try {
      await save.mutateAsync({ settings, repositories });
      onNotice("Settings saved.");
      onClose();
    } catch {
      // Shown below.
    }
  };
  const noRepoOn = form.enabled && !Object.values(repos).some(Boolean);
  const { data: ai } = useAIModels();

  return (
    <form className="air-form" onSubmit={submit}>
      <div className="connector-dialog-body">
        {locked && <p className="air-hint">Only admins can change these settings.</p>}
        <Switch label="Review automatically" hint="New pull and merge requests in the repositories below." {...check("enabled")} />
        <fieldset>
          <legend>Repositories</legend>
          {data.repositories.length === 0 && (
            <p className="muted">No GitHub or GitLab repositories yet. Connect one under Repos.</p>
          )}
          <div className="air-repos">
            {data.repositories.map((repo) => (
              <Switch
                key={repo.id}
                label={<><RepoIcon platform={repo.provider} s={14} /> {repo.full_name}</>}
                checked={repos[repo.id]}
                disabled={locked}
                onChange={(e) => setRepos((all) => ({ ...all, [repo.id]: e.target.checked }))}
              />
            ))}
          </div>
          {noRepoOn && data.repositories.length > 0 && <p className="air-hint">Turn on at least one repository.</p>}
        </fieldset>
        <fieldset>
          <legend>When to review</legend>
          <Switch label="New requests" {...check("review_on_open")} />
          <Switch label="New commits" {...check("review_on_push")} />
          <Switch label="Drafts" {...check("include_drafts")} />
          <Switch label="Requests opened by bots" {...check("include_bots")} />
        </fieldset>
        <fieldset>
          <legend>Review</legend>
          <div className="air-fields">
            <Field label="AI model" hint={ai && (ai.source ? ai.detail : "No AI service is connected yet. Connect OllaBridge under Connections.")}>
              <input className="input" list="air-models" placeholder={ai?.model || "Workspace default"} {...value("model")} />
              <datalist id="air-models">{(ai?.models || []).map((m) => <option key={m} value={m} />)}</datalist>
            </Field>
            <Field label="Language">
              <select className="input" {...value("language")}>{LANGUAGES.map((l) => <option key={l}>{l}</option>)}</select>
            </Field>
            <Field label="Comment length">
              <select className="input" {...value("verbosity")}>
                <option value="concise">Concise</option>
                <option value="detailed">Detailed</option>
              </select>
            </Field>
            <Field label="Lowest severity to report">
              <select className="input" {...value("min_severity")}>
                <option value="suggestion">Suggestion</option>
                <option value="warning">Warning</option>
                <option value="critical">Critical</option>
              </select>
            </Field>
            <Field label="Most files per review"><input className="input" type="number" min={1} max={300} required {...value("max_files")} /></Field>
            <Field label="Most characters per review"><input className="input" type="number" min={10000} max={600000} required {...value("max_diff_chars")} /></Field>
            <Field label="AI tokens per repository and day" hint="0 means no limit.">
              <input className="input" type="number" min={0} max={100000000} required {...value("daily_token_limit")} />
            </Field>
            <Field label="Publication"><input className="input" value="Manual copy and paste" readOnly /></Field>
          </div>
          <Field label="Custom instructions" hint="What reviewers should pay attention to. Don't include secrets.">
            <textarea className="input air-instructions" rows={3} maxLength={2000} {...value("instructions")} />
          </Field>
        </fieldset>
        {save.isError && <p className="air-error" role="alert">{save.error.detail || "The settings couldn't be saved."}</p>}
      </div>
      <div className="connector-dialog-foot">
        <button type="button" className="btn" onClick={onClose}>{locked ? "Close" : "Cancel"}</button>
        {!locked && <button className="btn btn-primary" disabled={save.isPending}>{save.isPending ? "Saving…" : "Save"}</button>}
      </div>
    </form>
  );
};

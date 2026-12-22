import React from "react";

import { Icon, Pill, RepoIcon } from "../components/atoms.jsx";
import {
  useAddRepos,
  useDiscoverRepos,
  useLocalFolder,
  useRepoSources,
  useRepoSourceToken,
} from "../hooks/useRepos.js";

const MAX_ADD = 50;

const SOURCES = [
  {
    id: "github",
    label: "GitHub",
    text: "Any public repository, or your private ones with a token.",
    placeholder: "Account, owner/name, or https://github.com/…",
    tokenUrl: "https://github.com/settings/personal-access-tokens/new",
    tokenHint: "Fine-grained token with read access to Contents. To open PRs too: write access to Contents and Pull requests.",
  },
  {
    id: "gitlab",
    label: "GitLab",
    text: "Projects from a gitlab.com user or group.",
    placeholder: "Group, group/project, or https://gitlab.com/…",
    tokenUrl: "https://gitlab.com/-/user_settings/personal_access_tokens",
    tokenHint: "Token with the read_api and read_repository scopes. To open merge requests too: the api scope.",
  },
  {
    id: "huggingface",
    label: "Hugging Face",
    text: "Spaces, models and datasets.",
    placeholder: "Account, spaces/owner/name, or https://huggingface.co/…",
    tokenUrl: "https://huggingface.co/settings/tokens",
    tokenHint: "Token of type “Read”.",
  },
  {
    id: "local",
    label: "Local folder",
    text: "Git projects on this computer. Your files are never changed.",
  },
];

const STEPS = ["Source", "Choose", "Done"];

const keyOf = (provider, name) => `${provider}:${name}`;

function errorText(error) {
  const detail = Array.isArray(error?.detail) ? error.detail[0]?.msg : error?.detail;
  return String(detail || "Something went wrong. Try again.");
}

function since(iso) {
  const days = Math.floor((Date.now() - new Date(iso).getTime()) / 86400000);
  if (!iso || Number.isNaN(days)) return "";
  if (days < 1) return "updated today";
  if (days < 30) return `updated ${days}d ago`;
  if (days < 365) return `updated ${Math.floor(days / 30)}mo ago`;
  return `updated ${Math.floor(days / 365)}y ago`;
}

/** Focus trap and Escape, restoring focus on close. */
function useDialog(onClose) {
  const ref = React.useRef(null);
  const close = React.useRef(onClose);
  close.current = onClose;
  React.useEffect(() => {
    const before = document.activeElement;
    ref.current?.focus();
    const onKey = (event) => {
      if (event.key === "Escape") close.current();
      if (event.key !== "Tab" || !ref.current) return;
      const items = [
        ...ref.current.querySelectorAll(
          "a[href],button:not([disabled]),input:not([disabled])",
        ),
      ];
      if (!items.length) return;
      const edge = event.shiftKey ? items[0] : items[items.length - 1];
      if (document.activeElement === edge) {
        event.preventDefault();
        (event.shiftKey ? items[items.length - 1] : items[0]).focus();
      }
    };
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("keydown", onKey);
      before?.focus?.();
    };
  }, []);
  return ref;
}

const Loading = ({ children }) => (
  <div className="repo-list-note" role="status">
    <span className="repo-spinner" /> {children}
  </div>
);

const ErrorNote = ({ children }) => (
  <p className="connector-error" role="alert">
    {children}
  </p>
);

/** One selectable repository. */
const RepoRow = ({ provider, name, title, added, checked, onToggle, children }) => (
  <label className={`repo-pick ${checked ? "is-checked" : ""} ${added ? "is-added" : ""}`}>
    <input
      type="checkbox"
      checked={checked || added}
      disabled={added}
      onChange={() => onToggle(provider, name)}
    />
    <RepoIcon platform={provider} s={15} />
    <span className="repo-pick-text">
      <strong>{title}</strong>
      <small>{children}</small>
    </span>
    {added && <Pill tone="ok">Added</Pill>}
  </label>
);

const AccountBar = ({ source, state }) => {
  const [open, setOpen] = React.useState(false);
  const [token, setToken] = React.useState("");
  const change = useRepoSourceToken(source.id);

  if (state?.connected) {
    return (
      <div className="repo-account is-connected">
        <Icon name="check" s={14} />
        <span>
          Connected as <strong>{state.account}</strong>
        </span>
        <button
          type="button"
          className="connector-remove"
          disabled={change.isPending}
          onClick={() => change.mutate(null)}
        >
          Disconnect
        </button>
      </div>
    );
  }
  if (!open) {
    return (
      <div className="repo-account">
        <Icon name="lock" s={14} />
        <span>Need private repositories?</span>
        <button type="button" className="connector-remove" onClick={() => setOpen(true)}>
          Connect your {source.label} account
        </button>
      </div>
    );
  }
  return (
    <form
      className="repo-account is-open"
      onSubmit={(e) => {
        e.preventDefault();
        change.mutate(token, {
          onSuccess: () => {
            setToken("");
            setOpen(false);
          },
        });
      }}
    >
      <label className="connector-field-label" htmlFor="repo-token">
        {source.label} access token
      </label>
      <div className="repo-inline">
        <input
          id="repo-token"
          className="connector-input"
          type="password"
          autoComplete="off"
          autoFocus
          value={token}
          onChange={(e) => setToken(e.target.value)}
        />
        <button className="btn btn-primary" disabled={!token.trim() || change.isPending}>
          {change.isPending ? "Checking…" : "Connect"}
        </button>
      </div>
      <small className="muted">
        {source.tokenHint} Stored encrypted.{" "}
        <a href={source.tokenUrl} target="_blank" rel="noreferrer">
          Create one
        </a>
      </small>
      {change.isError && <ErrorNote>{errorText(change.error)}</ErrorNote>}
    </form>
  );
};

const CloudPicker = ({ source, state, selected, onToggle, onSelectAll }) => {
  const [text, setText] = React.useState("");
  const [query, setQuery] = React.useState("");
  const [filter, setFilter] = React.useState("");
  const enabled = Boolean(query || state?.connected);
  const found = useDiscoverRepos(source.id, query, enabled);
  const all = (enabled && found.data?.items) || [];
  const shown = filter
    ? all.filter((r) => r.full_name.toLowerCase().includes(filter.toLowerCase()))
    : all;
  const open = shown.filter((r) => !r.added);
  const allOn =
    open.length > 0 && open.every((r) => selected.has(keyOf(source.id, r.full_name)));

  return (
    <>
      <form
        className="repo-inline"
        onSubmit={(e) => {
          e.preventDefault();
          setFilter("");
          if (text.trim() === query) found.refetch();
          else setQuery(text.trim());
        }}
      >
        <input
          className="connector-input"
          aria-label={`Find ${source.label} repositories`}
          placeholder={source.placeholder}
          value={text}
          onChange={(e) => setText(e.target.value)}
          autoFocus
        />
        <button className="btn btn-primary" disabled={!text.trim() && !state?.connected}>
          <Icon name="search" s={13} /> Find
        </button>
      </form>
      <AccountBar key={source.id} source={source} state={state} />

      {enabled && found.isFetching && !found.data && (
        <Loading>Looking on {source.label}…</Loading>
      )}
      {enabled && found.isError && <ErrorNote>{errorText(found.error)}</ErrorNote>}
      {!enabled && (
        <div className="repo-list-note">
          Type an account name to see its repositories, or paste a link to one.
        </div>
      )}
      {found.data && enabled && all.length === 0 && (
        <div className="repo-list-note">No repositories here.</div>
      )}
      {all.length > 0 && (
        <>
          <div className="repo-list-head">
            <label className="repo-check">
              <input
                type="checkbox"
                checked={allOn}
                disabled={!open.length}
                onChange={() =>
                  onSelectAll(source.id, open.map((r) => r.full_name), !allOn)
                }
              />
              {shown.length} {shown.length === 1 ? "repository" : "repositories"}
              {found.data.truncated ? " (most recent only)" : ""}
            </label>
            {all.length > 8 && (
              <input
                className="input"
                aria-label="Filter the list"
                placeholder="Filter…"
                value={filter}
                onChange={(e) => setFilter(e.target.value)}
              />
            )}
          </div>
          <div className="repo-list">
            {shown.map((r) => (
              <RepoRow
                key={r.full_name}
                provider={source.id}
                name={r.full_name}
                title={r.full_name}
                added={r.added}
                checked={selected.has(keyOf(source.id, r.full_name))}
                onToggle={onToggle}
              >
                {[
                  r.private && "Private",
                  r.archived && "Archived",
                  r.language,
                  since(r.updated_at),
                  r.description,
                ]
                  .filter(Boolean)
                  .join(" · ") || "Ready to add"}
              </RepoRow>
            ))}
          </div>
        </>
      )}
    </>
  );
};

const LocalPicker = ({ selected, onToggle, onSelectAll }) => {
  const [path, setPath] = React.useState("");
  const [text, setText] = React.useState(null); // null: show the current path
  const folder = useLocalFolder(path);
  const go = (next) => {
    setText(null);
    setPath(next);
  };
  const data = folder.data;
  const here = data?.is_repo && data.path;
  const repos = (data?.entries || []).filter((e) => e.is_repo);
  const folders = (data?.entries || []).filter((e) => !e.is_repo);
  const open = repos.filter((r) => !r.added);
  const allOn = open.length > 0 && open.every((r) => selected.has(keyOf("local", r.path)));

  return (
    <>
      <form
        className="repo-inline"
        onSubmit={(e) => {
          e.preventDefault();
          go((text ?? "").trim() || path);
        }}
      >
        <button
          type="button"
          className="btn repo-up"
          aria-label="Up one folder"
          disabled={data?.parent == null && !folder.isError}
          onClick={() => go(folder.isError ? "" : data.parent)}
        >
          <Icon name="up" s={14} />
        </button>
        <input
          className="connector-input mono"
          aria-label="Folder path"
          placeholder="Choose a location, or paste a folder path"
          value={text ?? data?.path ?? path}
          onChange={(e) => setText(e.target.value)}
        />
        <button className="btn">Open</button>
      </form>

      {folder.isLoading && <Loading>Reading folder…</Loading>}
      {folder.isError && <ErrorNote>{errorText(folder.error)}</ErrorNote>}
      {data && !folder.isError && (
        <>
          {repos.length > 0 && (
            <div className="repo-list-head">
              <label className="repo-check">
                <input
                  type="checkbox"
                  checked={allOn}
                  disabled={!open.length}
                  onChange={() => onSelectAll("local", open.map((r) => r.path), !allOn)}
                />
                {repos.length} Git {repos.length === 1 ? "project" : "projects"} here
              </label>
            </div>
          )}
          <div className="repo-list">
            {here && (
              <RepoRow
                provider="local"
                name={here}
                title="This folder"
                added={data.added}
                checked={selected.has(keyOf("local", here))}
                onToggle={onToggle}
              >
                {here}
              </RepoRow>
            )}
            {repos.map((r) => (
              <RepoRow
                key={r.path}
                provider="local"
                name={r.path}
                title={r.name}
                added={r.added}
                checked={selected.has(keyOf("local", r.path))}
                onToggle={onToggle}
              >
                Git project
              </RepoRow>
            ))}
            {folders.map((f) => (
              <button
                type="button"
                key={f.path}
                className="repo-pick repo-folder"
                onClick={() => go(f.path)}
              >
                <Icon name="folder" s={15} />
                <span className="repo-pick-text">
                  <strong>{f.name}</strong>
                </span>
                <Icon name="caret" s={14} />
              </button>
            ))}
            {!here && !repos.length && !folders.length && (
              <div className="repo-list-note">This folder has no subfolders.</div>
            )}
          </div>
          <p className="connector-safety">
            <Icon name="shield" s={15} /> SelfRepair works on a copy of the last
            commit. Uncommitted changes aren’t scanned.
          </p>
        </>
      )}
    </>
  );
};

const Result = ({ result }) => {
  const { added, failed, scans, queued } = result;
  const none = added.length === 0;
  return (
    <>
      <div className={`connector-result ${none ? "is-error" : ""}`} role="status">
        <span className="connector-result-icon">
          <Icon name={none ? "shield" : "check"} s={27} />
        </span>
        <h3>
          {none
            ? "Nothing was added"
            : `${added.length} ${added.length === 1 ? "repository" : "repositories"} connected`}
        </h3>
        {!none && scans > 0 && queued && <p>The first scan is on its way.</p>}
        {scans > 0 && !queued && (
          <p>
            The scan couldn’t start because the background worker isn’t reachable.
            Start it, then choose Scan.
          </p>
        )}
      </div>
      <div className="repo-result-list">
        {added.map((r) => (
          <div key={r.id}>
            <RepoIcon platform={r.provider} s={14} />
            <span className="truncate">{r.full_name}</span>
            <span className="muted">{r.default_branch}</span>
          </div>
        ))}
        {failed.map((r) => (
          <div key={r.full_name} className="is-failed">
            <Icon name="findings" s={14} />
            <span>
              {r.full_name}
              <small>{r.error}</small>
            </span>
          </div>
        ))}
      </div>
    </>
  );
};

export const RepoWizard = ({ onClose, onDone }) => {
  const sources = useRepoSources();
  const add = useAddRepos();
  const [sourceId, setSourceId] = React.useState(null);
  const [selected, setSelected] = React.useState(() => new Map());
  const [scan, setScan] = React.useState(true);
  const dialogRef = useDialog(onClose);

  const source = SOURCES.find((s) => s.id === sourceId);
  const state = sources.data?.providers.find((p) => p.id === sourceId);
  const step = add.isSuccess ? 2 : source ? 1 : 0;
  const tooMany = selected.size > MAX_ADD;

  const update = (provider, names, on) =>
    setSelected((prev) => {
      const next = new Map(prev);
      for (const name of names) {
        const key = keyOf(provider, name);
        if (on ?? !next.has(key)) next.set(key, { provider, full_name: name });
        else next.delete(key);
      }
      return next;
    });
  const toggle = (provider, name) => update(provider, [name]);

  const restart = () => {
    add.reset();
    setSelected(new Map());
    setSourceId(null);
  };

  return (
    <div
      className="connector-overlay"
      onMouseDown={(e) => {
        if (e.target === e.currentTarget && !selected.size) onClose();
      }}
    >
      <section
        className="connector-dialog repo-wizard"
        role="dialog"
        aria-modal="true"
        aria-labelledby="repo-wizard-title"
        tabIndex={-1}
        ref={dialogRef}
      >
        <header className="connector-dialog-head">
          <div>
            <h2 id="repo-wizard-title">
              {step !== 1
                ? "Connect repositories"
                : source.id === "local"
                  ? "Add local projects"
                  : `Add from ${source.label}`}
            </h2>
            <p className="muted">
              {step === 0 && "Where is your code?"}
              {step === 1 && "Pick what SelfRepair should look after."}
              {step === 2 && "You can manage them from the Repos tab."}
            </p>
          </div>
          <button className="connector-icon-btn" onClick={onClose} aria-label="Close">
            ×
          </button>
        </header>
        <nav className="connector-steps" aria-label="Progress">
          {STEPS.map((label, i) => (
            <div
              key={label}
              className={`connector-step ${i === step ? "is-current" : i < step ? "is-complete" : ""}`}
              aria-current={i === step ? "step" : undefined}
            >
              <span className="connector-step-number">{i < step ? "✓" : i + 1}</span>
              <span>{label}</span>
            </div>
          ))}
        </nav>

        <div className="connector-dialog-body">
          {sources.isLoading && <Loading>Loading…</Loading>}
          {sources.isError && <ErrorNote>{errorText(sources.error)}</ErrorNote>}
          {sources.data && !sources.data.can_manage && (
            <ErrorNote>Only an admin can connect repositories. Ask yours to add them.</ErrorNote>
          )}
          {sources.data?.can_manage && step === 0 && (
            <div className="repo-sources">
              {SOURCES.map((s) => {
                const off = s.id === "local" && !sources.data.local.enabled;
                const account = sources.data.providers.find((p) => p.id === s.id)?.account;
                return (
                  <button
                    key={s.id}
                    className="repo-source"
                    disabled={off}
                    onClick={() => setSourceId(s.id)}
                  >
                    <span className={`repo-source-logo is-${s.id}`}>
                      <RepoIcon platform={s.id} s={22} />
                    </span>
                    <strong>{s.label}</strong>
                    <small>{off ? "Turned off on this server." : s.text}</small>
                    {account && <Pill tone="ok">{account}</Pill>}
                  </button>
                );
              })}
            </div>
          )}
          {step === 1 &&
            (source.id === "local" ? (
              <LocalPicker selected={selected} onToggle={toggle} onSelectAll={update} />
            ) : (
              <CloudPicker
                source={source}
                state={state}
                selected={selected}
                onToggle={toggle}
                onSelectAll={update}
              />
            ))}
          {step === 1 && add.isError && <ErrorNote>{errorText(add.error)}</ErrorNote>}
          {step === 2 && <Result result={add.data} />}
        </div>

        {step === 1 && (
          <footer className="connector-dialog-foot repo-foot">
            <button className="btn" disabled={add.isPending} onClick={() => setSourceId(null)}>
              Back
            </button>
            <label className="repo-check">
              <input type="checkbox" checked={scan} onChange={(e) => setScan(e.target.checked)} />
              Scan right away
            </label>
            <span className="grow" />
            {tooMany && <span className="muted">Up to {MAX_ADD} at a time</span>}
            <button
              className="btn btn-primary"
              disabled={!selected.size || tooMany || add.isPending}
              onClick={() => add.mutate({ items: [...selected.values()], scan })}
            >
              {add.isPending
                ? "Connecting…"
                : selected.size
                  ? `Connect ${selected.size}`
                  : "Connect"}
            </button>
          </footer>
        )}
        {step === 2 && (
          <footer className="connector-dialog-foot">
            <button className="btn" onClick={restart}>
              Add more
            </button>
            <button className="btn btn-primary" onClick={onDone}>
              Go to Repos
            </button>
          </footer>
        )}
      </section>
    </div>
  );
};

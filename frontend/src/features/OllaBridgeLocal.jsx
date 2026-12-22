import React from "react";
import { useMutation, useQuery } from "@tanstack/react-query";

import { connectLocalOllaBridge, detectLocalOllaBridge } from "../api/connections.js";

export const LOCAL_ID = "ollabridge_local";

// Whether OllaBridge is running on this computer. Saves nothing.
export function useLocalOllaBridge(enabled, target = {}) {
  return useQuery({
    queryKey: ["ollabridge-local", target],
    queryFn: () => detectLocalOllaBridge(target),
    enabled,
    retry: false,
    staleTime: 10000,
  });
}

export function OllaBridgeLocalSetup({ existing, onCancel, onConnected }) {
  const [url, setUrl] = React.useState(existing?.base_url || "http://localhost:11435");
  const [apiKey, setApiKey] = React.useState("");
  const [target, setTarget] = React.useState({ base_url: url });
  const [choice, setChoice] = React.useState(existing?.model || "");
  // The key goes in a mutation, not in the query's cache key.
  const auto = useLocalOllaBridge(true, target);
  const withKey = useMutation({ mutationFn: detectLocalOllaBridge });
  const connect = useMutation({ mutationFn: connectLocalOllaBridge, onSuccess: onConnected });

  const found = withKey.data || auto.data;
  const checking = auto.isFetching || withKey.isPending;
  const models = found?.models || [];
  const here = models.filter((m) => m.on_this_computer);
  const elsewhere = models.filter((m) => !m.on_this_computer);
  const model = models.some((m) => m.id === choice) ? choice : here[0]?.id || "";
  const leaves = elsewhere.some((m) => m.id === model);
  const error = connect.error || withKey.error || auto.error;

  function check() {
    connect.reset();
    if (apiKey.trim()) {
      withKey.mutate({ base_url: url, api_key: apiKey.trim() });
      return;
    }
    withKey.reset();
    if (target.base_url === url) auto.refetch();
    else setTarget({ base_url: url });
  }

  function submit(event) {
    event.preventDefault();
    if (found?.status !== "ok") {
      check();
      return;
    }
    connect.mutate({
      base_url: found.base_url,
      model,
      ...(apiKey.trim() ? { api_key: apiKey.trim() } : {}),
    });
  }

  return (
    <form onSubmit={submit}>
      <div className="connector-dialog-body">
        <div className="connector-fields">
          <div className={`ollalocal-state ${found?.status === "ok" ? "is-ok" : ""}`} role="status">
            <span className="ollalocal-dot" />
            <span>{checking ? "Looking for OllaBridge…" : found?.detail || "Not checked yet"}</span>
            <button type="button" className="btn" onClick={check} disabled={checking}>
              Check again
            </button>
          </div>
          {!checking && found?.running === false && (
            <p className="muted">
              Run <code>make start</code> in your OllaBridge folder, then check again.
            </p>
          )}

          <label className="connector-field-label" htmlFor="ollalocal-url">Address</label>
          <input
            id="ollalocal-url"
            className="connector-input"
            value={url}
            onChange={(e) => setUrl(e.target.value)}
            onBlur={() => url !== target.base_url && check()}
            required
          />

          {(found?.needs_key || existing?.has_secret || apiKey) && (
            <>
              <label className="connector-field-label connector-field-gap" htmlFor="ollalocal-key">API key</label>
              <input
                id="ollalocal-key"
                className="connector-input"
                type="password"
                autoComplete="new-password"
                value={apiKey}
                onChange={(e) => setApiKey(e.target.value)}
                placeholder={existing?.has_secret ? "Leave blank to keep the saved key" : "sk-ollabridge-…"}
              />
            </>
          )}

          {models.length > 0 && (
            <>
              <label className="connector-field-label connector-field-gap" htmlFor="ollalocal-model">Model</label>
              <select
                id="ollalocal-model"
                className="connector-input"
                value={model}
                onChange={(e) => setChoice(e.target.value)}
                required
              >
                {!model && <option value="">Pick a model</option>}
                {here.length > 0 && (
                  <optgroup label="On this computer">
                    {here.map((m) => <option key={m.id}>{m.id}</option>)}
                  </optgroup>
                )}
                {elsewhere.length > 0 && (
                  <optgroup label="Through another service">
                    {elsewhere.map((m) => (
                      <option key={m.id} value={m.id}>{m.id} ({m.source})</option>
                    ))}
                  </optgroup>
                )}
              </select>
              <small className={leaves ? "ollalocal-warn" : "muted"}>
                {leaves
                  ? "OllaBridge passes requests for this model to another service, so your code may leave this computer."
                  : "Your code stays on this computer."}
              </small>
            </>
          )}
        </div>
        {error && (
          <p className="connector-error" role="alert">
            {typeof error.detail === "string" ? error.detail : "The check failed. Try again."}
          </p>
        )}
      </div>
      <footer className="connector-dialog-foot">
        <button type="button" className="btn" onClick={onCancel}>Cancel</button>
        <button
          type="submit"
          className="btn btn-primary"
          disabled={checking || connect.isPending || (found?.status === "ok" && !model)}
        >
          {connect.isPending ? "Connecting…" : found?.status === "ok" ? "Connect" : "Check"}
        </button>
      </footer>
    </form>
  );
}

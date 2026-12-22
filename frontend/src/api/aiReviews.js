import { api, qs } from "./client.js";

// `/v1/ai-reviews` — private review drafts. There is no call that posts anything.
const BASE = "/v1/ai-reviews";

export const list = (params) => api(`${BASE}${qs(params)}`);
export const stats = () => api(`${BASE}/stats`);
export const get = (id) => api(`${BASE}/${id}`);
export const history = (id) => api(`${BASE}/${id}/history`);
export const getSettings = (params) => api(`${BASE}/settings${qs(params)}`);
export const saveSettings = (body) => api(`${BASE}/settings`, { method: "PATCH", body });
export const sync = () => api(`${BASE}/sync`, { method: "POST" });
/** `action`: retry, cancel, refresh, read or unread. */
export const act = (id, action, signal) =>
  api(`${BASE}/${id}/${action}`, { method: "POST", signal });
export const saveDraft = (id, markdown) =>
  api(`${BASE}/${id}/draft`, { method: "PATCH", body: { markdown } });
export const resetDraft = (id) => api(`${BASE}/${id}/draft`, { method: "DELETE" });

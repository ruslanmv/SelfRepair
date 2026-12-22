import { api, qs } from "./client.js";

export const listRepos = (params) => api(`/v1/repos${qs(params)}`);
export const getRepo = (id) => api(`/v1/repos/${id}`);
export const getRepoSummary = (id) => api(`/v1/repos/${id}/summary`);
export const getRepoConfig = (id) => api(`/v1/repos/${id}/config`);
export const syncRepos = (body) =>
  api("/v1/repos/sync", { method: "POST", body: body || {} });

// Connecting and managing repositories
export const listRepoSources = () => api("/v1/repos/sources");
export const connectRepoSource = (provider, token) =>
  api(`/v1/repos/sources/${provider}`, { method: "PUT", body: { token } });
export const disconnectRepoSource = (provider) =>
  api(`/v1/repos/sources/${provider}`, { method: "DELETE" });
export const discoverRepos = (params) => api(`/v1/repos/discover${qs(params)}`);
export const browseLocalRepos = (path) => api(`/v1/repos/local${qs({ path })}`);
export const addRepos = (body) => api("/v1/repos", { method: "POST", body });
export const manageRepos = (body) =>
  api("/v1/repos/manage", { method: "POST", body });

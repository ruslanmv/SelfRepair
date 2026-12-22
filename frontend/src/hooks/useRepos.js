import {
  useMutation,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";

import { listJobs } from "../api/jobs.js";
import * as repos from "../api/repos.js";

export function useRepos(params) {
  return useQuery({
    queryKey: ["repos", params],
    queryFn: () => repos.listRepos(params),
    placeholderData: (prev) => prev,
  });
}

export function useRepo(id) {
  return useQuery({
    queryKey: ["repo", id],
    queryFn: () => repos.getRepo(id),
    enabled: Boolean(id),
  });
}

export function useRepoSummary(id) {
  return useQuery({
    queryKey: ["repo-summary", id],
    queryFn: () => repos.getRepoSummary(id),
    enabled: Boolean(id),
  });
}

export function useRepoConfig(id) {
  return useQuery({
    queryKey: ["repo-config", id],
    queryFn: () => repos.getRepoConfig(id),
    enabled: Boolean(id),
  });
}

export function useInvalidateRepo() {
  const qc = useQueryClient();
  return (id) => {
    qc.invalidateQueries({ queryKey: ["repo", id] });
    qc.invalidateQueries({ queryKey: ["repo-summary", id] });
    qc.invalidateQueries({ queryKey: ["repos"] });
  };
}

export function useSyncRepos() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body) => repos.syncRepos(body),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["repos"] });
    },
  });
}

// ---------------------- connecting and managing ----------------------

/** Where repositories can come from. Errors on servers without this feature. */
export function useRepoSources() {
  return useQuery({
    queryKey: ["repo-sources"],
    queryFn: repos.listRepoSources,
    retry: false,
  });
}

export function useDiscoverRepos(provider, q, enabled) {
  return useQuery({
    queryKey: ["repo-discover", provider, q],
    queryFn: () => repos.discoverRepos({ provider, q }),
    enabled,
    retry: false,
  });
}

export function useLocalFolder(path) {
  return useQuery({
    queryKey: ["repo-local", path],
    queryFn: () => repos.browseLocalRepos(path),
    retry: false,
  });
}

export function useRepoSourceToken(provider) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (token) =>
      token
        ? repos.connectRepoSource(provider, token)
        : repos.disconnectRepoSource(provider),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["repo-sources"] });
      qc.removeQueries({ queryKey: ["repo-discover", provider] });
    },
  });
}

function useRepoMutation(mutationFn) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn,
    onSuccess: () => {
      for (const key of [
        "repos",
        "repo-jobs",
        "jobs",
        "dashboard",
        "repo-discover",
        "repo-local",
      ]) {
        qc.invalidateQueries({ queryKey: [key] });
      }
    },
  });
}

export const useAddRepos = () => useRepoMutation(repos.addRepos);
export const useManageRepos = () => useRepoMutation(repos.manageRepos);

const ACTIVE_JOB_STATES = new Set([
  "queued",
  "cloning",
  "analyzing",
  "scanning",
  "planning",
  "repairing",
  "validating",
  "publishing",
]);
export const isActiveJob = (job) => ACTIVE_JOB_STATES.has(job?.state);

/** Latest job per repo id; polls while anything is running. */
export function useLatestRepoJobs() {
  return useQuery({
    queryKey: ["repo-jobs"],
    queryFn: () => listJobs({ limit: 200 }),
    select: (data) => {
      const latest = {};
      for (const job of data.items || []) latest[job.repo_id] ??= job;
      return latest;
    },
    refetchInterval: (q) =>
      (q.state.data?.items || []).some(isActiveJob) ? 4000 : false,
  });
}

export { useMutation };

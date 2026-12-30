import { useInfiniteQuery, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import * as api from "../api/aiReviews.js";
import { isActive } from "../features/aiReviewTools.js";

const FAST = 5_000;
const SLOW = 30_000;

export function useAIReviews(params) {
  return useInfiniteQuery({
    queryKey: ["ai-reviews", "list", params],
    queryFn: ({ pageParam }) => api.list({ ...params, limit: 30, cursor: pageParam }),
    initialPageParam: undefined,
    getNextPageParam: (last) => last.next_cursor || undefined,
    // Update by itself: often while something is being reviewed.
    refetchInterval: (query) =>
      query.state.data?.pages.some((p) => p.items.some((i) => isActive(i.status))) ? FAST : SLOW,
    placeholderData: (previous) => previous,
  });
}

export function useAIReviewStats(enabled = true) {
  return useQuery({
    queryKey: ["ai-reviews", "stats"],
    queryFn: api.stats,
    enabled,
    refetchInterval: (query) => (query.state.data?.reviewing ? FAST : SLOW),
  });
}

export function useAIReview(id) {
  return useQuery({
    queryKey: ["ai-review", id],
    queryFn: () => api.get(id),
    enabled: Boolean(id),
    refetchInterval: (query) => {
      const review = query.state.data;
      return review && (isActive(review.status) || review.is_outdated) ? FAST : SLOW;
    },
  });
}

export function useAIReviewHistory(id, enabled) {
  return useQuery({
    queryKey: ["ai-review", id, "history"],
    queryFn: () => api.history(id),
    enabled,
  });
}

export function useAIReviewSettings() {
  return useQuery({ queryKey: ["ai-review-settings"], queryFn: () => api.getSettings() });
}

/** Also asks the AI service for its models: slower, so only for the dialog. */
export function useAIModels() {
  return useQuery({
    queryKey: ["ai-review-settings", "ai"],
    queryFn: async () => (await api.getSettings({ ai: true })).ai || null,
  });
}

function useRefresh() {
  const qc = useQueryClient();
  return () => {
    qc.invalidateQueries({ queryKey: ["ai-reviews"] });
    qc.invalidateQueries({ queryKey: ["ai-review"] });
  };
}

export function useSaveAIReviewSettings() {
  const qc = useQueryClient();
  const refresh = useRefresh();
  return useMutation({
    mutationFn: api.saveSettings,
    onSuccess: (data) => {
      qc.setQueryData(["ai-review-settings"], data);
      refresh();
    },
  });
}

export function useAIReviewAction() {
  const refresh = useRefresh();
  return useMutation({
    mutationFn: ({ id, action, signal }) => api.act(id, action, signal),
    onSuccess: refresh,
  });
}

export function useSyncAIReviews() {
  const refresh = useRefresh();
  return useMutation({ mutationFn: api.sync, onSettled: refresh });
}

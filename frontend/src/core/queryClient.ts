import { hashKey, QueryClient } from "@tanstack/react-query";
import { requestBranch } from "./branch";

export const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      retry: 1,
      refetchOnWindowFocus: false,
      staleTime: 30_000,
      // The figures of one branch are never shown for another.
      queryKeyHashFn: (key) => hashKey([requestBranch(), key]),
    },
  },
});

/** Queries behind a printed document: always read when the page opens, and again on returning to its tab, so a print
 *  never uses print settings (or a bill) older than the last save. */
export const FRESH_PRINT = { staleTime: 0, gcTime: 0, refetchOnWindowFocus: true } as const;

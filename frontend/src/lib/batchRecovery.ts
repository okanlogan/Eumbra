import { ApiError } from "./api";

/** A temporary polling failure never invalidates a persisted job handle. */
export function pollingRetryMs(error: unknown, failures: number): number | null {
  if (error instanceof ApiError && (error.status === 404 || error.status === 410)) return null;
  return Math.min(5000, 750 * 2 ** Math.min(failures, 3));
}

// A lost POST response may already have started the run. Only a rejected
// preview token makes re-submitting the job safe.
export function isExpiredPreview(error: unknown): boolean {
  return error instanceof ApiError && error.status === 404 && /^Dataset preview expired\b/i.test(error.message);
}

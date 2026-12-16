import { ApiError } from "./api";
import { isExpiredPreview, pollingRetryMs } from "./batchRecovery";

for (const error of [new TypeError("network"), new Error("404"), new ApiError(503, "busy"), new ApiError(429, "slow down")]) {
  if (pollingRetryMs(error, 0) !== 750 || pollingRetryMs(error, 1) !== 1500 || pollingRetryMs(error, 10) !== 5000) {
    throw new Error("Batch polling should retry with a capped backoff");
  }
  if (isExpiredPreview(error)) throw new Error("Ambiguous start errors must not resubmit a batch");
}
for (const status of [404, 410]) {
  const missing = new ApiError(status, "Job not found");
  if (pollingRetryMs(missing, 0) !== null || isExpiredPreview(missing)) throw new Error("Incorrect job expiration handling");
}
if (!isExpiredPreview(new ApiError(404, "Dataset preview expired; load the dataset again"))) {
  throw new Error("A confirmed expired preview should be recoverable");
}

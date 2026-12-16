import { mergeBatchDelta } from "./batchPolling";
import type { BatchDelta, PairResult } from "../types/api";

function check(ok: boolean, name: string): asserts ok {
  if (!ok) throw new Error("Batch polling: " + name);
}

const b = { pair_id: "B" } as PairResult;
const a = { pair_id: "A" } as PairResult;
const first: BatchDelta = {
  job_id: "run", source_label: "test", status: "running", total: 2,
  result_start: 0, next_cursor: 1, completed: 1, current_item: "B",
  unpaired: ["extra"], ignored: [], results: [b], error: null, created_at: 1, finished_at: null,
};
const start = mergeBatchDelta(null, first);
check(start?.results[0] === b, "first result");
const heartbeat: BatchDelta = { ...first, result_start: 1, unpaired: undefined, results: [] };
const idle = mergeBatchDelta(start, heartbeat);
check(idle?.results === start.results && idle.unpaired[0] === "extra", "stable idle references");
const next: BatchDelta = { ...heartbeat, results: [a], completed: 2, next_cursor: 2 };
const running = mergeBatchDelta(idle, next);
check(running?.results[0] === b && running.results[1] === a, "append without replacing previous rows");
check(mergeBatchDelta(running, next) === null, "reject duplicate or stale cursors");
check(mergeBatchDelta(null, next) === null, "reconnect without prefix");
check(mergeBatchDelta(start, { ...next, job_id: "new" }) === null, "isolate jobs");
const terminal: BatchDelta = { ...next, status: "completed", result_order: [1, 0] };
for (const result of [
  mergeBatchDelta(idle, terminal),
  mergeBatchDelta(running, { ...terminal, result_start: 2, results: [] }),
  mergeBatchDelta(null, { ...terminal, result_start: 0, results: [b, a] }),
]) {
  check(result?.results[0] === a && result.results[1] === b, "terminal order across late and fresh polls");
}

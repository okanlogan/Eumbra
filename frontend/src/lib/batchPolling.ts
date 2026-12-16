import type { BatchDelta, BatchJob } from "../types/api";

/** Merge only contiguous responses. A missing prefix requires a new poll from zero. */
export function mergeBatchDelta(previous: BatchJob | null, update: BatchDelta): BatchJob | null {
  const { result_start: start, next_cursor: cursor, result_order: order, results: rows, ...job } = update;
  if (start !== 0 && (previous?.job_id !== job.job_id || previous.results.length !== start)) return null;
  if (cursor !== job.completed || start + rows.length !== cursor) return null;
  const prefix = previous?.job_id === job.job_id ? previous.results : undefined;
  const log = prefix?.length === start ? (rows.length ? prefix.concat(rows) : prefix) : rows;
  if (order && (order.length !== cursor || order.some(i => !log[i]) || new Set(order).size !== cursor)) return null;
  return {
    ...job,
    unpaired: job.unpaired ?? previous?.unpaired ?? [],
    ignored: job.ignored ?? previous?.ignored ?? [],
    results: order ? order.map(i => log[i]) : log,
  };
}

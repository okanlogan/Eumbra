"""Background job runner for batch structural analysis."""

from __future__ import annotations

import math
import statistics
import threading
import time
import uuid
from concurrent.futures import CancelledError, Future, ThreadPoolExecutor, as_completed
from dataclasses import asdict, dataclass, field, replace
from pathlib import Path
from typing import Any, Callable

from ..config import AppConfig, get_jobs_dir, load_config
from .matcher import MatchReport, StructurePair


@dataclass
class ChainResult:
    """Metrics for a single mapped Model -> Native chain pair."""

    model_chain: str
    native_chain: str
    tm_score: float | None = None
    rmsd: float | None = None
    lddt: float | None = None
    aligned_ca: int = 0
    native_sasa: float | None = None
    model_sasa: float | None = None
    auto_paired: bool = False
    completed_by: str = ""
    # USalign structural core for this chain pair: residues aligned and their RMSD (aligned subset only;
    # `rmsd` above is over ALL sequence-equivalent C-alpha pairs after an independent Kabsch fit).
    tm_aligned_len: int = 0
    tm_core_rmsd: float | None = None
    pruned_rmsd: float | None = None
    pruned_ca: int = 0


@dataclass
class ChainRMSDResult:
    """Per-chain RMSD metrics under the dedicated RMSD-optimal chain mapping."""

    model_chain: str
    native_chain: str
    rmsd: float | None = None
    lddt: float | None = None
    pruned_rmsd: float | None = None
    pruned_ca: int = 0
    aligned_ca: int = 0


@dataclass
class ViewerPairCache:
    """Cached superposition transforms and structures for instant Batch -> Fovea 3D loading."""

    complex_tm_transform: tuple[Any, Any] | None = None
    complex_rmsd_transform: tuple[Any, Any] | None = None
    chain_transforms: dict[tuple[str, str], tuple[Any, Any]] = field(default_factory=dict)
    native_structure: Any | None = None
    model_structure: Any | None = None
    native_warnings: list[str] = field(default_factory=list)
    model_warnings: list[str] = field(default_factory=list)
    superposed_payloads: dict[tuple[str, str, str | None, str | None], dict[str, Any]] = field(
        default_factory=dict
    )


@dataclass
class PairResult:
    """Complete analysis result for one Native vs Model complex."""

    pair_id: str
    category: str
    pdb_id: str
    native_path: str
    model_path: str
    status: str = "ok"  # "ok" | "error"
    error: str | None = None
    warnings: list[str] = field(default_factory=list)

    chain_count: int = 0
    complex_tm: float | None = None
    per_chain_tm_mean: float | None = None
    per_chain_tm_list: str = ""

    complex_rmsd: float | None = None
    complex_pruned_rmsd: float | None = None
    complex_pruned_ca: int = 0
    complex_aligned_ca: int = 0
    per_chain_rmsd_mean: float | None = None
    per_chain_rmsd_list: str = ""
    rmsd_engine: str = "eumbra_kabsch_f64"

    complex_lddt: float | None = None
    per_chain_lddt_mean: float | None = None
    per_chain_lddt_list: str = ""
    # Coverage and counts behind complex_lddt (engines/lddt.py, ComplexLDDTResult.summary)
    lddt_detail: dict[str, Any] | None = None

    native_complex_sasa: float | None = None
    model_complex_sasa: float | None = None
    native_per_chain_sasa_mean: float | None = None
    model_per_chain_sasa_mean: float | None = None
    native_interface_sasa: float | None = None
    model_interface_sasa: float | None = None
    native_norm_interface_sasa: float | None = None
    sasa_engine: str = "biopython"

    chain_mapping: str = ""
    tm_chain_mapping: str = ""
    rmsd_chain_mapping: str = ""
    mappings_diverge: bool = False
    # Provenance of both chain maps: objective, method, proven optimum, equivalents, transform (core/analyzer.py)
    mapping_detail: dict[str, Any] | None = None
    chains: list[ChainResult] = field(default_factory=list)
    rmsd_chains: list[ChainRMSDResult] = field(default_factory=list)
    # 2D chain-centroid schematic (core/topology.py): status, swaps, native/model projected centroids
    topology: dict[str, Any] | None = None
    elapsed_sec: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class BatchJob:
    """State of a batch analysis job."""

    job_id: str
    source_label: str
    work_dir: Path
    status: str = "queued"  # queued | running | completed | failed | cancelled
    total: int = 0
    completed: int = 0
    current_item: str = ""
    unpaired: list[str] = field(default_factory=list)
    ignored: list[str] = field(default_factory=list)
    results: list[PairResult] = field(default_factory=list)
    error: str | None = None
    created_at: float = field(default_factory=time.time)
    started_at: float | None = None
    finished_at: float | None = None
    metrics: list[str] = field(default_factory=lambda: ["tm", "rmsd", "lddt", "sasa"])
    cancel_requested: bool = False
    _futures: list[Future] = field(default_factory=list, repr=False)
    _source_indices: list[int] = field(default_factory=list, repr=False)
    _completion_log: list[PairResult] | None = field(default=None, repr=False)
    _result_order: list[int] | None = field(default=None, repr=False)

    def ordered_results(self) -> list[PairResult]:
        if not self._source_indices:
            return list(self.results)
        return [self.results[i] for i in sorted(range(len(self.results)), key=self._source_indices.__getitem__)]

    def finalize_results(self) -> None:
        # The completion log keeps cursors valid across the terminal transition.
        # Only references are retained, never copies of nested pair/chain data.
        self._completion_log = self.results
        self._result_order = sorted(range(len(self.results)), key=self._source_indices.__getitem__)
        self.results = [self.results[i] for i in self._result_order]
        self._source_indices.clear()
        self._futures.clear()

    def progress(self) -> dict[str, Any]:
        now = self.finished_at or time.time()
        elapsed = (now - self.started_at) if self.started_at else 0.0
        eta = None
        if self.status == "running" and self.completed > 0 and self.total > self.completed:
            eta = round(elapsed / self.completed * (self.total - self.completed), 1)
        return {"elapsed_sec": round(elapsed, 1), "eta_sec": eta}

    def to_dict(self, since: int | None = None) -> dict[str, Any]:
        """Serialize a snapshot. Deltas always use completion order, even after sorting."""
        results = self.results
        extra: dict[str, Any] = {}
        if since is None:
            extra["summary"] = summarize_results(results)
        else:
            log = self._completion_log if self._completion_log is not None else results
            # A cursor ahead of the server must restart rather than skip rows.
            start = since if 0 <= since <= self.completed else 0
            results = log[start:self.completed]
            extra.update(result_start=start, next_cursor=self.completed)
            if self.status not in {"queued", "running"}:
                extra["result_order"] = self._result_order
                extra["summary"] = summarize_results(self.results)
        if since is None or extra["result_start"] == 0:
            extra.update(unpaired=self.unpaired, ignored=self.ignored)
        return {
            "job_id": self.job_id,
            "source_label": self.source_label,
            "status": self.status,
            "total": self.total,
            "completed": self.completed,
            "current_item": self.current_item,
            "results": [r.to_dict() for r in results],
            **extra,
            "metrics": list(self.metrics),
            "error": self.error,
            "created_at": self.created_at,
            "started_at": self.started_at,
            "finished_at": self.finished_at,
            **self.progress(),
        }


def _stats(values: list[float]) -> dict[str, Any] | None:
    vals = [float(v) for v in values if v is not None and math.isfinite(float(v))]
    if not vals:
        return None
    return {
        "n": len(vals),
        "mean": round(statistics.fmean(vals), 4),
        "median": round(statistics.median(vals), 4),
        "std": round(statistics.stdev(vals), 4) if len(vals) > 1 else 0.0,
        "min": round(min(vals), 4),
        "max": round(max(vals), 4),
    }


def summarize_results(results: list["PairResult"]) -> dict[str, Any]:
    """Batch-level KPIs: counts plus mean/median/std/min/max of the headline metrics."""
    ok = [r for r in results if r.status == "ok"]
    dsasa = [
        r.model_interface_sasa - r.native_interface_sasa
        for r in ok
        if r.model_interface_sasa is not None and r.native_interface_sasa is not None
    ]
    by_category: dict[str, dict[str, Any]] = {}
    for cat in sorted({r.category for r in results}):
        rows = [r for r in ok if r.category == cat]
        by_category[cat] = {
            "pairs": sum(1 for r in results if r.category == cat),
            "ok": len(rows),
            "complex_tm": _stats([r.complex_tm for r in rows]),
            "complex_rmsd": _stats([r.complex_rmsd for r in rows]),
            "complex_lddt": _stats([r.complex_lddt for r in rows]),
        }
    return {
        "pairs": len(results),
        "succeeded": len(ok),
        "failed": len(results) - len(ok),
        "with_warnings": sum(1 for r in ok if r.warnings),
        "complex_tm": _stats([r.complex_tm for r in ok]),
        "complex_rmsd": _stats([r.complex_rmsd for r in ok]),
        "complex_lddt": _stats([r.complex_lddt for r in ok]),
        "interface_dsasa": _stats(dsasa),
        "by_category": by_category,
    }


PairAnalyzerFn = Callable[[StructurePair, Path, AppConfig], PairResult]


MAX_VIEWER_STRUCT_CACHE = 24


class JobManager:
    """In-memory registry and executor for batch analysis jobs."""

    def __init__(self) -> None:
        self._jobs: dict[str, BatchJob] = {}
        self._viewer_cache: dict[tuple[str, str], ViewerPairCache] = {}
        self._viewer_struct_lru: list[tuple[str, str]] = []
        self._lock = threading.RLock()

    def create_work_dir(self, job_id: str | None = None) -> tuple[str, Path]:
        jid = job_id or uuid.uuid4().hex[:12]
        work_dir = get_jobs_dir() / jid
        work_dir.mkdir(parents=True, exist_ok=True)
        return jid, work_dir

    def get_job(self, job_id: str) -> BatchJob | None:
        with self._lock:
            return self._jobs.get(job_id)

    def snapshot(self, job_id: str, since: int | None = None) -> BatchJob | None:
        """Freeze progress and the matching rows together, serialize outside the lock."""
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None:
                return None
            # The running list is append-only and never sorted in place. A delta
            # can safely slice up to the captured completed count without a copy.
            return replace(job, results=job.ordered_results() if since is None else job.results,
                           _source_indices=[], _futures=[])

    def get_pair(self, job_id: str, pair_id: str) -> PairResult | None:
        job = self.get_job(job_id)
        if not job:
            return None
        for r in job.results:
            if r.pair_id == pair_id:
                return r
        return None

    def set_viewer_cache(self, job_id: str, pair_id: str, cache: ViewerPairCache) -> None:
        key = (job_id, pair_id)
        with self._lock:
            self._viewer_cache[key] = cache
            if key in self._viewer_struct_lru:
                self._viewer_struct_lru.remove(key)
            if cache.native_structure is not None or cache.model_structure is not None:
                self._viewer_struct_lru.append(key)
                while len(self._viewer_struct_lru) > MAX_VIEWER_STRUCT_CACHE:
                    old_key = self._viewer_struct_lru.pop(0)
                    old = self._viewer_cache.get(old_key)
                    if old is not None:
                        old.native_structure = None
                        old.model_structure = None
                        old.superposed_payloads.clear()

    def get_viewer_cache(self, job_id: str, pair_id: str) -> ViewerPairCache | None:
        key = (job_id, pair_id)
        with self._lock:
            cache = self._viewer_cache.get(key)
            if cache is not None and (cache.native_structure is not None or cache.model_structure is not None):
                if key in self._viewer_struct_lru:
                    self._viewer_struct_lru.remove(key)
                self._viewer_struct_lru.append(key)
            return cache

    def submit_batch(
        self,
        *,
        job_id: str,
        work_dir: Path,
        source_label: str,
        match_report: MatchReport,
        analyzer: PairAnalyzerFn,
        run_async: bool = True,
        metrics: list[str] | None = None,
    ) -> BatchJob:
        job = BatchJob(
            job_id=job_id,
            source_label=source_label,
            work_dir=work_dir,
            status="queued",
            total=len(match_report.pairs),
            unpaired=list(match_report.unpaired),
            ignored=list(match_report.ignored),
        )
        if metrics is not None:
            job.metrics = list(metrics)
        with self._lock:
            self._jobs[job_id] = job

        if run_async:
            t = threading.Thread(
                target=self._run_job,
                args=(job, match_report.pairs, analyzer),
                daemon=True,
                name=f"eumbra-job-{job_id}",
            )
            t.start()
        else:
            self._run_job(job, match_report.pairs, analyzer)
        return job

    def _run_job(
        self,
        job: BatchJob,
        pairs: list[StructurePair],
        analyzer: PairAnalyzerFn,
    ) -> None:
        cfg = load_config()
        with self._lock:
            job.status = "running"
            job.started_at = time.time()
            if not pairs:
                job.status = "completed"
                job.finished_at = time.time()
                return

        workers = min(cfg.resolved_worker_count(), max(1, len(pairs)))

        try:
            with ThreadPoolExecutor(max_workers=workers) as pool:
                future_to_idx = {}
                for idx, pair in enumerate(pairs):
                    pair_tmp = job.work_dir / "pairs" / pair.pair_id
                    pair_tmp.mkdir(parents=True, exist_ok=True)
                    fut = pool.submit(self._safe_analyze, analyzer, pair, pair_tmp, cfg)
                    future_to_idx[fut] = (idx, pair)
                with self._lock:
                    job._futures = list(future_to_idx)
                    if job.cancel_requested:  # cancelled before the pool started
                        for f in job._futures:
                            f.cancel()

                for fut in as_completed(future_to_idx):
                    idx, pair = future_to_idx[fut]
                    try:
                        res = fut.result()
                    except CancelledError:
                        continue
                    vc = getattr(res, "_viewer_cache", None)
                    if isinstance(vc, ViewerPairCache):
                        self.set_viewer_cache(job.job_id, res.pair_id, vc)
                        delattr(res, "_viewer_cache")
                    with self._lock:
                        job.results.append(res)
                        job._source_indices.append(idx)
                        job.completed += 1
                        job.current_item = f"{pair.category}/{pair.pdb_id}"

            with self._lock:
                job.finalize_results()
                job.status = "cancelled" if job.cancel_requested and job.completed < job.total else "completed"
                job.current_item = ""
                job.finished_at = time.time()
        except Exception as exc:
            with self._lock:
                job.finalize_results()
                job.status = "failed"
                job.error = str(exc)
                job.finished_at = time.time()

    def cancel_job(self, job_id: str) -> BatchJob | None:
        """Stop a running batch: pairs already being analysed finish, queued pairs are skipped."""
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None:
                return None
            if job.status in {"queued", "running"}:
                job.cancel_requested = True
                for f in job._futures:
                    f.cancel()
            return job

    @staticmethod
    def _safe_analyze(
        analyzer: PairAnalyzerFn,
        pair: StructurePair,
        pair_tmp: Path,
        cfg: AppConfig,
    ) -> PairResult:
        t0 = time.perf_counter()
        try:
            res = analyzer(pair, pair_tmp, cfg)
            res.elapsed_sec = round(time.perf_counter() - t0, 3)
            return res
        except Exception as exc:
            return PairResult(
                pair_id=pair.pair_id,
                category=pair.category,
                pdb_id=pair.pdb_id,
                native_path=str(pair.native_path),
                model_path=str(pair.model_path),
                status="error",
                error=str(exc),
                elapsed_sec=round(time.perf_counter() - t0, 3),
            )


JOB_MANAGER = JobManager()

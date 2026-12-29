"""Measure one selected embedding workload and estimate remaining input work.

Spec: docs/common/process/internal_embedding_guide.md.
Cycle: selected nonempty input → measured batches → approximate remaining time.
LLM calls: 0. This module loads no model and connects to no database.
"""
from __future__ import annotations

import math
from contextlib import contextmanager
import threading
import time


def format_tdoc_progress(*, total, uploaded, existing, empty, failed, elapsed):
    """Estimate only this selected TDoc load using its observed upload rate."""
    counts = (f"  선택한 기고문 적재 · 전체 {total}청크 · 신규 {uploaded} · 기존 {existing}"
              f" · 빈 본문 {empty} · 임베딩 실패 {failed}")
    if failed:
        return counts + " · 실패 확인 후 시간 재산정"
    if not uploaded or elapsed <= 0:
        return counts + " · 처리 속도 관측 대기"
    # The resume lookup covers the entire selection, including later batches.
    remaining = total - existing - empty - uploaded
    if remaining <= 0:
        return counts
    rate = uploaded / elapsed
    seconds = remaining / rate
    estimate = "1분 미만" if seconds < 60 else f"약 {seconds / 60:.0f}분"
    return counts + f" · {rate:.3g} 포인트/초 · 이 단계 남은 시간 {estimate}"


class EmbeddingProgress:
    """Use observed characters and embedding time for a local, approximate ETA.

    Initialization, embedding, configured rest and uploads have separate timers.
    Character length is an input
    proxy; it does not represent tokenizer counts or a measured total-run ETA.
    """

    def __init__(self, chunks, *, existing_ids, point_id, text_of, clock=None,
                 report=None, report_interval_seconds=30.0):
        if not math.isfinite(report_interval_seconds) or report_interval_seconds <= 0:
            raise ValueError("report_interval_seconds must be finite and positive")
        self.clock = time.monotonic if clock is None else clock
        self.report = report
        self.report_interval_seconds = report_interval_seconds
        self.total_chunks = self.pending_chunks = self.pending_characters = 0
        self.resumed_chunks = self.empty_chunks = 0
        for chunk in chunks:
            self.total_chunks += 1
            if point_id(chunk) in existing_ids:
                self.resumed_chunks += 1
                continue
            text = text_of(chunk).strip()
            if not text:
                self.empty_chunks += 1
                continue
            self.pending_chunks += 1
            self.pending_characters += len(text)
        self.attempted_chunks = self.input_characters = 0
        self.completed_characters = self.active_chunks = 0
        self.embedded_chunks = self.failed_chunks = self.uploaded_chunks = 0
        self.embedding_seconds = self.upload_seconds = self.rest_seconds = 0.0
        self.embedding_with_rest_seconds = 0.0
        self.initialization_seconds = None
        self.initialization_failed = self.upload_failed = False
        self.embedding_cycle_failed = False
        self.phase = "waiting"
        self.phase_started = None

    def _notify(self):
        if self.report is not None:
            self.report(self.format_line())

    def _set_phase(self, phase):
        self.phase, self.phase_started = phase, self.clock()
        self._notify()

    @contextmanager
    def _reporting(self):
        """Report elapsed work while the caller keeps encoding on its own thread.

        The optional reporter only reads counters and writes progress. Its event
        stops and joins it on success, failure and interruption; it never outlives
        an embedding/upload call. Logging failures propagate after work returns.
        """
        if self.report is None:
            yield
            return
        stopped, errors = threading.Event(), []

        def heartbeat():
            try:
                while not stopped.wait(self.report_interval_seconds):
                    self._notify()
            except Exception as error:
                errors.append(error)

        reporter = threading.Thread(target=heartbeat, name="embedding-progress", daemon=True)
        reporter.start()
        try:
            yield
        finally:
            stopped.set()
            reporter.join()
        if errors:
            raise errors[0]

    def embed(self, texts, call, *, initialize, around=None, rest_ratio=0.0):
        """Time initialization and encoding inside the original resting wrapper.

        Rest remains proportional to the whole first call, including its lazy
        initialization. ETA applies the configured rest ratio to measured
        embedding time; it excludes initialization and its first-call rest.
        """
        if not texts:
            return call()
        if not math.isfinite(rest_ratio) or rest_ratio < 0:
            raise ValueError("rest_ratio must be finite and nonnegative")

        def measured():
            if self.initialization_seconds is None:
                started = self.clock()
                self._set_phase("initializing")
                try:
                    initialize()
                except BaseException:
                    self.initialization_failed = True
                    raise
                finally:
                    self.initialization_seconds = self.clock() - started
            started = self.clock()
            self.attempted_chunks += len(texts)
            self.input_characters += sum(len(text) for text in texts)
            self.active_chunks = len(texts)
            self._set_phase("encoding")
            try:
                vectors = call()
                if len(vectors) != len(texts):
                    self.failed_chunks += len(texts)
                else:
                    failed = sum(vector is None for vector in vectors)
                    self.failed_chunks += failed
                    self.embedded_chunks += len(texts) - failed
                    self.completed_characters += sum(len(text) for text, vector in zip(texts, vectors)
                                                     if vector is not None)
                return vectors
            except BaseException:
                self.failed_chunks += len(texts)
                raise
            finally:
                elapsed = self.clock() - started
                self.embedding_seconds += elapsed
                self.embedding_with_rest_seconds += elapsed * (1 + rest_ratio)
                self.active_chunks = 0
                self._set_phase("failed" if self.failed_chunks else
                                "resting" if around is not None and rest_ratio > 0 else "encoded")

        initial_time = self.initialization_seconds or 0.0
        embedding_time = self.embedding_seconds
        started = self.clock()
        try:
            with self._reporting():
                return measured() if around is None else around(measured)
        except BaseException:
            self.embedding_cycle_failed = True
            raise
        finally:
            embedding_time = self.embedding_seconds - embedding_time
            initialization_time = (self.initialization_seconds or 0.0) - initial_time
            if around is not None and rest_ratio > 0:
                self.rest_seconds += max(0.0, self.clock() - started - initialization_time - embedding_time)
            final_phase = "failed" if self.embedding_cycle_failed or self.failed_chunks else "encoded"
            if self.phase != final_phase:
                self._set_phase(final_phase)

    def upload(self, points, call):
        """Count uploaded points only after the original upload returns."""
        started = self.clock()
        try:
            with self._reporting():
                self.active_chunks = len(points)
                self._set_phase("uploading")
                result = call()
                self.uploaded_chunks += len(points)
                return result
        except BaseException:
            self.upload_failed = True
            raise
        finally:
            self.upload_seconds += self.clock() - started
            self.active_chunks = 0
            self._set_phase("failed" if self.upload_failed else "uploaded")

    def snapshot(self):
        remaining = max(0, self.pending_characters - self.completed_characters)
        failed = (self.failed_chunks or self.initialization_failed or self.upload_failed
                  or self.embedding_cycle_failed)
        if failed:
            eta, reason = None, "failure_requires_review"
        elif self.phase == "resting":
            eta, reason = None, "configured_rest_in_progress"
        elif not remaining:
            eta, reason = 0.0, "selected_embedding_input_processed"
        elif not self.completed_characters or self.embedding_seconds <= 0:
            eta, reason = None, "embedding_observation_pending"
        else:
            eta, reason = remaining * self.embedding_with_rest_seconds / self.completed_characters, "character_length_proportional"
        return {"total_chunks": self.total_chunks, "pending_chunks": self.pending_chunks,
                "resumed_chunks": self.resumed_chunks, "empty_chunks": self.empty_chunks,
                "attempted_chunks": self.attempted_chunks, "embedded_chunks": self.embedded_chunks,
                "failed_chunks": self.failed_chunks, "uploaded_chunks": self.uploaded_chunks,
                "pending_characters": self.pending_characters, "input_characters": self.input_characters,
                "completed_characters": self.completed_characters,
                "remaining_characters": remaining, "initialization_seconds": self.initialization_seconds,
                "phase": self.phase, "active_chunks": self.active_chunks,
                "phase_elapsed_seconds": (0.0 if self.phase_started is None else
                                          max(0.0, self.clock() - self.phase_started)),
                "embedding_seconds": self.embedding_seconds, "rest_seconds": self.rest_seconds,
                "embedding_with_rest_seconds": self.embedding_with_rest_seconds,
                "upload_seconds": self.upload_seconds,
                "initialization_failed": self.initialization_failed, "upload_failed": self.upload_failed,
                "embedding_cycle_failed": self.embedding_cycle_failed,
                "eta_embedding_seconds": eta, "eta_basis": reason,
                "eta_scope": "selected_remaining_embedding_including_configured_rest"}

    def format_line(self):
        row = self.snapshot()
        eta = row["eta_embedding_seconds"]
        estimate = "관측 대기" if eta is None else f"대략 {eta:.0f}초 (문자 길이 비례)"
        if row["eta_basis"] == "failure_requires_review":
            estimate = "실패 확인 후 재산정"
        initialization = ("관측 대기" if self.initialization_seconds is None else
                          f"{self.initialization_seconds:.1f}초")
        phases = {"waiting": "처리 대기", "initializing": "모델 초기화 중", "encoding": "임베딩 계산 중",
                  "resting": "계산 후 휴식 중", "encoded": "임베딩 계산 종료", "uploading": "업로드 중",
                  "uploaded": "업로드 완료", "failed": "실패 확인 필요"}
        return (f"진행: {phases[self.phase]} ({row['phase_elapsed_seconds']:.0f}초 경과"
                f" · 진행 중 {self.active_chunks}청크)"
                f" | 적재 {self.uploaded_chunks} · 재개 {self.resumed_chunks} · 빈 본문 {self.empty_chunks}"
                f" · 임베딩 실패 {self.failed_chunks} / 선택 {self.total_chunks}청크"
                f" | 임베딩 완료 본문 {self.completed_characters}/{self.pending_characters}자"
                f" · 모델 초기화 {initialization} · 임베딩 {self.embedding_seconds:.1f}초"
                f" · 휴식 {self.rest_seconds:.1f}초"
                f" · 업로드 {self.upload_seconds:.1f}초 | 남은 임베딩 {estimate}")

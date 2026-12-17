"""대량 임베딩 배치가 끝나면 GPU 사용 시간에 비례해 대기한다.

소량 검증과 업무 구축의 기본 대기 비율은 CUDA에서 0.5, CPU에서 0이다.
업무 구축은 SPECTRA_GPU_REST로 비율을 지정할 수 있다. 검색 질의에는 적용하지 않는다.
"""

from __future__ import annotations

from functools import lru_cache
import math
import os
import time


def default_rest_ratio(cuda_available: bool) -> float:
    return 0.5 if cuda_available else 0


@lru_cache(maxsize=1)
def rest_ratio() -> float:
    """첫 배치에서 한 번만 결정한다. 계획 확인이나 모듈 로딩 중에는 CUDA를 초기화하지 않는다."""
    configured = os.environ.get("SPECTRA_GPU_REST")
    if configured is not None:
        ratio = float(configured)
        if not math.isfinite(ratio) or ratio < 0:
            raise ValueError("SPECTRA_GPU_REST는 0 이상의 유한한 수여야 합니다")
        return ratio
    if os.environ.get("SPECTRA_INSTALL_PROFILE") == "cpu":
        return 0
    import torch
    return default_rest_ratio(torch.cuda.is_available())


# 명시한 값은 적재기가 컬렉션을 만들기 전에 검증한다. CUDA 감지는 첫 배치로 미룬다.
if "SPECTRA_GPU_REST" in os.environ:
    rest_ratio()


def rested(fn, *args, **kwargs):
    """배치가 성공하면 실행 시간에 대기 비율을 곱한 만큼 쉬고 결과를 반환한다."""
    ratio = rest_ratio()
    if ratio == 0:
        return fn(*args, **kwargs)
    started = time.monotonic()
    out = fn(*args, **kwargs)
    time.sleep((time.monotonic() - started) * ratio)
    return out

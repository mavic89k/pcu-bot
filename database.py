# database.py

import logging
from time import perf_counter

import httpx
from server_logging import elapsed_ms, log_event
import config as config

# =============================================================================
# [공지사항 DB] Firebase 저장소 관리
# =============================================================================
def _fetch_notice_db() -> tuple[int, dict | None]:
    url = f"{config.FIREBASE_DB_URL.rstrip('/')}/notices.json"
    response = httpx.get(url, params={"auth": config.FIREBASE_SECRET}, timeout=5.0)
    response.raise_for_status()
    data = response.json()
    if data is not None and not isinstance(data, dict):
        raise ValueError("Unexpected notice database response")
    return response.status_code, data


# 호출부는 빈 DB({})를 첫 조회로 처리하고, 실패(None)면 비교와 발송을 중단합니다.
def load_notice_db() -> dict | None:
    """Firebase에서 최신 공지 번호 데이터를 불러옵니다."""
    started = perf_counter()
    try:
        _, data = _fetch_notice_db()
        return data or {}
    except (httpx.HTTPError, httpx.InvalidURL, ValueError) as error:
        log_event("공지 DB 조회", "실패", elapsed=elapsed_ms(started),
                  response=error.response.status_code if isinstance(error, httpx.HTTPStatusError) else None,
                  detail=f"오류 {type(error).__name__}", level=logging.WARNING)
        return None

# 호출부가 게시판별 상태를 메모리에서 모으고, 이 함수는 /notices 전체를 PUT으로 저장합니다.
def save_notice_db(data: dict):
    """Firebase에 갱신된 공지 번호 데이터를 덮어씁니다."""
    started = perf_counter()
    try:
        url = f"{config.FIREBASE_DB_URL.rstrip('/')}/notices.json"
        resp = httpx.put(url, params={"auth": config.FIREBASE_SECRET}, json=data, timeout=5.0)
        resp.raise_for_status()
        log_event("공지 DB 저장", "완료", response=resp.status_code, elapsed=elapsed_ms(started))
    except (httpx.HTTPError, httpx.InvalidURL) as error:
        log_event("공지 DB 저장", "실패", elapsed=elapsed_ms(started),
                  response=error.response.status_code if isinstance(error, httpx.HTTPStatusError) else None,
                  detail=f"오류 {type(error).__name__}", level=logging.WARNING)

# (True, None)은 발송 기록이 없는 상태이고, (False, None)은 조회 자체가 실패한 상태입니다.
def load_next_meal_alert() -> tuple[bool, str | None]:
    """미발송 상태와 조회 실패를 구분합니다."""
    started = perf_counter()
    try:
        url = f"{config.FIREBASE_DB_URL.rstrip('/')}/next_meal_alert.json"
        response = httpx.get(url, params={"auth": config.FIREBASE_SECRET}, timeout=5.0)
        response.raise_for_status()
        data = response.json()
        if data is None or isinstance(data, str):
            return True, data
    except (httpx.HTTPError, httpx.InvalidURL, ValueError) as error:
        log_event("다음 주 식단 DB 조회", "실패", elapsed=elapsed_ms(started),
                  response=error.response.status_code if isinstance(error, httpx.HTTPStatusError) else None,
                  detail=f"오류 {type(error).__name__}", level=logging.WARNING)
        return False, None
    log_event("다음 주 식단 DB 조회", "실패", elapsed=elapsed_ms(started),
              detail="응답 형식 오류", level=logging.WARNING)
    return False, None


def save_next_meal_alert(week: str) -> None:
    started = perf_counter()
    try:
        url = f"{config.FIREBASE_DB_URL.rstrip('/')}/next_meal_alert.json"
        response = httpx.put(url, params={"auth": config.FIREBASE_SECRET}, json=week, timeout=5.0)
        response.raise_for_status()
        log_event("다음 주 식단 DB 저장", "완료", response=response.status_code, elapsed=elapsed_ms(started))
    except (httpx.HTTPError, httpx.InvalidURL) as error:
        log_event("다음 주 식단 DB 저장", "실패", elapsed=elapsed_ms(started),
                  response=error.response.status_code if isinstance(error, httpx.HTTPStatusError) else None,
                  detail=f"오류 {type(error).__name__}", level=logging.WARNING)


def check_notice_db() -> int:
    """Cloudtype 터미널에서 공지 DB 읽기 결과를 출력합니다."""
    missing = [
        name for name in ("FIREBASE_DB_URL", "FIREBASE_SECRET")
        if not getattr(config, name)
    ]
    if missing:
        print("필수 환경변수 누락: " + ", ".join(missing))
        return 1

    try:
        status, data = _fetch_notice_db()
    except httpx.HTTPStatusError as error:
        print(f"[Firebase] 공지 DB 읽기 실패 (HTTP {error.response.status_code})")
        return 1
    except (httpx.HTTPError, httpx.InvalidURL, ValueError) as error:
        print(f"[Firebase] 공지 DB 읽기 실패 ({type(error).__name__})")
        return 1

    print(f"[Firebase] 공지 DB 읽기 성공 (HTTP {status}, 게시판 {len(data or {})}개)")
    return 0


if __name__ == "__main__":
    raise SystemExit(check_notice_db())

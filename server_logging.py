import logging
import traceback
from copy import deepcopy
from pathlib import Path
from time import perf_counter

from uvicorn.config import LOGGING_CONFIG


def log_event(operation, result, *, response=None, elapsed=None, detail="", level=logging.INFO):
    duration = f"{elapsed:.0f}ms" if isinstance(elapsed, (int, float)) else elapsed or "-"
    logging.getLogger("uvicorn.error").log(
        level, "%s | %s | 응답 %s | 소요 %s | %s",
        operation, result, response if response is not None else "-", duration, detail or "-",
    )


def elapsed_ms(start):
    return (perf_counter() - start) * 1000


class RuntimeFormatter(logging.Formatter):
    # Cloudtype이 시각을 표시하므로 로그 메시지에 시각을 중복해서 넣지 않습니다.
    LIFECYCLE_MESSAGES = {
        "Started server process": ("시작", "프로세스 시작"),
        "Waiting for application startup": ("대기", "애플리케이션 초기화"),
        "Application startup complete": ("완료", "애플리케이션 초기화"),
        "Uvicorn running on": ("완료", "HTTP 서버 요청 대기"),
        "Shutting down": ("시작", "서버 종료"),
        "Waiting for application shutdown": ("대기", "애플리케이션 종료"),
        "Application shutdown complete": ("완료", "애플리케이션 종료"),
        "Finished server process": ("완료", "프로세스 종료"),
        "Application startup failed": ("실패", "애플리케이션 초기화"),
        "Application shutdown failed": ("실패", "애플리케이션 종료"),
        "Invalid HTTP request received": ("거절", "잘못된 HTTP 요청"),
        "Exception in ASGI application": ("실패", "처리되지 않은 예외"),
    }

    def format(self, record):
        # 예외 위치까지 같은 로그 한 줄에 표시합니다.
        return super().format(record).replace("\r\n", " | ").replace("\n", " | ").replace("\r", " | ")

    def formatMessage(self, record):
        if record.message.startswith("모니터링봇 체크 | ") or (
            " | 응답 " in record.message and " | 소요 " in record.message
        ):
            return super().formatMessage(record)

        operation = "서버 실행"
        result = "실패" if record.levelno >= logging.ERROR else "경고" if record.levelno >= logging.WARNING else "안내"
        detail = record.message
        if record.name.startswith("uvicorn"):
            for prefix, (result_name, detail_name) in self.LIFECYCLE_MESSAGES.items():
                if record.message.startswith(prefix):
                    result, detail = result_name, detail_name
                    break
        elif record.name.startswith(("httpx", "httpcore")):
            operation, detail = "외부 HTTP 연결", "HTTP 클라이언트 경고"
        elif record.name.startswith("apscheduler"):
            operation = "스케줄러"
        return f"{record.levelname} | {operation} | {result} | 응답 - | 소요 - | {detail}"

    def formatException(self, exc_info):
        # HTTP 예외에는 인증 쿼리 등이 포함될 수 있으므로 오류 종류와 발생 위치만 기록합니다.
        frames = traceback.extract_tb(exc_info[2])
        if not frames:
            return f"오류 {exc_info[0].__name__}"
        frame = frames[-1]
        return f"오류 {exc_info[0].__name__} | 위치 {Path(frame.filename).name}:{frame.lineno}"


def server_log_config():
    settings = deepcopy(LOGGING_CONFIG)
    settings["formatters"]["default"] = {
        "()": RuntimeFormatter,
        "fmt": "%(levelname)s | %(message)s",
    }
    settings["root"] = {"handlers": ["default"], "level": "WARNING"}
    for name in ("httpx", "httpcore", "apscheduler"):
        settings["loggers"][name] = {"handlers": [], "level": "WARNING", "propagate": True}
    return settings


class RequestLogMiddleware:
    # 요청 값, 쿼리, 헤더, IP는 로그에 넣지 않고 등록한 라우트만 기록합니다.
    # ASGI 응답 상태를 추적해 스트리밍 요청도 중복 없이 1줄로 기록합니다.
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        started = perf_counter()
        status = 500

        async def send_with_status(message):
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
            await send(message)

        try:
            await self.app(scope, receive, send_with_status)
        finally:
            state = scope.get("state", {})
            route = getattr(scope.get("route"), "path", "미등록 경로")
            detail = f"{scope['method']} {route}"
            if state.get("log_detail"):
                detail += f" | {state['log_detail']}"
            result = state.get("log_result", "실패" if status >= 500 else "거절" if status >= 400 else "완료")
            level = logging.ERROR if status >= 500 else logging.WARNING if status >= 400 else logging.INFO
            if route == "/monitoring/health" and scope["method"] in ("GET", "HEAD"):
                # 주기적인 헬스체크는 결과와 서버 처리 시간만 표시합니다.
                logging.getLogger("uvicorn.error").log(
                    level, "모니터링봇 체크 | %s | %.0fms",
                    "완료" if status < 400 else "실패", elapsed_ms(started),
                )
            else:
                log_event(state.get("log_operation", "HTTP 요청"), result, response=status,
                          elapsed=elapsed_ms(started), detail=detail, level=level)

"""Probe 2: Localhost Cortensor Portal / Router error-envelope & retry fault injection."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from openminion import Agent, ProviderError, TurnTimeoutError, tool


class _FaultState:
    def __init__(self) -> None:
        self.mode: str = "ok"
        self.request_count: int = 0
        self.last_path: str = ""
        self.last_body: dict[str, Any] = {}

    def reset(self, mode: str) -> None:
        self.mode = mode
        self.request_count = 0
        self.last_path = ""
        self.last_body = {}


STATE = _FaultState()


class _StubHandler(BaseHTTPRequestHandler):
    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        return

    def _send_json(
        self,
        status: int,
        payload: dict[str, Any],
        *,
        headers: dict[str, str] | None = None,
    ) -> None:
        raw = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self) -> None:  # noqa: N802
        if self.path.endswith("/models"):
            self._send_json(200, {"object": "list", "data": [{"id": "oss-20b"}]})
            return
        self._send_json(404, {"error": "not found"})

    def do_POST(self) -> None:  # noqa: N802
        STATE.request_count += 1
        STATE.last_path = self.path
        length = int(self.headers.get("Content-Length", "0") or 0)
        raw_body = self.rfile.read(length) if length else b"{}"
        try:
            STATE.last_body = json.loads(raw_body.decode("utf-8", "replace"))
        except json.JSONDecodeError:
            STATE.last_body = {}

        mode = STATE.mode
        if mode == "portal_envelope_502":
            self._send_json(
                502,
                {
                    "request_id": "req_test_01",
                    "status": "failed",
                    "model": "oss-20b",
                    "router_pool": "default",
                    "data": {},
                    "error": {
                        "code": "missing_v3_session_pool",
                        "message": "No session mapping",
                        "details": {},
                    },
                },
                headers={"X-Request-ID": "req_test_01"},
            )
        elif mode == "correlation_mismatch_502":
            self._send_json(
                502,
                {
                    "request_id": "req_corr_01",
                    "status": "failed",
                    "error": {
                        "code": "router_v4_correlation_mismatch",
                        "message": "Session correlation mismatch",
                        "details": {},
                    },
                },
                headers={"X-Request-ID": "req_corr_01"},
            )
        elif mode == "fastapi_422_no_req_id":
            self._send_json(
                422,
                {"detail": [{"loc": ["body", "messages"], "msg": "field required", "type": "missing"}]},
            )
        elif mode == "payment_402":
            self._send_json(
                402,
                {"error": {"code": "payment_required", "message": "x402 payment required"}},
            )
        elif mode == "rate_limit_429_int":
            self._send_json(
                429,
                {"error": {"code": "rate_limit_exceeded", "message": "Too many requests"}},
                headers={"Retry-After": "1"},
            )
        elif mode == "rate_limit_429_http_date":
            self._send_json(
                429,
                {"error": {"code": "rate_limit_exceeded", "message": "Too many requests"}},
                headers={"Retry-After": "Wed, 21 Oct 2026 07:28:00 GMT"},
            )
        elif mode == "tool_rejected_400":
            self._send_json(
                400,
                {"error": {"code": "tools_not_supported", "message": "Tool calling is not enabled on this route"}},
            )
        elif mode == "non_sse_json_on_stream":
            self._send_json(
                200,
                {
                    "id": "chatcmpl-nonstream",
                    "object": "chat.completion",
                    "model": "oss-20b",
                    "choices": [
                        {
                            "index": 0,
                            "message": {"role": "assistant", "content": "plain json instead of sse"},
                            "finish_reason": "stop",
                        }
                    ],
                },
            )
        else:
            self._send_json(200, {"choices": [{"message": {"role": "assistant", "content": "ok"}}]})


@tool(min_scope="READ_ONLY", idempotent=True)
def dummy_check(item: str) -> str:
    """Dummy read-only tool for testing tool rejection."""
    return f"checked:{item}"


def _setup_profiles(tmp_path: Path, base_url_v1: str, router_url: str) -> Path:
    home_dir = tmp_path / "home"
    data_dir = home_dir / ".openminion"
    home_dir.mkdir(parents=True, exist_ok=True)
    cfg_path = tmp_path / "agents.json"

    os.environ["OPENMINION_HOME"] = str(home_dir)
    os.environ["OPENMINION_DATA_ROOT"] = str(data_dir)
    os.environ["CORTENSOR_API_KEY"] = "test-cortensor-key"

    subprocess.run(
        [
            sys.executable,
            "-m",
            "openminion",
            "--config",
            str(cfg_path),
            "setup",
            "--provider",
            "cortensor-portal",
            "--agent",
            "portal-test",
            "--model",
            "oss-20b",
            "--no-chat",
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    subprocess.run(
        [
            sys.executable,
            "-m",
            "openminion",
            "--config",
            str(cfg_path),
            "setup",
            "--provider",
            "cortensor-router",
            "--agent",
            "router-test",
            "--model",
            "gpt-oss-20b",
            "--no-chat",
        ],
        check=True,
        capture_output=True,
        text=True,
    )

    data = json.loads(cfg_path.read_text(encoding="utf-8"))
    portal_agent = data["agents"]["portal-test"]
    portal_agent.setdefault("provider_config_overrides", {})["base_url"] = base_url_v1
    portal_agent["provider_config_overrides"]["timeout_seconds"] = 5
    for conn in portal_agent.get("model_connections", {}).values():
        conn.setdefault("provider_config_overrides", {})["base_url"] = base_url_v1
        conn["provider_config_overrides"]["timeout_seconds"] = 5

    router_agent = data["agents"]["router-test"]
    router_agent.setdefault("provider_config_overrides", {})["base_url"] = router_url
    router_agent["provider_config_overrides"]["timeout_seconds"] = 5
    for conn in router_agent.get("model_connections", {}).values():
        conn.setdefault("provider_config_overrides", {})["base_url"] = router_url
        conn["provider_config_overrides"]["timeout_seconds"] = 5

    data["providers"].setdefault("cortensor", {})["base_url"] = router_url
    data["providers"]["cortensor"]["timeout_seconds"] = 5
    data["runtime"]["provider_retry_max_attempts"] = 2

    cfg_path.write_text(json.dumps(data, indent=2), encoding="utf-8")
    return cfg_path


def _run_case(cfg_path: Path, agent_id: str, mode: str, *, use_tools: bool = False, stream: bool = False) -> None:
    STATE.reset(mode)
    t0 = time.perf_counter()
    try:
        kwargs: dict[str, Any] = {
            "config_path": str(cfg_path),
            "agent_id": agent_id,
            "instructions": "Answer concisely.",
            "session_id": f"sess-{agent_id}-{mode}",
        }
        if use_tools:
            kwargs["tools"] = [dummy_check]
            kwargs["forced_tools"] = ["dummy_check"]
        with Agent(**kwargs) as agent:
            if stream:
                res = agent.run_stream("hello", timeout_seconds=8)
            else:
                res = agent.run("hello", timeout_seconds=8)
        ms = int((time.perf_counter() - t0) * 1000)
        print(f"[{agent_id} | {mode}] RETURNED_OK reqs={STATE.request_count} ms={ms} text={res.text!r}")
    except ProviderError as exc:
        ms = int((time.perf_counter() - t0) * 1000)
        print(
            f"[{agent_id} | {mode}] ProviderError reqs={STATE.request_count} ms={ms} "
            f"code={exc.code!r} msg={exc.message!r} details={exc.details!r}"
        )
    except TurnTimeoutError as exc:
        ms = int((time.perf_counter() - t0) * 1000)
        print(f"[{agent_id} | {mode}] TurnTimeoutError reqs={STATE.request_count} ms={ms} err={exc}")
    except Exception as exc:
        ms = int((time.perf_counter() - t0) * 1000)
        print(f"[{agent_id} | {mode}] UNHANDLED {type(exc).__name__} reqs={STATE.request_count} ms={ms}: {exc}")


def main() -> int:
    server = ThreadingHTTPServer(("127.0.0.1", 0), _StubHandler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    try:
        with tempfile.TemporaryDirectory(prefix="om_stub_gw_", ignore_cleanup_errors=True) as tmp:
            tmp_path = Path(tmp)
            cfg_path = _setup_profiles(
                tmp_path,
                f"http://127.0.0.1:{port}/v1",
                f"http://127.0.0.1:{port}/api/v2/completions",
            )
            cases = [
                ("portal-test", "portal_envelope_502", False, False),
                ("portal-test", "correlation_mismatch_502", False, False),
                ("portal-test", "fastapi_422_no_req_id", False, False),
                ("portal-test", "payment_402", False, False),
                ("portal-test", "rate_limit_429_int", False, False),
                ("portal-test", "rate_limit_429_http_date", False, False),
                ("portal-test", "tool_rejected_400", True, False),
                ("portal-test", "non_sse_json_on_stream", False, True),
                ("router-test", "portal_envelope_502", False, False),
                ("router-test", "payment_402", False, False),
                ("router-test", "rate_limit_429_http_date", False, False),
            ]
            for agent_id, mode, use_tools, stream in cases:
                _run_case(cfg_path, agent_id, mode, use_tools=use_tools, stream=stream)
    finally:
        server.shutdown()
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

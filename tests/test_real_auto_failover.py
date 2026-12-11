"""Verify automatic failover against the installed core, without production data."""
import asyncio
import json
import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import httpx
import pytest

from proxy_manager.core import Core, inventory
from proxy_manager.service import Manager
from proxy_manager.store import Store

ROOT = Path(__file__).resolve().parent.parent


def free_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


@pytest.mark.skipif(not (ROOT / "bin" / "mihomo.exe").exists(), reason="需要已安装的 Windows Mihomo")
@pytest.mark.parametrize("strategy", ["periodic", "fast", "fast-primary"])
def test_auto_reselects_after_probe_failure_and_manual_remains_fixed(tmp_path, monkeypatch, strategy):
    class Proxy(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *args):
            pass

        def do_CONNECT(self):
            self.send_response(200 if self.server.healthy else 503)
            if not self.server.healthy:
                self.send_header("Content-Length", "0")
                self.close_connection = True
            self.end_headers()

        def do_GET(self):
            if not self.server.healthy:
                # Existing probe tunnels can be reused; fail those as well as new CONNECTs.
                self.close_connection = True
                self.connection.shutdown(socket.SHUT_RDWR)
                return
            time.sleep(self.server.delay)
            self.send_response(204)
            self.end_headers()

        do_HEAD = do_GET

    servers = []
    for delay in (.035, .130):
        server = ThreadingHTTPServer(("127.0.0.1", 0), Proxy)
        server.healthy, server.delay = True, delay
        threading.Thread(target=server.serve_forever, daemon=True).start()
        servers.append(server)
    monkeypatch.setenv("PROXY_MANAGER_CORE_PORT", str(free_port()))
    if strategy == "periodic":
        monkeypatch.setattr("proxy_manager.service.OUTLET_CHECK_INTERVAL", 300)
    elif strategy == "fast-primary":
        monkeypatch.setattr("proxy_manager.service.OUTLET_CHECK_INTERVAL", 0.4)
        monkeypatch.setattr("proxy_manager.service.OUTLET_RETRY_DELAY", 0.2)

    async def scenario():
        store = Store(tmp_path)
        store.state["settings"].update(proxy_port=free_port(), test_interval=1 if strategy == "periodic" else 300,
                                       test_url="http://probe.invalid/check")
        store.state["subscriptions"] = [{
            "id":"failover-test", "name":"自动切换测试", "url":"https://example.org/unused",
            "enabled":True, "last_attempt":time.time(), "last_success":None, "error":"", "warnings":[],
            "nodes":[{"name":name, "type":"http", "server":"127.0.0.1", "port":server.server_port}
                     for name, server in zip(("日本快速节点", "新加坡备用节点"), servers)],
        }]
        if strategy == "fast-primary":
            primary = store.state["subscriptions"][0]
            store.state["subscriptions"].append({**primary, "id": "backup", "nodes": [primary["nodes"].pop()]})
            store.state["settings"].update(selection_strategy="primary", primary_subscription_id=primary["id"])
        core = Core(tmp_path, store.state["controller_secret"], ROOT)
        manager = Manager(store, core)
        fast, backup = inventory(store.state)

        async def wait_for_selected(name, failed_name=None, *, native=False):
            deadline = time.monotonic() + 18
            while time.monotonic() < deadline:
                status = await manager.status()
                current = next((node for node in status["nodes"] if node["core_name"] == name), None)
                failed = next((node for node in status["nodes"] if node["core_name"] == failed_name), None)
                if (status["current_node"] == current["id"] and current["status"] == "available"
                        and (not failed_name or failed["status"] == "unavailable")
                        and (not native or manager.outlet_switched_at is None)):
                    return
                await asyncio.sleep(.2)
            raise AssertionError("自动组未在检测后选择预期节点：" + json.dumps({
                "routing":status["routing"], "nodes":status["nodes"], "events":status["events"],
            }, ensure_ascii=False))

        try:
            await manager.start()
            assert core.running, manager.error
            await wait_for_selected(fast["core_name"])
            assert (await core.request("GET", "/proxies/OUTBOUND"))["now"] == "AUTO"
            initial_probe = await core.request("GET", "/proxies")
            url = store.state["settings"]["test_url"]
            disconnected_at = time.monotonic()
            servers[0].healthy = False
            await wait_for_selected(backup["core_name"], fast["core_name"])
            if strategy != "periodic":
                recorded = (await core.request("GET", "/proxies"))["proxies"]
                assert recorded[fast["core_name"]]["extra"][url] == initial_probe["proxies"][fast["core_name"]]["extra"][url]
                assert recorded["OUTBOUND"]["now"] == backup["core_name"]
                assert store.state["selected"] == "AUTO"
            async with httpx.AsyncClient(proxy=f"http://127.0.0.1:{store.state['settings']['proxy_port']}",
                                         trust_env=False) as client:
                assert (await client.get("http://probe.invalid/after-failover", timeout=5)).status_code == 204
            if strategy == "fast":
                assert time.monotonic() - disconnected_at < 20
            if strategy != "periodic":
                await asyncio.gather(core.delay(fast["core_name"], url), core.delay(backup["core_name"], url))
                await wait_for_selected(backup["core_name"], fast["core_name"], native=True)
            await manager.select(fast["id"])
            assert (await core.request("GET", "/proxies/OUTBOUND"))["now"] == fast["core_name"]
            assert store.state["selected"] == fast["id"]
            if strategy != "periodic":
                await manager._check_outlet()
                assert (await core.request("GET", "/proxies/OUTBOUND"))["now"] == fast["core_name"]
        finally:
            await manager.close()

    try:
        asyncio.run(scenario())
    finally:
        for server in servers:
            server.shutdown()
            server.server_close()

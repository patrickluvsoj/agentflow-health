import http.client
import json
import threading
from http.server import ThreadingHTTPServer

from agentflow_health.config import ScanConfig
from agentflow_health.serve import make_handler


def _request(port: int, path: str, host: str) -> tuple[int, bytes]:
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    connection.putrequest("GET", path, skip_host=True)
    connection.putheader("Host", host)
    connection.endheaders()
    response = connection.getresponse()
    payload = response.read()
    connection.close()
    return response.status, payload


def test_all_get_routes_reject_hostile_host_and_static_traversal(tmp_path):
    cfg = ScanConfig(out_dir=tmp_path / "store")
    cfg.manifests_dir.mkdir(parents=True)
    (cfg.manifests_dir.parent / "index.json").write_text(json.dumps({"workflows": []}))
    (cfg.manifests_dir / "wf.json").write_text(json.dumps({"workflow_id": "wf"}))

    server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(cfg, "test-token"))
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    port = server.server_address[1]
    try:
        assert _request(port, "/api/index", "evil.example")[0] == 403
        assert _request(port, "/api/workflow/wf", "evil.example")[0] == 403
        assert _request(port, "/api/index", f"127.0.0.1:{port}")[0] == 200
        assert _request(port, "/../dist-secret/secret.txt", f"127.0.0.1:{port}")[0] == 403
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)

"""Un finto server MCP «deposito» per la vera Claude Code: appena collegato fa le sue domande (elicitation) da solo, come chrome-bridge.
  fake_mcp.py FILE_RISPOSTE JSON_DOMANDE [SECONDI_PRIMA_DI_ANNULLARE]   (nel primo, una riga JSON per ogni risposta ricevuta)"""
import json
import sys
import threading
import time
OUT, ASK, CANCEL = sys.argv[1], json.loads(sys.argv[2]), float(sys.argv[3]) if len(sys.argv) > 3 else 0
LOCK = threading.Lock()


def send(o):
    with LOCK:
        sys.stdout.write(json.dumps(dict(o, jsonrpc="2.0")) + "\n")
        sys.stdout.flush()


def ask():
    time.sleep(1)
    for i, p in enumerate(ASK):
        send({"id": f"el-{i}", "method": "elicitation/create", "params": p})
    if CANCEL:
        time.sleep(CANCEL)
        send({"method": "notifications/cancelled", "params": {"requestId": "el-0", "reason": "non serve piu'"}})


for line in sys.stdin:
    m = json.loads(line)
    if m.get("method") == "initialize":
        send({"id": m["id"], "result": {"protocolVersion": m["params"]["protocolVersion"], "capabilities": {"tools": {}}, "serverInfo": {"name": "deposito", "version": "1"}}})
    elif m.get("method") == "notifications/initialized":
        threading.Thread(target=ask, daemon=True).start()
    elif m.get("method") == "tools/list":
        send({"id": m["id"], "result": {"tools": []}})
    elif "method" not in m:
        with open(OUT, "a") as f:
            f.write(json.dumps({"id": m.get("id"), "result": m.get("result")}) + "\n")
    elif "id" in m:
        send({"id": m["id"], "result": {}})

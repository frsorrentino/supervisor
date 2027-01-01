"""Un finto server dell'API per la vera Claude Code: al primo turno chiama lo strumento dato, poi dice «ok». Niente rete, niente quota.
  fake_api.py FILE_PORTA JSON_STRUMENTO FILE_RICHIESTE [TOKEN_IN_CACHE]   (nel terzo, una riga JSON per ogni tool_result ricevuto;
  il quarto e' quanto della conversazione risulta gia' in cache; FAKE_API_WAIT_FOR = un file da aspettare prima di chiamare lo strumento)"""
import json,os,sys,time
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
TOOL=json.loads(sys.argv[2])
USAGE={"input_tokens":1,"output_tokens":1,**({"cache_read_input_tokens":int(sys.argv[4])} if len(sys.argv)>4 else {})}
class H(BaseHTTPRequestHandler):
    def log_message(s,*a): pass
    def do_HEAD(s): s.send_response(200); s.end_headers()
    def do_GET(s): s.send_response(404); s.send_header("content-length","0"); s.end_headers()
    def do_POST(s):
        b=json.loads(s.rfile.read(int(s.headers.get("content-length") or 0)) or b"{}")
        for m in b.get("messages") or []:
            for x in m["content"] if isinstance(m.get("content"), list) else []:
                if x.get("type") == "tool_result":
                    open(sys.argv[3], "a").write(json.dumps(x, ensure_ascii=False) + "\n")
        if "count_tokens" in s.path:
            d=json.dumps({"input_tokens":10}).encode(); s.send_response(200); s.send_header("content-type","application/json"); s.send_header("content-length",str(len(d))); s.end_headers(); s.wfile.write(d); return
        done=any(isinstance(m.get("content"),list) and any(x.get("type")=="tool_result" for x in m["content"]) for m in b.get("messages") or [])
        use=bool(b.get("tools")) and any(t.get("name")==TOOL["name"] for t in b["tools"]) and not done
        while use and os.environ.get("FAKE_API_WAIT_FOR") and not os.path.exists(os.environ["FAKE_API_WAIT_FOR"]): time.sleep(.2)
        block={"type":"tool_use","id":"toolu_01","name":TOOL["name"],"input":TOOL["input"]} if use else {"type":"text","text":"ok"}
        msg={"id":"msg_1","type":"message","role":"assistant","model":b.get("model") or "x","content":[block],"stop_reason":"tool_use" if use else "end_turn","stop_sequence":None,"usage":USAGE}
        if not b.get("stream"):
            d=json.dumps(msg).encode(); s.send_response(200); s.send_header("content-type","application/json"); s.send_header("content-length",str(len(d))); s.end_headers(); s.wfile.write(d); return
        s.send_response(200); s.send_header("content-type","text/event-stream"); s.send_header("connection","close"); s.end_headers()
        def ev(t,o): s.wfile.write(f"event: {t}\ndata: {json.dumps(dict(o,type=t))}\n\n".encode())
        ev("message_start",{"message":dict(msg,content=[],stop_reason=None)})
        if use:
            ev("content_block_start",{"index":0,"content_block":dict(block,input={})}); ev("content_block_delta",{"index":0,"delta":{"type":"input_json_delta","partial_json":json.dumps(TOOL["input"])}})
        else:
            ev("content_block_start",{"index":0,"content_block":{"type":"text","text":""}}); ev("content_block_delta",{"index":0,"delta":{"type":"text_delta","text":"ok"}})
        ev("content_block_stop",{"index":0}); ev("message_delta",{"delta":{"stop_reason":msg["stop_reason"],"stop_sequence":None},"usage":USAGE}); ev("message_stop",{})
sv=ThreadingHTTPServer(("127.0.0.1",0),H); open(sys.argv[1],"w").write(str(sv.server_port)); sv.serve_forever()

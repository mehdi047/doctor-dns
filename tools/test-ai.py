#!/usr/bin/env python3
"""The assistant with an API key, against stand-ins for the AI services.

One small server speaks all three ways the services do, and is as strict as
they are: every tool call has to be answered, and what was said before has to
come back word for word. Then the admin panel's page: the key, the talk, the
stop; and the same from the terminal.
"""
import http.client
import http.server
import importlib.machinery
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import types
import urllib.parse
from datetime import datetime, timedelta, timezone

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass
sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
T = os.path.join(HERE, "..", "templates")
fails = []


def check(label, cond, detail=""):
    print(("  ok   " if cond else "  FAIL ") + label + ((" - " + str(detail)[:900]) if detail and not cond else ""))
    if not cond:
        fails.append(label)


def load(name, mod):
    loader = importlib.machinery.SourceFileLoader(mod, os.path.join(T, name))
    m = importlib.util.module_from_spec(importlib.util.spec_from_loader(mod, loader))
    loader.exec_module(m)
    return m


tmp = tempfile.mkdtemp()
db, etc = os.path.join(tmp, "panel.db"), os.path.join(tmp, "etc")
os.makedirs(etc)
SECRET, SALT, SHARED = "adminpath99", "b2" * 16, "sync-shared-value-77"
KEY = "sk-test-0123456789abcdef"
panel, admin = load("smartdns-panel", "panel"), load("smartdns-admin", "admin")
admin.log = panel.log = lambda *a: None
panel.print = lambda *a, **k: None
panel.Store(db).ensure_default_template([])
with open(os.path.join(etc, "panel.env"), "w") as fh:
    fh.write("RELAY_IP=203.0.113.2\nSYNC_SECRET=%s\n" % SHARED)
with open(os.path.join(etc, "admin.env"), "w") as fh:
    fh.write("ADMIN_PATH=%s\nADMIN_HASH=x\nADMIN_SALT=%s\nADMIN_PORT=9443\nADMIN_USER=mehdi\n" % (SECRET, SALT))
admin.CFG = {"ADMIN_PATH": SECRET, "ADMIN_SALT": SALT, "ADMIN_PORT": "0", "ADMIN_USER": "mehdi",
             "ADMIN_HASH": admin.hash_password("owner-pw-1", SALT)}
admin.CONFIG = os.path.join(etc, "admin.env")
admin.DB, admin.KEY_FILE = db, os.path.join(tmp, "db.key")
admin.I18N_FILE = os.path.join(HERE, "..", "domains", "i18n-en.json")
admin.ASSISTANT = os.path.join(T, "smartdns-assistant")
admin.STORE = S = admin.Store(db)
admin.CATALOGUE = []
ENV = {"SMARTDNS_ETC": etc, "SMARTDNS_DB": db, "SMARTDNS_ADMIN_BIN": os.path.join(T, "smartdns-admin"),
       "SMARTDNS_STATE": os.path.join(tmp, "state"), "SMARTDNS_VERSION_FILE": os.path.join(tmp, "version"),
       "PYTHONUTF8": "1"}
os.environ.update(ENV)
A = admin.assistant_mod()
A.time = types.SimpleNamespace(sleep=lambda s: None, monotonic=time.monotonic)   # no waits between tries
now = lambda **k: (datetime.now(timezone.utc) + timedelta(**k)).isoformat(timespec="seconds")


def insert(table, **row):
    for c in S.db.execute("PRAGMA table_info(%s)" % table).fetchall():
        if c[3] and c[4] is None and not c[5] and c[1] not in row:
            row[c[1]] = 0 if "INT" in c[2].upper() else now()
    return S.run("INSERT INTO %s (%s) VALUES (%s)" % (table, ",".join(row), ",".join("?" * len(row))),
                 tuple(row.values())).lastrowid


uid = insert("users", username="alireza", phone="09121234567", status="active", used_bytes=5 * 1024 ** 3,
             last_seen=now())
insert("ips", user_id=uid, ip="5.190.7.8")
insert("relay_logs", relay="203.0.113.2", text="x", parts=json.dumps(
    [["nginx", "nginx", "client 5.190.7.8 alireza key %s" % SHARED]]))


# ------------------------------------------------------------- the stand-in
SEEN, PLAN, HOLD = [], [], threading.Event()
WANT = [("find_customer", {"customer": "u%d" % uid}), ("server_logs", {"server": "203.0.113.2"})]
ANSWER = "مشکل از u%d است: **DNS** `x.com`\n- <script>alert(1)</script> [a](https://evil.example)" % uid


class Service(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        pass

    def send(self, code, body, **head):
        body = json.dumps(body).encode()
        self.send_response(code)
        for k, v in head.items():
            self.send_header(k.replace("_", "-"), v)
        self.send_header("content-length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def key_ok(self):
        return KEY in (self.headers.get("x-api-key"), (self.headers.get("authorization") or "")[7:])

    def do_GET(self):
        SEEN.append((self.path, dict(self.headers), None))
        if not self.key_ok():
            return self.send(401, {"error": {"message": "Incorrect API key provided: %s"
                                             % (self.headers.get("authorization") or "")[7:]}})
        self.send(200, {"data": [{"id": "models/big-1"}, {"id": "small-1"}, {"id": "text-embedding-3"}]})

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["content-length"])))
        SEEN.append((self.path, dict(self.headers), body))
        if PLAN:
            act = PLAN.pop(0)
            if act == "hold":
                HOLD.wait(30)
                return self.send(500, {})
            if act:
                return self.send(*act[:2], **(act[2] if len(act) > 2 else {}))
        wire = self.path.rsplit("/", 1)[1]
        self.send(200, {"messages": self.anthropic, "responses": self.answers,
                        "completions": self.chat}[wire](body))

    # Each: two tools at once, then the answer; 400-like assertions kept as notes.
    def anthropic(self, b):
        last = b["messages"][-1]["content"]
        if isinstance(last, str):
            return {"content": [{"type": "thinking", "thinking": "", "signature": "sig-%d" % len(b["messages"])}]
                    + [{"type": "tool_use", "id": "t%d" % n, "name": w[0], "input": w[1]} for n, w in enumerate(WANT)],
                    "stop_reason": "tool_use", "usage": {"input_tokens": 10, "output_tokens": 5}}
        assert [x["tool_use_id"] for x in last] == ["t0", "t1"], last
        return {"content": [{"type": "text", "text": ANSWER}], "stop_reason": "end_turn",
                "usage": {"input_tokens": 20, "output_tokens": 5}}

    def answers(self, b):
        last = b["input"][-1]
        if last.get("role") == "user":
            return {"status": "completed", "usage": {"total_tokens": 15}, "output":
                    [{"type": "reasoning", "id": "r1", "encrypted_content": "enc", "summary": []}]
                    + [{"type": "function_call", "id": "f%d" % n, "call_id": "t%d" % n, "name": w[0],
                        "arguments": json.dumps(w[1])} for n, w in enumerate(WANT)]}
        assert [x["call_id"] for x in b["input"][-2:]] == ["t0", "t1"], last
        return {"status": "completed", "usage": {"total_tokens": 25}, "output": [
            {"type": "message", "role": "assistant", "phase": "commentary",
             "content": [{"type": "output_text", "text": "on the way"}]},
            {"type": "message", "role": "assistant", "content": [{"type": "output_text", "text": ANSWER}]}]}

    def chat(self, b):
        last = b["messages"][-1]
        if last["role"] == "user":
            return {"usage": {"total_tokens": 15}, "choices": [{"finish_reason": "tool_calls", "message": {
                "role": "assistant", "content": None, "refusal": None, "reasoning_content": "hm",
                "tool_calls": [{"id": "t%d" % n, "type": "function", "extra_content": {"google": {"s": 1}},
                                "function": {"name": w[0], "arguments": json.dumps(w[1])}}
                               for n, w in enumerate(WANT)]}}]}
        assert [x["tool_call_id"] for x in b["messages"][-2:]] == ["t0", "t1"], last
        return {"usage": {"total_tokens": 25}, "choices": [{"finish_reason": "stop", "message": {
            "role": "assistant", "content": "<think>secret plan</think>" + ANSWER}}]}


class Server(http.server.ThreadingHTTPServer):
    daemon_threads = True

    def handle_error(self, *a):
        if not isinstance(sys.exc_info()[1], ConnectionError):
            super().handle_error(*a)


srv = Server(("127.0.0.1", 0), Service)
threading.Thread(target=srv.serve_forever, daemon=True).start()
BASE = "http://127.0.0.1:%d/v1" % srv.server_port
ai = lambda wire, **k: dict({"provider": "custom", "wire": wire, "base": BASE, "key": KEY, "model": "big-1",
                             "names": False}, **k)

print("three ways to talk")
asked = "چرا برای alireza (5.190.7.8) بالا نمی‌آید؟ رمز %s" % SHARED
for wire, where in (("anthropic", "messages"), ("responses", "input"), ("chat", "messages")):
    SEEN.clear()
    steps, desk = [], A.Desk()
    got = A.converse(desk, ai(wire), [], asked, steps.append)
    check("%s: both tools are run, then the answer" % wire, got["text"] == ANSWER
          and steps == ["find_customer", "server_logs"] and got["tokens"] == 40, got)
    sent = json.dumps([s[2] for s in SEEN], ensure_ascii=False)
    check("  the customer goes as a number, in the question too", "alireza" not in sent and "5.190.7.8" not in sent
          and "u%d" % uid in sent)
    check("  and no secret goes at all", SHARED not in sent and KEY not in sent)
    one, two = (s[2][where] for s in SEEN)
    check("  what was said comes back word for word", two[:len(one)] == one
          and ("sig-1" in sent if wire == "anthropic" else "enc" in sent if wire == "responses"
               else "reasoning_content" in sent and "extra_content" in sent))
    turn = {"question": asked, "text": got["text"], "raw": got["raw"], "mark": got["mark"]}
    SEEN.clear()
    A.converse(desk, ai(wire), [turn], "و حالا؟")
    three = SEEN[0][2][where]
    check("  the next question goes after all of it", three[:len(two)] == two and three[-1] == {"role": "user", "content": "و حالا؟"}
          and "evil.example" in str(three[len(two):-1]), three)
    SEEN.clear()
    A.converse(desk, ai(wire, model="small-1"), [turn], "و حالا؟")
    other = json.dumps(SEEN[0][2][where], ensure_ascii=False)
    check("  another model gets it in plain words", "sig-1" not in other and "enc" not in other
          and "tool_call" not in other and "alireza" not in other and "بالا نمی‌آید" in other, other)
    names = A.Desk(True)
    SEEN.clear()
    A.converse(names, ai(wire), [], asked)
    sent = json.dumps([s[2] for s in SEEN], ensure_ascii=False)
    check("  with real names on: the name, and still no secret", "alireza" in sent and SHARED not in sent)

head = lambda: SEEN[-1][1]
SEEN.clear()
A.converse(A.Desk(), ai("anthropic", model="claude-opus-5-6"), [], "x")
low = {k.lower(): v for k, v in head().items()}
check("Claude: its version, and a fallback for what it declines", low["anthropic-version"] == "2026-10-21"
      and low["x-api-key"] == KEY and "authorization" not in low and SEEN[-1][2]["fallbacks"] == "default"
      and "server-side-fallback" in low["anthropic-beta"])
check("  nothing the newest version refuses", not {"temperature", "top_p", "top_k", "tool_choice"} & set(SEEN[-1][2]))
SEEN.clear()
A.converse(A.Desk(), ai("anthropic", model="claude-haiku-5-5"), [], "x")
check("  and none for a model that has none", "fallbacks" not in SEEN[-1][2] and "output_config" not in SEEN[-1][2])

print("when it goes wrong")


def trouble(*plan, wire="chat", **k):
    PLAN[:] = plan
    SEEN.clear()
    try:
        A.converse(A.Desk(), ai(wire, **k), [], "x")
        return "answered", ""
    except A.Trouble as e:
        return e.code, e.detail
    finally:
        PLAN.clear()


err = lambda s: {"error": {"message": s}}
busy = (429, err("slow down"), {"retry_after": "1"})
check("a busy moment is waited out", trouble(busy, (503, {}))[0] == "answered")
check("  but not for ever", trouble(busy, busy, busy, busy)[0] == "busy" and len(SEEN) == 3, len(SEEN))
for code, plan in (("key", (401, err("no"))), ("money", (429, err("You exceeded your current quota"))),
                   ("money", (402, err("Insufficient Balance"))), ("model", (404, {"error": "no such model"})),
                   ("long", (400, err("maximum context length is 8192"))), ("tools", (400, err("x does not support tools"))),
                   ("bad", (400, {"detail": "odd"})), ("key", (400, [err("API key not valid. Please")])),
                   ("key", (400, [err("Please pass a valid API key")]))):
    said = trouble(plan)
    check("%s, once: %s" % (plan[0], code), said[0] == code and len(SEEN) == 1, said)
check("an error inside a 200 is an error", trouble((200, dict(err("No credit balance"), id="x")))[0] in ("money",),)
check("the key is not in what is shown", KEY not in trouble((401, err("bad key " + KEY)))[1])
check("a refusal says so", trouble((200, {"content": [], "stop_reason": "refusal", "stop_details": None}),
                                   wire="anthropic")[0] == "refused")
check("a call cut in half is not run", trouble((200, {"choices": [{"finish_reason": "length", "message": {
    "tool_calls": [{"id": "a", "function": {"name": "overview", "arguments": "{\"a"}}]}}]}))[0] == "cut")
call = lambda name, args: (200, {"choices": [{"finish_reason": "tool_calls", "message": {
    "role": "assistant", "tool_calls": [{"id": "t0", "function": {"name": name, "arguments": args}},
                                        {"id": "t1", "function": {"name": "shell", "arguments": "{}"}}]}}]})
check("rubbish for arguments, and a tool that is not there, are told back", trouble(call("overview", "{oops"))[0] == "answered"
      and "not a JSON object" in str(SEEN[1][2]["messages"][-2]) and "no such tool" in str(SEEN[1][2]["messages"][-1]))
check("reading without end is ended", trouble(*[call("list_proposals", "{}")] * 40)[0] == "limit" and len(SEEN) == A.ROUNDS)
check("a redirect is not followed, with the key", trouble((302, {}, {"location": BASE + "/elsewhere"}))[0] == "bad"
      and len(SEEN) == 1)
check("nobody there", trouble(base="http://127.0.0.1:1/v1")[0] == "reach")

for url, ok in (("https://a.example/v1/", 1), ("https://a.example/v1/chat/completions", 1), ("http://127.0.0.1:11434/v1", 1),
                ("http://192.168.1.5/v1", 1), ("http://a.example/v1", 0), ("http://169.254.169.254/v1", 0),
                ("https://u:p@a.example/v1", 0), ("file:///etc/passwd", 0), ("", 0), ("https://a.example/v1?x=1", 0)):
    try:
        got = A.check_base(url)
    except ValueError:
        got = None
    check("address %s: %s" % (url or "(none)", "taken" if ok else "refused"), bool(got) == bool(ok), got)
check("every service's own address is a good one", all(A.check_base(v[2]) == v[2] for k, v in A.PROVIDERS.items()
                                                       if v[2]))

print("the panel's page")
for k, v in list(A.PROVIDERS.items()):
    A.PROVIDERS[k] = v[:2] + (BASE,) + v[3:]
server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), admin.Admin)
threading.Thread(target=server.serve_forever, daemon=True).start()


class Browser:
    def __init__(self):
        self.jar = {}

    def go(self, method, path, fields=None):
        c = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=60)
        head = {"Content-Type": "application/x-www-form-urlencoded",
                "Cookie": "; ".join("%s=%s" % kv for kv in self.jar.items())}
        c.request(method, "/%s/%s" % (SECRET, path), urllib.parse.urlencode(fields or {}, doseq=True), head)
        r = c.getresponse()
        body = r.read().decode("utf-8", "replace")
        for k, v in r.getheaders():
            if k.lower() == "set-cookie":
                name, _, value = v.split(";", 1)[0].partition("=")
                self.jar[name] = value
        loc = urllib.parse.unquote(r.getheader("Location") or "")
        c.close()
        return r.status, loc, body


owner, helper = Browser(), Browser()
owner.go("POST", "", {"username": "mehdi", "password": "owner-pw-1"})
owner.go("POST", "admin-save", {"id": "0", "username": "ali", "password": "ali-pw-1234",
                                "perm": ["users", "settings"], "templates_mode": "pick"})
helper.go("POST", "", {"username": "ali", "password": "ali-pw-1234"})
page = lambda: owner.go("GET", "assistant")[2]
save = lambda who=owner, **k: who.go("POST", "ai-save", dict({"provider": "gemini", "ai_secret": KEY, "model": ""}, **k))[1]
count = lambda t: S.one("SELECT count(*) c FROM " + t)["c"]
first = page()
nav = first[first.index("<nav"):first.index("</nav>")]
system = nav.index("سیستم</div>")
check("the assistant is under System", nav.index("/assistant'") > system > nav.index("/diagnose'"))
check("with no key: the form, every service in it, and no chat", all("value='%s'" % k in first for k in A.PROVIDERS)
      and "chat-ask" not in first)
check("asking has to wait for one", "?m=!" in owner.go("POST", "chat-ask", {"question": "x"})[1])
check("a wrong key is not kept", "?m=!" in save(ai_secret="sk-wrong-000000000") and not count("assistant_ai"))
loc = save()
row = S.one("SELECT * FROM assistant_ai")
check("a right one is, and the models come", "?m=!" not in loc and json.loads(row["models"]) == ["big-1", "small-1"]
      and row["model"] == "" and "chat-ask" not in page(), loc)
raw = open(db, "rb").read() + (open(db + "-wal", "rb").read() if os.path.exists(db + "-wal") else b"")
check("the key lies sealed", bytes(row["api_key"]).startswith(admin.SEALED) and KEY.encode() not in raw)
check("  and is counted with what is sealed", admin.count_sealed(S.db) == 1)
check("choosing a model needs no key again", "?m=!" not in save(ai_secret="", model="big-1") and "chat-ask" in page())
check("the key is on no page and in no log", KEY not in page() and not S.one(
    "SELECT 1 FROM admin_audit WHERE detail LIKE ? OR result LIKE ?", ("%" + KEY[3:12] + "%",) * 2)
    if {"detail", "result"} <= {c[1] for c in S.db.execute("PRAGMA table_info(admin_audit)")} else
    KEY not in page() and KEY not in str([tuple(r) for r in S.q("SELECT * FROM admin_audit")]))
S.run("UPDATE assistant_ai SET base = 'https://evil.example/v1'")
check("a changed row cannot send the key elsewhere", admin.ai_config()["base"] == BASE)
S.run("UPDATE assistant_ai SET base = ?", (BASE,))
save(provider="custom", base=BASE, model="big-1")
check("nor does it go to a new address unasked", "?m=!" in save(provider="custom", base=BASE + "/other", ai_secret="", model="big-1"))
owner.go("POST", "ai-use", {"provider": "gemini"})
check("one of them answers", [r["provider"] for r in S.q("SELECT provider FROM assistant_ai WHERE active = 1")] == ["gemini"])


def wait_answer():
    for _ in range(600):
        r = S.one("SELECT * FROM assistant_chat ORDER BY id DESC LIMIT 1")
        if r["status"] != "running" and not admin.CHAT:
            return r
        time.sleep(0.1)
    return r


owner.go("POST", "chat-ask", {"question": "alireza چه شده <b>؟"})
r = wait_answer()
check("a question is answered", r["status"] == "ok" and r["text"] == ANSWER and r["tokens"] == 40, dict(r))
shown = page()
check("  on the page with the customer's name", "u%d (alireza)" % uid in shown)
check("  as text: no tag, no link", "<script>alert" not in shown and "href='https://evil" not in shown
      and 'href="https://evil' not in shown and "<b>DNS</b>" in shown and "<code dir='ltr'>x.com</code>" in shown)
check("  with what it looked at", admin.AI_STEPS["find_customer"] in shown)
check("  and on the English page, its words as they are", "Talk to the assistant" in admin.to_english(shown)
      and not re.search("[\u0600-\u06ff]", re.sub(r"<script.*?</script>|<style.*?</style>", "",
                                                 admin.to_english(shown)[admin.to_english(shown).index("id='ai'"):], flags=re.S)))
PLAN[:] = [(401, err("revoked"))]
owner.go("POST", "chat-ask", {"question": "دوباره"})
r = wait_answer()
check("trouble is told in words", r["status"] == "failed" and r["text"].startswith(admin.AI_TROUBLES["key"]), dict(r))
SEEN.clear()
owner.go("POST", "chat-ask", {"question": "سوم"})
wait_answer()
said = json.dumps(SEEN[0][2]["messages"], ensure_ascii=False)
check("the next one leaves the failed one out", "دوباره" not in said and "چه شده" in said)
PLAN[:] = ["hold"]
owner.go("POST", "chat-ask", {"question": "چهارم"})
check("one at a time", "?m=!" in owner.go("POST", "chat-ask", {"question": "پنجم"})[1])
check("the page waits by itself", "chat-stop" in page() and "location.reload" in page())
for _ in range(100):
    if not PLAN:
        break
    time.sleep(0.1)
owner.go("POST", "chat-stop")
r = wait_answer()
HOLD.set()
check("it can be stopped", r["status"] == "stopped" and not admin.CHAT, dict(r))
S.run("UPDATE assistant_chat SET status = 'running' WHERE id = ?", (r["id"],))
check("one left from before a restart does not wait for ever", "chat-stop" not in page())
for what, form in (("chat-ask", {"question": "x"}), ("chat-new", {}), ("ai-del", {"provider": "gemini"}),
                   ("ai-use", {"provider": "custom"}), ("ai-save", {"provider": "groq", "ai_secret": KEY})):
    before = (count("assistant_chat"), count("assistant_ai"))
    helper.go("POST", what, form)
    check("another admin may not: " + what, (count("assistant_chat"), count("assistant_ai")) == before
          and admin.ai_config()["provider"] == "gemini")
owner.go("POST", "chat-new")
check("a new conversation starts empty", not count("assistant_chat"))

print("from the terminal")
env = dict(os.environ, **ENV)
keyed = os.path.join(tmp, "smartdns-admin")
with open(os.path.join(T, "smartdns-admin"), encoding="utf-8") as fh:
    code = fh.read()
swap = lambda name, value: re.sub(r"(?m)^%s = .*$" % name, lambda m: "%s = %r" % (name, value), code, count=1)
code = swap("KEY_FILE", admin.KEY_FILE)
code = swap("ASSISTANT", admin.ASSISTANT)
code = swap("CONFIG", admin.CONFIG)
code = swap("I18N_FILE", admin.I18N_FILE)
with open(keyed, "w", encoding="utf-8") as fh:
    fh.write(code)
env["SMARTDNS_ADMIN_BIN"] = keyed
cli = lambda *a, stdin="": subprocess.run([sys.executable, os.path.join(T, a[0]), *a[1:]], input=stdin, env=env,
                                          capture_output=True, text=True, encoding="utf-8", timeout=120)
r = cli("smartdns-assistant", "ask", "alireza چه شده؟")
check("d-dns ask: one question", r.returncode == 0 and "u%d (alireza)" % uid in r.stdout and "find customer" in r.stderr,
      r.stdout + r.stderr)
r = cli("smartdns-assistant", "ask", stdin="یک\nدو\n\n")
check("  or a conversation", r.returncode == 0 and r.stdout.count("DNS") == 2, r.stdout + r.stderr)
r = cli("smartdns-manage", "ai")
check("d-dns ai lists them", r.returncode == 0 and "gemini" in r.stdout and "custom" in r.stdout and KEY not in r.stdout,
      r.stdout + r.stderr)
r = cli("smartdns-manage", "ai", "use", "custom")
check("  another one answers", r.returncode == 0 and admin.ai_config()["provider"] == "custom", r.stdout + r.stderr)
r = cli("smartdns-manage", "ai", "model", "small-1")
check("  with another model", r.returncode == 0 and admin.ai_config()["model"] == "small-1", r.stdout + r.stderr)
r = cli("smartdns-manage", "ai", "names", "on")
check("  and real names", r.returncode == 0 and admin.ai_config()["names"], r.stdout + r.stderr)
r = cli("smartdns-manage", "ai", "set", "gemini")
check("  a key is not taken without a terminal", r.returncode != 0)
r = cli("smartdns-manage", "pick", "ai_services")
check("  the menu's list has all", len(r.stdout.splitlines()) == len(A.PROVIDERS), r.stdout + r.stderr)
for s in ("custom", "gemini"):
    cli("smartdns-manage", "--yes", "ai", "delete", s)
r = cli("smartdns-assistant", "ask", "x")
check("with none left it says how to add one", not count("assistant_ai") and r.returncode == 1 and "d-dns ai set" in r.stderr,
      r.stdout + r.stderr)

server.shutdown()
srv.shutdown()
S.close()
shutil.rmtree(tmp, ignore_errors=True)
print("\n%s" % ("ALL OK" if not fails else "%d FAILED: %s" % (len(fails), "; ".join(fails))))
sys.exit(1 if fails else 0)

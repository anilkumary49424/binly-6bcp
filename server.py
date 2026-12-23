#!/usr/bin/env python3
"""Binly server: serves the website and the /api/sort photo-sorting endpoint.

Run:  export GEMINI_API_KEY="your-free-key"   then   python3 server.py 8001
(Optional paid alternative: export ANTHROPIC_API_KEY instead.)
The API key stays on this server. It is never sent to the browser.
"""
import time
import functools, json, os, socket, sys, time, urllib.request, urllib.error
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import accounts

ROOT = os.path.dirname(os.path.abspath(__file__))
PORT = int(sys.argv[1]) if len(sys.argv) > 1 else int(os.environ.get("PORT", "8000"))
API_KEY = os.environ.get("ANTHROPIC_API_KEY", "").strip()
MODEL = os.environ.get("BINLY_MODEL", "claude-sonnet-5-5")
GEMINI_KEY = (os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY") or "").strip()
GOOD_MODEL = []  # remembers the model that worked last time
GEMINI_MODELS = [m.strip() for m in os.environ.get("GEMINI_MODEL", "gemini-3.5-flash-lite,gemini-3.8-flash,gemini-3.6-flash,gemini-2.5-flash").split(",") if m.strip()]
CATS = ["wet", "dry", "sanitary", "special_care", "ewaste", "unclear"]
BUSY_CODES = (500, 502, 503, 504)  # temporary "service busy" answers from the AI service

SYSTEM = """You are the waste-sorting vision assistant inside Binly, an app for households in India.
Look at the photo and identify each distinct waste item or material that you can actually see.
Put each one in exactly one category:
- wet: food waste, cooked food, vegetable and fruit peels, flowers, leaves, tea and coffee grounds, eggshells, meat and fish scraps.
- dry: paper, cardboard, plastic, glass, metal, wood, rubber, cloth and textiles, thermocol, tetra packs, packaging, broken ceramics.
- sanitary: used diapers, sanitary pads, tampons, masks, cotton or bandages soiled with blood or body fluids.
- special_care: medicines, paint containers, bulbs and tubes, batteries, mercury thermometers, pesticide or chemical containers, aerosol cans, syringes and needles.
- ewaste: phones, chargers, cables, earphones, remotes and other small electronics.
- unclear: you cannot tell what it is or which category it belongs to.
Rules:
- Never guess. If an item is hidden, blurry, tiny or ambiguous, use "unclear" with low confidence and say in the tip what would help (for example a closer photo). A wrong answer for a hazardous item is worse than "unclear".
- If the category depends on the item's condition (for example food-soiled paper), choose the safer category and mention it in the tip.
- share_percent is your estimate of how much of the visible waste each entry takes up by volume. Use whole numbers that add up to 100. 
- confidence is "high", "medium" or "low".
- Write "name" and "tip" in the language requested by the user. Keep each tip under 40 characters. List every separate visible item, at most 20, with names of 1 to 3 words.
- If the photo shows no waste at all, return an empty items list and explain briefly in "message".
- Give one entry per physical object; do not group objects. "box_2d" is the tight box around that object as [ymin,xmin,ymax,xmax], scaled 0 to 1000.
- Be exhaustive. Scan the whole photo region by region and list EVERY object, including small, thin, partly hidden and overlapping ones (pens, keys, locks, charms, bells, small gadgets, cords). Objects lying on or inside other objects get their own entry and box. Do not list the container, the floor or printed pictures.
- Typical items people miss: pens or sticks partly under other objects, bunches of keys, and small round charms or keychains. Check for each. A padlock is one object including its body and loop: give it ONE box, never a second "tin" or "metal piece" box.
- Before answering, look again for objects you skipped, especially inside tangled cords. Box a cord or earphones tightly and still list what lies under them.
- Use specific names, such as "padlock", "finger counter" or "brass bell".
Reply with JSON only, no markdown, in exactly this shape:
{"items":[{"name":"...","category":"wet|dry|sanitary|special_care|ewaste|unclear","box_2d":[ymin,xmin,ymax,xmax]}],"message":""}
Write compact JSON and add no other fields, even if a rule above mentions them.
An ID card or personal document is not ordinary waste: give it category "unclear"."""


def normalise(data):
    if isinstance(data.get("items"), list):  # compact rows -> normal dictionaries
        data["items"] = [{"name": r[0], "category": r[1], "box_2d": r[2:6]} if isinstance(r, list) and len(r) >= 6 else r
                         for r in data["items"]]
    items = []
    for it in (data.get("items") or [])[:20]:
        if not isinstance(it, dict):
            continue
        name = str(it.get("name", "")).strip()[:80]
        if not name:
            continue
        cat = it.get("category")
        cat = cat if cat in CATS else "unclear"
        try:
            share = max(float(it.get("share_percent", 0)), 0.0)
        except (TypeError, ValueError):
            share = 0.0
        box = it.get("box_2d")
        try:
            box = [min(max(float(v), 0.0), 1000.0) for v in box]
            box = box if len(box) == 4 and box[2] > box[0] and box[3] > box[1] else None
        except (TypeError, ValueError):
            box = None
        conf = it.get("confidence")
        conf = conf if conf in ("high", "medium", "low") else "low"
        if cat == "unclear":
            conf = "low"
        items.append({"box": box, "name": name, "category": cat, "share": share, "confidence": conf,
                      "tip": str(it.get("tip", "")).strip()[:160]})
    if items:
        total = sum(i["share"] for i in items)
        if total <= 0:
            for i in items:
                i["share"] = 100.0 / len(items)
            total = 100.0
        for i in items:
            i["share"] = int(round(i["share"] * 100.0 / total))
        diff = 100 - sum(i["share"] for i in items)
        max(items, key=lambda i: i["share"])["share"] += diff
        items.sort(key=lambda i: -i["share"])
    return {"items": items, "message": str(data.get("message", ""))[:200]}


def ask_model(image_b64, media_type, language):
    payload = {
        "model": MODEL,
        "max_tokens": 1500,
        "system": SYSTEM,
        "messages": [{"role": "user", "content": [
            {"type": "image", "source": {"type": "base64", "media_type": media_type, "data": image_b64}},
            {"type": "text", "text": "Sort the waste in this photo. Write item names and tips in %s. Reply with JSON only." % language},
        ]}],
    }
    req = urllib.request.Request(
        "https://api.anthropic.com/v1/messages",
        data=json.dumps(payload).encode("utf-8"),
        headers={"content-type": "application/json", "x-api-key": API_KEY, "anthropic-version": "2023-06-01"},
    )
    with urllib.request.urlopen(req, timeout=90) as resp:
        data = json.load(resp)
    text = "".join(b.get("text", "") for b in data.get("content", []) if b.get("type") == "text")
    return parse_text(text)


def http_error_detail(e):
    """Short, safe description of an HTTP error from the AI service."""
    try:
        raw = e.read().decode("utf-8", "replace")
    except Exception:
        raw = ""
    try:
        msg = json.loads(raw).get("error", {}).get("message", "")
    except Exception:
        msg = ""
    return (msg or raw or str(e))[:240].replace("\n", " ")


def parse_text(text):
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end < start:
        raise ValueError("The model did not return JSON")
    return normalise(json.loads(text[start:end + 1]))


def ask_gemini(image_b64, media_type, language):
    """Free option: Google Gemini API (free tier from Google AI Studio)."""
    payload = {
        "systemInstruction": {"parts": [{"text": SYSTEM}]},
        "contents": [{"role": "user", "parts": [
            {"inlineData": {"mimeType": media_type, "data": image_b64}},
            {"text": "Sort the waste in this photo. Write item names and tips in %s. Reply with JSON only." % language},
        ]}],
        "generationConfig": {"responseMimeType": "application/json", "maxOutputTokens": 8192},
    }
    # Turning "thinking" off makes Gemini answer in a few seconds instead of 20-60 s.
    # Some models reject this setting (HTTP 400), so we fall back to the normal request for them.
    fast = json.loads(json.dumps(payload))
    fast["generationConfig"]["thinkingConfig"] = {"thinkingBudget": 0}
    fast3 = json.loads(json.dumps(payload))
    fast3["generationConfig"]["thinkingConfig"] = {"thinkingLevel": "minimal"}  # Gemini 3 models
    last = None
    started = time.time()
    for model in GOOD_MODEL + [m for m in GEMINI_MODELS if m not in GOOD_MODEL]:
        if time.time() - started > 30:  # never keep the person waiting through every backup model
            break
        url = "https://generativelanguage.googleapis.com/v1beta/models/%s:generateContent" % model
        data = None
        for body in (fast3 if "gemini-3" in model else fast, payload):
            req = urllib.request.Request(
                url, data=json.dumps(body).encode("utf-8"),
                headers={"content-type": "application/json", "x-goog-api-key": GEMINI_KEY},
            )
            t0 = time.time()
            err = None
            for attempt in (1, 2):
                try:
                    with urllib.request.urlopen(req, timeout=15) as resp:
                        data = json.load(resp)
                    print("Gemini %s answered in %.1f s" % (model, time.time() - t0))
                    break
                except urllib.error.HTTPError as e:
                    err = e
                    # 500/502/503/504 mean Google is overloaded for a moment ("high demand"): wait 2 s and retry once
                    if e.code in BUSY_CODES and attempt == 1:
                        print("Gemini %s: HTTP %s (busy), retrying in 2 s" % (model, e.code))
                        time.sleep(2)
                        continue
                    break
                except (socket.timeout, TimeoutError) as e:
                    err = e
                    break
            if data is not None:
                break
            if isinstance(err, urllib.error.HTTPError):
                if err.code == 400 and body is not payload:  # this model does not accept thinkingConfig
                    continue
                if err.code in (404, 429) or err.code in BUSY_CODES:  # not available, quota used up or overloaded: try the next model
                    print("Gemini %s: HTTP %s, trying next model" % (model, err.code))
                    last = err
                    break
                raise err
            print("Gemini %s timed out after %.0f s, trying next model" % (model, time.time() - t0))
            last = err
            break
        if data is None:
            continue
        parts = ((data.get("candidates") or [{}])[0].get("content") or {}).get("parts") or []
        text = "".join(p.get("text", "") for p in parts if not p.get("thought"))
        result = parse_text(text)
        if GOOD_MODEL != [model]:
            print("Photo sorting is using model: %s" % model)
        GOOD_MODEL[:] = [model]
        return result
    raise last or ValueError("No Gemini model available")


class Handler(SimpleHTTPRequestHandler):
    def _send(self, code, obj):
        body = json.dumps(obj).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def end_headers(self):
        if not self.path.startswith("/api/"):
            self.send_header("Cache-Control", "no-cache")
        super().end_headers()

    def do_GET(self):
        if self.path.split("?")[0].lower().endswith((".py", ".md")):
            return self._send(404, {"error": "not_found"})
        return super().do_GET()

    def do_HEAD(self):
        if self.path.split("?")[0].lower().endswith((".py", ".md")):
            return self._send(404, {"error": "not_found"})
        return super().do_HEAD()

    def _accounts(self, handler):
        try:
            n = int(self.headers.get("Content-Length", "0"))
            if not 0 < n <= 10_000:
                return self._send(413, {"error": "That request is not valid."})
            body = json.loads(self.rfile.read(n))
            if not isinstance(body, dict):
                raise ValueError
        except ValueError:
            return self._send(400, {"error": "That request is not valid."})
        try:
            return self._send(200, handler(body))
        except accounts.Refused as e:
            return self._send(400, {"error": str(e)})
        except Exception as e:
            print("Accounts request failed: %r" % (e,))
            return self._send(500, {"error": "Something went wrong on the server. Please try again."})

    def do_POST(self):
        route = accounts.ROUTES.get(self.path.split("?")[0])
        if route:
            return self._accounts(route)
        if self.path.split("?")[0] != "/api/sort":
            return self._send(404, {"error": "not_found"})
        try:
            n = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            n = 0
        if n <= 0 or n > 10_000_000:
            return self._send(413, {"error": "bad_size"})
        try:
            body = json.loads(self.rfile.read(n))
        except ValueError:
            return self._send(400, {"error": "bad_json"})
        if not (GEMINI_KEY or API_KEY):
            return self._send(503, {"error": "setup"})
        image = body.get("image")
        media = body.get("media_type", "image/jpeg")
        language = body.get("language") if body.get("language") in ("English", "Telugu", "Hindi") else "English"
        if not isinstance(image, str) or media not in ("image/jpeg", "image/png", "image/webp", "image/gif"):
            return self._send(400, {"error": "bad_image"})
        try:
            return self._send(200, (ask_gemini if GEMINI_KEY else ask_model)(image, media, language))
        except urllib.error.HTTPError as e:
            detail = http_error_detail(e)
            print("AI service error %s: %s" % (e.code, detail))
            if e.code == 429 or e.code in BUSY_CODES:
                return self._send(429, {"error": "busy", "detail": detail})
            return self._send(502, {"error": "upstream", "status": e.code, "detail": detail})
        except Exception as e:  # network problems, bad JSON from the model, etc.
            print("Photo sorting failed: %r" % (e,))
            if "CERTIFICATE_VERIFY_FAILED" in repr(e):
                print("Hint: Python cannot verify HTTPS certificates. On macOS with python.org Python, run 'Install Certificates.command' in /Applications/Python 3.x/.")
            return self._send(502, {"error": "failed", "detail": repr(e)[:200]})


if __name__ == "__main__":
    # Locally this stays private (127.0.0.1). Hosting platforms set PORT, so listen on all interfaces there.
    HOST = os.environ.get("HOST") or ("0.0.0.0" if os.environ.get("PORT") else "127.0.0.1")
    accounts.init()
    print("Accounts database: %s" % ("PostgreSQL" if accounts.DATABASE_URL else accounts.SQLITE_PATH))
    httpd = ThreadingHTTPServer((HOST, PORT), functools.partial(Handler, directory=ROOT))
    print("Binly is running at http://%s:%d" % (HOST, PORT))
    if GEMINI_KEY:
        print("Photo sorting: ready (free Gemini API, models: %s)" % ", ".join(GEMINI_MODELS))
    elif API_KEY:
        print("Photo sorting: ready (Claude API, model %s)" % MODEL)
    else:
        print("Photo sorting: NOT set up. Set GEMINI_API_KEY (free) first, see README.md")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped.")

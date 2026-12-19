# -*- coding: utf-8 -*-
"""تطبيق التعليق الصوتي الشخصي: واجهة عربية فوق VoiceStudio المحلي.
يقسّم النص لجمل، يولّد كل جملة، يفحصها آلياً، ويعيد المحاولة ثم يدمج.
تشغيل:  python -X utf8 server.py   ثم افتح http://127.0.0.1:5630
"""
import json, os, re, sys, time, difflib, subprocess, threading, uuid
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from urllib.parse import urlparse, unquote
import requests

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "out"); os.makedirs(OUT, exist_ok=True)
DICT = os.path.join(HERE, "dict.json")
VS = "http://127.0.0.1:3900"
VS_EXE = os.path.join(os.environ.get("LOCALAPPDATA", ""), "Programs", "VoiceStudio", "VoiceStudio.exe")
PORT = int(os.environ.get("PORT", "5630"))
SEEDS = ["101", "202", "303", "404", "505", "606"]

# ───────── الأرقام إلى حروف ─────────
ONES = ["", "واحد", "اثنين", "ثلاثة", "أربعة", "خمسة", "ستة", "سبعة", "ثمانية", "تسعة", "عشرة",
        "أحد عشر", "اثني عشر", "ثلاثة عشر", "أربعة عشر", "خمسة عشر", "ستة عشر", "سبعة عشر", "ثمانية عشر", "تسعة عشر"]
TENS = ["", "", "عشرين", "ثلاثين", "أربعين", "خمسين", "ستين", "سبعين", "ثمانين", "تسعين"]
HUND = ["", "مئة", "مئتين", "ثلاثمئة", "أربعمئة", "خمسمئة", "ستمئة", "سبعمئة", "ثمانمئة", "تسعمئة"]
SCALES = [(10**9, "مليار", "مليارين", "مليارات"), (10**6, "مليون", "مليونين", "ملايين"), (10**3, "ألف", "ألفين", "آلاف")]

def _below1000(n):
    parts = []
    if n >= 100: parts.append(HUND[n // 100]); n %= 100
    if n >= 20:
        t, o = divmod(n, 10)
        parts.append((ONES[o] + " و" + TENS[t]) if o else TENS[t])
    elif n: parts.append(ONES[n])
    return " و".join(parts)

def num2words(n):
    if n == 0: return "صفر"
    parts = []
    for val, one, two, plural in SCALES:
        q, n = divmod(n, val)
        if not q: continue
        if q == 1: parts.append(one)
        elif q == 2: parts.append(two)
        elif 3 <= q <= 10: parts.append(_below1000(q) + " " + plural)
        else: parts.append(_below1000(q) + " " + one)
    if n: parts.append(_below1000(n))
    return " و".join(parts)

AR_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789")

def digits_to_words(t):
    t = t.translate(AR_DIGITS)
    t = re.sub(r"(\d+)\s*[%٪]", lambda m: num2words(int(m.group(1))) + " بالمئة", t)
    t = re.sub(r"(?<=\d)[,٬](?=\d{3})", "", t)
    return re.sub(r"\d+", lambda m: num2words(int(m.group())), t)

# ───────── القاموس (نطق الكلمات) ─────────
TASHKEEL = re.compile("[\u064b-\u0652\u0640]")
def strip_marks(w): return TASHKEEL.sub("", w)

def load_dict():
    try: return json.load(open(DICT, encoding="utf-8"))
    except Exception: return {}
def save_dict(d): json.dump(d, open(DICT, "w", encoding="utf-8"), ensure_ascii=False, indent=1, sort_keys=True)

def apply_dict(t):
    d = load_dict()
    if not d: return t
    def rep(m):
        w = m.group()
        if TASHKEEL.search(w): return w            # كلمة شكّلها المستخدم تبقى كما هي
        if w in d: return d[w]
        if w[0] in "وفبلك" and w[1:] in d and len(w) > 3: return w[0] + d[w[1:]]
        return w
    return re.sub(r"[\u0621-\u0652]+", rep, t)

def learn(orig, edited):
    """كل كلمة غيّر المستخدم تشكيلها أو كتابتها في نفس الموضع تنحفظ في القاموس."""
    a = re.findall(r"[\u0621-\u0652]+", orig); b = re.findall(r"[\u0621-\u0652]+", edited)
    if len(a) != len(b): return []
    d = load_dict(); added = []
    for x, y in zip(a, b):
        if x != y and strip_marks(x) == strip_marks(y):
            d[strip_marks(x)] = y; added.append([strip_marks(x), y])
    if added: save_dict(d)
    return added

# ───────── تقسيم النص ─────────
def split_text(text, maxlen=95):
    text = apply_dict(digits_to_words(text.replace("\r", "")))
    parts = []
    for para in re.split(r"\n\s*\n", text):
        sents = []
        for chunk in re.split(r"(?<=[.؟!:])\s+|\n", para):
            chunk = chunk.strip()
            if not chunk: continue
            if len(strip_marks(chunk)) > maxlen:   # جملة طويلة: نقسمها عند الفواصل
                cur = ""
                for piece in re.split(r"(?<=[،,])\s+", chunk):
                    if cur and len(strip_marks(cur)) + len(strip_marks(piece)) > maxlen:
                        sents.append(cur.strip()); cur = piece
                    else: cur = (cur + " " + piece).strip()
                if cur: sents.append(cur)
            else: sents.append(chunk)
        if sents: parts.append(sents)
    return parts

# ───────── الفحص الآلي ─────────
NUMWORDS = set(" ".join(ONES + TENS + HUND).split()) | {
    "مليون", "مليونين", "ملايين", "مليار", "مليارين", "مليارات", "ألف", "ألفين", "آلاف", "صفر", "بالمئة",
    "مية", "المية", "الميه", "ميه", "ستمية", "ستميه", "حداعشر", "اثنعشر", "المئة", "مائة", "ومائة", "أربعه", "خمسه", "سته", "ثمانون", "ثلاث", "خمس", "عشر", "ست", "سبع", "تسع", "أربع", "ثمان"}
def _n(w):
    w = strip_marks(w); w = re.sub("[أإآ]", "ا", w).replace("ة", "ه").replace("ى", "ي")
    return w
NUMN = {_n(w) for w in NUMWORDS}
def norm_words(t):
    t = digits_to_words(t)
    out = []
    for w in re.findall(r"[\u0621-\u0652]+", t):
        w = _n(w)
        bare = w[1:] if w.startswith("و") and len(w) > 2 else w
        if w in NUMN or bare in NUMN: continue
        out.append(w)
    return out

_whisper = None; _wlock = threading.Lock()
def transcribe(path):
    global _whisper
    with _wlock:
        if _whisper is None:
            from faster_whisper import WhisperModel
            _whisper = WhisperModel("large-v3", device="cpu", compute_type="int8")
        segs, _ = _whisper.transcribe(path, language="ar")
        return " ".join(s.text.strip() for s in segs)

# ───────── VoiceStudio ─────────
def vs_ok():
    try: return requests.get(VS + "/profiles", timeout=3).ok
    except Exception: return False

def vs_start():
    if vs_ok(): return True
    if os.path.exists(VS_EXE): subprocess.Popen([VS_EXE], close_fds=True)
    for _ in range(40):
        time.sleep(2)
        if vs_ok(): return True
    return False

def generate(text, voice, speed, tries, check=True):
    best = None; log = []
    for seed in SEEDS[:max(1, tries)]:
        r = requests.post(VS + "/generate", data={"text": text, "profile_id": voice, "seed": seed,
                          "effect_preset": "raw", "speed": str(speed)}, timeout=3600)
        if not r.ok or "audio" not in r.headers.get("content-type", ""):
            raise RuntimeError(r.text[:300])
        name = uuid.uuid4().hex[:10] + ".wav"; path = os.path.join(OUT, name)
        open(path, "wb").write(r.content)
        dur = float(r.headers.get("x-audio-duration", 0))
        if check:
            heard = transcribe(path)
            score = difflib.SequenceMatcher(None, norm_words(text), norm_words(heard)).ratio()
        else: heard, score = "", 1.0
        log.append({"seed": seed, "score": round(score, 2), "heard": heard})
        cand = {"file": name, "score": round(score, 2), "heard": heard, "duration": dur, "seed": seed}
        if best is None or score > best["score"]:
            if best: _rm(best["file"])
            best = cand
        else: _rm(name)
        if score >= 0.99: break
    best["tries"] = log
    return best

def _rm(name):
    try: os.remove(os.path.join(OUT, name))
    except OSError: pass

def merge(items):
    """items: [{file, gap_ms}] → ملف MP3 واحد."""
    ins, flt = [], []
    for k, it in enumerate(items):
        p = os.path.join(OUT, os.path.basename(it["file"]))
        if not os.path.exists(p): raise RuntimeError("ملف ناقص: " + it["file"])
        ins += ["-i", p]; flt.append(f"[{k}]apad=pad_dur={max(0, int(it.get('gap_ms', 250))) / 1000}[a{k}]")
    fc = ";".join(flt) + ";" + "".join(f"[a{k}]" for k in range(len(items))) + f"concat=n={len(items)}:v=0:a=1"
    name = "تعليق-" + time.strftime("%Y%m%d-%H%M%S") + ".mp3"
    subprocess.run(["ffmpeg", "-y", "-v", "error", *ins, "-filter_complex", fc, "-b:a", "192k", os.path.join(OUT, name)], check=True)
    return name


# ───────── إضافة صوت جديد من عيّنة ─────────
TMP = os.path.join(OUT, "_samples"); os.makedirs(TMP, exist_ok=True)
MAX_REF = 18.0   # VoiceStudio يحتاج عيّنة أقل من 20 ثانية مع نصها المطابق

def voice_analyze(b64, filename):
    import base64
    tid = uuid.uuid4().hex[:10]
    raw = os.path.join(TMP, tid + "_raw" + (os.path.splitext(filename or "")[1][:6] or ".bin"))
    open(raw, "wb").write(base64.b64decode(b64.split(",")[-1]))
    full = os.path.join(TMP, tid + "_full.wav")
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", raw, "-ac", "1", "-ar", "44100", full], check=True)
    os.remove(raw)
    global _whisper
    with _wlock:
        if _whisper is None:
            from faster_whisper import WhisperModel
            _whisper = WhisperModel("large-v3", device="cpu", compute_type="int8")
        segs, info = _whisper.transcribe(full, language="ar", word_timestamps=True)
        words = [w for s in segs for w in s.words]
    if not words: raise RuntimeError("ما لقيت كلام واضح في التسجيل")
    total = info.duration
    keep = [w for w in words if w.end <= MAX_REF] or words[:1]
    end = min(total, keep[-1].end + 0.25) if len(keep) < len(words) else min(total, MAX_REF + 1.5)
    ref = os.path.join(TMP, tid + ".wav")
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", full, "-t", f"{end:.2f}", "-af", f"afade=t=out:st={max(0, end - 0.12):.2f}:d=0.12", ref], check=True)
    os.remove(full)
    return {"tmp": tid, "text": "".join(w.word for w in keep).strip(), "duration": round(end, 1),
            "total": round(total, 1), "trimmed": len(keep) < len(words)}

def voice_save(tid, name, text):
    ref = os.path.join(TMP, os.path.basename(tid) + ".wav")
    if not os.path.exists(ref): raise RuntimeError("العيّنة غير موجودة، حلّلها من جديد")
    if not name.strip() or not text.strip(): raise RuntimeError("الاسم ونص العيّنة مطلوبين")
    with open(ref, "rb") as f:
        r = requests.post(VS + "/profiles", data={"name": name.strip(), "ref_text": text.strip(), "kind": "clone"},
                          files={"ref_audio": ("ref.wav", f, "audio/wav")}, timeout=600)
    if not r.ok: raise RuntimeError(r.text[:300])
    os.remove(ref)
    return {"id": r.json()["id"], "name": r.json()["name"]}

def voice_delete(vid):
    r = requests.delete(VS + "/profiles/" + vid, timeout=30)
    if not r.ok: raise RuntimeError(r.text[:300])
    return {"ok": True}

# ───────── الخادم ─────────
class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def _send(self, code, body, ctype="application/json; charset=utf-8"):
        if not isinstance(body, bytes): body = json.dumps(body, ensure_ascii=False).encode("utf-8")
        self.send_response(code); self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body))); self.send_header("Cache-Control", "no-store"); self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        p = unquote(urlparse(self.path).path)
        if p == "/": return self._send(200, open(os.path.join(HERE, "index.html"), "rb").read(), "text/html; charset=utf-8")
        if p == "/api/status": return self._send(200, {"voicestudio": vs_ok()})
        if p == "/api/voices":
            try:
                vs = requests.get(VS + "/profiles", timeout=5).json()
                return self._send(200, [{"id": v["id"], "name": v["name"], "demo": bool(v.get("is_demo"))} for v in vs])
            except Exception as e: return self._send(503, {"error": "VoiceStudio غير شغال"})
        if p == "/api/dict": return self._send(200, load_dict())
        if p.startswith("/sample/"):
            f = os.path.join(TMP, os.path.basename(p) + ".wav")
            if os.path.exists(f): return self._send(200, open(f, "rb").read(), "audio/wav")
        if p.startswith("/audio/"):
            f = os.path.join(OUT, os.path.basename(p))
            if os.path.exists(f):
                return self._send(200, open(f, "rb").read(), "audio/mpeg" if f.endswith(".mp3") else "audio/wav")
        self._send(404, {"error": "غير موجود"})

    def do_POST(self):
        p = urlparse(self.path).path
        try:
            n = int(self.headers.get("Content-Length", 0)); b = json.loads(self.rfile.read(n) or b"{}")
            if p == "/api/start": return self._send(200, {"voicestudio": vs_start()})
            if p == "/api/prepare": return self._send(200, {"parts": split_text(b.get("text", ""))})
            if p == "/api/generate":
                return self._send(200, generate(b["text"], b["voice"], float(b.get("speed", 1.0)), int(b.get("tries", 4)), b.get("check", True)))
            if p == "/api/merge": return self._send(200, {"file": merge(b["items"])})
            if p == "/api/voice/analyze": return self._send(200, voice_analyze(b["audio"], b.get("filename", "")))
            if p == "/api/voice/save": return self._send(200, voice_save(b["tmp"], b.get("name", ""), b.get("text", "")))
            if p == "/api/voice/delete": return self._send(200, voice_delete(b["id"]))
            if p == "/api/learn": return self._send(200, {"added": learn(b.get("orig", ""), b.get("edited", ""))})
            if p == "/api/dict":
                d = load_dict(); k = strip_marks(b.get("word", "").strip()); v = b.get("say", "").strip()
                if k and v: d[k] = v
                elif k: d.pop(k, None)
                save_dict(d); return self._send(200, d)
            self._send(404, {"error": "غير موجود"})
        except Exception as e:
            self._send(500, {"error": str(e)[:400]})

if __name__ == "__main__":
    if not os.path.exists(DICT):
        save_dict({"لوائح": "لَوائِح", "محافظ": "مَحافِظ", "حوكمة": "حَوْكَمَة", "التنموي": "التَّنمَوي"})
    print("ready http://127.0.0.1:%d" % PORT, flush=True)
    ThreadingHTTPServer(("127.0.0.1", PORT), H).serve_forever()

"""สร้างเสียงพากย์จากไฟล์บทพากย์ (.md) ด้วย Gemini TTS

วิธีใช้ (รันจากโฟลเดอร์หลักของโปรเจกต์):
    python _ระบบ/tts_generate.py "เรื่อง/02-เหตุการณ์-911/บทพากย์.md"
    python _ระบบ/tts_generate.py "เรื่อง/02-เหตุการณ์-911/บทพากย์.md" --only 2      (สร้างเฉพาะกล่อง 2)
    python _ระบบ/tts_generate.py "เรื่อง/02-เหตุการณ์-911/บทพากย์.md" --voice Cruz --max-pause 0.35
    python _ระบบ/tts_generate.py "เรื่อง/02-เหตุการณ์-911/บทพากย์.md" --key GEMINI_API_KEY_2 --resume

    python _ระบบ/tts_generate.py x --list-keys      (ดูว่ามี key อะไรบ้าง และตัวไหนหมดโควตา ไม่เรียก API)

key: ค่าเริ่มต้น (auto) ใช้ทุกตัวแปร GEMINI_API_KEY, GEMINI_API_KEY_2, _3, ... ที่ตั้งไว้ เรียงตามเลข
ถ้า key หนึ่งหมดโควตา (HTTP 429) สคริปต์จะสลับไป key ถัดไปเองแล้วลองกล่องเดิมใหม่ และจำไว้ใน
_ระบบ/.quota_state.json (เก็บแค่ชื่อตัวแปรกับเวลา ไม่เก็บค่า key) รอบหน้าจะข้าม key นั้นจนกว่าโควตารีเซ็ต
ถ้าหมดทุก key จะหยุด บอกว่าเสร็จไปกี่กล่อง แล้วจบด้วย exit code 3
รันซ้ำด้วย --resume จะข้ามกล่องที่สร้างไว้แล้ว (ไฟล์ใหม่กว่าการแก้บทพากย์ครั้งล่าสุด)

อ่านทุกหัวข้อ "## กล่อง N" ที่มี **สไตล์:** และ **บท:** เป็น code block
ผลลัพธ์: โฟลเดอร์ เสียงพากย์/ ข้างไฟล์บทพากย์ (ในโฟลเดอร์ของเรื่องนั้น) มี block1.wav, block2.wav, ...
และ full.wav (ต่อกัน) ส่วนไฟล์ก่อนย่อช่วงเงียบอยู่ใน เสียงพากย์/raw/
API key อ่านจากตัวแปร GEMINI_API_KEY (หรือจาก registry ของ Windows ถ้ายังไม่ได้รีสตาร์ทแอป)
"""
import argparse
import base64
import json
import os
import re
import struct
import sys
import urllib.error
import urllib.request
from pathlib import Path

MODEL = "gemini-3.8-flash-tts"
GAP_SECONDS = 0.4  # ช่วงเงียบระหว่างกล่องใน full.wav


class QuotaError(RuntimeError):
    """โควตาของ key นี้หมด (HTTP 429)"""


STATE_FILE = Path(__file__).parent / ".quota_state.json"  # key ไหนหมดโควตาถึงเมื่อไร (เก็บแค่ชื่อตัวแปร ไม่เก็บค่า key)
KEY_RE = re.compile(r"^GEMINI_API_KEY(_\d+)?$")


def discover_key_names() -> list:
    """หาชื่อตัวแปร GEMINI_API_KEY, GEMINI_API_KEY_2, _3, ... ทั้งใน process และ registry"""
    names = {n for n in os.environ if KEY_RE.match(n)}
    if sys.platform == "win32":
        import winreg
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment") as k:
                i = 0
                while True:
                    try:
                        n = winreg.EnumValue(k, i)[0]
                    except OSError:
                        break
                    if KEY_RE.match(n):
                        names.add(n)
                    i += 1
        except OSError:
            pass
    return sorted(names, key=lambda n: int(n.rsplit("_", 1)[1]) if n[-1].isdigit() else 1)


def parse_retry(text: str) -> float:
    """แปลง '13h41m51.29s' เป็นวินาที"""
    total = 0.0
    for num, unit in re.findall(r"([0-9.]+)([hms])", text or ""):
        total += float(num) * {"h": 3600, "m": 60, "s": 1}[unit]
    return total


def load_state() -> dict:
    try:
        return json.loads(STATE_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def mark_exhausted(name: str, retry_text: str):
    import time
    st = load_state()
    wait = parse_retry(retry_text) or 3600
    st[name] = time.time() + wait
    STATE_FILE.write_text(json.dumps(st, indent=1), encoding="utf-8")


def get_api_key(name: str = "GEMINI_API_KEY") -> str:
    key = os.environ.get(name)
    if not key and sys.platform == "win32":
        import winreg
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment") as k:
                key, _ = winreg.QueryValueEx(k, name)
        except OSError:
            key = None
    if not key:
        sys.exit(f"ไม่พบตัวแปร {name} (ตั้งด้วย: setx {name} \"key\")")
    return key


def parse_blocks(md_text: str):
    pattern = re.compile(
        r"^## (กล่อง\s*\d+[^\n]*)\n.*?\*\*สไตล์:\*\*\s*```\s*\n(.*?)\n```.*?\*\*บท:\*\*\s*```\s*\n(.*?)\n```",
        re.S | re.M,
    )
    return [(m.group(1).strip(), m.group(2).strip(), m.group(3).strip()) for m in pattern.finditer(md_text)]


def parse_mime(mime: str):
    bits, rate = 16, 24000
    for p in mime.split(";"):
        p = p.strip()
        if p.lower().startswith("rate="):
            try:
                rate = int(p.split("=", 1)[1])
            except ValueError:
                pass
        elif p.startswith("audio/L"):
            try:
                bits = int(p.split("L", 1)[1])
            except ValueError:
                pass
    return bits, rate


def wav_bytes(pcm: bytes, bits: int, rate: int) -> bytes:
    block_align = bits // 8
    header = struct.pack(
        "<4sI4s4sIHHIIHH4sI", b"RIFF", 36 + len(pcm), b"WAVE", b"fmt ", 16, 1, 1,
        rate, rate * block_align, block_align, bits, b"data", len(pcm),
    )
    return header + pcm


def compress_silence(pcm: bytes, rate: int, max_gap: float, threshold: int = 600) -> bytes:
    """ย่อช่วงเงียบที่ยาวกว่า max_gap วินาที ให้เหลือ max_gap (เฉพาะเสียง 16-bit)"""
    samples = struct.unpack(f"<{len(pcm) // 2}h", pcm)
    win = rate // 100  # ตรวจทีละ 10 ms
    keep_wins = int(max_gap * 100)
    out, quiet = [], 0
    for i in range(0, len(samples), win):
        chunk = samples[i:i + win]
        if max((abs(x) for x in chunk), default=0) < threshold:
            quiet += 1
            if quiet > keep_wins:
                continue
        else:
            quiet = 0
        out.extend(chunk)
    return struct.pack(f"<{len(out)}h", *out)


def synthesize(api_key: str, text: str, style: str, voice: str):
    """เรียก REST API โดยตรง (SDK เวอร์ชันปัจจุบันยังไม่มีฟิลด์ mode)"""
    body = {
        "contents": [{"role": "user", "parts": [{
            "text": text,
            "speechMetadata": {"speaker": "Speaker 1", "style": f"Style: {style}"},
        }]}],
        "generationConfig": {
            "temperature": 1,
            "responseModalities": ["AUDIO"],
            "speechConfig": {"multiSpeakerVoiceConfig": {
                "mode": "VERBATIM",
                # API ต้องการผู้พูด 2–10 คน: Speaker 2 ใส่ไว้เฉย ๆ ไม่มีบทพูด
                "speakerVoiceConfigs": [
                    {"speaker": "Speaker 1", "voiceConfig": {"prebuiltVoiceConfig": {"voiceName": voice}}},
                    {"speaker": "Speaker 2", "voiceConfig": {"prebuiltVoiceConfig": {
                        "voiceName": "Zeno" if voice != "Zeno" else "Cruz"}}},
                ],
            }},
        },
    }
    req = urllib.request.Request(
        f"https://generativelanguage.googleapis.com/v1beta/models/{MODEL}:generateContent",
        data=json.dumps(body).encode("utf-8"),
        headers={"Content-Type": "application/json", "x-goog-api-key": api_key},
    )
    try:
        with urllib.request.urlopen(req, timeout=300) as r:
            resp = json.load(r)
    except urllib.error.HTTPError as e:
        detail = e.read().decode("utf-8", "replace")
        if e.code == 429:
            m = re.search(r"retry in ([0-9hms.]+)", detail)
            raise QuotaError(m.group(1) if m else "ไม่ทราบ")
        raise RuntimeError(f"HTTP {e.code}: {detail[:800]}")
    pcm, mime = bytearray(), ""
    for cand in resp.get("candidates", []):
        for part in cand.get("content", {}).get("parts", []):
            d = part.get("inlineData")
            if d and d.get("data"):
                pcm.extend(base64.b64decode(d["data"]))
                mime = d.get("mimeType", "")
    if not pcm:
        raise RuntimeError(f"API ไม่ส่งเสียงกลับมา: {json.dumps(resp, ensure_ascii=False)[:800]}")
    return bytes(pcm), mime


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("md")
    ap.add_argument("--voice", default="Cruz")
    ap.add_argument("--only", type=int, help="สร้างเฉพาะกล่องหมายเลขนี้")
    ap.add_argument("--max-pause", type=float, default=0.35,
                    help="ย่อช่วงเงียบให้ยาวไม่เกินกี่วินาที (0 = ไม่ย่อ, ไฟล์ดิบเก็บไว้ที่ raw/)")
    ap.add_argument("--key", default="auto",
                    help="auto = ใช้ทุกตัวแปร GEMINI_API_KEY, GEMINI_API_KEY_2, _3, ... ที่ตั้งไว้ "
                         "หรือระบุชื่อตัวแปรเองคั่นด้วยจุลภาค เมื่อ key หนึ่งหมดโควตาจะสลับไปตัวถัดไปเอง")
    ap.add_argument("--list-keys", action="store_true",
                    help="แสดงรายชื่อ key ที่พบ และสถานะโควตาที่จำไว้ แล้วจบ (ไม่เรียก API)")
    ap.add_argument("--resume", action="store_true",
                    help="ข้ามกล่องที่สร้างไว้แล้วหลังแก้บทพากย์ครั้งล่าสุด")
    args = ap.parse_args()

    import time
    names = discover_key_names() if args.key == "auto" else [n.strip() for n in args.key.split(",") if n.strip()]
    state = load_state()
    if args.list_keys:
        for n in names:
            until = state.get(n, 0)
            left = until - time.time()
            print(f"{n}: " + (f"หมดโควตา อีกราว {left / 3600:.1f} ชม. จะใช้ได้" if left > 0 else "พร้อมใช้"))
        return

    md_path = Path(args.md)
    blocks = parse_blocks(md_path.read_text(encoding="utf-8"))
    if not blocks:
        sys.exit("ไม่พบหัวข้อ '## กล่อง' ในไฟล์")

    out_dir = md_path.resolve().parent / "เสียงพากย์"
    out_dir.mkdir(parents=True, exist_ok=True)
    keys = []
    for name in names:
        if state.get(name, 0) > time.time():
            print(f"ข้าม {name} (หมดโควตา อีกราว {(state[name] - time.time()) / 3600:.1f} ชม. จะใช้ได้)")
            continue
        try:
            keys.append((name, get_api_key(name)))
        except SystemExit:
            print(f"ข้าม {name} (ยังไม่ได้ตั้งค่า)")
    if not keys:
        print("ไม่มี key ที่ยังเหลือโควตา รอโควตารีเซ็ตแล้วรันคำสั่งเดิมพร้อม --resume หรือใช้ tts_edge.py แทน")
        sys.exit(3)
    ki = 0
    md_mtime = md_path.stat().st_mtime

    def is_fresh(i: int) -> bool:
        p = out_dir / f"block{i}.wav"
        return p.exists() and p.stat().st_mtime > md_mtime

    print(f"ใช้ key จากตัวแปร {keys[ki][0]} (สำรอง: {', '.join(n for n, _ in keys[1:]) or 'ไม่มี'})")
    used = {}  # กล่อง -> ชื่อ key ที่ใช้สร้าง
    fmt = None
    for i, (title, style, text) in enumerate(blocks, 1):
        if args.only and i != args.only:
            continue
        if args.resume and is_fresh(i):
            print(f"ข้าม {title} (สร้างไว้แล้ว)")
            continue
        print(f"กำลังสร้าง {title} ...", flush=True)
        while True:
            try:
                pcm, mime = synthesize(keys[ki][1], text, style, args.voice)
                used[i] = keys[ki][0]
                break
            except QuotaError as q:
                print(f"  โควตาของ {keys[ki][0]} หมด (รอได้อีกราว {q})")
                mark_exhausted(keys[ki][0], str(q))
                if ki + 1 < len(keys):
                    ki += 1
                    print(f"  สลับไปใช้ {keys[ki][0]} แล้วลองกล่องนี้ใหม่", flush=True)
                    continue
                done = [n for n in range(1, len(blocks) + 1) if is_fresh(n)]
                print(f"\nโควตาของทุก key หมดแล้ว")
                print(f"กล่องที่สร้างเสร็จแล้ว: {done or 'ยังไม่มี'} จากทั้งหมด {len(blocks)} กล่อง")
                print("เมื่อโควตารีเซ็ต รันคำสั่งเดิมพร้อม --resume เพื่อสร้างเฉพาะกล่องที่เหลือ")
                sys.exit(3)
        bits, rate = parse_mime(mime)
        fmt = (bits, rate)
        raw_dir = out_dir / "raw"
        raw_dir.mkdir(exist_ok=True)
        (raw_dir / f"block{i}.wav").write_bytes(wav_bytes(pcm, bits, rate))
        if args.max_pause > 0 and bits == 16:
            before = len(pcm) / (rate * 2)
            pcm = compress_silence(pcm, rate, args.max_pause)
            print(f"  ย่อช่วงเงียบ: {before:.1f} -> {len(pcm) / (rate * 2):.1f} วินาที")
        path = out_dir / f"block{i}.wav"
        path.write_bytes(wav_bytes(pcm, bits, rate))
        print(f"  -> {path}  ({len(pcm) / (rate * bits // 8):.1f} วินาที)")

    if not args.only and all(is_fresh(n) for n in range(1, len(blocks) + 1)):
        if fmt is None:  # ทุกกล่องข้ามไปหมด อ่านรูปแบบเสียงจากไฟล์แรก
            import wave
            with wave.open(str(out_dir / "block1.wav")) as w:
                fmt = (w.getsampwidth() * 8, w.getframerate())
        bits, rate = fmt
        gap = b"\x00" * int(rate * GAP_SECONDS) * (bits // 8)
        full = bytearray()
        for i in range(1, len(blocks) + 1):
            data = (out_dir / f"block{i}.wav").read_bytes()[44:]
            full.extend(data + (gap if i < len(blocks) else b""))
        (out_dir / "full.wav").write_bytes(wav_bytes(bytes(full), bits, rate))
        print(f"รวมทั้งหมด -> {out_dir / 'full.wav'}  ({len(full) / (rate * bits // 8):.1f} วินาที)")
    if used:
        print("key ที่ใช้: " + ", ".join(f"กล่อง {b} = {n}" for b, n in sorted(used.items())))


if __name__ == "__main__":
    main()

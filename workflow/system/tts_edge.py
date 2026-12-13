"""สร้างเสียงพากย์จากไฟล์บทพากย์ (.md) ด้วย edge-tts (ฟรี ไม่มีโควตา)

ใช้ไฟล์บทพากย์รูปแบบเดียวกับ tts_generate.py (หัวข้อ "## กล่อง N" + **บท:** code block)
edge-tts ไม่รองรับคำสั่งสไตล์ จึงอ่านเฉพาะบท ส่วน **สไตล์:** ถูกข้าม

วิธีใช้ (รันจากโฟลเดอร์หลักของโปรเจกต์):
    python _ระบบ/tts_edge.py "เรื่อง/02-เหตุการณ์-911/บทพากย์.md"
    python _ระบบ/tts_edge.py "เรื่อง/02-เหตุการณ์-911/บทพากย์.md" --rate +15% --voice th-TH-PremwadeeNeural

ผลลัพธ์ในโฟลเดอร์ เสียงพากย์/ ข้างไฟล์บทพากย์:
    block1.wav, block2.wav, ...   เสียงแยกตามกล่อง (48 kHz mono)
    full.wav                      เสียงรวม
    words.json                    เวลาของแต่ละคำใน full.wav (ใช้กับวิดีโอการ์ตูน 3D และซับ)
    lines.json                    เวลาของแต่ละวลีใน full.wav
"""
import argparse
import asyncio
import json
import subprocess
import sys
import wave
from pathlib import Path

import edge_tts
import numpy as np

sys.path.insert(0, str(Path(__file__).parent))
from tts_generate import parse_blocks  # noqa: E402

SR = 48000
PAUSE_TAG = "<short pause>"


def decode(mp3: bytes) -> np.ndarray:
    out = subprocess.run(
        ["ffmpeg", "-v", "error", "-i", "pipe:0", "-ar", str(SR), "-ac", "1", "-f", "s16le", "pipe:1"],
        input=mp3, capture_output=True, check=True,
    ).stdout
    return np.frombuffer(out, dtype=np.int16)


def trim(x: np.ndarray, thr: int = 300):
    idx = np.where(np.abs(x) > thr)[0]
    return (x[idx[0]:idx[-1] + 1], idx[0] / SR) if len(idx) else (x, 0.0)


async def speak(text: str, voice: str, rate: str):
    c = edge_tts.Communicate(text, voice, rate=rate, boundary="WordBoundary")
    buf, words = b"", []
    async for ch in c.stream():
        if ch["type"] == "audio":
            buf += ch["data"]
        elif ch["type"] == "WordBoundary":
            words.append({"w": ch["text"], "s": ch["offset"] / 1e7, "e": (ch["offset"] + ch["duration"]) / 1e7})
    return decode(buf), words


def write_wav(path: Path, y: np.ndarray):
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes(y.tobytes())


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("md")
    ap.add_argument("--voice", default="th-TH-NiwatNeural")
    ap.add_argument("--rate", default="+8%", help="ความเร็ว เช่น +0%%, +10%%, -5%%")
    ap.add_argument("--pause", type=float, default=0.35, help="ช่วงเงียบตรง <short pause> (วินาที)")
    ap.add_argument("--block-gap", type=float, default=0.4, help="ช่วงเงียบระหว่างกล่องใน full.wav (วินาที)")
    args = ap.parse_args()

    md = Path(args.md)
    blocks = parse_blocks(md.read_text(encoding="utf-8"))
    if not blocks:
        sys.exit("ไม่พบหัวข้อ '## กล่อง' ในไฟล์")
    out = md.resolve().parent / "เสียงพากย์"
    out.mkdir(parents=True, exist_ok=True)

    full, words, lines, t = [], [], [], 0.0
    for bi, (title, _style, text) in enumerate(blocks, 1):
        print(f"กำลังสร้าง {title} ...", flush=True)
        phrases = [p.strip() for p in text.split(PAUSE_TAG) if p.strip()]
        parts, bt = [], 0.0
        for pi, ph in enumerate(phrases):
            a, ws = await speak(ph, args.voice, args.rate)
            a, off = trim(a)
            for w in ws:
                words.append({"w": w["w"], "s": round(w["s"] - off + t + bt, 3),
                              "e": round(w["e"] - off + t + bt, 3), "block": bi})
            lines.append({"block": bi, "text": ph, "s": round(t + bt, 3), "e": round(t + bt + len(a) / SR, 3)})
            parts.append(a)
            bt += len(a) / SR
            if pi < len(phrases) - 1:
                parts.append(np.zeros(int(args.pause * SR), np.int16))
                bt += args.pause
        y = np.concatenate(parts)
        write_wav(out / f"block{bi}.wav", y)
        print(f"  -> {out / f'block{bi}.wav'}  ({len(y) / SR:.1f} วินาที)")
        full.append(y)
        t += len(y) / SR
        if bi < len(blocks):
            full.append(np.zeros(int(args.block_gap * SR), np.int16))
            t += args.block_gap

    y = np.concatenate(full)
    write_wav(out / "full.wav", y)
    (out / "words.json").write_text(json.dumps(words, ensure_ascii=False, indent=0), encoding="utf-8")
    (out / "lines.json").write_text(json.dumps(lines, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"รวมทั้งหมด -> {out / 'full.wav'}  ({len(y) / SR:.1f} วินาที, {len(words)} คำ)")


if __name__ == "__main__":
    asyncio.run(main())

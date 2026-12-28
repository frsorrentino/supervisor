"""Le parole di un filmato, con Whisper in locale (28/12/2026, supervisor-filmati-parole-28-12). Lo lancia cm-film.py col Python
di film.python, quello che ha openvino_genai e numpy: supervisor da solo non ne ha bisogno.

Uso: PYTHON cm-film-words.py MODELLO DISPOSITIVO CACHE LINGUA < audio   (32 bit float, mono, 16 kHz)
Stampa una riga JSON: {"voice": bool, "words": [{"from", "to", "text"}]}. Niente esce dal computer.
"""
import json
import sys


def voice(np, a):
    """C'e' almeno mezzo secondo sopra il rumore di fondo: sul silenzio Whisper inventa frasi."""
    step = 480   # 30 ms
    n = len(a) // step
    if n < 10:
        return False
    lev = np.sqrt((a[:n * step].reshape(n, step) ** 2).mean(axis=1))
    return int((lev > max(0.006, float(np.percentile(lev, 10)) * 4)).sum()) * 0.03 >= 0.5


def main(argv):
    model, device, cache, lang = argv
    import numpy as np
    a = np.frombuffer(sys.stdin.buffer.read(), np.float32)
    if not voice(np, a):   # prima di caricare il modello
        print(json.dumps({"voice": False, "words": []}))
        return 0
    import openvino_genai as og
    opts = {"CACHE_DIR": cache} if cache else {}
    r = og.WhisperPipeline(model, device, **opts).generate(a, language=f"<|{lang}|>", task="transcribe", return_timestamps=True)
    end = len(a) / 16000
    words = [{"from": round(max(0.0, c.start_ts), 1), "to": round(c.end_ts if c.end_ts > 0 else end, 1), "text": " ".join(c.text.split())} for c in r.chunks or []]
    print(json.dumps({"voice": True, "words": [w for w in words if w["text"]]}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

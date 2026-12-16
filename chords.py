"""Chord timeline for a split song: reads the harmonic stems (guitar, piano, other, bass)
and writes chords.json as [[start_seconds, "Am"], ...]. Uses numpy + ffmpeg only."""
import json, os, subprocess, sys
import numpy as np
SR, N, HOP = 11025, 4096, 551            # ~0.05 s hop
NOTES = ['C','C#','D','Eb','E','F','F#','G','Ab','A','Bb','B']

def load(path):
    if not os.path.exists(path): return None
    raw = subprocess.run(['ffmpeg', '-v', 'quiet', '-i', path, '-ac', '1', '-ar', str(SR), '-f', 'f32le', '-'], capture_output=True).stdout
    a = np.frombuffer(raw, dtype=np.float32)
    return a if len(a) else None

def chroma(x, lo, hi):
    if len(x) < N: x = np.pad(x, (0, N - len(x)))
    nf = 1 + (len(x) - N) // HOP
    idx = np.arange(N)[None, :] + HOP * np.arange(nf)[:, None]
    spec = np.abs(np.fft.rfft(x[idx] * np.hanning(N), axis=1)) ** 2
    f = np.fft.rfftfreq(N, 1 / SR)
    sel = (f >= lo) & (f <= hi)
    pc = (np.round(12 * np.log2(f[sel] / 440)) + 69).astype(int) % 12
    C = np.zeros((nf, 12))
    for k in range(12): C[:, k] = spec[:, sel][:, pc == k].sum(1)
    return C

def run(d):
    stems = {s: load(os.path.join(d, s + '.mp3')) for s in ['guitar', 'piano', 'other', 'bass']}
    L = max(len(v) for v in stems.values() if v is not None)
    mix = np.zeros(L, dtype=np.float32)
    for s in ['guitar', 'piano', 'other']:
        if stems[s] is not None: mix[:len(stems[s])] += stems[s]
    C = chroma(mix, 80, 2000)
    B = chroma(stems['bass'], 35, 260) if stems['bass'] is not None else np.zeros_like(C)
    n = min(len(C), len(B)); C, B = C[:n], B[:n]
    energy = C.sum(1) + B.sum(1)
    C = C / (C.sum(1, keepdims=True) + 1e-12); B = B / (B.sum(1, keepdims=True) + 1e-12)
    k = 15  # smooth over ~0.75 s
    ker = np.ones(k) / k
    C = np.apply_along_axis(lambda c: np.convolve(c, ker, 'same'), 0, C)
    B = np.apply_along_axis(lambda c: np.convolve(c, ker, 'same'), 0, B)
    names, T = [], []
    for r in range(12):
        for q, third in (('', 4), ('m', 3)):
            t = np.zeros(12); t[r] = 1.0; t[(r + third) % 12] = .8; t[(r + 7) % 12] = .8
            names.append(NOTES[r] + q); T.append(t / np.linalg.norm(t))
    T = np.array(T)
    S = C @ T.T + 0.35 * B[:, [i // 2 for i in range(24)]]
    # Viterbi with a cost for changing chord, so it doesn't flicker
    stay = 0.0; move = 0.12
    score = S[0].copy(); back = np.zeros((n, 24), dtype=int)
    for i in range(1, n):
        best = score.max(); arg = score.argmax()
        cand = np.where(score + stay >= best - move, np.arange(24), arg)
        back[i] = cand
        score = np.maximum(score + stay, best - move) + S[i]
    path = np.zeros(n, dtype=int); path[-1] = score.argmax()
    for i in range(n - 1, 0, -1): path[i - 1] = back[i, path[i]]
    quiet = energy < np.percentile(energy, 10) * 0.5
    out, last = [], None
    for i in range(n):
        c = 'N' if quiet[i] else names[path[i]]
        if c != last: out.append([round(i * HOP / SR, 2), c]); last = c
    # drop blips shorter than 0.6 s
    clean = []
    for j, (t, c) in enumerate(out):
        end = out[j + 1][0] if j + 1 < len(out) else t + 9
        if end - t < 0.6 and clean: continue
        if clean and clean[-1][1] == c: continue
        clean.append([t, c])
    with open(os.path.join(d, 'chords.json'), 'w') as f: json.dump(clean, f)

if __name__ == '__main__':
    run(sys.argv[1])

# -*- coding: utf-8 -*-
"""把超长截图分块交给 macOS Vision 做行级 OCR，再按 y 归并。
整图一次性送进去会返回 0 条（长宽比过于极端），所以必须分块。
每块高 2500、步进 2300，块内核只保留 y_local<2300 的行，保证每行都被完整覆盖一次。
"""
import json, subprocess, sys, os, difflib, re, shutil
from PIL import Image

HERE = os.path.dirname(os.path.abspath(__file__))
SWIFT = os.path.join(HERE, 'ocr_lines.swift')


def ocr_chunk(img_path, out_png, y0, y1, y_off):
    if not os.path.exists(out_png) or os.path.getmtime(out_png) < os.path.getmtime(img_path):
        Image.open(img_path).crop((0, y0, Image.open(img_path).size[0], y1)).save(out_png)
    r = subprocess.run(['swift', SWIFT, out_png, str(y_off)], capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(r.stderr[:400])
    return json.loads(r.stdout or '[]')


def norm(s):
    return re.sub(r'\s+', '', s or '')


def main(img_path, out_json):
    W, H = Image.open(img_path).size
    step, h = 2300, 2500
    cache = os.environ.get('OCR_CACHE') or os.path.join(
        os.path.dirname(os.path.abspath(out_json)), 'chunks')
    os.makedirs(cache, exist_ok=True)
    lines = []
    y0 = 0
    n = 0
    while y0 < H:
        y1 = min(H, y0 + h)
        png = os.path.join(cache, f'c{y0:05d}_{y1:05d}.png')
        chunk = ocr_chunk(img_path, png, y0, y1, y0)
        keep = [r for r in chunk if r['y'] - y0 < step]
        lines.extend(keep)
        n += 1
        print(f'{y0}-{y1}: raw {len(chunk)} keep {len(keep)}', file=sys.stderr)
        y0 += step

    # 归并跨块重复行（同一文字、y 相差很小）
    lines.sort(key=lambda r: (r['y'], r['x']))
    merged = []
    for r in lines:
        dup = False
        for k in merged[-40:]:
            if abs(k['y'] - r['y']) < 26 and abs(k['x'] - r['x']) < 40:
                a, b = norm(k['text']), norm(r['text'])
                if a == b or (a and b and difflib.SequenceMatcher(None, a, b).ratio() > 0.7):
                    if r['conf'] > k['conf'] or len(b) > len(a):
                        merged[merged.index(k)] = r
                    dup = True
                    break
        if not dup:
            merged.append(r)

    merged.sort(key=lambda r: r['y'])
    json.dump(merged, open(out_json, 'w'), ensure_ascii=False)
    print(f'chunks={n} raw_lines={len(lines)} merged_lines={len(merged)} -> {out_json}', file=sys.stderr)

    # 切片只是中间产物（一张长图 15 块≈14MB），lines.json 才是可复用缓存，跑完就清
    if not os.environ.get('OCR_KEEP_CHUNKS'):
        shutil.rmtree(cache, ignore_errors=True)


if __name__ == '__main__':
    main(sys.argv[1], sys.argv[2])

"""從照片辨識車牌。相片只在記憶體處理，不保存檔案。"""
from threading import Lock
import re
import unicodedata

_reader = None
_lock = Lock()


def normalize(plate):
    if not isinstance(plate, str):
        return ''
    plate = unicodedata.normalize('NFKC', plate)
    return re.sub(r'\s+', '', plate).upper()


def plate_key(plate):
    # OCR 可能漏掉連字號，比對時只看英數，顯示時仍保留輸入格式。
    return normalize(plate).replace('-', '')


def valid_plate(plate):
    return (4 <= len(plate_key(plate)) <= 12 and len(plate) <= 12
            and re.fullmatch(r'[A-Z0-9]+(?:-[A-Z0-9]+)?', plate) is not None)


def candidate(lines):
    matches = []
    fragments = []
    for box, text, score in lines or []:
        plate = re.sub(r'[.·•‧∙・:–—−]', '-', normalize(text))
        score = float(score)
        if score < 0.5:
            continue
        if valid_plate(plate) and re.search('[A-Z]', plate) and re.search('[0-9]', plate):
            matches.append((score, plate))
        if re.fullmatch(r'-?[A-Z0-9]{2,5}-?', plate):
            fragments.append((box, plate.strip('-'), score))
    # OCR 有時把連字號兩側切成兩個框。僅合併相鄰、同一行的字母與數字。
    for box, left, a in fragments:
        height = box[3][1] - box[0][1]
        for other, right, b in fragments:
            gap = other[0][0] - box[1][0]
            if not (-height * .3 <= gap <= height and abs(other[0][1] - box[1][1]) < height * .5):
                continue
            if (left.isalpha() and right.isdigit()) or (left.isdigit() and right.isalpha()):
                matches.append((min(a, b), left + '-' + right))
    return max(matches)[1] if matches else None


def detect(stream):
    from PIL import Image, ImageOps, UnidentifiedImageError
    import numpy as np
    from rapidocr_onnxruntime import RapidOCR

    try:
        with Image.open(stream, formats=['PNG', 'JPEG', 'WEBP']) as image:
            if image.width * image.height > 16_000_000 or min(image.size) < 20:
                raise ValueError('請選擇邊長至少 20 像素、總像素不超過 1,600 萬的照片')
            image.thumbnail((1500, 1500))
            rgb = ImageOps.exif_transpose(image).convert('RGB')
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError) as exc:
        raise ValueError('請選擇有效的 JPG、PNG 或 WebP 圖片') from exc
    global _reader
    with _lock:
        if _reader is None:
            _reader = RapidOCR()
        lines, _ = _reader(np.asarray(rgb)[:, :, ::-1].copy())
    return candidate(lines)

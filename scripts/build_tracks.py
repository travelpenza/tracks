#!/usr/bin/env python3
"""Собирает все GPX-треки клуба в один файл tracks.geojson.

Треки лежат по папкам вида туризма: Вело, Лыжи, Пешие, Сплав, Триатлон.
Новый трек = положить GPX в нужную папку и запустить скрипт (из корня репозитория):
    python3 scripts/build_tracks.py
Потом проверить вывод и отправить на GitHub:
    git add -A && git commit -m "Новые треки" && git push

У каждого трека в tracks.geojson: линия (упрощённая, чтобы файл был лёгким) и свойства
name, kind, distance_km, start_date, days, moving_hours, ele_min_m, ele_max_m,
circular, start_place, finish_place, source_file.

Названия мест старта и финиша берутся из открытой карты OpenStreetMap один раз и
запоминаются в scripts/places_cache.json (повторно сеть не нужна).
Набор высоты не считаем: по GPS он выходит завышенным в разы (у сплава — 2 км «подъёма»).
"""

import json
import math
import sys
import time
import unicodedata
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUTPUT = ROOT / "tracks.geojson"
PLACES_CACHE = Path(__file__).resolve().parent / "places_cache.json"

# Папка → вид туризма (английские коды понимает и приложение)
KINDS = {"Вело": "bike", "Лыжи": "ski", "Пешие": "hiking", "Сплав": "water", "Триатлон": "triathlon"}

# GPS-приборы без часов пишут «нулевую» дату — такие даты не настоящие
FAKE_DATE_BEFORE = "2013-01-01"
SIMPLIFY_M = 15  # точки ближе 15 м к линии выбрасываем: на карте не видно, файл в разы легче


def nfc(text):
    """Имена с Mac бывают в другой юникод-форме (й = и + ˘). Приводим к обычной."""
    return unicodedata.normalize("NFC", text or "").strip()


def km_between(a, b):
    """Расстояние между точками (lon, lat) в км."""
    lon1, lat1, lon2, lat2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    h = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    return 2 * 6371.0 * math.asin(math.sqrt(h))


def simplify(coords, tolerance_m=SIMPLIFY_M):
    """Упрощение линии (Дуглас — Пекер) без рекурсии."""
    if len(coords) < 3:
        return coords
    lat0 = math.radians(coords[0][1])
    xy = [(c[0] * 111320 * math.cos(lat0), c[1] * 110540) for c in coords]
    keep = [False] * len(coords)
    keep[0] = keep[-1] = True
    stack = [(0, len(coords) - 1)]
    while stack:
        i, j = stack.pop()
        (x1, y1), (x2, y2) = xy[i], xy[j]
        dx, dy = x2 - x1, y2 - y1
        norm = math.hypot(dx, dy) or 1e-9
        best, best_k = 0.0, None
        for k in range(i + 1, j):
            d = abs(dy * (xy[k][0] - x1) - dx * (xy[k][1] - y1)) / norm
            if d > best:
                best, best_k = d, k
        if best_k is not None and best > tolerance_m:
            keep[best_k] = True
            stack += [(i, best_k), (best_k, j)]
    return [c for c, k in zip(coords, keep) if k]


def read_times(root, ns):
    """Время точек. Возвращает (дата старта, дней, часов в движении) или пустые значения."""
    stamps = []
    for t in root.findall(".//g:trkpt/g:time", ns):
        try:
            stamps.append(datetime.fromisoformat(t.text.strip().replace("Z", "+00:00")))
        except (AttributeError, ValueError):
            pass
    if not stamps:
        return None, None, None
    stamps.sort()
    start = stamps[0].date().isoformat()
    if start < FAKE_DATE_BEFORE:
        return None, None, None
    unique = sorted(set(stamps))
    # Если у тысяч точек одна-две секунды, время записано «для галочки»: верим только дате
    if len(unique) < 100:
        return start, None, None
    days = (unique[-1].date() - unique[0].date()).days + 1
    if days > 21:  # трек склеен из разных поездок — длительность не считаем
        return start, None, None
    moving = sum(
        (b - a).total_seconds() for a, b in zip(unique, unique[1:]) if (b - a).total_seconds() <= 300
    )
    return start, days, round(moving / 3600, 1)


def place_name(lat, lon, cache):
    """Населённый пункт и район по координатам (OpenStreetMap, с запоминанием)."""
    key = f"{lat:.3f},{lon:.3f}"
    if key in cache:
        return cache[key]
    url = "https://nominatim.openstreetmap.org/reverse?" + urllib.parse.urlencode(
        {"lat": lat, "lon": lon, "format": "json", "zoom": 14, "accept-language": "ru"}
    )
    req = urllib.request.Request(url, headers={"User-Agent": "travelpenza-tracks/1.0 (github.com/travelpenza)"})
    try:
        import certifi, ssl  # у python.org-сборки нет корневых сертификатов
        ctx = ssl.create_default_context(cafile=certifi.where())
    except ImportError:
        ctx = None
    try:
        with urllib.request.urlopen(req, timeout=30, context=ctx) as r:
            a = json.load(r).get("address", {})
    except Exception as e:
        print(f"    (место не определилось: {e})")
        return None
    finally:
        time.sleep(1.1)  # правило OpenStreetMap: не чаще раза в секунду
    town = next((a[k] for k in ("city", "town", "village", "hamlet", "suburb", "municipality") if a.get(k)), None)
    district = a.get("county") or a.get("city_district")
    region = a.get("state")
    parts = [p for p in (town, district) if p]
    if region and region != "Пензенская область":
        parts.append(region)
    cache[key] = ", ".join(dict.fromkeys(parts)) or None
    return cache[key]


def read_gpx(path, kind, places):
    root = ET.parse(path).getroot()
    ns = {"g": root.tag.split("}")[0].strip("{")}
    name_el = root.find(".//g:trk/g:name", ns)
    if name_el is None:
        name_el = root.find(".//g:metadata/g:name", ns)
    name = nfc(name_el.text if name_el is not None else path.stem.replace("_", " "))

    coords = []
    for p in root.findall(".//g:trkpt", ns) or root.findall(".//g:rtept", ns):
        c = [round(float(p.get("lon")), 6), round(float(p.get("lat")), 6)]
        ele = p.find("g:ele", ns)
        if ele is not None and ele.text:
            c.append(round(float(ele.text), 1))
        coords.append(c)
    if len(coords) < 2:
        raise ValueError(f"{path.name}: в треке меньше двух точек")

    distance = sum(km_between(coords[i], coords[i + 1]) for i in range(len(coords) - 1))
    eles = [c[2] for c in coords if len(c) > 2]
    start_date, days, moving_hours = read_times(root, ns)
    start, finish = coords[0], coords[-1]
    circular = km_between(start, finish) < 2

    return {
        "type": "Feature",
        "properties": {
            "name": name,
            "kind": kind,
            "distance_km": round(distance, 1),
            "start_date": start_date,
            "days": days,
            "moving_hours": moving_hours,
            "ele_min_m": round(min(eles)) if eles else None,
            "ele_max_m": round(max(eles)) if eles else None,
            "circular": circular,
            "start_place": place_name(start[1], start[0], places),
            "finish_place": None if circular else place_name(finish[1], finish[0], places),
            "source_file": nfc(path.name),  # по нему club.json и приложение находят трек
        },
        "geometry": {"type": "LineString", "coordinates": simplify(coords)},
    }


def main():
    places = json.loads(PLACES_CACHE.read_text()) if PLACES_CACHE.exists() else {}
    features, problems = [], []
    for folder, kind in KINDS.items():
        for path in sorted((ROOT / folder).glob("*.gpx")):
            try:
                features.append(read_gpx(path, kind, places))
            except Exception as e:
                problems.append(f"{folder}/{path.name}: {e}")
            PLACES_CACHE.write_text(json.dumps(places, ensure_ascii=False, indent=1, sort_keys=True))
    unknown = [p.name for p in ROOT.iterdir() if p.is_dir() and not p.name.startswith(".")
               and nfc(p.name) not in KINDS and p.name != "scripts"]
    if not features:
        sys.exit("Не нашлось ни одного трека")

    features.sort(key=lambda f: (f["properties"]["start_date"] or "0", f["properties"]["name"]), reverse=True)
    OUTPUT.write_text(json.dumps({"type": "FeatureCollection", "features": features},
                                 ensure_ascii=False, separators=(",", ":")), encoding="utf-8")

    for f in features:
        p = f["properties"]
        where = p["start_place"] or "?"
        if not p["circular"]:
            where += f" → {p['finish_place'] or '?'}"
        print(f"  {p['kind']:9} {p['start_date'] or 'без даты':10}  {p['distance_km']:6} км  {p['name']}  ({where})")
    print(f"\nГотово: {len(features)} треков → {OUTPUT.name} ({OUTPUT.stat().st_size // 1024} КБ)")
    for p in problems:
        print(f"  ! не прочитан: {p}")
    for u in unknown:
        print(f"  ! папка «{u}» не знакома скрипту — добавьте её в KINDS")


if __name__ == "__main__":
    main()

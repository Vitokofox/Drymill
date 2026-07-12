import argparse
import json
import random
import re
import sys
import time
import urllib.error
import urllib.request
from collections import defaultdict, deque
from dataclasses import dataclass
from datetime import date, datetime, time as dt_time, timedelta
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class ProductProfile:
    key: str
    sort_name: str
    product_name: str
    width_mm: int
    thickness_mm: int
    lengths_mm: list[int]
    target_lpm: float
    grade: str
    bins: list[int]
    capacity_pieces: int
    reject_rate: float = 0.04
    weight: float = 1.0


REFERENCE_REPORT_PATH = Path(__file__).resolve().parents[2] / "app" / "frontend" / "modelo" / "Reporte_DryMill_2.0_2026-03-23.xlsx"
SHIFT_CONFIG_PATH = Path(__file__).resolve().parents[2] / "config" / "shift_config.json"
VELOCIDADES_LUGLOADER_PATH = Path(__file__).resolve().parents[2] / "app" / "frontend" / "modelo" / "velocidades_Lugloader.json"
LINE_MAX_LPM = 140.0


@dataclass(frozen=True)
class ReferencePiece:
    event_time: datetime
    profile_key: str
    product_name: str
    width_mm: int
    thickness_mm: int
    nominal_length: int
    measured_length: int
    output_length: int
    grade: str
    reject: bool


PRODUCTS = [
    ProductProfile(
        key="45x120",
        sort_name="45x120 Premium",
        product_name="MOLDURA 45x120 PREMIUM",
        width_mm=120,
        thickness_mm=45,
        lengths_mm=[3660, 4270, 4880],
        target_lpm=77.0,
        grade="1",
        bins=[1, 2, 3, 4],
        capacity_pieces=24,
        reject_rate=0.03,
    ),
    ProductProfile(
        key="19x85",
        sort_name="19x85 Cepillado",
        product_name="TABLA 19x85 CEP",
        width_mm=85,
        thickness_mm=19,
        lengths_mm=[3050, 3660, 3960],
        target_lpm=140.0,
        grade="2",
        bins=[5, 6, 7, 8, 9],
        capacity_pieces=34,
        reject_rate=0.05,
    ),
    ProductProfile(
        key="32x100",
        sort_name="32x100 Estructural",
        product_name="TABLA 32x100 ESTR",
        width_mm=100,
        thickness_mm=32,
        lengths_mm=[3050, 3660, 4270],
        target_lpm=98.0,
        grade="1",
        bins=[10, 11, 12, 13],
        capacity_pieces=28,
        reject_rate=0.035,
    ),
    ProductProfile(
        key="28x90",
        sort_name="28x90 Staker2",
        product_name="MOLDURA 28x90 ST2",
        width_mm=90,
        thickness_mm=28,
        lengths_mm=[2440, 3050, 3660],
        target_lpm=112.0,
        grade="3",
        bins=[14, 15, 16, 33],
        capacity_pieces=30,
        reject_rate=0.04,
    ),
]


def normalize_product_key(value: str) -> str:
    txt = " ".join(str(value or "").strip().split())
    return txt.lower()


def estimate_target_lpm(thickness_mm: float, width_mm: float) -> float:
    area = max(1.0, float(thickness_mm) * float(width_mm))
    base_area = 45.0 * 120.0
    estimated = 140.0 * (base_area / area)
    return max(55.0, min(LINE_MAX_LPM, estimated))


def parse_escuadria_key_dims(value: str) -> tuple[int, int]:
    txt = str(value or "").strip().lower().replace(" ", "")
    if "x" not in txt:
        return 0, 0
    left, right = txt.split("x", 1)
    try:
        return int(left), int(right)
    except Exception:
        return 0, 0


def _extract_potential_values_from_payload(raw: dict) -> dict[str, float]:
    extracted: dict[str, float] = {}

    values = raw.get("values")
    if isinstance(values, dict):
        for key, value in values.items():
            key_norm = str(key or "").strip().lower().replace(" ", "")
            if not key_norm:
                continue
            try:
                extracted[key_norm] = min(float(value), LINE_MAX_LPM)
            except Exception:
                continue

    for list_key in ["velocidadddes", "velocidades", "values_list"]:
        rows = raw.get(list_key)
        if not isinstance(rows, list):
            continue
        for row in rows:
            if not isinstance(row, dict):
                continue
            key_norm = str(row.get("escuadria") or row.get("key") or "").strip().lower().replace(" ", "")
            if not key_norm:
                continue
            speed = row.get("velocidad_potencial")
            if speed is None:
                speed = row.get("potential_lpm")
            if speed is None:
                speed = row.get("value")
            try:
                extracted[key_norm] = min(float(speed), LINE_MAX_LPM)
            except Exception:
                continue

    return extracted


def load_escuadria_potential_table() -> dict[str, Any]:
    defaults = {
        "base_escuadria": "45x120",
        "base_lpm": 140.0,
        "min_lpm": 1.0,
        "max_lpm": LINE_MAX_LPM,
        "values": {},
    }
    source_paths = [VELOCIDADES_LUGLOADER_PATH]
    for source_path in source_paths:
        if not source_path.exists():
            continue
        try:
            raw = json.loads(source_path.read_text(encoding="utf-8"))
            if not isinstance(raw, dict):
                continue
            cleaned_values = _extract_potential_values_from_payload(raw)
            if not cleaned_values:
                continue
            return {
                "base_escuadria": str(raw.get("base_escuadria") or defaults["base_escuadria"]).strip().lower().replace(" ", ""),
                "base_lpm": min(float(raw.get("base_lpm") or defaults["base_lpm"]), LINE_MAX_LPM),
                "min_lpm": float(raw.get("min_lpm") or defaults["min_lpm"]),
                "max_lpm": min(float(raw.get("max_lpm") or defaults["max_lpm"]), LINE_MAX_LPM),
                "values": cleaned_values,
            }
        except Exception:
            continue
    return defaults


def nearest_up_potential_for_escuadria(key: str, values: dict[str, Any], min_lpm: float, max_lpm: float) -> float | None:
    req_t, req_w = parse_escuadria_key_dims(key)
    if req_t <= 0 or req_w <= 0:
        return None

    parsed = []
    for esc_key, potential in (values or {}).items():
        t, w = parse_escuadria_key_dims(esc_key)
        if t <= 0 or w <= 0:
            continue
        parsed.append((esc_key, t, w, float(potential)))

    if not parsed:
        return None

    upper_rect = [item for item in parsed if item[1] >= req_t and item[2] >= req_w]
    if upper_rect:
        selected = min(
            upper_rect,
            key=lambda item: ((item[1] - req_t) + (item[2] - req_w), abs((item[1] * item[2]) - (req_t * req_w)))
        )
        return max(min_lpm, min(max_lpm, selected[3]))

    req_area = req_t * req_w
    upper_area = [item for item in parsed if (item[1] * item[2]) >= req_area]
    if upper_area:
        selected = min(upper_area, key=lambda item: ((item[1] * item[2]) - req_area, abs(item[1] - req_t) + abs(item[2] - req_w)))
        return max(min_lpm, min(max_lpm, selected[3]))

    selected = max(parsed, key=lambda item: item[1] * item[2])
    return max(min_lpm, min(max_lpm, selected[3]))


def calc_potential_lpm_for_escuadria(escuadria_key: str, table: dict[str, Any], fallback_target_lpm: float) -> float:
    key = str(escuadria_key or "").strip().lower().replace(" ", "")
    max_lpm = min(float(table.get("max_lpm") or LINE_MAX_LPM), LINE_MAX_LPM)
    min_lpm = min(float(table.get("min_lpm") or 1.0), max_lpm)
    if not key:
        return min(float(fallback_target_lpm), max_lpm)
    values = table.get("values") or {}
    if key in values:
        return max(min_lpm, min(max_lpm, float(values[key])))

    nearest = nearest_up_potential_for_escuadria(key, values, min_lpm, max_lpm)
    if nearest is not None:
        return float(nearest)
    return min(float(fallback_target_lpm), max_lpm)


def extract_dims_from_product_name(product_name: str) -> tuple[int, int]:
    txt = str(product_name or "").lower()
    match = re.search(r"(\d{2})\s*[xX]\s*(\d{2,3})", txt)
    if not match:
        return 0, 0
    try:
        return int(match.group(1)), int(match.group(2))
    except Exception:
        return 0, 0


def allocate_bins_for_profiles(profile_count: int) -> list[list[int]]:
    productive_bins = list(range(1, 31))
    if profile_count <= 0:
        return []
    groups = [[] for _ in range(profile_count)]
    for index, bin_id in enumerate(productive_bins):
        groups[index % profile_count].append(bin_id)
    if groups:
        groups[0].append(33)
    return groups


def parse_hhmm(value: str, fallback: tuple[int, int]) -> tuple[int, int]:
    try:
        hour_text, minute_text = str(value or "").strip().split(":", 1)
        hour = int(hour_text)
        minute = int(minute_text)
        if 0 <= hour <= 23 and 0 <= minute <= 59:
            return hour, minute
    except Exception:
        pass
    return fallback


def load_shift_selection() -> dict[str, Any]:
    config: dict[str, Any] = {}
    if SHIFT_CONFIG_PATH.exists():
        try:
            config = json.loads(SHIFT_CONFIG_PATH.read_text(encoding="utf-8"))
        except Exception:
            config = {}

    requested_date = str(config.get("fecha") or "").strip()
    try:
        shift_date = datetime.strptime(requested_date, "%Y-%m-%d").date() if requested_date else datetime.now().date()
    except ValueError:
        shift_date = datetime.now().date()

    start_hour, start_minute = parse_hhmm(config.get("inicio", "08:00"), (8, 0))
    end_hour, end_minute = parse_hhmm(config.get("termino", "17:30"), (17, 30))
    lunch_hour, lunch_minute = parse_hhmm(config.get("colacion", "12:15"), (12, 15))

    shift_start = datetime.combine(shift_date, dt_time(hour=start_hour, minute=start_minute))
    shift_end = datetime.combine(shift_date, dt_time(hour=end_hour, minute=end_minute))
    if shift_end <= shift_start:
        shift_end += timedelta(days=1)

    colacion_start = datetime.combine(shift_start.date(), dt_time(hour=lunch_hour, minute=lunch_minute))
    if colacion_start < shift_start:
        colacion_start += timedelta(days=1)
    colacion_end = colacion_start + timedelta(minutes=30)

    return {
        "fecha": shift_date.isoformat(),
        "nombre": str(config.get("nombre") or "Turno Simulado").strip() or "Turno Simulado",
        "inicio": shift_start.strftime("%H:%M"),
        "termino": shift_end.strftime("%H:%M"),
        "colacion": colacion_start.strftime("%H:%M"),
        "supervisor": str(config.get("supervisor") or "Simulador Local").strip() or "Simulador Local",
        "operador": str(config.get("operador") or "Linea Offline").strip() or "Linea Offline",
        "line_fill_green_percent": float(config.get("line_fill_green_percent", 95) or 95),
        "line_fill_amber_percent": float(config.get("line_fill_amber_percent", 80) or 80),
        "shift_start": shift_start,
        "shift_end": shift_end,
        "colacion_start": colacion_start,
        "colacion_end": colacion_end,
    }


def load_reference_dataframe() -> Any:
    if not REFERENCE_REPORT_PATH.exists():
        return None
    import pandas as pd

    df = pd.read_excel(REFERENCE_REPORT_PATH)
    if df.empty:
        return None

    df = df.copy()
    normalized_columns = {str(column).strip().upper(): column for column in df.columns}
    fecha_hora_column = normalized_columns.get("FECHA/HORA")
    if fecha_hora_column is not None:
        df["FECHA/HORA"] = pd.to_datetime(df[fecha_hora_column], errors="coerce")
    else:
        fecha_column = normalized_columns.get("FECHA")
        hora_column = normalized_columns.get("HORA")
        if fecha_column is None or hora_column is None:
            return None
        df["FECHA/HORA"] = pd.to_datetime(
            df[fecha_column].astype(str).str.strip() + " " + df[hora_column].astype(str).str.strip(),
            errors="coerce",
        )
    df = df[df["FECHA/HORA"].notna()]
    if df.empty:
        return None

    df["PRODUCTO"] = df["PRODUCTO"].fillna("Sin clasificación").astype(str).str.strip()
    df = df[df["PRODUCTO"] != ""]
    df["ESPESOR [mm]"] = pd.to_numeric(df["ESPESOR [mm]"], errors="coerce").fillna(0)
    df["ANCHO [mm]"] = pd.to_numeric(df["ANCHO [mm]"], errors="coerce").fillna(0)
    df["LARGO [mm]"] = pd.to_numeric(df["LARGO [mm]"], errors="coerce").fillna(0)
    df["GRADO"] = df["GRADO"].fillna("-").astype(str).str.strip()
    df["RECHAZADO"] = df["RECHAZADO"].fillna("").astype(str).str.strip().str.upper()
    df["__reject__"] = df["RECHAZADO"].isin(["SI", "SÍ", "YES", "TRUE", "1"])
    return df.sort_values("FECHA/HORA").reset_index(drop=True)


def _slice_day_window(df: Any, candidate_date: date, start_time: dt_time, end_time: dt_time) -> Any:
    start_dt = datetime.combine(candidate_date, start_time)
    end_dt = datetime.combine(candidate_date, end_time)
    if end_dt <= start_dt:
        end_dt += timedelta(days=1)
    mask = (df["FECHA/HORA"] >= start_dt) & (df["FECHA/HORA"] <= end_dt)
    return df.loc[mask].copy(), start_dt, end_dt


def select_reference_period(df: Any, shift_selection: dict[str, Any]) -> tuple[Any, dict[str, Any]]:
    if df is None or df.empty:
        return None, {"source": "fallback", "rows": 0}

    requested_date = datetime.strptime(shift_selection["fecha"], "%Y-%m-%d").date()
    start_hour, start_minute = parse_hhmm(shift_selection["inicio"], (8, 0))
    end_hour, end_minute = parse_hhmm(shift_selection["termino"], (17, 30))
    start_clock = dt_time(hour=start_hour, minute=start_minute)
    end_clock = dt_time(hour=end_hour, minute=end_minute)

    candidate_dates = sorted({ts.date() for ts in df["FECHA/HORA"]})
    exact_slice, exact_start, exact_end = _slice_day_window(df, requested_date, start_clock, end_clock)
    if exact_slice is not None and not exact_slice.empty:
        return exact_slice, {
            "source": str(REFERENCE_REPORT_PATH.name),
            "requested_date": requested_date.isoformat(),
            "applied_date": requested_date.isoformat(),
            "rows": int(len(exact_slice)),
            "period_start": exact_start.isoformat(),
            "period_end": exact_end.isoformat(),
        }

    candidates: list[tuple[int, Any, date, datetime, datetime]] = []
    for candidate_date in candidate_dates:
        day_slice, day_start, day_end = _slice_day_window(df, candidate_date, start_clock, end_clock)
        if day_slice is None or day_slice.empty:
            continue
        distance = abs((candidate_date - requested_date).days)
        candidates.append((distance, day_slice, candidate_date, day_start, day_end))

    if not candidates:
        return None, {"source": "fallback_no_period_rows", "requested_date": requested_date.isoformat(), "rows": 0}

    candidates.sort(key=lambda item: (item[0], -len(item[1])))
    _, best_slice, applied_date, period_start, period_end = candidates[0]
    return best_slice, {
        "source": str(REFERENCE_REPORT_PATH.name),
        "requested_date": requested_date.isoformat(),
        "applied_date": applied_date.isoformat(),
        "rows": int(len(best_slice)),
        "period_start": period_start.isoformat(),
        "period_end": period_end.isoformat(),
        "date_fallback": True,
    }


def build_profiles_from_period(df: Any) -> list[ProductProfile]:
    if df is None or df.empty:
        return PRODUCTS

    potential_table = load_escuadria_potential_table()
    grouped = []
    grouped_df = df.groupby(["PRODUCTO", "ESPESOR [mm]", "ANCHO [mm]"], dropna=False)
    for (product_name, thickness_raw, width_raw), group in grouped_df:
        count = int(len(group))
        if count <= 0:
            continue
        thickness = max(1, int(round(float(thickness_raw or 0))))
        width = max(1, int(round(float(width_raw or 0))))
        name_t, name_w = extract_dims_from_product_name(str(product_name))
        if name_t > 0 and name_w > 0:
            thickness, width = name_t, name_w
        lengths = [
            int(length)
            for length in group["LARGO [mm]"].dropna().astype(int).value_counts().head(4).index.tolist()
            if int(length) > 0
        ] or [3050]
        valid_grades = group["GRADO"].dropna().astype(str)
        grade = valid_grades.mode().iloc[0] if not valid_grades.empty else "-"
        reject_rate = max(0.01, float(group["__reject__"].mean() if count > 0 else 0.0))
        grouped.append({
            "product_name": str(product_name),
            "count": count,
            "thickness": thickness,
            "width": width,
            "lengths": lengths,
            "grade": str(grade),
            "target_lpm": calc_potential_lpm_for_escuadria(f"{thickness}x{width}", potential_table, estimate_target_lpm(thickness, width)),
            "reject_rate": reject_rate,
        })

    if not grouped:
        return PRODUCTS

    merged: dict[str, dict[str, Any]] = {}
    for item in grouped:
        key_id = f"{item['thickness']}x{item['width']}:{normalize_product_key(item['product_name'])}"
        existing = merged.get(key_id)
        if existing is None:
            merged[key_id] = {
                **item,
                "key_id": key_id,
                "_weighted_reject_sum": item["reject_rate"] * item["count"],
            }
            continue
        existing["count"] += item["count"]
        existing["_weighted_reject_sum"] += item["reject_rate"] * item["count"]
        existing["lengths"] = list(dict.fromkeys((existing.get("lengths") or []) + (item.get("lengths") or [])))[:4]

    grouped = []
    for merged_item in merged.values():
        merged_item["reject_rate"] = merged_item["_weighted_reject_sum"] / max(1, merged_item["count"])
        merged_item.pop("_weighted_reject_sum", None)
        grouped.append(merged_item)

    grouped.sort(key=lambda item: item["count"], reverse=True)
    bin_groups = allocate_bins_for_profiles(len(grouped))
    total_count = sum(item["count"] for item in grouped)
    profiles = []
    for index, item in enumerate(grouped):
        capacity = max(18, min(42, int(round(26 + (item["width"] * item["thickness"]) / 900.0))))
        assigned_bins = bin_groups[index] if index < len(bin_groups) and bin_groups[index] else [((index % 30) + 1)]
        profiles.append(ProductProfile(
            key=item["key_id"],
            sort_name=item["product_name"],
            product_name=item["product_name"],
            width_mm=item["width"],
            thickness_mm=item["thickness"],
            lengths_mm=item["lengths"],
            target_lpm=item["target_lpm"],
            grade=item["grade"],
            bins=assigned_bins,
            capacity_pieces=capacity,
            reject_rate=item["reject_rate"],
            weight=item["count"] / max(1, total_count),
        ))
    return profiles


def build_reference_pieces(period_df: Any) -> list[ReferencePiece]:
    if period_df is None or period_df.empty:
        return []
    pieces: list[ReferencePiece] = []
    for row in period_df.to_dict("records"):
        product_name = str(row.get("PRODUCTO") or "Sin clasificación").strip()
        thickness = max(1, int(round(float(row.get("ESPESOR [mm]") or 0))))
        width = max(1, int(round(float(row.get("ANCHO [mm]") or 0))))
        name_t, name_w = extract_dims_from_product_name(product_name)
        if name_t > 0 and name_w > 0:
            thickness, width = name_t, name_w
        nominal_length = int(round(float(row.get("LARGO [mm]") or 0)))
        if nominal_length <= 0:
            nominal_length = 3050
        timestamp = row.get("FECHA/HORA")
        reject = bool(row.get("__reject__", False))
        measured_length = nominal_length
        output_length = nominal_length if reject else max(int(nominal_length * 0.965), nominal_length - 25)
        pieces.append(ReferencePiece(
            event_time=timestamp.to_pydatetime() if hasattr(timestamp, "to_pydatetime") else timestamp,
            profile_key=f"{thickness}x{width}:{normalize_product_key(product_name)}",
            product_name=product_name,
            width_mm=width,
            thickness_mm=thickness,
            nominal_length=nominal_length,
            measured_length=measured_length,
            output_length=output_length,
            grade=str(row.get("GRADO") or "-"),
            reject=reject,
        ))
    return pieces


def infer_nominal_interval_seconds(reference_pieces: list[ReferencePiece], colacion_start: datetime, colacion_end: datetime) -> float:
    intervals = []
    previous_time = None
    for piece in reference_pieces:
        if previous_time is None:
            previous_time = piece.event_time
            continue
        delta_seconds = max(0.0, (piece.event_time - previous_time).total_seconds())
        lunch_overlap = overlap_seconds(previous_time, piece.event_time, colacion_start, colacion_end)
        effective_seconds = max(0.0, delta_seconds - lunch_overlap)
        if 0.1 <= effective_seconds <= 60.0:
            intervals.append(effective_seconds)
        previous_time = piece.event_time
    if not intervals:
        return 0.43
    intervals.sort()
    return max(0.43, intervals[len(intervals) // 2])


def overlap_seconds(start_a: datetime, end_a: datetime, start_b: datetime, end_b: datetime) -> float:
    latest_start = max(start_a, start_b)
    earliest_end = min(end_a, end_b)
    if earliest_end <= latest_start:
        return 0.0
    return (earliest_end - latest_start).total_seconds()


def load_reference_model() -> tuple[list[ProductProfile], dict[int, float], dict[str, Any]]:
    try:
        shift_selection = load_shift_selection()
        df = load_reference_dataframe()
        period_df, meta = select_reference_period(df, shift_selection)
        if period_df is None or period_df.empty:
            return PRODUCTS, {hour: 1.0 for hour in range(24)}, meta

        hourly_counts = period_df.groupby(period_df["FECHA/HORA"].dt.hour).size().to_dict()
        avg_hour = (sum(hourly_counts.values()) / max(1, len(hourly_counts))) if hourly_counts else 1.0
        hourly_factors = {
            hour: max(0.35, min(1.85, (hourly_counts.get(hour, 0) / avg_hour)))
            for hour in range(24)
        }
        profiles = build_profiles_from_period(period_df)
        meta.update({
            "profiles": len(profiles),
            "start": period_df["FECHA/HORA"].min().isoformat(),
            "end": period_df["FECHA/HORA"].max().isoformat(),
        })
        return profiles, hourly_factors, meta
    except Exception as exc:
        return PRODUCTS, {hour: 1.0 for hour in range(24)}, {"source": f"fallback_error:{exc}", "rows": 0}


class OfflineLineSimulator:
    def __init__(self, base_url: str, seed: int, tick_seconds: float, sim_minutes_per_tick: float, snapshot_every: int, max_ticks: int | None = None):
        self.base_url = base_url.rstrip("/")
        self.random = random.Random(seed)
        self.tick_seconds = max(0.2, tick_seconds)
        self.sim_minutes_per_tick = max(0.01, sim_minutes_per_tick)
        self.snapshot_every = max(1, snapshot_every)
        self.max_ticks = max_ticks if isinstance(max_ticks, int) and max_ticks > 0 else None
        self.shift_selection = load_shift_selection()
        self.shift_start = self.shift_selection["shift_start"]
        self.shift_end = self.shift_selection["shift_end"]
        self.colacion_start = self.shift_selection["colacion_start"]
        self.colacion_end = self.shift_selection["colacion_end"]

        self.reference_df = load_reference_dataframe()
        self.period_df, self.reference_meta = select_reference_period(self.reference_df, self.shift_selection)
        self.product_profiles = build_profiles_from_period(self.period_df)
        self.profile_by_key = {profile.key: profile for profile in self.product_profiles}
        self.reference_pieces = build_reference_pieces(self.period_df)
        self.reference_period_start = self.shift_start
        if self.reference_meta.get("period_start"):
            self.reference_period_start = datetime.fromisoformat(self.reference_meta["period_start"])
        self.reference_meta["profiles"] = len(self.product_profiles)
        self.reference_meta["start"] = self.reference_pieces[0].event_time.isoformat() if self.reference_pieces else None
        self.reference_meta["end"] = self.reference_pieces[-1].event_time.isoformat() if self.reference_pieces else None
        self.nominal_gap_seconds = infer_nominal_interval_seconds(self.reference_pieces, self.colacion_start, self.colacion_end)

        hourly_counts = defaultdict(int)
        for piece in self.reference_pieces:
            hourly_counts[self._sim_time_for_reference(piece.event_time).hour] += 1
        avg_hour = (sum(hourly_counts.values()) / max(1, len(hourly_counts))) if hourly_counts else 1.0
        self.hourly_factors = {
            hour: max(0.35, min(1.85, (hourly_counts.get(hour, 0) / avg_hour)))
            for hour in range(24)
        }

        self.sim_now = self.shift_start
        self.package_seq = 1
        self.sequence = 0
        self.tick_index = 0
        self.current_profile = self.product_profiles[0] if self.product_profiles else PRODUCTS[0]
        self.current_segment = None
        self.segments = []
        self.next_piece_index = 0
        self.last_piece_time = None
        self.target_total_pieces = len(self.reference_pieces)

        self.total_pieces = 0
        self.accepted_pieces = 0
        self.reject_pieces = 0
        self.rejects_to_33 = 0
        self.staker2_total = 0
        self.vol_entrada = 0.0
        self.vol_salida = 0.0
        self.long_entrada = 0.0
        self.long_salida = 0.0

        self.dead_fault_minutes = 0.0
        self.dead_manual_minutes = 0.0
        self.dead_fault_events = 0
        self.dead_manual_events = 0
        self.wood_shortage_minutes = 0.0
        self.wood_shortage_events = 0
        self.micro_gap_minutes = 0.0
        self.micro_gap_events = 0
        self.gap_events_ge_3s = 0
        self.gap_events_ge_5s = 0
        self.gap_events_ge_10s = 0
        self.last_effective_piece_at = None
        self.top_empty_gaps = []

        self.bins = self._build_bins()
        self.package_history = deque(maxlen=200)
        self.recent_piece_events = deque(maxlen=50)
        self.recent_piece_times = deque(maxlen=600)
        self.recent_accepted_times = deque(maxlen=600)
        self.recent_length_samples = deque(maxlen=600)

    def _build_bins(self) -> dict[int, dict[str, Any]]:
        bins = {}
        for bin_id in range(1, 34):
            sort_name = "Sin asignar"
            if bin_id == 31:
                sort_name = "Rechazos"
            elif bin_id == 32:
                sort_name = "COL"
            elif bin_id == 33:
                sort_name = "Staker 2"
            bins[bin_id] = {
                "bin_id": str(bin_id),
                "pieces": 0,
                "volume_m3": 0.0,
                "fill_percentage": 0.0,
                "sort_name": sort_name,
                "status": "spare",
                "enabled": True,
                "products_breakdown": defaultdict(int),
                "capacity_pieces": 180,
                "profile_key": None,
            }
        return bins

    def request_json(self, method: str, path: str, payload: dict | None = None) -> Any:
        url = f"{self.base_url}{path}"
        data = None
        headers = {}
        if payload is not None:
            data = json.dumps(payload).encode("utf-8")
            headers["Content-Type"] = "application/json"
        req = urllib.request.Request(url, data=data, headers=headers, method=method.upper())
        with urllib.request.urlopen(req, timeout=8) as response:
            raw = response.read().decode("utf-8")
        if not raw:
            return None
        return json.loads(raw)

    def configure_shift(self) -> None:
        payload = {
            "fecha": self.shift_selection["fecha"],
            "nombre": self.shift_selection["nombre"],
            "inicio": self.shift_start.strftime("%H:%M"),
            "termino": self.shift_end.strftime("%H:%M"),
            "colacion": self.colacion_start.strftime("%H:%M"),
            "supervisor": self.shift_selection["supervisor"],
            "operador": self.shift_selection["operador"],
            "line_fill_green_percent": self.shift_selection["line_fill_green_percent"],
            "line_fill_amber_percent": self.shift_selection["line_fill_amber_percent"],
        }
        self.request_json("POST", "/api/config/shift", payload)

    def reset_remote(self) -> None:
        self.request_json("POST", "/api/sim/offline/reset", self.build_snapshot())

    def run(self) -> None:
        self.configure_shift()
        self.reset_remote()
        print(f"[SIM] Iniciando simulacion offline contra {self.base_url}")
        print(f"[SIM] Tick real={self.tick_seconds:.2f}s | avance simulado={self.sim_minutes_per_tick:.3f} min/tick")
        print(
            f"[SIM] Fuente referencia: {self.reference_meta.get('source')} | fecha solicitada={self.reference_meta.get('requested_date')} "
            f"| fecha aplicada={self.reference_meta.get('applied_date')} | filas={self.reference_meta.get('rows')}"
        )
        try:
            while True:
                self.tick()
                if self.max_ticks is not None and self.tick_index >= self.max_ticks:
                    print(f"[SIM] Fin automatico tras {self.tick_index} ticks")
                    break
                if self.sim_now >= self.shift_end and self.next_piece_index >= len(self.reference_pieces):
                    print(f"[SIM] Fin de período {self.shift_start.strftime('%H:%M')}->{self.shift_end.strftime('%H:%M')} total={self.total_pieces}")
                    break
                time.sleep(self.tick_seconds)
        except KeyboardInterrupt:
            print("\n[SIM] Simulacion detenida por usuario")

    def tick(self) -> None:
        self.tick_index += 1
        step_end = min(self.shift_end, self.sim_now + timedelta(minutes=self.sim_minutes_per_tick))
        self._emit_reference_pieces_until(step_end)
        self.sim_now = step_end

        if self.tick_index % self.snapshot_every == 0:
            self.request_json("POST", "/api/sim/offline/pulse", self.build_snapshot())
            print(
                f"[SIM] {self.sim_now.strftime('%H:%M:%S')} | total={self.total_pieces} aceptadas={self.accepted_pieces} "
                f"rechazos={self.reject_pieces} paquetes={len(self.package_history)}"
            )

    def _start_segment(self, profile: ProductProfile, start_time: datetime) -> None:
        if self.current_segment is not None:
            self.current_segment["end"] = start_time
            self.segments.append(self.current_segment)
        self.current_segment = {
            "profile": profile,
            "start": start_time,
            "end": start_time,
            "accepted_pieces": 0,
            "fault_minutes": 0.0,
            "manual_minutes": 0.0,
            "wood_minutes": 0.0,
        }

    def _sim_time_for_reference(self, event_time: datetime) -> datetime:
        return self.shift_start + (event_time - self.reference_period_start)

    def _emit_reference_pieces_until(self, window_end: datetime) -> None:
        while self.next_piece_index < len(self.reference_pieces):
            reference_piece = self.reference_pieces[self.next_piece_index]
            simulated_piece_time = self._sim_time_for_reference(reference_piece.event_time)
            if simulated_piece_time > window_end:
                break
            self._register_gap_until(simulated_piece_time)
            self.sim_now = simulated_piece_time
            piece_event = self._create_piece_from_reference(reference_piece, simulated_piece_time)
            self.request_json("POST", "/api/sim/offline/pulse", {"piece_event": piece_event})
            self.last_piece_time = simulated_piece_time
            self.next_piece_index += 1

    def _register_gap_until(self, next_time: datetime) -> None:
        previous_time = self.last_piece_time or self.shift_start
        raw_gap_seconds = max(0.0, (next_time - previous_time).total_seconds())
        lunch_overlap_seconds = overlap_seconds(previous_time, next_time, self.colacion_start, self.colacion_end)
        effective_gap_seconds = max(0.0, raw_gap_seconds - lunch_overlap_seconds)
        excess_gap_seconds = max(0.0, effective_gap_seconds - self.nominal_gap_seconds)
        if effective_gap_seconds <= self.nominal_gap_seconds:
            return
        if effective_gap_seconds < 3.0:
            self.micro_gap_events += 1
            self.micro_gap_minutes += excess_gap_seconds / 60.0
            return
        self._register_pause(previous_time, next_time, excess_gap_seconds)

    def _register_pause(self, gap_start: datetime, gap_end: datetime, gap_seconds: float) -> None:
        gap_minutes = gap_seconds / 60.0
        if gap_seconds >= 3.0:
            self.gap_events_ge_3s += 1
        if gap_seconds >= 5.0:
            self.gap_events_ge_5s += 1
        if gap_seconds >= 10.0:
            self.gap_events_ge_10s += 1

        pause_type = self.random.choices(["wood", "fault", "manual"], weights=[0.46, 0.34, 0.20], k=1)[0]
        if pause_type == "wood":
            self.wood_shortage_minutes += gap_minutes
            self.wood_shortage_events += 1
            if self.current_segment is not None:
                self.current_segment["wood_minutes"] += gap_minutes
        elif pause_type == "fault":
            self.dead_fault_minutes += gap_minutes
            self.dead_fault_events += 1
            if self.current_segment is not None:
                self.current_segment["fault_minutes"] += gap_minutes
        else:
            self.dead_manual_minutes += gap_minutes
            self.dead_manual_events += 1
            if self.current_segment is not None:
                self.current_segment["manual_minutes"] += gap_minutes

        self.top_empty_gaps.append({
            "start": gap_start.isoformat(),
            "end": gap_end.isoformat(),
            "gap_seconds": round(gap_seconds, 3),
            "empty_seconds": round(gap_seconds, 3),
            "type": "real",
        })
        self.top_empty_gaps = sorted(self.top_empty_gaps, key=lambda item: item["gap_seconds"], reverse=True)[:10]

    def _create_piece_from_reference(self, reference_piece: ReferencePiece, piece_time: datetime) -> dict[str, Any]:
        profile = self.profile_by_key.get(reference_piece.profile_key)
        if profile is None:
            profile = ProductProfile(
                key=reference_piece.profile_key,
                sort_name=reference_piece.product_name,
                product_name=reference_piece.product_name,
                width_mm=reference_piece.width_mm,
                thickness_mm=reference_piece.thickness_mm,
                lengths_mm=[reference_piece.nominal_length],
                target_lpm=estimate_target_lpm(reference_piece.thickness_mm, reference_piece.width_mm),
                grade=reference_piece.grade,
                bins=allocate_bins_for_profiles(1)[0] or [1],
                capacity_pieces=28,
                reject_rate=0.02,
                weight=1.0,
            )
            self.profile_by_key[profile.key] = profile
            self.product_profiles.append(profile)

        if self.current_segment is None or self.current_segment["profile"].key != profile.key:
            self.current_profile = profile
            self._start_segment(profile, piece_time)

        self.sequence += 1
        nominal_length = reference_piece.nominal_length
        measured_length = reference_piece.measured_length
        output_length = reference_piece.output_length
        is_reject = reference_piece.reject

        if is_reject:
            bin_id = 31
            self.reject_pieces += 1
        else:
            bin_id = self._select_bin(profile)
            self.accepted_pieces += 1
            self.current_segment["accepted_pieces"] += 1
            if bin_id == 33:
                self.staker2_total += 1

        self.total_pieces += 1
        self.long_entrada += measured_length
        self.long_salida += output_length

        in_vol = (profile.width_mm * profile.thickness_mm * measured_length) / 1_000_000_000.0
        out_vol = (profile.width_mm * profile.thickness_mm * output_length) / 1_000_000_000.0
        self.vol_entrada += in_vol
        self.vol_salida += out_vol

        self.recent_piece_times.append(piece_time)
        self.recent_length_samples.append((piece_time, measured_length))
        if not is_reject:
            self.recent_accepted_times.append(piece_time)
            self.last_effective_piece_at = piece_time
            self._load_bin(profile, bin_id, out_vol, nominal_length, output_length, piece_time)

        piece_event = {
            "created_at": piece_time.isoformat(),
            "bin_id": bin_id,
            "reject": is_reject,
            "stop": False,
            "display_name": f"{profile.product_name} {nominal_length}",
            "display_length": nominal_length,
            "measured_length": measured_length,
            "length": {
                "name": str(nominal_length),
                "nominal": output_length,
                "value": output_length,
            },
            "product": {
                "name": profile.product_name,
                "description": profile.product_name,
                "width_nominal": profile.width_mm,
                "thickness_nominal": profile.thickness_mm,
                "grade": {"name": profile.grade},
            },
            "sequence": self.sequence,
        }
        self.recent_piece_events.append(piece_event)
        return piece_event

    def _select_bin(self, profile: ProductProfile) -> int:
        candidate_ids = list(profile.bins)
        candidate_ids.sort(key=lambda bin_id: self.bins[bin_id]["fill_percentage"])
        top_candidates = candidate_ids[: min(3, len(candidate_ids))]
        return self.random.choice(top_candidates)

    def _load_bin(self, profile: ProductProfile, bin_id: int, volume_m3: float, nominal_length: int, output_length: int, piece_time: datetime) -> None:
        state = self.bins[bin_id]
        state["sort_name"] = profile.sort_name
        state["status"] = "active"
        state["profile_key"] = profile.key
        state["capacity_pieces"] = profile.capacity_pieces
        state["pieces"] += 1
        state["volume_m3"] += volume_m3
        state["products_breakdown"][f"{profile.product_name} {nominal_length}"] += 1
        state["fill_percentage"] = min(100.0, (state["pieces"] / max(1, profile.capacity_pieces)) * 100.0)
        if state["fill_percentage"] >= 95.0:
            state["status"] = "full"
        if state["fill_percentage"] >= self.random.uniform(96.0, 100.0):
            self._evacuate_bin(bin_id, piece_time)

    def _evacuate_bin(self, bin_id: int, event_time: datetime) -> None:
        state = self.bins[bin_id]
        if state["pieces"] <= 0:
            return

        products_detail = []
        for name, count in sorted(state["products_breakdown"].items(), key=lambda item: item[1], reverse=True):
            products_detail.append({
                "name": name,
                "cant": int(count),
                "length_mm": self._extract_length_from_name(name),
                "grade": self.current_profile.grade,
                "class": "Normal",
            })

        package_id = self.package_seq
        self.package_seq += 1
        self.package_history.appendleft({
            "id": f"sim-{package_id}",
            "package_id": package_id,
            "serial": f"SIM-{package_id:05d}",
            "name": products_detail[0]["name"] if products_detail else state["sort_name"],
            "zone": f"Buzón {bin_id}",
            "timestamp": event_time.isoformat(),
            "pieces_total": int(state["pieces"]),
            "grade_summary": self.current_profile.grade,
            "class_summary": "Normal",
            "products_detail": products_detail,
        })

        state["pieces"] = 0
        state["volume_m3"] = 0.0
        state["fill_percentage"] = 0.0
        state["status"] = "spare"
        state["products_breakdown"] = defaultdict(int)

    def _extract_length_from_name(self, name: str) -> int | None:
        numbers = [int(token) for token in name.split() if token.isdigit()]
        return numbers[-1] if numbers else None

    def _effective_minutes(self) -> float:
        now = self.sim_now
        if now <= self.shift_start:
            return 0.0
        effective_end = min(now, self.shift_end)
        total = max(0.0, (effective_end - self.shift_start).total_seconds() / 60.0)
        overlap_start = max(self.shift_start, self.colacion_start)
        overlap_end = min(effective_end, self.colacion_end)
        if overlap_end > overlap_start:
            total -= (overlap_end - overlap_start).total_seconds() / 60.0
        return max(0.0, total)

    def _planned_effective_minutes(self) -> float:
        total = max(0.0, (self.shift_end - self.shift_start).total_seconds() / 60.0)
        total -= max(0.0, (self.colacion_end - self.colacion_start).total_seconds() / 60.0)
        return total

    def _current_segments(self) -> list[dict[str, Any]]:
        segments = list(self.segments[-8:])
        if self.current_segment is not None:
            live_segment = dict(self.current_segment)
            live_segment["end"] = self.sim_now
            segments.append(live_segment)
        return segments

    def build_snapshot(self) -> dict[str, Any]:
        effective_minutes = self._effective_minutes()
        planned_effective_minutes = self._planned_effective_minutes()
        dead_total = self.dead_fault_minutes + self.dead_manual_minutes
        available_minutes = max(0.0, effective_minutes - dead_total - self.wood_shortage_minutes)
        target_pieces_current = self._target_pieces_until(self.sim_now)
        target_pieces_shift = self.target_total_pieces
        target_lpm = self._weighted_target_lpm()
        ppm_actual = self.total_pieces / effective_minutes if effective_minutes > 0 else 0.0
        ritmo_real_ppm = self.accepted_pieces / available_minutes if available_minutes > 0 else 0.0
        usage_percent = (available_minutes / effective_minutes * 100.0) if effective_minutes > 0 else 0.0
        ritmo_percent = (ritmo_real_ppm / target_lpm * 100.0) if target_lpm > 0 else 0.0
        fo_rows, fo_expected_total, fo_percent = self._fo_rows()
        yield_percent = (self.accepted_pieces / self.total_pieces * 100.0) if self.total_pieces > 0 else 0.0
        reject_percent = (self.reject_pieces / self.total_pieces * 100.0) if self.total_pieces > 0 else 0.0
        trim_loss_volume = max(0.0, self.vol_entrada - self.vol_salida)
        trim_loss_percent = (trim_loss_volume / self.vol_entrada * 100.0) if self.vol_entrada > 0 else 0.0
        line_speed_lpm, line_recent_pieces, line_actual_cycle = self._line_speed_window(minutes=1)
        line_avg_speed_lpm, _, line_avg_cycle = self._line_speed_window(minutes=10)
        line_fill_lost_pieces = self.wood_shortage_minutes * target_lpm
        line_fill_total = self.total_pieces + line_fill_lost_pieces
        line_fill_percent = (self.total_pieces / line_fill_total * 100.0) if line_fill_total > 0 else 0.0
        avg_length_mm = self._average_recent_length_mm(minutes=10)
        line_material_speed_mpm = ((line_avg_speed_lpm * avg_length_mm) / 1000.0) if avg_length_mm > 0 else 0.0

        bins_payload = []
        total_bin_vol = sum(float(item["volume_m3"]) for item in self.bins.values())
        for bin_id in range(1, 34):
            state = self.bins[bin_id]
            volume = round(float(state["volume_m3"]), 3)
            bins_payload.append({
                "bin_id": str(bin_id),
                "pieces": int(state["pieces"]),
                "volume_m3": volume,
                "fill_percentage": round(float(state["fill_percentage"]), 1),
                "sort_name": state["sort_name"],
                "status": state["status"],
                "enabled": bool(state["enabled"]),
                "products_breakdown": [
                    {"name": name, "cant": int(count)}
                    for name, count in sorted(state["products_breakdown"].items(), key=lambda item: item[1], reverse=True)
                ],
                "percent": round((volume / total_bin_vol * 100.0), 1) if total_bin_vol > 0 else 0.0,
            })

        stats = {
            "total": self.total_pieces,
            "accepted_total": self.accepted_pieces,
            "rejects": self.reject_pieces,
            "reject_percent": round(reject_percent, 3),
            "staker2_total": self.staker2_total,
            "unclass_to_33": self.rejects_to_33,
            "vol_entrada": round(self.vol_entrada, 6),
            "vol_salida": round(self.vol_salida, 6),
            "trim_loss_volume": round(trim_loss_volume, 6),
            "trim_loss_percent": round(trim_loss_percent, 3),
            "long_entrada": round(self.long_entrada, 3),
            "long_salida": round(self.long_salida, 3),
            "ppm_actual": round(ppm_actual, 3),
            "yield_percent": round(yield_percent, 3),
            "fo_percent": round(fo_percent, 3),
            "fo_method": "offline_sim",
            "fo_escuadria_rows": fo_rows,
            "fo_effective_total": self.accepted_pieces,
            "fo_expected_total": round(fo_expected_total, 3),
            "usage_percent": round(usage_percent, 3),
            "ritmo_percent": round(ritmo_percent, 3),
            "ritmo_real_ppm": round(ritmo_real_ppm, 3),
            "target_lpm": round(target_lpm, 3),
            "target_lpm_base": round(target_lpm, 3),
            "target_lpm_dynamic": round(target_lpm, 3),
            "target_pieces_current": int(target_pieces_current),
            "target_pieces_shift": int(target_pieces_shift),
            "productive_minutes": round(max(0.0, effective_minutes - dead_total), 3),
            "available_minutes": round(available_minutes, 3),
            "dead_time_minutes_total": round(dead_total, 3),
            "dead_time_minutes_fault": round(self.dead_fault_minutes, 3),
            "dead_time_minutes_manual": round(self.dead_manual_minutes, 3),
            "dead_time_events_total": self.dead_fault_events + self.dead_manual_events,
            "wood_shortage_minutes": round(self.wood_shortage_minutes, 3),
            "wood_shortage_events": self.wood_shortage_events,
            "micro_gap_minutes": round(self.micro_gap_minutes, 3),
            "micro_gap_events": self.micro_gap_events,
            "gap_events_ge_3s": self.gap_events_ge_3s,
            "gap_events_ge_5s": self.gap_events_ge_5s,
            "gap_events_ge_10s": self.gap_events_ge_10s,
            "nominal_gap_seconds": 0.43,
            "real_gap_threshold_seconds": 3.0,
            "top_empty_gaps": self.top_empty_gaps,
            "last_effective_piece_at": self.last_effective_piece_at.isoformat() if isinstance(self.last_effective_piece_at, datetime) else None,
            "availability_percent": round(usage_percent, 3),
            "speed_window_seconds": 60,
            "line_effective_window_seconds": 60.0,
            "line_speed_lpm": round(line_speed_lpm, 3),
            "line_avg_speed_window_seconds": 600,
            "line_avg_effective_window_seconds": 600.0,
            "line_avg_speed_lpm": round(line_avg_speed_lpm, 3),
            "line_avg_cycle_seconds": round(line_avg_cycle, 3) if line_avg_cycle is not None else None,
            "line_avg_interval_samples": len(self.recent_piece_times),
            "line_target_lpm": round(target_lpm, 3),
            "line_recent_pieces": line_recent_pieces,
            "line_target_cycle_seconds": round(60.0 / target_lpm, 3) if target_lpm > 0 else None,
            "line_actual_cycle_seconds": round(line_actual_cycle, 3) if line_actual_cycle is not None else None,
            "line_material_speed_mpm": round(line_material_speed_mpm, 3),
            "line_fill_percent": round(line_fill_percent, 3),
            "line_fill_produced_pieces": float(self.total_pieces),
            "line_fill_lost_pieces": round(line_fill_lost_pieces, 3),
            "line_fill_total_opportunity": round(line_fill_total, 3),
            "line_fill_green_percent": self.shift_selection["line_fill_green_percent"],
            "line_fill_amber_percent": self.shift_selection["line_fill_amber_percent"],
            "potential_source": f"offline_sim:{self.reference_meta.get('source', 'fallback')}",
            "shift_name": self.shift_selection["nombre"],
            "shift_start": self.shift_start.isoformat(),
            "shift_end": self.shift_end.isoformat(),
            "colacion_start": self.colacion_start.isoformat(),
            "colacion_end": self.colacion_end.isoformat(),
            "planned_effective_minutes": round(planned_effective_minutes, 3),
            "timestamp": self.sim_now.isoformat(),
            "escuadria_mix_total_pieces": self.accepted_pieces,
            "escuadria_coverage_percent": 100.0 if self.accepted_pieces > 0 else 0.0,
            "escuadria_mix_top": self._mix_top(),
        }

        return {
            "stats": stats,
            "bins_live": {
                "bins": bins_payload,
                "total_volume_m3": round(total_bin_vol, 3),
                "period": {"start": self.shift_start.isoformat(), "end": self.sim_now.isoformat()},
            },
            "packages_history": {
                "count": len(self.package_history),
                "total_pieces": sum(int(item["pieces_total"]) for item in self.package_history),
                "shift_name": self.shift_selection["nombre"],
                "shift_start": self.shift_start.isoformat(),
                "shift_end": self.sim_now.isoformat(),
                "source_offset_hours": 0,
                "mode": "auto",
                "scope": "turno",
                "fallback_used": False,
                "items": list(self.package_history),
            },
            "recent_pieces": list(self.recent_piece_events),
        }

    def _line_speed_window(self, minutes: int) -> tuple[float, int, float | None]:
        cutoff = self.sim_now - timedelta(minutes=minutes)
        samples = [ts for ts in self.recent_piece_times if ts >= cutoff]
        if not samples:
            return 0.0, 0, None
        span_minutes = max(minutes, (samples[-1] - cutoff).total_seconds() / 60.0)
        lpm = len(samples) / span_minutes if span_minutes > 0 else 0.0
        cycle = (60.0 / lpm) if lpm > 0 else None
        return lpm, len(samples), cycle

    def _average_recent_length_mm(self, minutes: int) -> float:
        cutoff = self.sim_now - timedelta(minutes=minutes)
        values = [length for ts, length in self.recent_length_samples if ts >= cutoff]
        return sum(values) / len(values) if values else 0.0

    def _target_pieces_until(self, when: datetime) -> int:
        count = 0
        for piece in self.reference_pieces:
            if self._sim_time_for_reference(piece.event_time) <= when:
                count += 1
            else:
                break
        return count

    def _weighted_target_lpm(self) -> float:
        weights = defaultdict(int)
        for segment in self._current_segments():
            weights[segment["profile"].key] += int(segment["accepted_pieces"])
        if not weights:
            return self.current_profile.target_lpm
        total = sum(weights.values())
        weighted = 0.0
        for profile in self.product_profiles:
            count = weights.get(profile.key, 0)
            weighted += profile.target_lpm * count
        return weighted / max(1, total)

    def _fo_rows(self) -> tuple[list[dict[str, Any]], float, float]:
        rows = []
        factors = []
        expected_total = 0.0
        for segment in self._current_segments()[-8:]:
            profile = segment["profile"]
            end = segment.get("end") or self.sim_now
            total_minutes = max(0.0, (end - segment["start"]).total_seconds() / 60.0)
            if total_minutes <= 0:
                continue
            detencion = segment["fault_minutes"] + segment["manual_minutes"]
            shortage = segment["wood_minutes"]
            net_minutes = max(0.0, total_minutes - detencion - shortage)
            expected = profile.target_lpm * total_minutes
            expected_total += expected
            llenado = (segment["accepted_pieces"] / (segment["accepted_pieces"] + shortage * profile.target_lpm) * 100.0) if (segment["accepted_pieces"] + shortage * profile.target_lpm) > 0 else 0.0
            uso = (net_minutes / total_minutes * 100.0) if total_minutes > 0 else 0.0
            ritmo_ppm = (segment["accepted_pieces"] / net_minutes) if net_minutes > 0 else 0.0
            ritmo = (ritmo_ppm / profile.target_lpm * 100.0) if profile.target_lpm > 0 else 0.0
            factor = (segment["accepted_pieces"] / expected * 100.0) if expected > 0 else 0.0
            factors.append(factor)
            rows.append({
                "tipo": "Unico",
                "escuadria": profile.key,
                "inicio": segment["start"].strftime("%H:%M"),
                "fin": end.strftime("%H:%M"),
                "minutes_assigned": round(total_minutes, 2),
                "minutes": round(total_minutes, 2),
                "detencion_minutes": round(detencion, 2),
                "wood_shortage_minutes": round(shortage, 2),
                "pieces_effective": int(segment["accepted_pieces"]),
                "pieces_expected": round(expected, 2),
                "llenado_percent": round(llenado, 2),
                "uso_percent": round(uso, 2),
                "ritmo_percent": round(ritmo, 2),
                "factor_percent": round(factor, 3),
                "potential_lpm": round(profile.target_lpm, 3),
                "source": "tabla",
            })
        fo_percent = sum(factors) / len(factors) if factors else 0.0
        return rows, expected_total, fo_percent

    def _mix_top(self) -> list[dict[str, Any]]:
        counter = defaultdict(int)
        for segment in self._current_segments():
            counter[segment["profile"].key] += int(segment["accepted_pieces"])
        results = []
        for profile in self.product_profiles:
            pieces = counter.get(profile.key, 0)
            if pieces <= 0:
                continue
            results.append({
                "escuadria": profile.key,
                "pieces": pieces,
                "potential_lpm": profile.target_lpm,
                "source": "tabla",
            })
        results.sort(key=lambda item: item["pieces"], reverse=True)
        return results[:10]


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Simula una linea DryMill offline contra el backend local")
    parser.add_argument("--base-url", default="http://127.0.0.1:8000", help="URL base del backend local")
    parser.add_argument("--seed", type=int, default=20260421, help="Semilla random para repetir escenarios")
    parser.add_argument("--tick-seconds", type=float, default=1.0, help="Segundos reales por tick")
    parser.add_argument("--sim-minutes-per-tick", type=float, default=0.03, help="Minutos simulados que avanza cada tick")
    parser.add_argument("--snapshot-every", type=int, default=1, help="Cada cuantos ticks se publica snapshot completo")
    parser.add_argument("--max-ticks", type=int, default=0, help="Si es > 0, detiene la simulacion automaticamente tras ese numero de ticks")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    simulator = OfflineLineSimulator(
        base_url=args.base_url,
        seed=args.seed,
        tick_seconds=args.tick_seconds,
        sim_minutes_per_tick=args.sim_minutes_per_tick,
        snapshot_every=args.snapshot_every,
        max_ticks=args.max_ticks,
    )
    try:
        simulator.run()
    except urllib.error.URLError as exc:
        print(f"[SIM] No fue posible conectar al backend local: {exc}")
        return 1
    except Exception as exc:
        print(f"[SIM] Error inesperado: {exc}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
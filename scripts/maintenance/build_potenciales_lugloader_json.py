import json
from datetime import datetime
from pathlib import Path

from openpyxl import load_workbook
from openpyxl.utils.cell import range_boundaries


PROJECT_ROOT = Path(__file__).resolve().parents[2]
XLSX_PATH = PROJECT_ROOT / "app" / "frontend" / "modelo" / "Velocidades Sorter.xlsx"
OUTPUT_PATH = PROJECT_ROOT / "config" / "potenciales_lugloader.json"
TARGET_SHEET = "Velocidades Mix"
TARGET_TABLE = "Tabla13"


def normalize_escuadria_key(value: str) -> str | None:
    text = str(value or "").strip().lower().replace(" ", "")
    if "x" not in text:
        return None
    left, right = text.split("x", 1)
    try:
        t = int(float(left))
        w = int(float(right))
    except Exception:
        return None
    if t <= 0 or w <= 0:
        return None
    return f"{t}x{w}"


def main() -> int:
    if not XLSX_PATH.exists():
        print(f"[ERROR] No existe el archivo: {XLSX_PATH}")
        return 1

    wb = load_workbook(XLSX_PATH, data_only=True, read_only=False)
    if TARGET_SHEET not in wb.sheetnames:
        print(f"[ERROR] No existe la hoja '{TARGET_SHEET}' en {XLSX_PATH.name}")
        return 1

    ws = wb[TARGET_SHEET]
    if TARGET_TABLE not in ws.tables:
        print(f"[ERROR] No existe la tabla '{TARGET_TABLE}' en hoja '{TARGET_SHEET}'")
        return 1

    table = ws.tables[TARGET_TABLE]
    min_col, min_row, max_col, max_row = range_boundaries(table.ref)

    headers = [
        str(ws.cell(row=min_row, column=col).value or "").strip().lower()
        for col in range(min_col, max_col + 1)
    ]
    try:
        esc_idx = headers.index("escuadría")
    except ValueError:
        try:
            esc_idx = headers.index("escuadria")
        except ValueError:
            print("[ERROR] No se encontro columna 'Escuadria' en Tabla13")
            return 1

    try:
        pot_idx = headers.index("velocidad potencial")
    except ValueError:
        print("[ERROR] No se encontro columna 'Velocidad potencial' en Tabla13")
        return 1

    values = {}
    entries = []
    for row in range(min_row + 1, max_row + 1):
        esc_raw = ws.cell(row=row, column=min_col + esc_idx).value
        pot_raw = ws.cell(row=row, column=min_col + pot_idx).value
        esc_key = normalize_escuadria_key(esc_raw)
        if not esc_key:
            continue
        try:
            potential = float(pot_raw)
        except Exception:
            continue
        if potential <= 0:
            continue
        potential = min(140.0, round(potential, 3))
        values[esc_key] = potential
        entries.append({"escuadria": esc_key, "potential_lpm": potential})

    if not values:
        print("[ERROR] No se extrajeron potenciales validos de Tabla13")
        return 1

    entries.sort(key=lambda item: (int(item["escuadria"].split("x")[0]), int(item["escuadria"].split("x")[1])))

    payload = {
        "source": {
            "workbook": XLSX_PATH.name,
            "sheet": TARGET_SHEET,
            "table": TARGET_TABLE,
            "table_ref": table.ref,
            "exported_at": datetime.now().isoformat(),
        },
        "base_lpm": 140.0,
        "min_lpm": 1.0,
        "max_lpm": 140.0,
        "values": values,
        "entries": entries,
    }

    OUTPUT_PATH.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"[OK] Exportado {len(entries)} potenciales a {OUTPUT_PATH}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

from core.logging import logger

def get_mock_cascade_matrix() -> dict:
    return {
       "grades": ["Grado 1", "Grado 2", "Grado 3", "Económico"],
       "lengths": [4270, 3960, 3660, 3350, 3050],
       "status": {
          "Grado 1_4270": {"fill": 100, "bin": "1"},
          "Grado 1_3960": {"fill": 85, "bin": "2"},
          "Grado 1_3660": {"fill": 40, "bin": "3"},
          "Grado 1_3350": {"fill": 10, "bin": "4"},
          "Grado 1_3050": {"fill": 5, "bin": "5"},
          "Grado 2_4270": {"fill": 60, "bin": "6"},
          "Grado 2_3960": {"fill": 90, "bin": "7"},
          "Grado 2_3660": {"fill": 20, "bin": "8"},
          "Grado 2_3350": {"fill": 0, "bin": "9"},
          "Grado 2_3050": {"fill": 0, "bin": "10"},
          "Grado 3_4270": {"fill": 100, "bin": "11"},
          "Grado 3_3960": {"fill": 100, "bin": "12"},
          "Grado 3_3660": {"fill": 95, "bin": "13"},
          "Grado 3_3350": {"fill": 30, "bin": "14"},
          "Grado 3_3050": {"fill": 10, "bin": "15"}
       }
    }

def trigger_cascade_rule(source_grade: str, source_length: int, target_grade: str, target_length: int) -> dict:
    logger.info(f"[TISA INTEGRATION] Triggering Cascade: {source_grade} L={source_length} -> {target_grade} L={target_length}")
    # Simulate DB update logic
    return {
        "status": "success",
        "message": f"Regla de corte actualizada. Trim Saw despuntará sobrante a {target_length}mm."
    }

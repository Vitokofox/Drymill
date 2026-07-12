from datetime import datetime, date
from typing import Optional, List, Dict, Any
from repositories import (
    postgres_turno_repository,
    postgres_programa_repository,
    postgres_config_repository,
)
from core.logging import logger

def _parse_datetime(val: Any) -> Optional[datetime]:
    """
    Parsea de manera robusta una fecha y hora, soportando objetos datetime y strings ISO.
    Retorna datetimes timezone-naive (sin zona horaria) para evitar problemas de comparación.
    """
    if not val:
        return None
    dt = None
    if isinstance(val, datetime):
        dt = val
    elif isinstance(val, str):
        # Reemplazar Z por offset UTC para python < 3.11
        cleaned = val.replace('Z', '+00:00') if val.endswith('Z') else val
        dt = datetime.fromisoformat(cleaned)
    
    if dt is not None:
        if dt.tzinfo is not None:
            # Quitamos la zona horaria para estandarizar a naive datetime
            dt = dt.replace(tzinfo=None)
        return dt
    return None

def _parse_date(val: Any) -> Optional[date]:
    """
    Parsea de manera robusta una fecha, soportando objetos date, datetime y strings ISO.
    """
    if not val:
        return None
    if isinstance(val, date) and not isinstance(val, datetime):
        return val
    if isinstance(val, datetime):
        return val.date()
    if isinstance(val, str):
        if 'T' in val:
            return datetime.fromisoformat(val.replace('Z', '+00:00')).date()
        return date.fromisoformat(val)
    return None

def calcular_potencial_linea(maquinas: List[Dict[str, Any]]) -> float:
    """
    Calcula el potencial exigible de la línea a partir de la ponderación de las máquinas.
    Fórmula: potencial_linea = potencial_cepilladora * 0.70 + potencial_sorter * 0.30
    """
    return sum(
        float(m["potencial_lpm"]) * float(m["porcentaje_aporte"]) / 100.0
        for m in maquinas
    )

def crear_turno(payload: Dict[str, Any]) -> str:
    """
    Crea un turno en PostgreSQL y valida que no existan otros turnos activos (Regla 1).
    """
    estado = payload.get("estado", "BORRADOR")
    if estado == "ACTIVO":
        activo = postgres_turno_repository.get_turno_activo()
        if activo:
            raise ValueError("Ya existe un turno activo en el sistema.")
            
    # Normalizar valores de fechas y horas
    payload["fecha_turno"] = _parse_date(payload.get("fecha_turno"))
    payload["hora_inicio"] = _parse_datetime(payload.get("hora_inicio"))
    payload["hora_fin"] = _parse_datetime(payload.get("hora_fin"))
    
    if payload["hora_fin"] <= payload["hora_inicio"]:
        raise ValueError("La hora de término del turno debe ser mayor a la hora de inicio.")
        
    return postgres_turno_repository.create_turno(payload)

def obtener_turno_activo() -> Optional[Dict[str, Any]]:
    """
    Retorna el turno activo en PostgreSQL, si existe.
    """
    return postgres_turno_repository.get_turno_activo()

def actualizar_turno(id_turno: str, payload: Dict[str, Any]) -> None:
    """
    Actualiza la información de un turno. Valida regla de único activo (Regla 1).
    """
    current = postgres_turno_repository.get_turno_by_id(id_turno)
    if not current:
        raise ValueError(f"No se encontró el turno con ID {id_turno}")
        
    nuevo_estado = payload.get("estado")
    if nuevo_estado == "ACTIVO" and current.get("estado") != "ACTIVO":
        activo = postgres_turno_repository.get_turno_activo()
        if activo and str(activo["id_turno"]) != id_turno:
            raise ValueError("Ya existe un turno activo en el sistema.")
            
    if "fecha_turno" in payload:
        payload["fecha_turno"] = _parse_date(payload["fecha_turno"])
    if "hora_inicio" in payload:
        payload["hora_inicio"] = _parse_datetime(payload["hora_inicio"])
    if "hora_fin" in payload:
        payload["hora_fin"] = _parse_datetime(payload["hora_fin"])
        
    h_inicio = payload.get("hora_inicio") or current.get("hora_inicio")
    h_fin = payload.get("hora_fin") or current.get("hora_fin")
    if _parse_datetime(h_fin) <= _parse_datetime(h_inicio):
        raise ValueError("La hora de término del turno debe ser mayor a la hora de inicio.")
        
    postgres_turno_repository.update_turno(id_turno, payload)

def cerrar_turno(id_turno: str, payload: Dict[str, Any]) -> None:
    """
    Cierra el turno e interviene para cerrar automáticamente el programa activo 
    anterior usando el término del turno (Regla 8).
    """
    turno = postgres_turno_repository.get_turno_by_id(id_turno)
    if not turno:
        raise ValueError(f"No se encontró el turno con ID {id_turno}")
        
    hora_fin = payload.get("hora_fin")
    if not hora_fin:
        hora_fin = datetime.now()
    else:
        hora_fin = _parse_datetime(hora_fin)
        
    observaciones = payload.get("observaciones")
    
    # Regla 8: Si el turno se cierra y hay programa activo, cerrar ese programa con la hora_fin del turno
    prog_activo = postgres_programa_repository.get_programa_activo_by_turno(id_turno)
    if prog_activo:
        postgres_programa_repository.close_programa(prog_activo["id_programa"], hora_fin)
        
    postgres_turno_repository.close_turno(id_turno, hora_fin, observaciones)

def crear_programa(id_turno: str, payload: Dict[str, Any]) -> str:
    """
    Registra un nuevo programa asignando orden, potencial y horas según las reglas de negocio
    para evitar espacios (Regla 4) y traslapes (Regla 5).
    """
    turno = postgres_turno_repository.get_turno_by_id(id_turno)
    if not turno:
        raise ValueError(f"No se encontró el turno con ID {id_turno}")
        
    turno_inicio = _parse_datetime(turno["hora_inicio"])
    turno_fin = _parse_datetime(turno["hora_fin"])
    
    payload["id_turno"] = id_turno
    
    # Obtener programas existentes del turno para calcular orden secuencial
    progs_existentes = postgres_programa_repository.list_programas_by_turno(id_turno)
    progs_existentes.sort(key=lambda p: p["orden_programa"])
    es_primero = len(progs_existentes) == 0
    
    payload["orden_programa"] = len(progs_existentes) + 1
    
    # Determinar hora de inicio preliminar
    prog_inicio = payload.get("hora_inicio")
    if prog_inicio:
        prog_inicio = _parse_datetime(prog_inicio)
    else:
        prog_inicio = datetime.now()
        payload["hora_inicio"] = prog_inicio
        
    # Regla 2: El primer programa debe iniciar con hora_inicio del turno
    if es_primero:
        prog_inicio = turno_inicio
        payload["hora_inicio"] = prog_inicio
    else:
        ultimo_prog = progs_existentes[-1]
        ultimo_prog_inicio = _parse_datetime(ultimo_prog["hora_inicio"])
        
        # Validar traslape hacia atrás (Evitar que el nuevo programa inicie antes del inicio del programa anterior)
        if prog_inicio < ultimo_prog_inicio:
            raise ValueError("La hora de inicio del nuevo programa no puede ser menor que la hora de inicio del programa anterior.")
            
        if ultimo_prog["estado"] != "ACTIVO":
            # Regla 4: Evitar espacios entre programas (la hora de inicio es igual al término del último cerrado)
            prog_inicio = _parse_datetime(ultimo_prog["hora_fin"])
            payload["hora_inicio"] = prog_inicio

    # Regla 6: El programa no puede iniciar antes del turno
    if prog_inicio < turno_inicio:
        raise ValueError("El programa no puede iniciar antes del inicio del turno.")
    if prog_inicio > turno_fin:
        raise ValueError("El programa no puede iniciar después del término del turno.")
        
    # Regla 7: El programa no puede terminar después del turno
    prog_fin = payload.get("hora_fin")
    if prog_fin:
        prog_fin = _parse_datetime(prog_fin)
        if prog_fin > turno_fin:
            raise ValueError("El programa no puede terminar después del término del turno.")
        if prog_fin < prog_inicio:
            raise ValueError("La hora de término del programa debe ser mayor a la hora de inicio.")
            
    # VALIDACIONES EXITOSAS: Aplicar cambios persistentes en la base de datos
    if not es_primero:
        ultimo_prog = progs_existentes[-1]
        # Regla 3: Al crear un nuevo programa, cerrar automáticamente el programa activo anterior usando la hora de inicio del nuevo
        if ultimo_prog["estado"] == "ACTIVO":
            postgres_programa_repository.close_programa(ultimo_prog["id_programa"], prog_inicio)
            
    # Validar y resolver potencial para el arreglo de máquinas
    maquinas = payload.get("maquinas", [])
    if len(maquinas) != 2:
        raise ValueError("Se requieren exactamente dos máquinas (CEPILLADORA y SORTER) para registrar un programa.")
        
    maquinas_nombres = [m.get("maquina") for m in maquinas]
    if "CEPILLADORA" not in maquinas_nombres or "SORTER" not in maquinas_nombres:
        raise ValueError("Se debe registrar una CEPILLADORA y un SORTER en el programa.")
        
    for maq in maquinas:
        esc_id = maq.get("escuadria_id")
        if not esc_id:
            raise ValueError(f"Falta el campo escuadria_id para la máquina {maq.get('maquina')}.")
            
        esc = postgres_config_repository.get_escuadria_by_id(esc_id)
        if not esc:
            raise ValueError(f"No se encontró la escuadría con ID {esc_id} en el catálogo.")
            
        maq["potencial_lpm"] = float(esc.get("potencial_lpm") or 0.0)
        
        # Asignar porcentajes de aporte fijos (70% Cepilladora y 30% Sorter)
        if maq.get("maquina") == "CEPILLADORA":
            maq["porcentaje_aporte"] = 70.0
        else:
            maq["porcentaje_aporte"] = 30.0
        maq["activo"] = True

    # Guardar potencial ponderado de línea calculado
    potencial_linea = calcular_potencial_linea(maquinas)
    payload["potencial_lpm"] = potencial_linea
    
    return postgres_programa_repository.create_programa(payload)

def actualizar_programa(id_programa: str, payload: Dict[str, Any]) -> None:
    """
    Actualiza la información de un programa, recalculando el potencial de línea si se actualizan máquinas.
    """
    if "maquinas" in payload:
        maquinas = payload.get("maquinas", [])
        if len(maquinas) != 2:
            raise ValueError("Se requieren exactamente dos máquinas (CEPILLADORA y SORTER) para actualizar el programa.")
            
        maquinas_nombres = [m.get("maquina") for m in maquinas]
        if "CEPILLADORA" not in maquinas_nombres or "SORTER" not in maquinas_nombres:
            raise ValueError("Se debe registrar una CEPILLADORA y un SORTER en el programa.")
            
        for maq in maquinas:
            esc_id = maq.get("escuadria_id")
            if not esc_id:
                raise ValueError(f"Falta el campo escuadria_id para la máquina {maq.get('maquina')}.")
                
            esc = postgres_config_repository.get_escuadria_by_id(esc_id)
            if not esc:
                raise ValueError(f"No se encontró la escuadría con ID {esc_id} en el catálogo.")
                
            maq["potencial_lpm"] = float(esc.get("potencial_lpm") or 0.0)
            
            if maq.get("maquina") == "CEPILLADORA":
                maq["porcentaje_aporte"] = 70.0
            else:
                maq["porcentaje_aporte"] = 30.0
            maq["activo"] = True

        potencial_linea = calcular_potencial_linea(maquinas)
        payload["potencial_lpm"] = potencial_linea

    postgres_programa_repository.update_programa(id_programa, payload)

def obtener_programa_activo(id_turno: str) -> Optional[Dict[str, Any]]:
    """
    Retorna el programa activo asociado a un turno.
    """
    return postgres_programa_repository.get_programa_activo_by_turno(id_turno)

def cerrar_programa(id_programa: str, payload: Dict[str, Any]) -> None:
    """
    Cierra el programa con la hora de fin real provista.
    """
    prog = postgres_programa_repository.get_programa_by_id(id_programa)
    if not prog:
        raise ValueError(f"No se encontró el programa con ID {id_programa}")
        
    hora_fin = payload.get("hora_fin")
    if not hora_fin:
        hora_fin = datetime.now()
    else:
        hora_fin = _parse_datetime(hora_fin)
        
    turno = postgres_turno_repository.get_turno_by_id(prog["id_turno"])
    if turno:
        turno_fin = _parse_datetime(turno["hora_fin"])
        # Regla 7: El programa no puede terminar después del turno
        if hora_fin > turno_fin:
            raise ValueError("El programa no puede terminar después del término del turno.")
            
    prog_inicio = _parse_datetime(prog["hora_inicio"])
    if hora_fin < prog_inicio:
        raise ValueError("La hora de término del programa debe ser mayor a la hora de inicio.")
        
    postgres_programa_repository.close_programa(id_programa, hora_fin)

def listar_programas_turno(id_turno: str) -> List[Dict[str, Any]]:
    """
    Lista todos los programas asociados a un turno.
    """
    return postgres_programa_repository.list_programas_by_turno(id_turno)

def obtener_programas_con_kpis(id_turno: str) -> List[Dict[str, Any]]:
    """Obtiene la lista de programas de un turno con los campos necesarios para los cálculos
    de KPIs globales ponderados y para el detalle por programa.
    Campos requeridos (de vw_programas_detalle):
        - potencial_linea_lpm
        - velocidad_real_limpia_lpm
        - minutos_programa_maquina_base
        - minutos_operativo_programa
        - minutos_detenido_programa
        - lugs_total_programa (BMW)
        - lugs_llenos_programa (BMR)
    """
    # Utilizamos el repositorio existente que devuelve los programas completos
    programas = postgres_programa_repository.get_programas_detalle_by_turno(id_turno)
    
    if not programas:
        return []
        
    try:
        from repositories.postgres_speed_repository import get_velocidad_turno
        
        # Usamos los buckets de 10 minutos de PostgreSQL que ya contienen los 
        # sumandos exactos de segundos_operando y segundos_detenido que insertó el archiver
        buckets = get_velocidad_turno(id_turno, bucket_minutos=10)
        
        from collections import defaultdict
        prog_buckets = defaultdict(list)
        for b in buckets:
            prog_buckets[str(b.get("id_programa"))].append(b)
            
        for p in programas:
            pid = str(p.get("id_programa"))
            bs = prog_buckets.get(pid, [])
            
            minutos_base = 0.0
            minutos_operativo = 0.0
            minutos_detenido = 0.0
            lugs_total = 0
            lugs_llenos = 0
            sum_vel_real_ponderada = 0.0
            
            for b in bs:
                seg_op = float(b.get("segundos_operando") or 0)
                seg_det = float(b.get("segundos_detenido") or 0)
                lugs_tot = int(b.get("lugs_total") or 0)
                lugs_llen = int(b.get("lugs_llenos") or 0)
                vel_real = float(b.get("velocidad_real_lpm") or 0)
                
                bucket_min_base = (seg_op + seg_det) / 60.0
                minutos_base += bucket_min_base
                minutos_operativo += seg_op / 60.0
                minutos_detenido += seg_det / 60.0
                lugs_total += lugs_tot
                lugs_llenos += lugs_llen
                sum_vel_real_ponderada += vel_real * bucket_min_base
                
            p["minutos_programa_maquina_base"] = round(minutos_base, 2)
            p["minutos_operativo_programa"] = round(minutos_operativo, 2)
            p["minutos_detenido_programa"] = round(minutos_detenido, 2)
            p["lugs_total_programa"] = lugs_total
            p["lugs_llenos_programa"] = lugs_llenos
            
            if minutos_base > 0:
                p["velocidad_real_limpia_lpm"] = round(sum_vel_real_ponderada / minutos_base, 2)
                p["disponibilidad_programa_percent"] = round((minutos_operativo / minutos_base) * 100.0, 2)
            else:
                p["velocidad_real_limpia_lpm"] = 0.0
                p["disponibilidad_programa_percent"] = 0.0
    except Exception as e:
        logger.error(f"Error calculando KPIs de programas desde PostgreSQL: {e}")
        
    return programas

def calcular_kpis_globales_ponderados(programas: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Calcula los KPIs globales ponderados según las reglas de negocio.
    Devuelve un dict con los campos especificados en la especificación.
    """
    total_minutos_base = 0.0
    sum_potencial = 0.0
    sum_velocidad_real = 0.0
    sum_lugs_total = 0.0
    sum_lugs_llenos = 0.0
    total_minutos_operativo = 0.0
    total_minutos_detenido = 0.0

    for prog in programas:
        minutos_base = prog.get('minutos_programa_maquina_base')
        potencial = prog.get('potencial_lpm')
        velocidad_real = prog.get('velocidad_real_limpia_lpm')
        lugs_total = prog.get('lugs_total_programa')
        lugs_llenos = prog.get('lugs_llenos_programa')
        minutos_operativo = prog.get('minutos_operativo_programa')
        minutos_detenido = prog.get('minutos_detenido_programa')

        # Validaciones de exclusión
        if not minutos_base or minutos_base <= 0:
            logger.warning(f"Programa {prog.get('id_programa')} excluido del cálculo global: minutos_programa_maquina_base inválido ({minutos_base})")
            continue
        if not potencial or potencial <= 0:
            logger.warning(f"Programa {prog.get('id_programa')} excluido del cálculo global: potencial_lpm inválido ({potencial})")
            continue

        total_minutos_base += minutos_base
        sum_potencial += potencial * minutos_base
        if velocidad_real is not None:
            sum_velocidad_real += velocidad_real * minutos_base
        # Lugs se suman sin ponderación
        if lugs_total is not None:
            sum_lugs_total += lugs_total
        if lugs_llenos is not None:
            sum_lugs_llenos += lugs_llenos
        if minutos_operativo is not None:
            total_minutos_operativo += minutos_operativo
        if minutos_detenido is not None:
            total_minutos_detenido += minutos_detenido

    # Evitar división por cero
    if total_minutos_base == 0:
        logger.warning('No hay programas válidos para cálculo global; minutos_base total es 0')
        return {}

    potencial_global = sum_potencial / total_minutos_base
    velocidad_real_global = sum_velocidad_real / total_minutos_base if sum_velocidad_real else 0.0
    cumplimiento_velocidad_global = (sum_velocidad_real / sum_potencial * 100) if sum_potencial else 0.0
    disponibilidad_global = (total_minutos_operativo / total_minutos_base * 100) if total_minutos_base else 0.0
    lugs_vacios_global = sum_lugs_total - sum_lugs_llenos
    cumplimiento_lugs_global = (sum_lugs_llenos / sum_lugs_total * 100) if sum_lugs_total else 0.0

    # Validación de lugs inconsistentes
    if sum_lugs_llenos > sum_lugs_total:
        logger.warning('Lugs llenos mayor que total en cálculo global')
        sum_lugs_llenos = sum_lugs_total
        lugs_vacios_global = 0

    return {
        'potencial_global_lpm': round(potencial_global, 2),
        'velocidad_real_global_lpm': round(velocidad_real_global, 2),
        'cumplimiento_velocidad_global_percent': round(cumplimiento_velocidad_global, 2),
        'disponibilidad_global_percent': round(disponibilidad_global, 2),
        'lugs_total_global': int(sum_lugs_total),
        'lugs_llenos_global': int(sum_lugs_llenos),
        'lugs_vacios_global': int(lugs_vacios_global),
        'cumplimiento_lugs_global_percent': round(cumplimiento_lugs_global, 2),
        'minutos_maquina_base_global': int(total_minutos_base),
        'minutos_operativo_global': int(total_minutos_operativo),
        'minutos_detenido_global': int(total_minutos_detenido),
    }


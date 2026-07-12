# TISA Conexión Mejorada - Guía de Recuperación

## 🔧 Cambios Aplicados

### 1. Parámetros de Conexión Optimizados (main.py)
- **MONGO_TIMEOUT_MS**: 2000 → **5000 ms** (más tolerante con networks lentas)
- **MONGO_SOCKET_TIMEOUT_MS**: 5000 → **10000 ms** (más tiempo para queries)
- **RAW_COUNTER_RECONNECT_SECONDS**: 5 → **2 segundos** (reintentos más frecuentes)
- **DB_CIRCUIT_THRESHOLD**: 3 → **5 errores** (más tolerancia con fallos transitorios)
- **DB_RECOVERY_INTERVAL_SECONDS**: 30 → **15 segundos** (reintentos Mongo más rápidos)

### 2. Herramientas Nuevas

#### A. Script de Diagnóstico Robusto
```bash
cd e:\Drymill_2.0
python scripts/test_tisa_robust.py
```

**Qué hace:**
- Prueba 192.168.22.10 + alternativas (22.9, 22.11, localhost)
- Verifica TCP (puertos 27017, 61613)
- Valida handshake MongoDB y STOMP
- Genera recomendación automática
- Guarda resultados en `tisa_test_results.json`

**Cuándo usar:**
- Cuando quieras verificar si TISA está recuperado
- Para diagnosticar problemas de red específicos
- Para encontrar IPs alternativas

#### B. Watchdog de TISA (Monitor Automático)
```bash
cd e:\Drymill_2.0
python scripts/tisa_watchdog.py
```

**Qué hace:**
- Monitorea disponibilidad de TISA cada 10 segundos
- Si se detecta conexión estable → **reinicia backend automáticamente**
- Genera alertas y log en `tisa_watchdog_status.json`
- Corre indefinidamente en segundo plano

**Cuándo usar:**
- Mientras esperas que IT restaure TISA
- Para recuperación automática cuando TISA se recupere
- Para logging de estados de conexión

**En una terminal aparte:**
```powershell
python scripts/tisa_watchdog.py
# Deja corriendo mientras trabajas...
# [10:30:45] ⚠️  Conexión perdida (1/3)
# [10:31:15] 🔴 Sin conexión (2/3)
# [10:33:25] ❌ TISA OFFLINE - Backend en modo degradado
# ... cuando IT restaura ...
# [14:22:10] ⚠️  Conexión recuperada (1/3)
# [14:22:20] 🟢 Conexión estable (2/3)
# [14:22:30] ✓ TISA RESTORED - Reiniciando backend...
# [14:22:40] ✅ Backend reiniciado exitosamente
```

## 📊 Modo Offline (Alternativa)

Mientras TISA está offline, puedes usar simulación local:

```bash
# Terminal 1: Backend con simulación offline
python src/backend/main.py

# Terminal 2 (en otra ventana): Simulador
python scripts/simulate_offline_line.py --tick-seconds 0.1 --max-ticks 1000
```

El frontend verá:
- ✓ Buzones con datos de simulación
- ✓ Indicadores en línea funcionando
- ✓ Piezas actualizándose en tiempo real
- ℹ️ Banner rojo indicando "modo degradado"

## 🔄 Flujo de Recuperación Recomendado

1. **Ahora**: Contacta IT para restaurar 192.168.22.10 (Mongo + STOMP)
2. **Mientras esperas**: 
   - Usa `python scripts/tisa_watchdog.py` para monitoreo automático
   - O usa `python scripts/simulate_offline_line.py` para testing
3. **Cuando TISA regrese**:
   - Watchdog detectará conexión automáticamente
   - Reiniciará backend
   - Frontend cambiará de modo degradado a operacional
   - Todo volverá a la normalidad

## 🔍 Verificación Rápida

Para verificar si TISA está disponible ahora:

```powershell
# PowerShell
Test-NetConnection 192.168.22.10 -Port 27017 | Select-Object ComputerName, RemotePort, TcpTestSucceeded
Test-NetConnection 192.168.22.10 -Port 61613 | Select-Object ComputerName, RemotePort, TcpTestSucceeded
```

Ambas deberían decir `TcpTestSucceeded: True` cuando TISA esté disponible.

## 📝 Variables de Entorno

Si necesitas usar otra IP:

```powershell
# En PowerShell
$env:TISA_HOST = "192.168.22.11"
python src/backend/main.py

# O en .bat
set TISA_HOST=192.168.22.11
python src/backend/main.py
```

Otras variables configurables:
- `MONGO_TIMEOUT_MS` (default: 5000)
- `MONGO_SOCKET_TIMEOUT_MS` (default: 10000)
- `RAW_COUNTER_RECONNECT_SECONDS` (default: 2)
- `DB_RECOVERY_INTERVAL_SECONDS` (default: 15)
- `POLL_INTERVAL_SECONDS` (default: 1.0)

## 💡 Ventajas de los Cambios

| Cambio | Beneficio |
|--------|-----------|
| Timeouts más largos (5s → 10s) | Tolera networks lentas/congestionadas |
| Reconexiones más frecuentes (5s → 2s) | Recuperación más rápida de desconexiones |
| Circuit breaker + tolerancia (3 → 5 errores) | No abre circuito por fallos transitorios |
| DB recovery más frecuente (30s → 15s) | Reintenta Mongo 2x más frecuentemente |
| Watchdog automático | Backend se reinicia sin intervención manual |

## ⚠️ Actualización de Código

- `src/backend/main.py`: Parámetros optimizados ✅
- `scripts/test_tisa_robust.py`: Script de diagnóstico robusto ✅
- `scripts/tisa_watchdog.py`: Monitor y auto-recovery ✅

## 🆘 Troubleshooting

**P: Watchdog detecta conexión pero backend no inicia**
- Verifica que Python virtualenv está activado
- Chequea que no hay otro proceso Python ya corriendo
- Revisa logs en `tisa_watchdog_status.json`

**P: Quiero cambiar IP de TISA**
- Ejecuta: `python scripts/test_tisa_robust.py` para encontrar alternativa
- O establece: `$env:TISA_HOST = "nueva.ip.aqui"`

**P: Cómo veo qué está pasando con TISA**
- Chequea: `cat tisa_watchdog_status.json` (en PowerShell: `Get-Content tisa_watchdog_status.json`)
- O corre: `python scripts/test_tisa_robust.py`

---

**Última actualización**: 2026-05-11

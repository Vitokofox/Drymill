"""Verifica rango de dead_times para el turno actual."""
from pymongo import MongoClient
from datetime import datetime, timedelta

client = MongoClient('192.168.22.10', 27017, serverSelectionTimeoutMS=4000)
db = client.dry_mill

# Último dead_time
last = db.dead_times.find_one({}, sort=[('timestamp', -1)])
print('Ultimo dead_time:', {k: v for k, v in last.items() if k != '_id'})

# 10 últimos timestamps de dead_times
print('\nUltimos 10 dead_times:')
for d in db.dead_times.find({}, {'_id': 0, 'timestamp': 1, 'duration': 1, 'type': 1}).sort('timestamp', -1).limit(10):
    print(' ', d)

# Rango del turno de hoy: 08:00 a 13:12 hora local Chile (UTC-3)
# Si el servidor guarda en UTC local (sin offset), probamos distintos rangos
print('\n--- Buscando en rangos posibles ---')
for offset_h in [0, 3, -3]:
    start = datetime(2026, 5, 7, 8, 0, 0) + timedelta(hours=offset_h)
    end = datetime(2026, 5, 7, 13, 15, 0) + timedelta(hours=offset_h)
    count = db.dead_times.count_documents({'timestamp': {'$gte': start, '$lte': end}})
    print(f'  Offset +{offset_h}h  ({start.strftime("%H:%M")} - {end.strftime("%H:%M")} UTC):  {count} docs')

# Último día completo de dead_times
day_start = last['timestamp'].replace(hour=0, minute=0, second=0)
day_end = last['timestamp'].replace(hour=23, minute=59, second=59)
day_count = db.dead_times.count_documents({'timestamp': {'$gte': day_start, '$lte': day_end}})
print(f'\ndead_times en el dia del ultimo registro ({day_start.date()}): {day_count}')
total_min = sum(
    d.get('duration', 0) / 60.0
    for d in db.dead_times.find({'timestamp': {'$gte': day_start, '$lte': day_end}}, {'duration': 1})
)
print(f'  Total TM ese dia: {total_min:.1f} min')

import stomp
import time

class MultiListener(stomp.ConnectionListener):
    def on_message(self, frame):
        dest = frame.headers.get('destination')
        print(f">>> RECEIVED on {dest}: {frame.body[:50]}")
        with open('stomp_discovery.log', 'a') as f:
            f.write(f"{dest} | {frame.body}\n")

def discover():
    conn = stomp.Connection([('192.168.22.10', 61613)])
    conn.set_listener('', MultiListener())
    conn.connect('tisa', 'tisa', wait=True)
    topics = [
        '/topic/pieces',
        '/topic/online_products',
        '/exchange/model/board.new',
        '/exchange/model/piece.new',
        '/topic/boards'
    ]
    for i, t in enumerate(topics):
        conn.subscribe(destination=t, id=f'discover_{i}')
    print(f"Subscribed to {len(topics)} topics. Waiting hit for 60s...")
    time.sleep(60)
    conn.disconnect()

if __name__ == "__main__":
    discover()

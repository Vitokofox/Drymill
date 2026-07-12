import stomp
import time
import sys

class Listener(stomp.ConnectionListener):
    def on_message(self, frame):
        print(f"TOPIC: {frame.headers.get('destination')}")
        print(f"MESSAGE: {frame.body[:200]}...")
        sys.exit(0)

def test_stomp():
    conn = stomp.Connection([('192.168.22.10', 61613)])
    conn.set_listener('', Listener())
    conn.connect('tisa', 'tisa', wait=True)
    # Suscribirse a varios para ver cuál es activo
    conn.subscribe(destination='/topic/pieces', id=1, ack='auto')
    conn.subscribe(destination='/topic/dry_mill.pieces', id=2, ack='auto')
    conn.subscribe(destination='/exchange/model/board.new', id=3, ack='auto')
    print("Listening for 30s...")
    time.sleep(30)
    conn.disconnect()

if __name__ == "__main__":
    test_stomp()

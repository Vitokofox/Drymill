import stomp
import time
import os

class Listener(stomp.ConnectionListener):
    def on_message(self, frame):
        with open('stomp_capture.log', 'a') as f:
            f.write(f"DESTINATION: {frame.headers.get('destination')}\n")
            f.write(f"BODY: {frame.body}\n")
            f.write("-" * 20 + "\n")

def test():
    conn = stomp.Connection([('192.168.22.10', 61613)])
    conn.set_listener('', Listener())
    conn.connect('tisa', 'tisa', wait=True)
    conn.subscribe(destination='/topic/pieces', id=1)
    conn.subscribe(destination='/topic/dry_mill.pieces', id=2)
    conn.subscribe(destination='/exchange/model/board.new', id=3)
    conn.subscribe(destination='/exchange/model/piece.new', id=4)
    print("Capturing STOMP for 20s...")
    time.sleep(20)
    conn.disconnect()

if __name__ == "__main__":
    if os.path.exists('stomp_capture.log'): os.remove('stomp_capture.log')
    test()

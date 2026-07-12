// Centralized WebSocket client for DryMill 2.0
class DryMillWebSocketClient {
    constructor() {
        this.ws = null;
        this.listeners = new Set();
        this.reconnectInterval = 3000;
        this.shouldReconnect = true;
    }

    connect() {
        if (this.ws && (this.ws.readyState === WebSocket.OPEN || this.ws.readyState === WebSocket.CONNECTING)) {
            return;
        }
        
        const wsProto = window.location.protocol === 'https:' ? 'wss' : 'ws';
        const wsUrl = `${wsProto}://${window.location.host}/ws/live`;
        
        console.log(`Connecting to WebSocket at ${wsUrl}...`);
        this.ws = new WebSocket(wsUrl);

        this.ws.onopen = () => {
            console.log('WebSocket Connection established.');
            this._notifyListeners({ type: 'status', status: 'connected' });
        };

        this.ws.onmessage = (event) => {
            try {
                const data = JSON.parse(event.data);
                this._notifyListeners({ type: 'message', data });
            } catch (e) {
                this._notifyListeners({ type: 'raw', data: event.data });
            }
        };

        this.ws.onclose = (event) => {
            console.log('WebSocket Connection closed.', event.reason);
            this._notifyListeners({ type: 'status', status: 'disconnected' });
            if (this.shouldReconnect) {
                setTimeout(() => this.connect(), this.reconnectInterval);
            }
        };

        this.ws.onerror = (error) => {
            console.error('WebSocket Error:', error);
            this.ws.close();
        };
    }

    disconnect() {
        this.shouldReconnect = false;
        if (this.ws) {
            this.ws.close();
        }
    }

    addListener(callback) {
        this.listeners.add(callback);
        // Immediately notify of current status if connection exists
        if (this.ws) {
            const status = this.ws.readyState === WebSocket.OPEN ? 'connected' : 'disconnected';
            callback({ type: 'status', status });
        }
    }

    removeListener(callback) {
        this.listeners.delete(callback);
    }

    _notifyListeners(event) {
        for (const listener of this.listeners) {
            try {
                listener(event);
            } catch (e) {
                console.error('Error in WebSocket listener callback:', e);
            }
        }
    }
}

const wsClient = new DryMillWebSocketClient();
window.wsClient = wsClient;

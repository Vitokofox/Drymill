// Centralized UI State management for DryMill 2.0
const uiState = {
    state: {
        degradedMode: false,
        dbConnected: false,
        stompConnected: false,
        quietWindow: false,
        todayStats: {},
        currentShift: null,
    },
    listeners: new Set(),

    setState(key, value) {
        if (this.state[key] !== value) {
            this.state[key] = value;
            this.notify(key, value);
        }
    },

    getState(key) {
        return this.state[key];
    },

    subscribe(callback) {
        this.listeners.add(callback);
        return () => this.listeners.delete(callback);
    },

    notify(key, value) {
        for (const listener of this.listeners) {
            try {
                listener(key, value, this.state);
            } catch (e) {
                console.error('Error in state subscriber:', e);
            }
        }
    }
};

window.uiState = uiState;

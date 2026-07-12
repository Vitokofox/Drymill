// Centralized DryMill API Client V2
const apiClientV2 = {
    apiKey: localStorage.getItem('DRYMILL_API_KEY') || '',
    baseUrl: '',

    formatDateTimeLocal(isoStr) {
        if (!isoStr) return "---";
        if (isoStr instanceof Date) {
            const date = isoStr;
            const year = date.getFullYear();
            const month = String(date.getMonth() + 1).padStart(2, '0');
            const day = String(date.getDate()).padStart(2, '0');
            const hours = String(date.getHours()).padStart(2, '0');
            const minutes = String(date.getMinutes()).padStart(2, '0');
            const seconds = String(date.getSeconds()).padStart(2, '0');
            return `${day}/${month}/${year}, ${hours}:${minutes}:${seconds}`;
        }
        const tParts = isoStr.split('T');
        if (tParts.length !== 2) {
            return new Date(isoStr).toLocaleString();
        }
        const datePart = tParts[0];
        let timePart = tParts[1];
        const tzIndex = timePart.search(/[-+Z]/);
        if (tzIndex !== -1) {
            timePart = timePart.substring(0, tzIndex);
        }
        const dParts = datePart.split('-');
        if (dParts.length === 3) {
            return `${parseInt(dParts[2], 10)}/${parseInt(dParts[1], 10)}/${dParts[0]}, ${timePart}`;
        }
        return `${datePart}, ${timePart}`;
    },

    formatTimeLocal(isoStr) {
        if (!isoStr) return "---";
        if (isoStr instanceof Date) {
            const date = isoStr;
            const hours = String(date.getHours()).padStart(2, '0');
            const minutes = String(date.getMinutes()).padStart(2, '0');
            const seconds = String(date.getSeconds()).padStart(2, '0');
            return `${hours}:${minutes}:${seconds}`;
        }
        const tParts = isoStr.split('T');
        let timePart = tParts.length === 2 ? tParts[1] : tParts[0];
        const tzIndex = timePart.search(/[-+Z]/);
        if (tzIndex !== -1) {
            timePart = timePart.substring(0, tzIndex);
        }
        return timePart;
    },

    async init() {
        // Look at query parameters for API key first
        const urlParams = new URLSearchParams(window.location.search);
        const paramKey = urlParams.get('api_key') || urlParams.get('apikey');
        if (paramKey) {
            this.setApiKey(paramKey);
        }

        // Try to load client API key from backend if allowed (development fallback)
        try {
            const res = await fetch(`${this.baseUrl}/api/config/client-api-key`);
            if (res.ok) {
                const data = await res.json();
                if (data.api_key) {
                    this.setApiKey(data.api_key);
                    console.log('V2 API Client: Key loaded from server fallback.');
                }
            }
        } catch (e) {
            console.warn('V2 API Client: Auto-fetch API key bypassed. Using local keys.', e);
        }
    },

    setApiKey(key) {
        this.apiKey = key;
        localStorage.setItem('DRYMILL_API_KEY', key);
    },

    getHeaders(customHeaders = {}) {
        const headers = { ...customHeaders };
        if (this.apiKey) {
            headers['X-API-Key'] = this.apiKey;
        }
        return headers;
    },

    async fetch(url, options = {}) {
        const fullUrl = url.startsWith('http') ? url : `${this.baseUrl}${url}`;
        options.headers = this.getHeaders(options.headers);
        
        let response = await fetch(fullUrl, options);
        
        // If unauthorized/forbidden, and we don't have a valid key, prompt the user
        if (response.status === 403) {
            console.error('V2 API Client: 403 Forbidden. Key missing or invalid.');
            const userKey = prompt('El servidor requiere una clave API (X-API-Key) válida. Por favor, ingrésela:');
            if (userKey) {
                this.setApiKey(userKey);
                options.headers = this.getHeaders(options.headers);
                response = await fetch(fullUrl, options);
            }
        }
        
        return response;
    },

    async _requestJson(url, options = {}) {
        const response = await this.fetch(url, options);
        if (!response.ok) {
            let errorMsg = `Error HTTP ${response.status}`;
            try {
                const errData = await response.json();
                errorMsg = errData.detail || errData.error || errorMsg;
            } catch (_) {}
            throw new Error(errorMsg);
        }
        return response.json();
    },

    // --- CONFIGURATION CATALOGS ---
    async getSupervisores() {
        return this._requestJson('/api/config/supervisores');
    },

    async getOperadores() {
        return this._requestJson('/api/config/operadores');
    },

    async getProductos(linea = null) {
        const query = linea ? `?linea=${encodeURIComponent(linea)}` : '';
        return this._requestJson(`/api/config/productos${query}`);
    },

    async getEscuadrias() {
        return this._requestJson('/api/config/escuadrias');
    },

    async createSupervisor(payload) {
        return this._requestJson('/api/config/supervisores', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(payload)
        });
    },

    async createOperador(payload) {
        return this._requestJson('/api/config/operadores', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(payload)
        });
    },

    async createProducto(payload) {
        return this._requestJson('/api/config/productos', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(payload)
        });
    },

    async createEscuadria(payload) {
        return this._requestJson('/api/config/escuadrias', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(payload)
        });
    },

    // --- SHIFTS (TURNOS) ---
    async getTurnoActual() {
        const res = await this._requestJson('/api/turnos/current');
        return res ? res.shift : null;
    },

    async getTurnoActivo() {
        const res = await this._requestJson('/api/turnos/active');
        return res ? res.shift : null;
    },

    async createTurno(payload) {
        return this._requestJson('/api/turnos', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(payload)
        });
    },

    async updateTurno(idTurno, payload) {
        return this._requestJson(`/api/turnos/${encodeURIComponent(idTurno)}`, {
            method: 'PUT',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(payload)
        });
    },

    async closeTurno(idTurno, payload) {
        return this._requestJson(`/api/turnos/${encodeURIComponent(idTurno)}/close`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(payload)
        });
    },

    async getTurnosHistory() {
        return this._requestJson('/api/turnos/history');
    },

    // --- PROGRAMS (PROGRAMAS) ---
    async getProgramaActual() {
        return this._requestJson('/api/program/current');
    },

    async getProgramasTurno(idTurno) {
        return this._requestJson(`/api/turnos/${encodeURIComponent(idTurno)}/programas`);
    },

    async createPrograma(idTurno, payload) {
        return this._requestJson(`/api/turnos/${encodeURIComponent(idTurno)}/programas`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(payload)
        });
    },

    async updatePrograma(idPrograma, payload) {
        return this._requestJson(`/api/programas/${encodeURIComponent(idPrograma)}`, {
            method: 'PUT',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(payload)
        });
    },

    async closePrograma(idPrograma, payload) {
        return this._requestJson(`/api/programas/${encodeURIComponent(idPrograma)}/close`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(payload)
        });
    },

    // --- SPEED & LUGS ---
    async getVelocidadTurno(idTurno, bucketMinutes = 10) {
        return this._requestJson(`/api/speed/turno/${encodeURIComponent(idTurno)}?bucket_minutes=${encodeURIComponent(bucketMinutes)}`);
    },

    async getVelocidadPrograma(idPrograma, bucketMinutes = 10) {
        return this._requestJson(`/api/speed/program/${encodeURIComponent(idPrograma)}?bucket_minutes=${encodeURIComponent(bucketMinutes)}`);
    },

    async getSpeedShiftSeries(bucketMinutes = 10, fecha = null) {
        const query = `?bucket_minutes=${encodeURIComponent(bucketMinutes)}` + (fecha ? `&fecha=${encodeURIComponent(fecha)}` : '');
        return this._requestJson(`/api/speed/shift-series${query}`);
    },
    
    async getActiveProgramDashboard() {
        return this._requestJson('/api/dashboard/active-program');
    }
};

// Initialize client
apiClientV2.init();
window.apiClientV2 = apiClientV2;

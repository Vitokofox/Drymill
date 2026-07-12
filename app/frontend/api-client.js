// Centralized DryMill API Client
const apiClient = {
    apiKey: localStorage.getItem('DRYMILL_API_KEY') || '',
    baseUrl: '',

    async init() {
        // Look at query parameters first
        const urlParams = new URLSearchParams(window.location.search);
        const paramKey = urlParams.get('api_key') || urlParams.get('apikey');
        if (paramKey) {
            this.setApiKey(paramKey);
        }

        // Try to load client API key from backend if allowed (development only)
        try {
            const res = await fetch(`${this.baseUrl}/api/config/client-api-key`);
            if (res.ok) {
                const data = await res.json();
                if (data.api_key) {
                    this.setApiKey(data.api_key);
                    console.log('API Key loaded from server successfully.');
                }
            }
        } catch (e) {
            console.warn('Could not auto-fetch client API key. Using cached/local keys.', e);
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
            console.error('API request failed with 403 Forbidden (missing or invalid API Key).');
            const userKey = prompt('El servidor requiere una clave API (X-API-Key) válida. Por favor, ingrésela:');
            if (userKey) {
                this.setApiKey(userKey);
                options.headers = this.getHeaders(options.headers);
                response = await fetch(fullUrl, options);
            }
        }
        
        return response;
    },

    // Helper interno para realizar peticiones y devolver JSON limpio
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

    // --- Configuración ---
    
    // Obtiene supervisores configurados en PostgreSQL
    async getSupervisores() {
        return this._requestJson('/api/config/supervisores');
    },

    // Obtiene operadores configurados en PostgreSQL
    async getOperadores() {
        return this._requestJson('/api/config/operadores');
    },

    // Obtiene productos. Si se especifica linea ('CEPILLADORA' o 'SORTER'), filtra por ella
    async getProductos(linea = null) {
        const query = linea ? `?linea=${encodeURIComponent(linea)}` : '';
        return this._requestJson(`/api/config/productos${query}`);
    },

    // Obtiene escuadrías configuradas en PostgreSQL
    async getEscuadrias() {
        return this._requestJson('/api/config/escuadrias');
    },

    // Crea un nuevo supervisor en PostgreSQL
    async createSupervisor(payload) {
        return this._requestJson('/api/config/supervisores', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(payload)
        });
    },

    // Crea un nuevo operador en PostgreSQL
    async createOperador(payload) {
        return this._requestJson('/api/config/operadores', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(payload)
        });
    },

    // Crea un nuevo producto en PostgreSQL
    async createProducto(payload) {
        return this._requestJson('/api/config/productos', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(payload)
        });
    },

    // Crea una nueva escuadría en PostgreSQL
    async createEscuadria(payload) {
        return this._requestJson('/api/config/escuadrias', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(payload)
        });
    },

    // --- Turnos ---

    // Obtiene la información del turno actual (activo o último cerrado)
    async getTurnoActual() {
        return this._requestJson('/api/turnos/current');
    },

    // Obtiene la información del turno activo vigente
    async getTurnoActivo() {
        return this._requestJson('/api/turnos/active');
    },

    // Crea (inicia) un nuevo turno en PostgreSQL
    async createTurno(payload) {
        return this._requestJson('/api/turnos', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(payload)
        });
    },

    // Actualiza los datos del turno indicado en PostgreSQL
    async updateTurno(idTurno, payload) {
        return this._requestJson(`/api/turnos/${encodeURIComponent(idTurno)}`, {
            method: 'PUT',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(payload)
        });
    },

    // Cierra el turno indicado en PostgreSQL
    async closeTurno(idTurno, payload) {
        return this._requestJson(`/api/turnos/${encodeURIComponent(idTurno)}/close`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(payload)
        });
    },

    // --- Programas ---

    // Obtiene el programa activo del turno actual
    async getProgramaActual() {
        return this._requestJson('/api/program/current');
    },

    // Obtiene los programas asociados a un turno específico en PostgreSQL
    async getProgramasTurno(idTurno) {
        return this._requestJson(`/api/turnos/${encodeURIComponent(idTurno)}/programas`);
    },

    // Crea un programa asociado a un turno específico en PostgreSQL
    async createPrograma(idTurno, payload) {
        return this._requestJson(`/api/turnos/${encodeURIComponent(idTurno)}/programas`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(payload)
        });
    },

    // Actualiza los datos del programa indicado en PostgreSQL
    async updatePrograma(idPrograma, payload) {
        return this._requestJson(`/api/programas/${encodeURIComponent(idPrograma)}`, {
            method: 'PUT',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(payload)
        });
    },

    // Cierra el programa indicado en PostgreSQL
    async closePrograma(idPrograma, payload) {
        return this._requestJson(`/api/programas/${encodeURIComponent(idPrograma)}/close`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(payload)
        });
    },

    // --- Velocidad ---

    // Obtiene las series de velocidad de un turno agrupadas por buckets de minutos
    async getVelocidadTurno(idTurno, bucketMinutes = 10) {
        return this._requestJson(`/api/speed/turno/${encodeURIComponent(idTurno)}?bucket_minutes=${encodeURIComponent(bucketMinutes)}`);
    },

    // Obtiene las series de velocidad de un programa agrupadas por buckets de minutos
    async getVelocidadPrograma(idPrograma, bucketMinutes = 10) {
        return this._requestJson(`/api/speed/program/${encodeURIComponent(idPrograma)}?bucket_minutes=${encodeURIComponent(bucketMinutes)}`);
    }
};

// Initialize client
apiClient.init();
window.apiClient = apiClient;

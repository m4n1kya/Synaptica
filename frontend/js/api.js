/**
 * Synaptica — API Client
 * Handles all communication with the FastAPI backend.
 */
const API = {
    // If hosted on localhost, use localhost. Otherwise, route all API calls to the Render backend.
    baseUrl: (window.location.hostname === 'localhost' || window.location.hostname === '127.0.0.1') 
        ? window.location.origin 
        : 'https://synaptica-7ha3.onrender.com',

    async wakeUpBackend() {
        try {
            // Silently ping the backend to wake up the Render free tier instance
            fetch(`${this.baseUrl}/api/documents`).catch(() => {});
        } catch (e) {}
    },
    /**
     * Helper to wrap fetch calls with auth and standard error handling.
     * @param {string} endpoint - The API endpoint to call.
     * @param {Object} options - Standard fetch options.
     * @param {string|null} token - Optional Firebase auth token.
     * @returns {Promise<any>} The parsed JSON response.
     */
    async request(endpoint, options = {}, token = null) {
        try {
            const url = `${this.baseUrl}${endpoint}`;
            
            const headers = { ...options.headers };
            if (!(options.body instanceof FormData)) {
                headers['Content-Type'] = 'application/json';
            }
            if (token) {
                headers['Authorization'] = `Bearer ${token}`;
            }

            const response = await fetch(url, {
                ...options,
                headers
            });
            if (!response.ok) {
                throw new Error(`API Error: ${response.status} ${response.statusText}`);
            }
            return await response.json();
        } catch (error) {
            console.error(`API request failed: ${endpoint}`, error);
            throw error;
        }
    },

    // Documents
    async getDocuments(token = null, params = {}) {
        const query = new URLSearchParams();
        if (params.dataset) query.set('dataset', params.dataset);
        if (params.search) query.set('search', params.search);
        if (params.status) query.set('status', params.status);
        const qs = query.toString();
        return this.request(`/api/documents${qs ? '?' + qs : ''}`, {}, token);
    },

    async getDocument(docId, token = null) {
        return this.request(`/api/documents/${docId}`, {}, token);
    },

    async getDocumentRelationships(docId, token = null) {
        return this.request(`/api/documents/${docId}/relationships`, {}, token);
    },

    async getDocumentSummary(docId, token = null) {
        return this.request(`/api/documents/${docId}/summary`, {}, token);
    },

    async deleteDocument(docId, token = null) {
        return this.request(`/api/documents/${docId}`, { method: 'DELETE' }, token);
    },

    async uploadPdf(file, token = null) {
        const formData = new FormData();
        formData.append('file', file);
        const headers = token ? { 'Authorization': `Bearer ${token}` } : {};
        const response = await fetch(`${this.baseUrl}/api/upload`, {
            method: 'POST',
            body: formData,
            headers
        });
        if (!response.ok) throw new Error('Upload failed');
        return response.json();
    },

    // Facts
    async getFacts(params = {}, token = null) {
        const query = new URLSearchParams();
        if (params.category) query.set('category', params.category);
        if (params.doc_id) query.set('doc_id', params.doc_id);
        if (params.min_confidence !== undefined && params.min_confidence !== null) {
            query.set('min_confidence', params.min_confidence);
        }
        if (params.dataset) query.set('dataset', params.dataset);
        if (params.search) query.set('search', params.search);
        if (params.sort_by) query.set('sort_by', params.sort_by);
        if (params.order) query.set('order', params.order);
        if (params.limit) query.set('limit', params.limit);
        if (params.offset) query.set('offset', params.offset);
        const qs = query.toString();
        return this.request(`/api/facts${qs ? '?' + qs : ''}`, {}, token);
    },

    async getFactsSummary(token = null) {
        return this.request('/api/facts/summary', {}, token);
    },

    async getFactConflicts(params = {}, token = null) {
        const query = new URLSearchParams();
        if (params.conflict_type) query.set('conflict_type', params.conflict_type);
        if (params.min_confidence !== undefined && params.min_confidence !== null) {
            query.set('min_confidence', params.min_confidence);
        }
        const qs = query.toString();
        return this.request(`/api/facts/conflicts${qs ? '?' + qs : ''}`, {}, token);
    },

    async getFact(factId, token = null) {
        return this.request(`/api/facts/${factId}`, {}, token);
    },

    async getCategories(token = null) {
        return this.request('/api/categories', {}, token);
    },

    // Relationships
    async getRelationships(relTypeOrParams = null, token = null) {
        const query = new URLSearchParams();
        if (typeof relTypeOrParams === 'string' && relTypeOrParams) {
            query.set('relationship_type', relTypeOrParams);
        } else if (relTypeOrParams && typeof relTypeOrParams === 'object') {
            if (relTypeOrParams.relationship_type) query.set('relationship_type', relTypeOrParams.relationship_type);
            if (relTypeOrParams.min_confidence !== undefined && relTypeOrParams.min_confidence !== null) {
                query.set('min_confidence', relTypeOrParams.min_confidence);
            }
            if (relTypeOrParams.search) query.set('search', relTypeOrParams.search);
            if (relTypeOrParams.sort_by) query.set('sort_by', relTypeOrParams.sort_by);
            if (relTypeOrParams.order) query.set('order', relTypeOrParams.order);
            if (relTypeOrParams.limit) query.set('limit', relTypeOrParams.limit);
            if (relTypeOrParams.offset) query.set('offset', relTypeOrParams.offset);
        }
        const qs = query.toString();
        return this.request(`/api/relationships${qs ? '?' + qs : ''}`, {}, token);
    },

    async getRelationshipStats(token = null) {
        return this.request('/api/relationships/stats', {}, token);
    },

    async getDocumentPairsMatrix(token = null) {
        return this.request('/api/matrix/document-pairs', {}, token);
    },

    // Cases
    async getCases(token = null) {
        return this.request('/api/cases', {}, token);
    },

    async getCaseDetail(caseId, token = null) {
        return this.request(`/api/cases/${caseId}`, {}, token);
    },

    // Stats & Export
    async getStats(token = null) {
        return this.request('/api/stats', {}, token);
    },

    async getStatsSummary(token = null) {
        return this.request('/api/stats/summary', {}, token);
    },

    async exportKnowledgeGraph(token = null) {
        return this.request('/api/export', {}, token);
    },

    // Health
    async healthCheck() {
        return this.request('/api/health');
    },

    async readinessCheck() {
        return this.request('/api/ready');
    }
};

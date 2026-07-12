// Centralized Chart Service for DryMill 2.0
const chartService = {
    // Shared chart configurations and theme
    theme: {
        textColor: '#b8af98',
        borderColor: 'rgba(77,70,56,0.55)',
        programmedColor: '#3a86c8',
        programmedBgColor: 'rgba(58,134,200,0.06)',
        potentialColor: 'rgba(234,118,0,0.75)',
        potentialBgColor: 'rgba(234,118,0,0.06)',
        bmrColor: '#f43f5e',
        bmrBgColor: 'rgba(244,63,94,0.06)',
        bmwColor: '#d8bf00',
        bmwBgColor: 'rgba(216,191,0,0.06)',
        tooltipBg: 'rgba(20,18,15,0.96)',
        tooltipBorder: 'rgba(77,70,56,0.7)',
    },

    configureDefaults() {
        if (typeof Chart !== 'undefined') {
            Chart.defaults.color = this.theme.textColor;
            Chart.defaults.borderColor = this.theme.borderColor;
        }
    },

    createSpeedChart(canvasId, items, existingInstance) {
        this.configureDefaults();
        const ctx = document.getElementById(canvasId).getContext('2d');

        if (existingInstance) {
            existingInstance.destroy();
        }

        const labels = items.map(i => i.label);

        // Determine bucket minutes dynamically from first item
        const firstItem = items[0];
        let bucketMinutes = 10;
        if (firstItem && firstItem.bucket_start && firstItem.bucket_end) {
            const start = new Date(firstItem.bucket_start);
            const end = new Date(firstItem.bucket_end);
            const diffMs = end - start;
            if (!isNaN(diffMs) && diffMs > 0) {
                bucketMinutes = Math.round(diffMs / 60000);
            }
        }

        const progData = items.map(i => i.speed_programmed !== undefined ? i.speed_programmed : i.potential_lpm);
        const potData = items.map(i => i.potential_lpm);
        const bmrData = items.map(i => (i.bmr_pieces_count || 0) / bucketMinutes);
        const bmwData = items.map(i => (i.bmw_pieces_count || 0) / bucketMinutes);

        return new Chart(ctx, {
            type: 'line',
            data: {
                labels,
                datasets: [
                    {
                        label: 'Velocidad programada (pzas/min)',
                        data: progData,
                        borderColor: this.theme.programmedColor,
                        backgroundColor: this.theme.programmedBgColor,
                        borderWidth: 2.5,
                        pointRadius: items.length > 60 ? 0 : 3,
                        pointHoverRadius: 5,
                        pointBackgroundColor: this.theme.programmedColor,
                        fill: false,
                        tension: 0.2,
                        yAxisID: 'y',
                    },
                    {
                        label: 'Velocidad potencial (pzas/min)',
                        data: potData,
                        borderColor: this.theme.potentialColor,
                        backgroundColor: this.theme.potentialBgColor,
                        borderWidth: 2,
                        borderDash: [6, 4],
                        pointRadius: items.length > 60 ? 0 : 3,
                        pointHoverRadius: 5,
                        pointBackgroundColor: this.theme.potentialColor,
                        fill: false,
                        tension: 0.2,
                        yAxisID: 'y',
                    },
                    {
                        label: 'Velocidad lugloader BMR (pzas/min)',
                        data: bmrData,
                        borderColor: this.theme.bmrColor,
                        backgroundColor: this.theme.bmrBgColor,
                        borderWidth: 2,
                        pointRadius: items.length > 60 ? 0 : 3,
                        pointHoverRadius: 5,
                        pointBackgroundColor: this.theme.bmrColor,
                        fill: false,
                        tension: 0.3,
                        yAxisID: 'y',
                    },
                    {
                        label: 'Piezas reales BMW (pzas/min)',
                        data: bmwData,
                        borderColor: this.theme.bmwColor,
                        backgroundColor: this.theme.bmwBgColor,
                        borderWidth: 2.5,
                        pointRadius: items.length > 60 ? 0 : 3,
                        pointHoverRadius: 5,
                        pointBackgroundColor: this.theme.bmwColor,
                        fill: true,
                        tension: 0.35,
                        yAxisID: 'y',
                    },
                ],
            },
            options: {
                responsive: true,
                maintainAspectRatio: false,
                interaction: { mode: 'index', intersect: false },
                plugins: {
                    legend: { display: true, position: 'top', labels: { boxWidth: 12, padding: 15 } },
                    tooltip: {
                        backgroundColor: this.theme.tooltipBg,
                        borderColor: this.theme.tooltipBorder,
                        borderWidth: 1,
                        titleColor: this.theme.bmwColor,
                        bodyColor: '#f3ead3',
                        padding: 12,
                        callbacks: {
                            title(tooltipItems) {
                                const idx = tooltipItems[0].dataIndex;
                                const item = items[idx] || {};
                                return `Hora: ${item.label || ''} · ${item.program_name || 'Sin programa'}`;
                            },
                            label(context) {
                                let label = context.dataset.label || '';
                                if (label) {
                                    label += ': ';
                                }
                                if (context.parsed.y !== null) {
                                    label += context.parsed.y.toFixed(1) + ' LPM';
                                }
                                return label;
                            }
                        }
                    }
                },
                scales: {
                    y: {
                        type: 'linear',
                        display: true,
                        position: 'left',
                        title: { display: true, text: 'Piezas / Minuto', color: this.theme.textColor },
                        min: 0,
                    }
                }
            }
        });
    }
};

window.chartService = chartService;

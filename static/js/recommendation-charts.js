function renderRecommendationCharts() {
    if (typeof Chart === "undefined") {
        return;
    }

    const data = JSON.parse(document.getElementById("recommendation-chart-data").textContent);
    const groupSize = 10;
    const groupSelect = document.getElementById("chart-group");
    const qCanvas = document.getElementById("chart-q");
    const srCanvas = document.getElementById("chart-sr");
    const numberFormat = new Intl.NumberFormat("ru-RU", { maximumFractionDigits: 4 });
    let rows = [];

    function options(showLegend) {
        return {
            indexAxis: "y",
            maintainAspectRatio: false,
            animation: false,
            locale: "ru-RU",
            scales: { x: { min: 0, max: 1 } },
            plugins: {
                legend: { display: showLegend },
                tooltip: {
                    callbacks: {
                        title: ([point]) => rows[point.dataIndex].name,
                        afterTitle: ([point]) => {
                            const row = rows[point.dataIndex];
                            return row.recommended ? "Рекомендован" : "";
                        },
                        label: (point) => point.dataset.label + " · " + numberFormat.format(point.parsed.x),
                    },
                },
            },
        };
    }

    const qDataset = { label: "Q", borderRadius: 3 };
    const sDataset = { label: "S", backgroundColor: "#4b7263", borderRadius: 3 };
    const rDataset = { label: "R", backgroundColor: "#a16b41", borderRadius: 3 };

    function selectGroup() {
        const start = Number(groupSelect.value);
        rows = data.slice(start, start + groupSize);
        const height = Math.max(168, 48 + rows.length * 34) + "px";
        qCanvas.parentElement.style.height = height;
        srCanvas.parentElement.style.height = height;
        qDataset.data = rows.map((row) => row.q);
        qDataset.backgroundColor = rows.map((row) => row.recommended ? "#224b3b" : "#91a89a");
        sDataset.data = rows.map((row) => row.s);
        rDataset.data = rows.map((row) => row.r);
        return rows.map((row) => String(row.rank));
    }

    for (let start = 0; start < data.length; start += groupSize) {
        const end = Math.min(start + groupSize, data.length);
        const label = start + 1 === end ? String(end) : (start + 1) + "–" + end;
        groupSelect.add(new Option(label, String(start)));
    }
    document.getElementById("chart-filter").hidden = data.length <= groupSize;
    document.getElementById("recommendation-charts").hidden = false;

    const labels = selectGroup();
    const qChart = new Chart(qCanvas, {
        type: "bar", data: { labels, datasets: [qDataset] }, options: options(false),
    });
    const srChart = new Chart(srCanvas, {
        type: "bar", data: { labels, datasets: [sDataset, rDataset] }, options: options(true),
    });
    document.getElementById("chart-fallback").hidden = true;

    groupSelect.addEventListener("change", () => {
        const labels = selectGroup();
        for (const chart of [qChart, srChart]) {
            chart.data.labels = labels;
            chart.update();
        }
    });
}

renderRecommendationCharts();

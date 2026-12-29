const form = document.getElementById("job-form");
const startBtn = document.getElementById("start-btn");
const formError = document.getElementById("form-error");
const stock = document.getElementById("stock");
const progress = document.getElementById("progress");
const progressTitle = document.getElementById("progress-title");
const progressMeta = document.getElementById("progress-meta");
const logBox = document.getElementById("log");
const tray = document.getElementById("tray");
const fileList = document.getElementById("file-list");
const downloadAll = document.getElementById("download-all");
const findValue6 = document.getElementById("find-value6");
const findNames = document.getElementById("find-names");

let pollTimer = null;

function showError(message) {
    formError.hidden = !message;
    formError.textContent = message || "";
}

function setRunning(isRunning) {
    startBtn.disabled = isRunning;
    document.getElementById("value6").disabled = isRunning;
    document.getElementById("names").disabled = isRunning;
}

function renderOutputs(files) {
    fileList.innerHTML = "";

    if (!files.length) {
        tray.hidden = true;
        return;
    }

    tray.hidden = false;
    downloadAll.hidden = files.length < 2;

    for (const name of files) {
        const item = document.createElement("li");
        const label = document.createElement("span");
        const link = document.createElement("a");

        label.textContent = name;
        link.href = "/download/" + encodeURIComponent(name);
        link.textContent = "Татах";

        item.append(label, link);
        fileList.append(item);
    }
}

function applyStatus(data) {
    const findValues = data.find_values || [];

    if (findValues[5]) {
        findValue6.textContent = "FIND: " + findValues[5];
    }

    if (findValues[1] && findValues[0]) {
        findNames.textContent = "FIND: " + findValues[1] + "  /  " + findValues[0];
    }

    stock.textContent = "input хавтсанд " + data.input_count + " PDF байна.";

    if (data.status === "running") {
        progress.hidden = false;
        tray.hidden = true;
        progressTitle.textContent = "Ажиллаж байна";
        setRunning(true);
    }

    if (data.logs && data.logs.length) {
        progress.hidden = false;
        logBox.textContent = data.logs.join("\n");
        logBox.scrollTop = logBox.scrollHeight;
    }

    if (data.started_at) {
        const end = data.finished_at || (Date.now() / 1000);
        const seconds = Math.max(0, Math.round(end - data.started_at));
        progressMeta.textContent = seconds + " сек";
    }

    if (data.status === "done" || data.status === "error") {
        setRunning(false);
        progress.hidden = false;
        progressTitle.textContent = data.status === "done"
            ? "Дууссан"
            : "Алдаа гарлаа";

        if (data.error) {
            showError(data.error);
        }

        renderOutputs(data.outputs || []);
        stopPolling();
    }
}

async function refreshStatus() {
    const response = await fetch("/api/status");
    const data = await response.json();
    applyStatus(data);
    return data;
}

function startPolling() {
    stopPolling();
    pollTimer = setInterval(() => {
        refreshStatus().catch(() => {});
    }, 800);
}

function stopPolling() {
    if (pollTimer) {
        clearInterval(pollTimer);
        pollTimer = null;
    }
}

form.addEventListener("submit", async (event) => {
    event.preventDefault();
    showError("");
    tray.hidden = true;
    fileList.innerHTML = "";

    const payload = {
        value6: document.getElementById("value6").value,
        names: document.getElementById("names").value
    };

    setRunning(true);

    try {
        const response = await fetch("/api/start", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(payload)
        });
        const data = await response.json();

        if (!response.ok || !data.ok) {
            setRunning(false);
            showError(data.error || "Эхлүүлж чадсангүй.");
            return;
        }

        progress.hidden = false;
        progressTitle.textContent = "Ажиллаж байна";
        logBox.textContent = "";
        startPolling();
        await refreshStatus();
    } catch (error) {
        setRunning(false);
        showError("Сервертэй холбогдож чадсангүй.");
    }
});

refreshStatus().then((data) => {
    if (data.status === "running") {
        startPolling();
    }
}).catch(() => {
    stock.textContent = "Серверийн төлөв уншигдсангүй.";
});

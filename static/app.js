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
const clearOutput = document.getElementById("clear-output");
const trayNote = document.getElementById("tray-note");
const findValue6 = document.getElementById("find-value6");
const findNames = document.getElementById("find-names");
const uploadBtn = document.getElementById("upload-btn");
const uploadError = document.getElementById("upload-error");
const pdfInput = document.getElementById("pdfs");

let pollTimer = null;
let currentOutputs = [];

function showError(target, message) {
    target.hidden = !message;
    target.textContent = message || "";
}

function setRunning(isRunning) {
    startBtn.disabled = isRunning;
    document.getElementById("value6").disabled = isRunning;
    document.getElementById("names").disabled = isRunning;
    uploadBtn.disabled = isRunning;
    pdfInput.disabled = isRunning;
    clearOutput.disabled = isRunning;
}

function downloadFile(name) {
    const link = document.createElement("a");
    link.href = "/download/" + encodeURIComponent(name);
    link.download = name;
    document.body.appendChild(link);
    link.click();
    link.remove();
}

function downloadAllFiles() {
    currentOutputs.forEach((name, index) => {
        window.setTimeout(() => downloadFile(name), index * 400);
    });
}

function renderOutputs(files) {
    fileList.innerHTML = "";
    currentOutputs = files.slice();

    if (!files.length) {
        tray.hidden = true;
        return;
    }

    tray.hidden = false;
    downloadAll.hidden = files.length < 2;
    trayNote.hidden = files.length < 2;

    for (const name of files) {
        const item = document.createElement("li");
        const label = document.createElement("span");
        const link = document.createElement("a");

        label.textContent = name;
        link.href = "/download/" + encodeURIComponent(name);
        link.setAttribute("download", name);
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

    const names = data.input_files || [];
    stock.textContent = data.input_count
        ? "input хавтсанд " + data.input_count + " PDF байна."
        : "input хавтсанд PDF алга. Эхлээд файл оруулна уу.";

    if (names.length) {
        stock.textContent += " " + names.join(", ");
    }

    if (data.status === "running") {
        progress.hidden = false;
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
            showError(formError, data.error);
        }

        stopPolling();
    }

    if (data.status !== "running") {
        setRunning(false);
    }

    renderOutputs(data.outputs || []);
}

async function refreshStatus() {
    const response = await fetch("/api/status");

    if (response.status === 401) {
        window.location.href = "/login";
        return null;
    }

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

uploadBtn.addEventListener("click", async () => {
    showError(uploadError, "");

    if (!pdfInput.files.length) {
        showError(uploadError, "PDF файл сонгоно уу.");
        return;
    }

    const body = new FormData();
    for (const file of pdfInput.files) {
        body.append("pdfs", file);
    }

    uploadBtn.disabled = true;

    try {
        const response = await fetch("/api/upload", {
            method: "POST",
            body
        });
        const data = await response.json();

        if (!response.ok || !data.ok) {
            showError(uploadError, data.error || "Оруулж чадсангүй.");
            return;
        }

        pdfInput.value = "";
        await refreshStatus();
    } catch (error) {
        showError(uploadError, "Сервертэй холбогдож чадсангүй.");
    } finally {
        uploadBtn.disabled = false;
    }
});

downloadAll.addEventListener("click", () => {
    downloadAllFiles();
});

clearOutput.addEventListener("click", async () => {
    showError(formError, "");

    try {
        const response = await fetch("/api/clear-output", { method: "POST" });
        const data = await response.json();

        if (!response.ok || !data.ok) {
            showError(formError, data.error || "Output цэвэрлэж чадсангүй.");
            return;
        }

        renderOutputs([]);
        await refreshStatus();
    } catch (error) {
        showError(formError, "Сервертэй холбогдож чадсангүй.");
    }
});

form.addEventListener("submit", async (event) => {
    event.preventDefault();
    showError(formError, "");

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
            showError(formError, data.error || "Эхлүүлж чадсангүй.");
            return;
        }

        progress.hidden = false;
        progressTitle.textContent = "Ажиллаж байна";
        logBox.textContent = "";
        startPolling();
        await refreshStatus();
    } catch (error) {
        setRunning(false);
        showError(formError, "Сервертэй холбогдож чадсангүй.");
    }
});

refreshStatus().then((data) => {
    if (data && data.status === "running") {
        startPolling();
    }
}).catch(() => {
    stock.textContent = "Серверийн төлөв уншигдсангүй.";
});

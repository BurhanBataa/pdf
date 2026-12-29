#!/usr/bin/env python3
import io
import sys
import threading
import time
import zipfile
from pathlib import Path

from flask import Flask, abort, jsonify, render_template, request, send_file

import ireedui

HOST = "0.0.0.0"
PORT = 8080

app = Flask(__name__)


class ThreadAwareStream:
    def __init__(self, default):
        self.default = default
        self.local = threading.local()

    def write(self, text):
        target = getattr(self.local, "target", self.default)
        return target.write(text)

    def flush(self):
        target = getattr(self.local, "target", self.default)
        return target.flush()

    def reconfigure(self, *args, **kwargs):
        if hasattr(self.default, "reconfigure"):
            return self.default.reconfigure(*args, **kwargs)

    @property
    def encoding(self):
        return getattr(self.default, "encoding", "utf-8")


sys.stdout = ThreadAwareStream(sys.stdout)
sys.stderr = ThreadAwareStream(sys.stderr)

job_lock = threading.Lock()
job = {
    "status": "idle",
    "logs": [],
    "result": None,
    "error": None,
    "started_at": None,
    "finished_at": None
}


class JobLog:
    def __init__(self):
        self._buffer = ""

    def write(self, text):
        if not text:
            return 0

        self._buffer += text

        while "\n" in self._buffer:
            line, self._buffer = self._buffer.split("\n", 1)
            line = line.rstrip()

            if line:
                with job_lock:
                    job["logs"].append(line)

        return len(text)

    def flush(self):
        leftover = self._buffer.strip()

        if leftover:
            with job_lock:
                job["logs"].append(leftover)
            self._buffer = ""


def snapshot_job():
    with job_lock:
        payload = {
            "status": job["status"],
            "logs": list(job["logs"]),
            "result": job["result"],
            "error": job["error"],
            "started_at": job["started_at"],
            "finished_at": job["finished_at"],
            "input_count": len(ireedui.list_input_pdfs()),
            "find_values": list(ireedui.FIND_VALUES),
            "outputs": []
        }

        if job["status"] in ("done", "error"):
            payload["outputs"] = [
                path.name for path in ireedui.list_output_pdfs()
            ]

        return payload


def run_website_job(value6, names_line):
    log = JobLog()

    try:
        sys.stdout.local.target = log
        sys.stderr.local.target = log

        replacement_values = ireedui.parse_interactive_inputs(
            value6,
            names_line
        )
        result = ireedui.run_job(
            replacement_values,
            clear_output=True
        )

        with job_lock:
            job["result"] = result
            job["status"] = "done" if result and result.get("ok") else "error"
            job["error"] = None if result and result.get("ok") else (
                (result or {}).get("error") or "Process failed"
            )
            job["finished_at"] = time.time()

    except Exception as e:
        with job_lock:
            job["status"] = "error"
            job["error"] = str(e)
            job["finished_at"] = time.time()
            job["logs"].append(f"ERROR: {e}")

    finally:
        log.flush()
        sys.stdout.local.target = sys.stdout.default
        sys.stderr.local.target = sys.stderr.default


@app.get("/")
def index():
    return render_template("index.html")


@app.get("/api/status")
def api_status():
    return jsonify(snapshot_job())


@app.post("/api/start")
def api_start():
    data = request.get_json(silent=True) or {}
    value6 = str(data.get("value6") or "").strip()
    names_line = str(data.get("names") or "").strip()

    if not value6:
        return jsonify({"ok": False, "error": "Value6 хоосон байна."}), 400

    if not names_line:
        return jsonify({"ok": False, "error": "Нэрийн мөр хоосон байна."}), 400

    try:
        replacement_values = ireedui.parse_interactive_inputs(
            value6,
            names_line
        )
    except ValueError as e:
        return jsonify({"ok": False, "error": str(e)}), 400

    if len(replacement_values[5]) <= ireedui.FILENAME_REMOVE_FIRST:
        return jsonify({
            "ok": False,
            "error": (
                f"Value6 хамгийн багадаа "
                f"{ireedui.FILENAME_REMOVE_FIRST + 1} тэмдэгт байх ёстой."
            )
        }), 400

    if not ireedui.list_input_pdfs():
        return jsonify({
            "ok": False,
            "error": "input хавтсанд PDF файл алга."
        }), 400

    with job_lock:
        if job["status"] == "running":
            return jsonify({
                "ok": False,
                "error": "Өмнөх ажил дуусаагүй байна."
            }), 409

        job["status"] = "running"
        job["logs"] = []
        job["result"] = None
        job["error"] = None
        job["started_at"] = time.time()
        job["finished_at"] = None

    worker = threading.Thread(
        target=run_website_job,
        args=(value6, names_line),
        daemon=True
    )
    worker.start()

    return jsonify({"ok": True})


def safe_output_pdf(filename):
    safe_name = Path(filename).name
    path = ireedui.OUTPUT_DIR / safe_name

    if not ireedui.valid_pdf(path):
        abort(404)

    return path


@app.get("/download/<path:filename>")
def download_one(filename):
    with job_lock:
        if job["status"] == "running":
            abort(409)

    path = safe_output_pdf(filename)
    return send_file(
        path,
        as_attachment=True,
        download_name=path.name
    )


@app.get("/download-all")
def download_all():
    with job_lock:
        if job["status"] == "running":
            abort(409)

    files = ireedui.list_output_pdfs()

    if not files:
        abort(404)

    buffer = io.BytesIO()

    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for path in files:
            archive.write(path, arcname=path.name)

    buffer.seek(0)

    return send_file(
        buffer,
        as_attachment=True,
        download_name="output-pdfs.zip",
        mimetype="application/zip"
    )


if __name__ == "__main__":
    ireedui.ensure_writable_dir(ireedui.INPUT_DIR)
    ireedui.ensure_writable_dir(ireedui.OUTPUT_DIR)
    app.run(host=HOST, port=PORT, threaded=True)

#!/usr/bin/env python3
import os
import shutil
import sys
import threading
import time
from datetime import timedelta
from functools import wraps
from pathlib import Path

from authlib.integrations.flask_client import OAuth
from dotenv import load_dotenv
from flask import (
    Flask,
    abort,
    jsonify,
    redirect,
    render_template,
    request,
    send_file,
    session,
    url_for
)
from werkzeug.utils import secure_filename

import db
import ireedui

load_dotenv()

HOST = "0.0.0.0"
PORT = 8080
SESSION_HOURS = int(os.environ.get("SESSION_HOURS", "24"))
WORK_DIR = ireedui.BASE_DIR / "work"

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "dev-secret-change-me")
app.config["PERMANENT_SESSION_LIFETIME"] = timedelta(hours=SESSION_HOURS)
app.config["MAX_CONTENT_LENGTH"] = 200 * 1024 * 1024

oauth = OAuth(app)
oauth.register(
    name="google",
    client_id=os.environ.get("GOOGLE_CLIENT_ID", ""),
    client_secret=os.environ.get("GOOGLE_CLIENT_SECRET", ""),
    server_metadata_url="https://accounts.google.com/.well-known/openid-configuration",
    client_kwargs={"scope": "openid email profile"}
)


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

jobs_lock = threading.Lock()
jobs = {}


def allowed_emails():
    raw = os.environ.get("ALLOWED_EMAILS", "").strip()
    if not raw:
        return None
    return {item.strip().lower() for item in raw.split(",") if item.strip()}


def current_user():
    user_id = session.get("user_id")
    if not user_id:
        return None
    return db.get_user(user_id)


def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        user = current_user()
        if not user:
            if request.path.startswith("/api/") or request.path.startswith("/download/"):
                return jsonify({"ok": False, "error": "Нэвтэрнэ үү."}), 401
            return redirect(url_for("login"))
        request.user = user
        return view(*args, **kwargs)

    return wrapped


def user_output_dir(user_id):
    path = ireedui.OUTPUT_DIR / str(user_id)
    path.mkdir(parents=True, exist_ok=True)
    return path


def empty_job():
    return {
        "status": "idle",
        "logs": [],
        "result": None,
        "error": None,
        "started_at": None,
        "finished_at": None
    }


def get_job(user_id):
    with jobs_lock:
        if user_id not in jobs:
            jobs[user_id] = empty_job()
        return jobs[user_id]


class JobLog:
    def __init__(self, user_id):
        self.user_id = user_id
        self._buffer = ""

    def write(self, text):
        if not text:
            return 0

        self._buffer += text

        while "\n" in self._buffer:
            line, self._buffer = self._buffer.split("\n", 1)
            line = line.rstrip()

            if line:
                with jobs_lock:
                    jobs.setdefault(self.user_id, empty_job())
                    jobs[self.user_id]["logs"].append(line)

        return len(text)

    def flush(self):
        leftover = self._buffer.strip()

        if leftover:
            with jobs_lock:
                jobs.setdefault(self.user_id, empty_job())
                jobs[self.user_id]["logs"].append(leftover)
            self._buffer = ""


def snapshot_job(user_id):
    job = get_job(user_id)
    with jobs_lock:
        payload = {
            "status": job["status"],
            "logs": list(job["logs"]),
            "result": job["result"],
            "error": job["error"],
            "started_at": job["started_at"],
            "finished_at": job["finished_at"],
            "input_count": len(ireedui.list_input_pdfs()),
            "input_files": [path.name for path in ireedui.list_input_pdfs()],
            "find_values": list(ireedui.FIND_VALUES),
            "outputs": [
                path.name for path in ireedui.list_output_pdfs(
                    user_output_dir(user_id)
                )
            ]
        }
        return payload


def snapshot_input_files(work_dir):
    work_dir.mkdir(parents=True, exist_ok=True)
    copied = []

    for src in ireedui.list_input_pdfs():
        dest = work_dir / src.name
        shutil.copy2(src, dest)
        copied.append(dest)

    return copied


def run_website_job(user_id, value6, names_line, work_dir):
    log = JobLog(user_id)
    output_dir = user_output_dir(user_id)

    try:
        sys.stdout.local.target = log
        sys.stderr.local.target = log

        replacement_values = ireedui.parse_interactive_inputs(
            value6,
            names_line
        )
        result = ireedui.run_job(
            replacement_values,
            clear_output=False,
            input_dir=work_dir,
            output_dir=output_dir
        )

        with jobs_lock:
            job = jobs.setdefault(user_id, empty_job())
            job["result"] = result
            job["status"] = "done" if result and result.get("ok") else "error"
            job["error"] = None if result and result.get("ok") else (
                (result or {}).get("error") or "Process failed"
            )
            job["finished_at"] = time.time()

    except Exception as e:
        with jobs_lock:
            job = jobs.setdefault(user_id, empty_job())
            job["status"] = "error"
            job["error"] = str(e)
            job["finished_at"] = time.time()
            job["logs"].append(f"ERROR: {e}")

    finally:
        log.flush()
        sys.stdout.local.target = sys.stdout.default
        sys.stderr.local.target = sys.stderr.default
        shutil.rmtree(work_dir, ignore_errors=True)


@app.get("/login")
def login():
    if current_user():
        return redirect(url_for("index"))
    return render_template(
        "login.html",
        google_ready=bool(
            os.environ.get("GOOGLE_CLIENT_ID")
            and os.environ.get("GOOGLE_CLIENT_SECRET")
        )
    )


@app.get("/auth/google")
def auth_google():
    if not os.environ.get("GOOGLE_CLIENT_ID") or not os.environ.get("GOOGLE_CLIENT_SECRET"):
        return render_template(
            "login.html",
            google_ready=False,
            error="Google auth тохиргоо дутуу байна."
        )

    redirect_uri = url_for("auth_callback", _external=True)
    return oauth.google.authorize_redirect(redirect_uri)


@app.get("/auth/callback")
def auth_callback():
    token = oauth.google.authorize_access_token()
    info = token.get("userinfo") or {}
    email = (info.get("email") or "").strip().lower()
    google_id = info.get("sub")

    if not email or not google_id:
        return render_template(
            "login.html",
            google_ready=True,
            error="Google account мэдээлэл уншигдсангүй."
        )

    allowed = allowed_emails()
    if allowed is not None and email not in allowed:
        return render_template(
            "login.html",
            google_ready=True,
            error="Энэ Google account-д эрх байхгүй."
        )

    user = db.upsert_user(
        google_id,
        email,
        info.get("name") or email,
        info.get("picture")
    )

    session.clear()
    session.permanent = True
    session["user_id"] = user["id"]
    return redirect(url_for("index"))


@app.get("/logout")
def logout():
    session.clear()
    return redirect(url_for("login"))


@app.get("/")
@login_required
def index():
    return render_template("index.html", user=request.user)


@app.get("/api/status")
@login_required
def api_status():
    payload = snapshot_job(request.user["id"])
    payload["user"] = {
        "name": request.user["name"],
        "email": request.user["email"]
    }
    return jsonify(payload)


@app.post("/api/upload")
@login_required
def api_upload():
    files = request.files.getlist("pdfs")
    pdfs = [item for item in files if item and item.filename]

    if not pdfs:
        return jsonify({"ok": False, "error": "PDF файл сонгоно уу."}), 400

    saved = []

    for item in pdfs:
        filename = secure_filename(item.filename) or "upload.pdf"
        if not filename.lower().endswith(".pdf"):
            return jsonify({
                "ok": False,
                "error": f"PDF биш файл байна: {item.filename}"
            }), 400
        saved.append((filename, item))

    ireedui.clear_input_pdfs()

    used_names = set()
    stored = []

    for filename, item in saved:
        name = filename
        stem = Path(filename).stem
        suffix = Path(filename).suffix
        counter = 1

        while name.lower() in used_names:
            name = f"{stem}_{counter}{suffix}"
            counter += 1

        used_names.add(name.lower())
        dest = ireedui.INPUT_DIR / name
        item.save(dest)

        if not ireedui.valid_pdf(dest):
            dest.unlink(missing_ok=True)
            ireedui.clear_input_pdfs()
            return jsonify({
                "ok": False,
                "error": f"Буруу PDF файл: {filename}"
            }), 400

        stored.append(name)

    return jsonify({
        "ok": True,
        "input_count": len(stored),
        "input_files": stored
    })


@app.post("/api/start")
@login_required
def api_start():
    data = request.get_json(silent=True) or {}
    value6 = str(data.get("value6") or "").strip()
    names_line = str(data.get("names") or "").strip()
    user_id = request.user["id"]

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

    with jobs_lock:
        job = jobs.setdefault(user_id, empty_job())
        if job["status"] == "running":
            return jsonify({
                "ok": False,
                "error": "Таны өмнөх ажил дуусаагүй байна."
            }), 409

        job["status"] = "running"
        job["logs"] = []
        job["result"] = None
        job["error"] = None
        job["started_at"] = time.time()
        job["finished_at"] = None

    work_dir = WORK_DIR / f"{user_id}-{int(time.time() * 1000)}"
    snapshot_input_files(work_dir)

    worker = threading.Thread(
        target=run_website_job,
        args=(user_id, value6, names_line, work_dir),
        daemon=True
    )
    worker.start()

    return jsonify({"ok": True})


@app.post("/api/clear-output")
@login_required
def api_clear_output():
    user_id = request.user["id"]
    job = get_job(user_id)

    if job["status"] == "running":
        return jsonify({
            "ok": False,
            "error": "Ажил дууссаны дараа output цэвэрлэнэ үү."
        }), 409

    ireedui.clear_output_pdfs(user_output_dir(user_id))
    return jsonify({"ok": True, "outputs": []})


def safe_output_pdf(user_id, filename):
    safe_name = Path(filename).name
    path = user_output_dir(user_id) / safe_name

    if not ireedui.valid_pdf(path):
        abort(404)

    return path


@app.get("/download/<path:filename>")
@login_required
def download_one(filename):
    path = safe_output_pdf(request.user["id"], filename)
    return send_file(
        path,
        as_attachment=True,
        download_name=path.name
    )


if __name__ == "__main__":
    db.init_db()
    ireedui.ensure_writable_dir(ireedui.INPUT_DIR)
    ireedui.ensure_writable_dir(ireedui.OUTPUT_DIR)
    ireedui.ensure_writable_dir(WORK_DIR)
    app.run(host=HOST, port=PORT, threaded=True)

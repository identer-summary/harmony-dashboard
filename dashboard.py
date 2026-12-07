import hmac
import os
import time
from datetime import datetime

from flask import Flask, Response, jsonify, redirect, render_template, request, session, url_for


app = Flask(__name__)


# cloud-01: 접근 제한(로그인). 아이디·비밀번호·서명키는 Render 환경 변수로만 설정한다.
#   DASHBOARD_USER / DASHBOARD_PASSWORD / DASHBOARD_SECRET_KEY
# 로그인 없이 열어 두는 주소: POST /api/report(1차 베타 앱), /health(Render 점검), /login, 로고 이미지
app.secret_key = os.getenv("DASHBOARD_SECRET_KEY") or None
app.config.update(
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=os.getenv("DASHBOARD_COOKIE_SECURE", "true").lower() not in {"0", "false", "off"},
)

LOGIN_HOURS = 12
MAX_FAILURES = 5
LOCK_SECONDS = 5 * 60
DEMO_REQUEST_URL = "https://docs.google.com/forms/d/e/1FAIpQLSeeM0ScdzwdYaZpdqUTwKmAcGeaQYg_OMK_HD3cpic6ojj7tw/viewform?usp=pp_url&entry.102404993=%EA%B4%80%EC%A0%9C%20%EC%84%9C%EB%B9%84%EC%8A%A4%28Harmony%20Bridge%29%20%EC%8B%9C%EC%97%B0%20%EC%9A%94%EC%B2%AD"
OPEN_PATHS = {("POST", "/api/report"), ("GET", "/health"), ("HEAD", "/health")}
_failures = {}


def _login_ready():
    return bool(os.getenv("DASHBOARD_USER") and os.getenv("DASHBOARD_PASSWORD") and app.secret_key)


def _client_ip():
    forwarded = request.headers.get("X-Forwarded-For", "")
    return forwarded.split(",")[0].strip() or request.remote_addr or "unknown"


def _is_logged_in():
    login_at = session.get("login_at")
    if not isinstance(login_at, (int, float)) or time.time() - login_at > LOGIN_HOURS * 3600:
        session.clear()
        return False
    return True


def _safe_next(value):
    if isinstance(value, str) and value.startswith("/") and not value.startswith("//") and "\\" not in value:
        return value
    return "/"


@app.before_request
def require_login():
    if (request.method, request.path) in OPEN_PATHS:
        return None
    if request.endpoint == "static" and (request.view_args or {}).get("filename", "").startswith("images/"):
        return None
    if not _login_ready():
        return Response("접근 설정이 아직 되지 않았습니다. 관리자에게 문의해 주세요.", 503,
                        {"Content-Type": "text/plain; charset=utf-8"})
    if request.endpoint == "login" or _is_logged_in():
        return None
    if request.path.startswith("/api/"):
        return jsonify({"status": "error", "message": "로그인이 필요합니다."}), 401
    return redirect(url_for("login", next=request.full_path.rstrip("?")))


@app.route("/login", methods=["GET", "POST"])
def login():
    next_path = _safe_next(request.values.get("next", "/"))
    if request.method == "GET":
        if _is_logged_in():
            return redirect(next_path)
        info = "로그아웃했습니다." if request.args.get("logged_out") else ""
        return render_template("login.html", error="", info=info, username="", next_path=next_path,
                               demo_url=DEMO_REQUEST_URL)

    ip = _client_ip()
    now = time.time()
    record = _failures.get(ip, {"count": 0, "until": 0})
    username = request.form.get("username", "").strip()
    if record["until"] > now:
        error = "여러 번 틀려서 잠시 잠겼습니다. 5분 뒤에 다시 시도해 주세요."
        return render_template("login.html", error=error, info="", username=username, next_path=next_path,
                               demo_url=DEMO_REQUEST_URL), 429

    ok_user = hmac.compare_digest(username.encode(), os.getenv("DASHBOARD_USER", "").encode())
    ok_password = hmac.compare_digest(request.form.get("password", "").encode(),
                                      os.getenv("DASHBOARD_PASSWORD", "").encode())
    if ok_user and ok_password:
        _failures.pop(ip, None)
        session.clear()
        session["login_at"] = now
        return redirect(next_path)

    record["count"] += 1
    if record["count"] >= MAX_FAILURES:
        record = {"count": 0, "until": now + LOCK_SECONDS}
    _failures[ip] = record
    return render_template("login.html", error="아이디 또는 비밀번호가 맞지 않습니다.", info="", username=username,
                           next_path=next_path, demo_url=DEMO_REQUEST_URL), 401


@app.post("/logout")
def logout():
    session.clear()
    return redirect(url_for("login", logged_out=1))


reports_db = {
    "202-603": {
        "building": "202",
        "unit": "603",
        "avgNoise": 45,
        "maxNoise": 60,
        "status": "주의",
        "vibration": 0.0015,
        "frequency": 150,
        "source": "demo",
        "time": "22:41:18",
    },
    "202-503": {
        "building": "202",
        "unit": "503",
        "avgNoise": 55,
        "maxNoise": 82,
        "status": "심각",
        "vibration": 0.0021,
        "frequency": 120,
        "source": "demo",
        "time": "23:17:42",
    },
}


def _number(value, default=0):
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _status_from_average(avg_noise):
    if avg_noise >= 50:
        return "심각"
    if avg_noise >= 40:
        return "주의"
    return "양호"


@app.post("/api/report")
def receive_report():
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return jsonify({"status": "error", "message": "JSON 형식의 측정값이 필요합니다."}), 400

    building = str(payload.get("building", "미상")).strip() or "미상"
    unit = str(payload.get("unit", "미상")).strip() or "미상"
    avg_noise = _number(payload.get("avgNoise"))

    report = dict(payload)
    report.update(
        {
            "building": building,
            "unit": unit,
            "avgNoise": avg_noise,
            "maxNoise": _number(payload.get("maxNoise"), avg_noise),
            "vibration": _number(payload.get("vibration")),
            "frequency": _number(payload.get("frequency")),
            "status": _status_from_average(avg_noise),
            "source": payload.get("source", "sensor"),
            "time": datetime.now().strftime("%H:%M:%S"),
        }
    )

    key = f"{building}-{unit}"
    reports_db.setdefault(key, {}).update(report)
    return jsonify({"status": "success", "key": key, "report": reports_db[key]})


@app.get("/api/data")
def get_data():
    return jsonify(reports_db)


@app.get("/health")
def health():
    return jsonify({"status": "ok"})


@app.get("/")
def dashboard():
    demo_mode = os.getenv("DEMO_MODE", "true").lower() not in {"0", "false", "off"}
    return render_template("dashboard.html", reports=reports_db, demo_mode=demo_mode)


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5001, debug=True)

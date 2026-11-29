from flask import Flask, Response, request, redirect, render_template_string, send_file, abort, send_from_directory, url_for
from utils import serve_basic_site, serve_error, authenticate_user, get_locale, LOCALES, change_user_passwd, serve_profile
from consts import WEB_ROOT, SESSIONS_SAVED_PATH, SESSIONS_MAX_AGE
from cachetools import TTLCache
from werkzeug.security import safe_join
import hashlib
from PIL import Image, ImageOps
import io
import os
import pathlib
import shutil
import secrets
import traceback
import json
import threading
import rcssmin
import rjsmin
import datetime
# import magic
from db import DatabaseManager
db = DatabaseManager()
db.initdb()
Image.MAX_IMAGE_PIXELS = 24_000_000 # 24 megapixels

app = Flask(__name__)
app.config["SECURE_SERVER"] = False # HTTPS
app.config["DEVELOPMENT"] = False # In development?
app.config['MAX_CONTENT_LENGTH'] = 10 * 1024 * 1024 # Making sure theres no BIG ASS file uploads

# Also authentication. Sessions list actually.
sessions_list: dict[str, dict] = {}
sessions_list_lock = threading.Lock()
if os.path.exists(SESSIONS_SAVED_PATH):
    sessions_list = json.load(open(SESSIONS_SAVED_PATH, "r", encoding='utf-8'))

def save_sessions_async():
    thread = threading.Thread(target=save_sessions)
    thread.start()

def save_sessions():
    with sessions_list_lock:
        with open(SESSIONS_SAVED_PATH, "w", encoding='utf-8') as f:
            json.dump(sessions_list, f)

# Routing basic sites
@app.route("/")
def page_main():
    # print(WEB_ROOT)
    return serve_basic_site(db, sessions_list, WEB_ROOT / "index.html", request.cookies)

@app.route("/login")
def page_login():
    if request.cookies.get("SESSION_TOKEN") not in sessions_list:
        return serve_basic_site(db, sessions_list, WEB_ROOT / "login.html", request.cookies)
    return redirect(url_for('page_main'))

@app.route("/config")
def page_config():
    if request.cookies.get("SESSION_TOKEN") not in sessions_list:
        return redirect(url_for('page_login'))
    return serve_basic_site(db, sessions_list, WEB_ROOT / "config.html", request.cookies)

@app.route("/user/<username>")
def page_profile(username: str):
    return serve_profile(db, sessions_list, username, request.cookies)

# Routing css
JS_DIR = WEB_ROOT / "js"
CSS_DIR = WEB_ROOT / "css"

# full path -> (mtime_ns, minified bytes, etag)
_asset_cache: dict[str, tuple[int, bytes, str]] = {}
_asset_lock = threading.Lock()

def _get_minified(full_path: str, minifier) -> tuple[bytes, str]:
    mtime = os.stat(full_path).st_mtime_ns

    with _asset_lock:
        entry = _asset_cache.get(full_path)
        if entry and entry[0] == mtime:
            return entry[1], entry[2]

    with open(full_path, "r", encoding="utf-8") as f:
        minified = minifier(f.read())

    # Narrow the type (the stubs say str | bytes | bytearray)
    body = minified.encode("utf-8") if isinstance(minified, str) else bytes(minified)
    etag = hashlib.md5(body).hexdigest()

    with _asset_lock:
        _asset_cache[full_path] = (mtime, body, etag)
    return body, etag


def _serve_minified(directory, filename: str, extension: str, mimetype: str, minifier):
    if app.config["DEVELOPMENT"]:
        return send_from_directory(directory, filename, max_age=0)

    # Non-target files (source maps, etc.): max_age=0 -> "no-cache", still conditional (ETag/Last-Modified)
    if not filename.endswith(extension):
        return send_from_directory(directory, filename, max_age=0)

    full_path = safe_join(str(directory), filename)
    if full_path is None or not os.path.isfile(full_path):
        abort(404)

    body, etag = _get_minified(full_path, minifier)

    response = Response(body, mimetype=mimetype)
    response.set_etag(etag)
    response.headers["Cache-Control"] = "no-cache"
    return response.make_conditional(request)


@app.route("/js/<path:filename>")
def js_serve(filename: str):
    return _serve_minified(JS_DIR, filename, ".js", "text/javascript", rjsmin.jsmin)


@app.route("/css/<path:filename>")
def css_serve(filename: str):
    return _serve_minified(CSS_DIR, filename, ".css", "text/css", rcssmin.cssmin)
    
# Images section
pfp_sizes = ["500", "250", "100"]
user_default_pfp_paths: list[pathlib.Path] = [
    WEB_ROOT / "templates" / "default_user_img_100.webp",
    WEB_ROOT / "templates" / "default_user_img_250.webp",
    WEB_ROOT / "templates" / "default_user_img_500.webp"
]

# Routing user profile pictures
def _send_pfp(path):
    response = send_file(path, conditional=True)
    response.headers["Cache-Control"] = "no-cache"  # cache it, but revalidate every time
    return response

@app.route("/img/user/<username>/<size>")
def img_user_serve(username: str, size: str):
    if size not in pfp_sizes:
        return serve_error(db, sessions_list, 404, "Not Found", request.cookies)

    target_path = WEB_ROOT / "img" / f"user.{username}.{size}.webp"

    # If the requested size already exists, serve it directly
    if target_path.exists():
        return _send_pfp(target_path)

    # Self-Healing: Try to find ANY existing size variant to resize from (500 -> 250 -> 100)
    source_path = None
    for fallback_size in ["500", "250", "100"]:
        candidate = WEB_ROOT / "img" / f"user.{username}.{fallback_size}.webp"
        if candidate.exists():
            source_path = candidate
            break

    if source_path:
        try:
            with Image.open(source_path) as img:
                img = img.resize((int(size), int(size)))
                img.save(target_path, "WEBP", quality=75, optimize=True, method=6)
            return _send_pfp(target_path)
        except Exception:
            # If the image file is corrupted, fall through to defaults
            pass

    # If no custom images exist at all, but the user is valid, provision defaults
    if db.user_exists(username):
        try:
            shutil.copyfile(user_default_pfp_paths[0], WEB_ROOT / "img" / f"user.{username}.100.webp")
            shutil.copyfile(user_default_pfp_paths[1], WEB_ROOT / "img" / f"user.{username}.250.webp")
            shutil.copyfile(user_default_pfp_paths[2], WEB_ROOT / "img" / f"user.{username}.500.webp")
            if target_path.exists():
                return _send_pfp(target_path)
        except Exception:
            pass

    return Response(status=404)

# Routing images
@app.route("/img/<filename>")
def img_serve(filename: str):
    target_path = WEB_ROOT / "img" / filename
    if target_path.is_file():
        return send_file(target_path, max_age=31536000)   # 1 year. cuz images are usually static here and i aint changing that shit
    return serve_error(db, sessions_list, 404, "Not Found", request.cookies)

# Error handling
@app.errorhandler(404)
def error_handler_404(e):
    return serve_error(db, sessions_list, 404, "Not Found", request.cookies)

# Authentication
import time
rate_limiter = TTLCache(maxsize=10000, ttl=30)
rate_limiter_lock = threading.Lock()

@app.route("/loginauth", methods=['POST'])
def auth():
    with rate_limiter_lock:
        if request.remote_addr in rate_limiter:
            if rate_limiter[request.remote_addr] > 3: return LOCALES[get_locale(request.cookies)]["login_rate_limited"], 429 # type: ignore
            else: rate_limiter[request.remote_addr] += 1 # type: ignore
        else:
            rate_limiter[request.remote_addr] = 1

    locale = get_locale(request.cookies)
    data = request.get_json()
    username = data["username"]
    password = data["password"]

    if authenticate_user(db, username, password):
        new_token = secrets.token_hex(16)
        sessions_list[new_token] = {
            "user": username,
            "time": int(time.time())
        }
        save_sessions_async()

        response = Response("Authorized")
        response.set_cookie(
            key="SESSION_TOKEN",
            max_age=SESSIONS_MAX_AGE, # 30 days
            httponly=True, # Prevents client side javascript from reading
            samesite='Lax',
            secure=app.config["SECURE_SERVER"],
            value=new_token
        )

        return response, 200
    return LOCALES[locale]["login_credentials"], 401

@app.route("/logout")
def logout_session():
    session_token = request.cookies.get("SESSION_TOKEN")
    if session_token in sessions_list:
        del sessions_list[session_token]
        save_sessions_async()

    response = redirect(url_for("page_main"))
    response.set_cookie("SESSION_TOKEN", "", max_age=0, expires=0)
    return response

@app.route("/api/changepass")
def changepass_session():
    # Gotta borrow this over at login
    with rate_limiter_lock:
        if request.remote_addr in rate_limiter:
            if rate_limiter[request.remote_addr] > 3: return LOCALES[get_locale(request.cookies)]["login_rate_limited"], 429 # type: ignore
            else: rate_limiter[request.remote_addr] += 1 # type: ignore
        else:
            rate_limiter[request.remote_addr] = 1

    locale = get_locale(request.cookies)
    session_token = request.cookies.get("SESSION_TOKEN")
    if session_token not in sessions_list:
        return LOCALES[locale]["login_credentials"], 403
    username = sessions_list[session_token]["user"]

    current_pass = request.headers.get("cpass", "")
    if current_pass == "" or not db.user_exists(username): return "Forbidden", 403

    if authenticate_user(db, username, current_pass):
        new_pass = request.headers.get("npass", "")
        if new_pass == "": return LOCALES[locale]["login_credentials"], 403

        change_user_passwd(db, username, new_pass)
        return LOCALES[locale]["success"], 200

    return LOCALES[locale]["login_credentials"], 403

@app.route("/api/getuserdata")
def getuserdata_session():
    locale = get_locale(request.cookies)
    session_token = request.cookies.get("SESSION_TOKEN")
    if session_token not in sessions_list:
        return LOCALES[locale]["login_credentials"], 403
    username = sessions_list[session_token]["user"]

    userdata = db.get_user_data(username)
    response = Response(json.dumps({
        "realname": userdata[0],
        "bio": userdata[1],
        "gender": userdata[2],
        "created": userdata[3].timestamp(),
        "birthday": (userdata[4].timestamp() if userdata[4] else None),
        "linked": userdata[5]
    }))
    response.headers.set("Content-Type", "application/json")

    return response, 200

@app.route("/api/updatedetails", methods=['POST'])
def updatedetails_session():
    locale = get_locale(request.cookies)
    session_token = request.cookies.get("SESSION_TOKEN")
    if session_token not in sessions_list:
        return LOCALES[locale]["login_credentials"], 403
    username = sessions_list[session_token]["user"]

    req = request.get_json()

    if "realname" not in req or "bio" not in req or "gender" not in req:
        # birthday could go into a corner and cry
        return LOCALES[locale]["malformed_request"], 400

    if "birthday" not in req: req["birthday"] = None

    realname = req["realname"]
    bio = req["bio"]
    gender = req["gender"]
    birthday = req["birthday"]

    db.modify_user(username, realname, bio, gender == "F", datetime.datetime.fromtimestamp(int(birthday)) if birthday else None)

    return LOCALES[locale]["success"], 200

@app.route("/api/updateprofilepic", methods=['POST'])
def updateprofilepic_session():
    locale = get_locale(request.cookies)
    session_token = request.cookies.get("SESSION_TOKEN")
    if session_token not in sessions_list:
        return LOCALES[locale]["login_credentials"], 403
    username = sessions_list[session_token]["user"]

    data_bytes = request.get_data()

    # update profile picture
    try:
        img = Image.open(io.BytesIO(data_bytes))
        img.load()
    except Exception as e:
        traceback.print_exc()
        return LOCALES[locale]["malformed_request"], 400

    # do the resizing
    img = ImageOps.fit(img, (500, 500), method=Image.Resampling.LANCZOS)
    img.save(WEB_ROOT / "img" / f"user.{username}.500.webp")

    img = img.resize((250, 250))
    img.save(WEB_ROOT / "img" / f"user.{username}.250.webp")

    img = img.resize((100, 100))
    img.save(WEB_ROOT / "img" / f"user.{username}.100.webp")

    return LOCALES[locale]["success"], 200
    
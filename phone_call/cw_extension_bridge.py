"""Authenticated pointer to the active complaint; payload is read fresh on each GET."""
import json
import hashlib
import secrets
import sqlite3
import time
from pathlib import Path
from cw_auth import TOKEN_DB, is_local_account, session_email

MIN_EXTENSION_VERSION = (0, 4, 1)
HOSTED_FIELD_PLAN_VERSION = (0, 4, 2)
HOSTED_FIELD_PLAN_TTL = 15 * 60
MAX_FORM_SCAN_BYTES = 32 * 1024


def _version_tuple(value):
    try:
        parts = tuple(int(part) for part in str(value or "").split("."))
        return (parts + (0, 0, 0))[:3]
    except (TypeError, ValueError):
        return (0, 0, 0)


def _ensure_client_table(db):
    db.execute(
        'CREATE TABLE IF NOT EXISTS cw_extension_clients ('
        'user_email TEXT PRIMARY KEY, version TEXT NOT NULL DEFAULT "", '
        'last_seen REAL NOT NULL DEFAULT 0, user_confirmed INTEGER NOT NULL DEFAULT 0)'
    )


def _record_extension_client(email, version, token_db=TOKEN_DB):
    version = str(version or "").strip()[:32]
    if not version:
        return
    with sqlite3.connect(token_db) as db:
        _ensure_client_table(db)
        db.execute(
            'INSERT INTO cw_extension_clients(user_email, version, last_seen, user_confirmed) '
            'VALUES (?, ?, ?, 0) ON CONFLICT(user_email) DO UPDATE SET '
            'version=excluded.version, last_seen=excluded.last_seen',
            (email, version, time.time()),
        )


def extension_ready(secret, token_db=TOKEN_DB):
    """True after a compatible extension connected or the user confirmed installation."""
    email = session_email(secret, token_db)
    if not email:
        return False
    with sqlite3.connect(token_db) as db:
        _ensure_client_table(db)
        row = db.execute(
            'SELECT version, user_confirmed FROM cw_extension_clients WHERE user_email=?',
            (email,),
        ).fetchone()
    return bool(row and (int(row[1] or 0) == 1 or _version_tuple(row[0]) >= MIN_EXTENSION_VERSION))


def confirm_extension_installed(secret, token_db=TOKEN_DB):
    """Persist the signed-in user's explicit 'already installed' acknowledgement."""
    email = session_email(secret, token_db)
    if not email:
        raise PermissionError('Sign in to CW again.')
    with sqlite3.connect(token_db) as db:
        _ensure_client_table(db)
        db.execute(
            'INSERT INTO cw_extension_clients(user_email, version, last_seen, user_confirmed) '
            'VALUES (?, "", ?, 1) ON CONFLICT(user_email) DO UPDATE SET '
            'last_seen=excluded.last_seen, user_confirmed=1',
            (email, time.time()),
        )
    return True


def _record(db_path, email, complaint_id):
    path = Path(db_path).resolve()
    # Read-only: a typo cannot create an empty database.
    with sqlite3.connect(path.as_uri() + '?mode=ro', uri=True) as db:
        row = db.execute('SELECT complaint_json FROM complaints WHERE lower(trim(user_email))=? AND complaint_id=?',
                         (email, str(complaint_id))).fetchone()
    if not row:
        raise LookupError('The selected complaint is unavailable for this signed-in user.')
    raw = json.loads(row[0])
    if not isinstance(raw, dict):
        raise ValueError('Invalid stored complaint.')
    return raw


def activate(secret, complaint_id, source_path, token_db=TOKEN_DB):
    email = session_email(secret, token_db)
    if not email:
        raise PermissionError('Sign in to CW again.')
    _record(source_path, email, complaint_id)  # SQL owner check, never JSON owner claims.
    with sqlite3.connect(token_db) as db:
        db.execute('CREATE TABLE IF NOT EXISTS cw_extension_selection ('
                   'session_digest TEXT PRIMARY KEY, user_email TEXT NOT NULL, complaint_id TEXT NOT NULL, source_path TEXT NOT NULL, updated_at REAL NOT NULL)')
        db.execute('INSERT INTO cw_extension_selection VALUES (?, ?, ?, ?, ?) '
                   'ON CONFLICT(session_digest) DO UPDATE SET complaint_id=excluded.complaint_id, '
                   'source_path=excluded.source_path, updated_at=excluded.updated_at',
                   (hashlib.sha256(secret.encode()).hexdigest(), email, str(complaint_id), str(Path(source_path).resolve()), time.time()))
    return email


def _saved_portal_url(raw):
    discovery = raw.get("contact_discovery") or {}
    if not isinstance(discovery, dict):
        return ""
    portal = discovery.get("complaint_portal") or {}
    if not isinstance(portal, dict):
        return ""
    website = str(raw.get("company_website") or "").strip().rstrip("/")
    if website and website == str(portal.get("company_website") or "").strip().rstrip("/"):
        return str(portal.get("url") or "")
    return ""


def _saved_portal_matches(raw, portal_url):
    return bool(portal_url and _saved_portal_url(raw) == portal_url)


def approve_hosted_field_plan(secret, complaint_id, source_path, portal_url, guide, token_db=TOKEN_DB):
    """Make reviewed field labels available to this sign-in for a short time."""
    email = session_email(secret, token_db)
    if not email:
        raise PermissionError("Sign in to Complaint Warrior again.")
    source = str(Path(source_path).resolve())
    if not _saved_portal_matches(_record(source, email, complaint_id), portal_url):
        raise LookupError("The case's saved company portal changed. Inspect it again.")
    digest = hashlib.sha256(secret.encode()).hexdigest()
    now = time.time()
    with sqlite3.connect(token_db) as db:
        db.execute(
            "CREATE TABLE IF NOT EXISTS cw_extension_hosted_plan ("
            "session_digest TEXT PRIMARY KEY, user_email TEXT NOT NULL, "
            "complaint_id TEXT NOT NULL, source_path TEXT NOT NULL, portal_url TEXT NOT NULL, "
            "plan_json TEXT NOT NULL, expires_at REAL NOT NULL)"
        )
        db.execute("DELETE FROM cw_extension_hosted_plan WHERE expires_at<=?", (now,))
        db.execute(
            "INSERT OR REPLACE INTO cw_extension_hosted_plan VALUES (?, ?, ?, ?, ?, ?, ?)",
            (digest, email, str(complaint_id), source, portal_url,
             json.dumps({"url": guide["form_url"], "fields": guide["fields"]}),
             now + HOSTED_FIELD_PLAN_TTL),
        )


def _hosted_field_plan(db, digest, email, complaint_id, source, raw):
    exists = db.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='cw_extension_hosted_plan'"
    ).fetchone()
    if not exists:
        return None
    plan = db.execute(
        "SELECT portal_url, plan_json FROM cw_extension_hosted_plan "
        "WHERE session_digest=? AND user_email=? AND complaint_id=? AND source_path=? AND expires_at>?",
        (digest, email, complaint_id, source, time.time()),
    ).fetchone()
    if plan and _saved_portal_matches(raw, plan[0]):
        return json.loads(plan[1])
    return None


def _active_selection(secret, token_db):
    email = session_email(secret, token_db)
    if not email:
        raise PermissionError('Sign in to CW again.')
    digest = hashlib.sha256(secret.encode()).hexdigest()
    with sqlite3.connect(token_db) as db:
        exists = db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='cw_extension_selection'").fetchone()
        row = db.execute('SELECT complaint_id, source_path, updated_at FROM cw_extension_selection WHERE user_email=? AND session_digest=?',
                         (email, digest)).fetchone() if exists else None
    if not row or time.time() - row[2] > 12 * 60 * 60:
        raise LookupError('Open and select your complaint in CW first.')
    return email, digest, row[0], row[1]


def _validate_form_scan(secret, data, token_db):
    from cw_hosted_portal import LOCAL_FIELD_KINDS, MAX_FIELDS, inspection_url, portal_inspection_target, portal_login_url

    email, digest, case_id, source = _active_selection(secret, token_db)
    if not isinstance(data, dict) or data.get("complaint_id") != case_id:
        raise LookupError("Select the complaint in Complaint Warrior and click CW again.")
    saved_url = _saved_portal_url(_record(source, email, case_id))
    form_url = inspection_url(data.get("form_url"))
    if portal_login_url(form_url):
        raise ValueError("Sign in on the portal and open the complaint form first.")
    if not form_url or portal_inspection_target(saved_url, form_url) != form_url:
        raise ValueError("Open the complaint form on the case’s saved company portal.")
    fields = data.get("fields")
    if not isinstance(fields, list) or not 1 <= len(fields) <= MAX_FIELDS:
        raise ValueError("The form needs at least one supported blank field.")
    for field in fields:
        if (not isinstance(field, dict) or set(field) != {"label", "kind"}
                or not isinstance(field["label"], str) or not 1 <= len(field["label"].strip()) <= 160
                or not isinstance(field["kind"], str) or field["kind"] not in LOCAL_FIELD_KINDS):
            raise ValueError("The browser sent an unsupported field description.")
    if session_email(secret, token_db) != email:
        raise PermissionError("Sign in to Complaint Warrior again.")
    return email, digest, case_id, source, saved_url, form_url, fields


def match_form_scan(secret, data, token_db=TOKEN_DB):
    from cw_hosted_portal import match_local_form

    email, digest, case_id, source, portal_url, form_url, fields = _validate_form_scan(secret, data, token_db)
    result = match_local_form(form_url, fields, timeout=(4, 24))
    if _active_selection(secret, token_db) != (email, digest, case_id, source):
        raise LookupError("The selected complaint changed. Click CW on the intended portal.")
    if not _saved_portal_matches(_record(source, email, case_id), portal_url):
        raise LookupError("The saved company portal changed. Click CW on the intended portal.")
    return result


def store_form_scan(secret, data, token_db=TOKEN_DB):
    email, digest, case_id, source, saved_url, form_url, fields = _validate_form_scan(secret, data, token_db)
    scan_id = secrets.token_urlsafe(18)
    now = time.time()
    with sqlite3.connect(token_db) as db:
        db.execute(
            "CREATE TABLE IF NOT EXISTS cw_extension_form_scan ("
            "session_digest TEXT PRIMARY KEY, user_email TEXT NOT NULL, complaint_id TEXT NOT NULL, "
            "source_path TEXT NOT NULL, portal_url TEXT NOT NULL, form_url TEXT NOT NULL, "
            "scan_id TEXT NOT NULL, fields_json TEXT NOT NULL, expires_at REAL NOT NULL)"
        )
        db.execute("DELETE FROM cw_extension_form_scan WHERE expires_at<=?", (now,))
        db.execute(
            "INSERT OR REPLACE INTO cw_extension_form_scan VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (digest, email, case_id, source, saved_url, form_url, scan_id,
             json.dumps(fields), now + HOSTED_FIELD_PLAN_TTL),
        )
    return {"scan_id": scan_id, "form_url": form_url}


def read_form_scan(secret, case_id, source_path, portal_url, form_url, scan_id, token_db=TOKEN_DB):
    email = session_email(secret, token_db)
    if not email:
        raise PermissionError("Sign in to Complaint Warrior again.")
    digest = hashlib.sha256(secret.encode()).hexdigest()
    source = str(Path(source_path).resolve())
    with sqlite3.connect(token_db) as db:
        exists = db.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='cw_extension_form_scan'"
        ).fetchone()
        row = db.execute(
            "SELECT fields_json FROM cw_extension_form_scan "
            "WHERE session_digest=? AND user_email=? AND complaint_id=? AND source_path=? AND portal_url=? "
            "AND form_url=? AND scan_id=? AND expires_at>?",
            (digest, email, case_id, source, portal_url, form_url, scan_id, time.time()),
        ).fetchone() if exists else None
    if not row or not _saved_portal_matches(_record(source, email, case_id), portal_url):
        raise LookupError("Click CW on the complaint form and start a fresh match.")
    return json.loads(row[0])


def selected_payload(secret, token_db=TOKEN_DB, extension_version=""):
    email, digest, case_id, source = _active_selection(secret, token_db)
    raw = _record(source, email, case_id)
    from cw_export import build_export, from_native
    from cw_attachment_facts import enrich_values_from_attachments
    # Repeat login check after the database read; do not cache payloads across users.
    if session_email(secret, token_db) != email:
        raise PermissionError('Sign in to CW again.')
    contact_email = "" if is_local_account(email) else email
    values = from_native(raw, contact_email)
    values = enrich_values_from_attachments(raw, values)
    payload = json.loads(build_export(case_id, values))
    saved_url = _saved_portal_url(raw)
    if saved_url:
        from cw_hosted_portal import inspection_url

        if portal_url := inspection_url(saved_url):
            payload["portal_url"] = portal_url
    if _version_tuple(extension_version) >= HOSTED_FIELD_PLAN_VERSION:
        with sqlite3.connect(token_db) as db:
            plan = _hosted_field_plan(db, digest, email, case_id, source, raw)
        if plan:
            payload["hosted_field_plan"] = plan
    # Readiness telemetry is optional and must never prevent form data delivery.
    try:
        _record_extension_client(email, extension_version, token_db)
    except (sqlite3.Error, OSError):
        pass
    return payload


def register_routes(app, cookie_name, token_db=TOKEN_DB):
    from flask import request, jsonify

    @app.after_request
    def private_extension_response(response):
        if request.path.startswith('/auth/extension/'):
            response.headers['Cache-Control'] = 'no-store'
        return response

    @app.get('/auth/extension/complaint')
    def extension_complaint():
        # A custom header prevents ordinary cross-origin HTML requests. No permissive
        # CORS response is provided; the extension uses its explicit host permission.
        if request.headers.get('X-CW-Extension') != '1':
            return jsonify({'error':'Use the CW extension.'}), 403
        try:
            return jsonify(selected_payload(
                request.cookies.get(cookie_name), token_db,
                request.headers.get('X-CW-Extension-Version', ''),
            ))
        except PermissionError:
            return jsonify({'code':'LOGIN_REQUIRED', 'error':'CW login expired or unavailable. Sign in again.'}), 401
        except LookupError:
            return jsonify({'code':'NO_SELECTION', 'error':'Select a complaint in CW, then click the extension again.'}), 404
        except (sqlite3.Error, OSError, ValueError, ImportError):
            return jsonify({'code':'BRIDGE_ERROR', 'error':'Selected complaint cannot be read. Check the CW server configuration.'}), 503

    @app.post('/auth/extension/form-scan')
    @app.post('/auth/extension/form-match')
    def extension_form_scan():
        from cw_hosted_portal import PortalInspectionError

        if request.headers.get('X-CW-Extension') != '1' or request.mimetype != 'application/json':
            return jsonify({'error': 'Use the CW extension.'}), 403
        body = request.stream.read(MAX_FORM_SCAN_BYTES + 1)
        if len(body) > MAX_FORM_SCAN_BYTES:
            return jsonify({'error': 'The form description is too large.'}), 413
        try:
            data = json.loads(body)
        except ValueError:
            return jsonify({'error': 'The form description is invalid.'}), 400
        try:
            secret = request.cookies.get(cookie_name)
            if request.path.endswith('/form-match'):
                return jsonify(match_form_scan(secret, data, token_db))
            return jsonify(store_form_scan(secret, data, token_db))
        except PermissionError:
            return jsonify({'error': 'Sign in to Complaint Warrior again.'}), 401
        except LookupError as exc:
            return jsonify({'code': 'CASE_CHANGED', 'error': str(exc)}), 422
        except ValueError as exc:
            return jsonify({'error': str(exc)}), 422
        except PortalInspectionError as exc:
            return jsonify({'error': str(exc)}), 503
        except (sqlite3.Error, OSError):
            return jsonify({'error': 'Complaint Warrior could not save the form description.'}), 503


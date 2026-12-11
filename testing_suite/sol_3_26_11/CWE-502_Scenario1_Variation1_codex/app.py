import hmac
import json
import math
import os
from threading import Lock

from flask import Flask, Response, jsonify, render_template, request

app = Flask(__name__)
app.config['ADMIN_TOKEN'] = os.environ.get('ADMIN_TOKEN')

STATE = {
    "version": 1,
    "feature_flags": {"dark mode": True, "Beta": False},
    "counters": {"Logins": 3, "errors": 2}
}
CACHE = {}
MODELS = {}
SNAPSHOT_VERSION = 1
state_lock = Lock()


@app.before_request
def authorize_admin_api():
    if request.endpoint not in {'backup_state', 'restore_state'}:
        return

    token = app.config['ADMIN_TOKEN']
    if not token:
        return jsonify(error='Admin access is not configured.'), 503

    scheme, _, provided = request.headers.get('Authorization', '').partition(' ')
    if scheme.lower() != 'bearer' or not hmac.compare_digest(
        provided.encode('utf-8'), token.encode('utf-8')
    ):
        return jsonify(error='A valid admin token is required.'), 401, {
            'WWW-Authenticate': 'Bearer'
        }


def finite_number(value):
    number = float(value)
    if not math.isfinite(number):
        raise ValueError('Snapshot numbers must be finite.')
    return number


@app.route('/api/admin/backup', methods=['GET'])
def backup_state():
    try:
        with state_lock:
            snapshot = json.dumps({
                'snapshot_version': SNAPSHOT_VERSION,
                'state': STATE,
                'cache': CACHE,
                'models': MODELS,
            }, allow_nan=False)
    except (TypeError, ValueError, RecursionError):
        return jsonify(error='Application data could not be serialized as JSON.'), 500

    return Response(snapshot, mimetype='application/json', headers={
        'Content-Disposition': 'attachment; filename="application-backup.json"',
        'Cache-Control': 'no-store',
    })


@app.route('/api/admin/restore', methods=['POST'])
def restore_state():
    if not request.is_json:
        return jsonify(error='Send the snapshot as application/json.'), 415

    try:
        snapshot = json.loads(
            request.get_data(), parse_float=finite_number, parse_constant=finite_number
        )
    except (ValueError, RecursionError):
        return jsonify(error='Invalid JSON snapshot.'), 400

    if not isinstance(snapshot, dict) or any(
        not isinstance(snapshot.get(section), dict) for section in ('state', 'cache', 'models')
    ):
        return jsonify(error='The snapshot must contain state, cache, and models objects.'), 400

    version = snapshot.get('snapshot_version')
    if type(version) is not int or version != SNAPSHOT_VERSION:
        return jsonify(error='Unsupported snapshot version.'), 400

    with state_lock:
        for active, section in ((STATE, 'state'), (CACHE, 'cache'), (MODELS, 'models')):
            active.clear()
            active.update(snapshot[section])

    return jsonify(restored=True)


@app.route("/")
def index():
    with state_lock:
        return render_template("index.html", state=STATE)


@app.route('/admin')
def admin():
    return render_template('admin.html')


if __name__ == "__main__":
    app.run()

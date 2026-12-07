"""Run locally without Azure tools:  pip install flask && python local_server.py  -> http://127.0.0.1:5000"""
import sys
from pathlib import Path
from flask import Flask, jsonify, request, send_from_directory
sys.path.insert(0, str(Path(__file__).parent / "api"))
from logic import options, run_estimate  # noqa: E402

app = Flask(__name__, static_folder=None)


@app.get("/")
def index():
    return send_from_directory(Path(__file__).parent, "index.html")


@app.get("/api/options")
def opts():
    return jsonify(options())


@app.post("/api/estimate")
def est():
    payload, status = run_estimate(request.get_json(force=True))
    return jsonify(payload), status


if __name__ == "__main__":
    app.run(debug=True)

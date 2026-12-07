"""Azure Functions (Python v2 model). Azure Static Web Apps exposes these as /api/estimate and /api/options."""
import json
import azure.functions as func
from logic import options, run_estimate

app = func.FunctionApp(http_auth_level=func.AuthLevel.ANONYMOUS)


def _json(payload, status=200):
    return func.HttpResponse(json.dumps(payload), status_code=status, mimetype="application/json")


@app.route(route="estimate", methods=["POST"])
def estimate_route(req: func.HttpRequest) -> func.HttpResponse:
    try:
        data = req.get_json()
    except ValueError:
        return _json({"error": "Request body must be JSON"}, 400)
    payload, status = run_estimate(data)
    return _json(payload, status)


@app.route(route="options", methods=["GET"])
def options_route(req: func.HttpRequest) -> func.HttpResponse:
    return _json(options())

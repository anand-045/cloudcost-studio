"""Framework-free API logic, shared by Azure Functions (function_app.py) and the local Flask server."""
import copy
from estimator import estimate, load_pricing

BASE = load_pricing()


def apply_custom_prices(P, cp):
    """If the user typed their own prices, replace the sample rates (reserved rates keep their original discount ratio)."""
    if not cp or not cp.get("enabled"):
        return P
    Q = copy.deepcopy(P)
    for section, key in (("compute", "server_hourly"), ("database", "db_hourly")):
        v = cp.get(key)
        if v is None:
            continue
        for spec in Q[section].values():
            od = spec["on_demand_hourly"]
            spec["reserved_1yr_hourly"] *= v / od
            spec["reserved_3yr_hourly"] *= v / od
            spec["on_demand_hourly"] = v
    for section, key in (("storage", "storage_per_gb"), ("egress", "egress_per_gb")):
        if cp.get(key) is not None:
            Q[section]["tiers"] = [{"up_to_gb": None, "per_gb": cp[key]}]
    Q["meta"]["disclaimer"] = "Calculated with the prices you entered. Free-tier allowances still use the sample limits."
    return Q


def explain(r, P):
    free_value = 0.0
    for l in r["lines"]:
        unit = "h" if l["category"] in ("Compute", "Database") else "GB"
        l["unit"] = unit
        if l["billed"] > 0:
            l["how"] = f"{l['billed']:,.0f} {unit} × ${l['cost'] / l['billed']:.4f}" + (" avg (tiered)" if unit == "GB" else "")
        else:
            l["how"] = "Fully covered by free tier"
        if l["category"] in ("Compute", "Database"):
            rate = P["compute" if l["category"] == "Compute" else "database"][l["item"].split(" x ")[1]]["on_demand_hourly"]
        else:
            rate = P["storage" if l["category"] == "Storage" else "egress"]["tiers"][0]["per_gb"]
        free_value += l["free"] * rate
    r["free_tier_value"] = free_value


def serverless_curve(r, P):
    sl = r["serverless"]
    if not sl:
        return None
    sp, ft = P["serverless"], P["free_tier"]
    per_gbs = sl["gb_seconds"] / sl["requests"] if sl["requests"] else 0.00006
    top = max(sl["requests"] * 1.6, (sl["breakeven_requests"] or 0) * 1.25, 2_000_000)
    pts = []
    for i in range(25):
        n = top * i / 24
        c = max(0, n - ft["serverless_requests"]) / 1e6 * sp["per_million_requests"] + max(0, n * per_gbs - ft["serverless_gb_seconds"]) * sp["per_gb_second"]
        pts.append([n / 1e6, c])
    return {"serverless": pts, "provisioned": [[p[0], sl["provisioned_cost"]] for p in pts]}


def _catalog(section):
    return [{"name": k, "vcpu": v.get("vcpu"), "ram": v.get("ram_gb"), "best_for": v.get("best_for", ""),
             "od": v["on_demand_hourly"], "res1": v["reserved_1yr_hourly"], "res3": v["reserved_3yr_hourly"],
             "free": v.get("free_tier_eligible", False)} for k, v in BASE[section].items()]


def options():
    return {"servers": list(BASE["compute"]), "databases": list(BASE["database"]), "hours": BASE["meta"]["hours_per_month"],
            "catalog": {"servers": _catalog("compute"), "databases": _catalog("database"), "hours": BASE["meta"]["hours_per_month"]}}


def run_estimate(data):
    """Returns (payload, http_status)."""
    try:
        P = apply_custom_prices(BASE, data.get("custom_prices"))
        r = estimate(data, P)
    except (ValueError, KeyError, TypeError, ZeroDivisionError) as e:
        return {"error": f"Check your inputs: {e}"}, 400
    explain(r, P)
    r["curve"] = serverless_curve(r, P)
    return r, 200
"""Core cost engine. Pure functions: inputs dict + pricing dict -> result dict."""
import json
from pathlib import Path

DEFAULT_PRICING = Path(__file__).with_name("pricing.json")


def load_pricing(path=None):
    with open(path or DEFAULT_PRICING, encoding="utf-8") as f:
        return json.load(f)


def tiered_cost(units, tiers):
    """Price `units` through cumulative tiers (up_to_gb is the tier's upper bound)."""
    cost, prev, remaining = 0.0, 0.0, float(units)
    for t in tiers:
        if remaining <= 0:
            break
        cap = t["up_to_gb"]
        span = float("inf") if cap is None else cap - prev
        used = min(remaining, span)
        cost += used * t["per_gb"]
        remaining -= used
        prev = cap if cap is not None else prev
    return cost


def _instances(items, catalog, kind, free_hours, hpm):
    """Price compute/database lines. Free hours are pooled and deducted BEFORE billing."""
    lines, free_left = [], float(free_hours)
    for it in items:
        name = it["instance_type"]
        if name not in catalog:
            raise ValueError(f"Unknown {kind} type '{name}'. Options: {', '.join(catalog)}")
        spec = catalog[name]
        count = it.get("count", 1)
        hrs = it.get("hours_per_instance", hpm)
        if count < 0 or hrs < 0 or hrs > hpm:
            raise ValueError(f"{name}: count must be >= 0 and hours between 0 and {hpm}")
        gross = count * hrs
        free = min(gross, free_left) if spec.get("free_tier_eligible") else 0.0
        free_left -= free
        billed = gross - free
        committed = count * hpm  # reserved pricing bills every hour of the month
        lines.append({
            "category": kind, "item": f"{count} x {name}",
            "detail": f"{hrs:g} h each", "gross": gross, "free": free, "billed": billed,
            "cost": billed * spec["on_demand_hourly"],
            "reserved_1yr": committed * spec["reserved_1yr_hourly"],
            "reserved_3yr": committed * spec["reserved_3yr_hourly"],
            # hours/month above which a 1-yr reservation beats on-demand
            "breakeven_hours_1yr": hpm * spec["reserved_1yr_hourly"] / spec["on_demand_hourly"],
            "hours_each": hrs,
        })
    return lines


def _metered(gb, free_gb, tiers, kind, label):
    free = min(gb, free_gb)
    billed = gb - free
    return {"category": kind, "item": label, "detail": f"{gb:,.0f} GB", "gross": gb,
            "free": free, "billed": billed, "cost": tiered_cost(billed, tiers)}


def serverless_vs_provisioned(sl, pricing, provisioned_cost):
    p, ft = pricing["serverless"], pricing["free_tier"]
    req, dur, mem = sl["requests_per_month"], sl["avg_duration_ms"], sl["memory_mb"]
    gb_s = req * (dur / 1000) * (mem / 1024)
    req_cost = max(0, req - ft["serverless_requests"]) / 1e6 * p["per_million_requests"]
    cpu_cost = max(0, gb_s - ft["serverless_gb_seconds"]) * p["per_gb_second"]
    per_req = p["per_million_requests"] / 1e6 + (dur / 1000) * (mem / 1024) * p["per_gb_second"]
    return {
        "requests": req, "gb_seconds": gb_s, "request_cost": req_cost, "duration_cost": cpu_cost,
        "serverless_cost": req_cost + cpu_cost, "provisioned_cost": provisioned_cost,
        # ignores free tier, so it is a conservative (slightly low) crossover point
        "breakeven_requests": provisioned_cost / per_req if per_req else None,
    }


def estimate(inputs, pricing):
    hpm, ft = pricing["meta"]["hours_per_month"], pricing["free_tier"]
    lines = _instances(inputs.get("servers", []), pricing["compute"], "Compute", ft["compute_hours"], hpm)
    lines += _instances(inputs.get("databases", []), pricing["database"], "Database", ft["database_hours"], hpm)
    lines.append(_metered(inputs.get("storage_gb", 0), ft["storage_gb"], pricing["storage"]["tiers"], "Storage", "Object storage"))
    lines.append(_metered(inputs.get("egress_gb", 0), ft["egress_gb"], pricing["egress"]["tiers"], "Networking", "Data egress"))

    by_cat = {}
    for l in lines:
        by_cat[l["category"]] = by_cat.get(l["category"], 0) + l["cost"]
    total = sum(by_cat.values())

    fixed = sum(l["cost"] for l in lines if l["category"] in ("Storage", "Networking"))
    inst = [l for l in lines if l["category"] in ("Compute", "Database")]
    scenarios = {
        "On-demand (free tier applied)": total,
        "Reserved 1-year": fixed + sum(l["reserved_1yr"] for l in inst),
        "Reserved 3-year": fixed + sum(l["reserved_3yr"] for l in inst),
    }

    compute_cost = by_cat.get("Compute", 0)
    sl = None
    if inputs.get("serverless"):
        sl = serverless_vs_provisioned(inputs["serverless"], pricing, compute_cost)

    budget = inputs.get("monthly_budget")
    alerts, recs = [], []
    if budget:
        pct = total / budget * 100
        if pct >= 100:
            alerts.append(("CRITICAL", f"Estimated spend ${total:,.2f} exceeds the ${budget:,.2f} budget by ${total - budget:,.2f}."))
        elif pct >= 80:
            alerts.append(("WARNING", f"Estimated spend is {pct:.0f}% of the ${budget:,.2f} budget; only ${budget - total:,.2f} headroom."))
        elif pct >= 50:
            alerts.append(("INFO", f"Estimated spend is {pct:.0f}% of the budget."))
        else:
            alerts.append(("OK", f"Estimated spend is {pct:.0f}% of the budget."))

    base = scenarios["On-demand (free tier applied)"]
    for name in ("Reserved 1-year", "Reserved 3-year"):
        if base > 0 and scenarios[name] < base * 0.95:
            recs.append(f"{name} would save ${base - scenarios[name]:,.2f}/month ({(base - scenarios[name]) / base:.0%}) if the servers run around the clock.")
    for l in inst:
        if l["hours_each"] < l["breakeven_hours_1yr"] and l["billed"] > 0:
            recs.append(f"{l['item']} runs {l['hours_each']:g} h/month, below the {l['breakeven_hours_1yr']:.0f} h break-even, so keep it on-demand.")
    if total > 0 and by_cat.get("Networking", 0) / total > 0.25 and by_cat["Networking"] > 20:
        recs.append(f"Data egress is {by_cat['Networking'] / total:.0%} of the bill. A CDN or caching layer can cut outbound traffic.")
    if inputs.get("storage_gb", 0) > 1000:
        recs.append("Storage exceeds 1 TB: move rarely-used data to a cheaper archive class with lifecycle rules.")
    if sl and sl["provisioned_cost"] > 0:
        if sl["serverless_cost"] < sl["provisioned_cost"]:
            recs.append(f"Serverless (${sl['serverless_cost']:,.2f}) is cheaper than always-on servers (${sl['provisioned_cost']:,.2f}) at {sl['requests']:,.0f} requests/month.")
        else:
            recs.append(f"Always-on servers (${sl['provisioned_cost']:,.2f}) are cheaper than serverless (${sl['serverless_cost']:,.2f}) at this traffic.")
    used_free = sum(l["free"] for l in lines)
    if used_free > 0:
        recs.append("Free-tier allowances are in use. Check whether they expire for your account (many last 12 months).")

    return {"project": inputs.get("project", "Untitled project"), "currency": pricing["meta"]["currency"],
            "lines": lines, "by_category": by_cat, "total": total, "scenarios": scenarios,
            "serverless": sl, "budget": budget, "alerts": alerts, "recommendations": recs,
            "disclaimer": pricing["meta"]["disclaimer"], "as_of": pricing["meta"]["as_of"]}

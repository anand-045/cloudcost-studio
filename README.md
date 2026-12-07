# CloudCost Studio: Cloud Infrastructure Cost Estimator (Azure East US prices)

Interactive tool that estimates monthly cloud spend for compute, databases, storage and network egress, compares pricing models, and exports a PDF budget report. React front end, Python back end, deployable to Azure Static Web Apps.

## Project layout
```
index.html                 React front end (light and dark theme, PDF export)
api/function_app.py        Azure Functions (Python) -> /api/estimate, /api/options
api/logic.py               request handling, custom prices, explanations
api/estimator.py           calculation engine
api/pricing.json           pricing configuration dataset (edit to change prices)
api/test_estimator.py      tests (free tier, tiers, reserved, validation)
staticwebapp.config.json   Static Web Apps settings (Python 3.11 API)
local_server.py            run everything locally with Flask
sample_cost_report.pdf     sample generated budget breakdown report
```

## Run locally
```bash
pip install flask pytest
python local_server.py            # http://127.0.0.1:5000
cd api && pytest                  # run the tests
```

## Deploy to Azure Static Web Apps
1. Push this folder to a GitHub repo.
2. Azure Portal > Create a resource > **Static Web App** > Free plan > connect the repo.
3. Build preset **Custom**; App location `/`; Api location `api`; Output location empty.
4. Azure adds a GitHub Actions workflow and redeploys on every push.

## Pricing formula assumptions
1. **Free tier first.** Allowances (750 compute h, 750 database h, 5 GB storage, 100 GB egress, 1M serverless requests, 400,000 GB-seconds) are subtracted before any rate is applied: `billed = max(0, used - free)`.
2. Free instance hours are pooled and apply only to instance types marked `free_tier_eligible`.
3. **Tiered pricing** (storage, egress): billed GB fills tiers in order, each tier at its own per-GB rate.
4. **On-demand** = billed hours x hourly rate.
5. **Reserved** = committed hours (730 per month x count) x reserved rate, billed whether or not the instance runs, with no free tier and no upfront payment. Reserved can therefore cost more than on-demand for part-time servers; the report flags this.
6. **Serverless** = billed requests / 1M x request price + billed GB-seconds x duration price, where GB-seconds = requests x duration (s) x memory (GB).
7. **Serverless break-even** = provisioned compute cost / cost per request (free tier ignored, so slightly conservative).
8. **My own prices:** one flat price applies to all server types, one to all database types, and one each to storage and egress (replacing the tiers). Reserved rates keep their original discount ratio.
9. A month is 730 hours. Taxes, support plans, inter-region transfer and request-level storage fees are not modeled.
10. **Prices are real Azure list prices** (East US, Linux, pay-as-you-go, USD, compiled 2026-12-07). Several values are derived or come from a single third-party tracker; `pricing.json` lists exactly which (see below). Confirm in the Azure Pricing Calculator before budgeting. Free-tier allowances for VMs, PostgreSQL and blob storage last 12 months for new accounts; the 100 GB egress allowance and 1M serverless requests are always free.

## Where the prices come from
All rates are in `api/pricing.json` under Azure East US. The file's `sources_and_confidence` section separates:
- **Verified:** VM rates (B2s, D2s v5, D4s v5, D8s v5), D2s v5 reserved rates, egress tiers and the 100 GB free allowance, PostgreSQL B1ms / B2s / D2ds v5, Functions consumption rates, and the free-account allowances.
- **Derived or single-source (check first):** reserved rates for D4s/D8s and the B-series (scaled from D2s v5), B1s on-demand, D4ds v5, blob storage tiers above 50 TB, and egress above 500 TB.

To refresh prices, use Microsoft's free Retail Prices API (`https://prices.azure.com/api/retail/prices`, filter by `serviceName`, `armRegionName` and `armSkuName`) or the Azure Pricing Calculator, then edit the JSON. No code changes needed.

## Architecture recommendations the tool gives
- **Always-on workloads** (high utilisation): reserved 1 or 3 year terms; the sample saves about 10% and 20%.
- **Part-time workloads:** stay on-demand; below the break-even hours a reservation costs more.
- **Spiky or low-traffic workloads:** serverless, since you pay per request, not per idle hour.
- **High egress** (over 25% of the bill): add a CDN or caching layer.
- **Large storage** (over 1 TB): lifecycle rules to move cold data to archive tiers.
- **Budget alerts:** INFO at 50%, WARNING at 80%, CRITICAL at 100% of the monthly budget.

## API
`POST /api/estimate` with
```json
{"project":"name","monthly_budget":400,
 "servers":[{"instance_type":"B2s","count":2,"hours_per_instance":730}],
 "databases":[{"instance_type":"pg.B2s","count":1,"hours_per_instance":730}],
 "storage_gb":800,"egress_gb":1500,
 "serverless":{"requests_per_month":20000000,"avg_duration_ms":120,"memory_mb":512},
 "custom_prices":{"enabled":false,"server_hourly":0.096,"db_hourly":0.178,"storage_per_gb":0.0208,"egress_per_gb":0.087}}
```
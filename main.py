from fastapi import FastAPI
from fastapi.responses import HTMLResponse

app = FastAPI(title="AwaazLab Maintenance")

HTML = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>AwaazLab — Under Maintenance</title>
<style>
  body{margin:0;min-height:100vh;display:grid;place-items:center;background:#F9F8F6;color:#141413;font-family:Inter,system-ui,-apple-system,sans-serif;padding:20px}
  .card{max-width:440px;width:100%;background:#fff;border:1px solid rgba(20,20,19,.1);border-radius:24px;padding:32px 24px;text-align:center;box-shadow:0 10px 30px rgba(0,0,0,.05)}
  .badge{display:inline-block;background:rgba(217,119,87,.14);color:#c25937;padding:6px 14px;border-radius:999px;font-size:12.5px;font-weight:600;margin-bottom:14px}
  h1{font-family:Georgia,serif;font-size:28px;margin:0 0 10px;font-weight:600}
  p{color:#5c5b57;font-size:15px;line-height:1.55;margin:0 0 20px}
  a{display:inline-block;background:#141413;color:#fff;text-decoration:none;padding:12px 22px;border-radius:999px;font-size:14px;font-weight:600}
  .ft{margin-top:18px;font-size:12px;color:#8a8882}
</style>
</head>
<body>
  <div class="card">
    <div class="badge">🛠️ Scheduled Maintenance</div>
    <h1>AwaazLab</h1>
    <p>We are currently upgrading AwaazLab and will be back soon.<br>Meanwhile, visit our active platform <b>SOLVYAONE</b>.</p>
    <a href="https://solvyaone.online">Visit SOLVYAONE →</a>
    <div class="ft">AwaazLab · Prathmesh Chindhe</div>
  </div>
</body>
</html>"""

@app.get("/api/health")
async def health():
    return {"status": "maintenance", "app": "AwaazLab"}

@app.api_route("/{full_path:path}", methods=["GET", "POST", "PUT", "DELETE"])
async def maintenance_page(full_path: str = ""):
    return HTMLResponse(HTML, status_code=200)

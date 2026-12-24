"""一時的な確かめ。PR の前に消す。"""
import base64, json, os, threading, time
import httpx
from playwright.sync_api import sync_playwright

repo, token = os.environ["GITHUB_REPOSITORY"], os.environ["GH_TOKEN"]
api = httpx.Client(base_url=f"https://api.github.com/repos/{repo}", headers={"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json"}, timeout=60)
branch = "setup/probe"
head = api.get("/git/ref/heads/main").json()["object"]["sha"]
r = api.post("/git/refs", json={"ref": f"refs/heads/{branch}", "sha": head}); print("create branch", r.status_code)
try:
    sha = None
    for i in range(3):
        body = {"message": "probe", "branch": branch, "content": base64.b64encode(json.dumps({"n": i}).encode()).decode()}
        if sha: body["sha"] = sha
        t = time.time(); r = api.put("/contents/message.json", json=body); print("put", r.status_code, round(time.time()-t, 2))
        sha = r.json()["content"]["sha"]
        t = time.time()
        while True:
            g = api.get("/contents/message.json", params={"ref": branch}, headers={"Accept": "application/vnd.github.raw+json"})
            if g.status_code == 200 and g.json()["n"] == i: break
            time.sleep(0.5)
        print("seen after", round(time.time()-t, 2), "etag", bool(g.headers.get("etag")), "remaining", g.headers.get("x-ratelimit-remaining"))
    e = g.headers["etag"]
    for _ in range(3):
        g = api.get("/contents/message.json", params={"ref": branch}, headers={"Accept": "application/vnd.github.raw+json", "If-None-Match": e})
        print("conditional", g.status_code, "remaining", g.headers.get("x-ratelimit-remaining"))
    with sync_playwright() as p:
        b = p.chromium.launch(channel="chrome"); page = b.new_page(); page.goto("https://example.com")
        js = """async ([method, url, headers, body]) => { try { const r = await fetch(url, {method, headers, body: body ?? undefined, cache: 'no-store'}); return [r.status, r.headers.get('etag') !== null, (await r.text()).slice(0, 80)] } catch (e) { return ['failed', String(e)] } }"""
        A = "https://api.github.com"
        H = {"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"}
        def go(name, *a):
            out = page.evaluate(js, list(a)); print("browser", name, out[:2], out[2][:60] if name in ("conversions", "installations", "tokens") else "")
        go("conversions", "POST", f"{A}/app-manifests/{'a'*40}/conversions", H, None)
        go("installations", "GET", f"{A}/app/installations", H | {"Authorization": "Bearer a.b.c"}, None)
        go("tokens", "POST", f"{A}/app/installations/1/access_tokens", H | {"Authorization": "Bearer a.b.c"}, None)
        T = {"Authorization": f"Bearer {token}"}
        go("read", "GET", f"{A}/repos/{repo}/contents/message.json?ref={branch}", H | T | {"Accept": "application/vnd.github.raw+json"}, None)
        go("read conditional", "GET", f"{A}/repos/{repo}/contents/message.json?ref={branch}", H | T | {"Accept": "application/vnd.github.raw+json", "If-None-Match": e}, None)
        go("put", "PUT", f"{A}/repos/{repo}/contents/message.json", H | T | {"Content-Type": "application/json"}, json.dumps({"message": "probe", "branch": branch, "content": "e30=", "sha": sha}))
        go("dispatch", "POST", f"{A}/repos/{repo}/actions/workflows/none.yaml/dispatches", H | T | {"Content-Type": "application/json"}, json.dumps({"ref": "main"}))
        go("runs", "GET", f"{A}/repos/{repo}/actions/runs?per_page=1", H | T, None)
        go("delete", "DELETE", f"{A}/repos/{repo}/git/refs/heads/{branch}", H | T, None)
        b.close()
finally:
    r = api.delete(f"/git/refs/heads/{branch}"); print("cleanup", r.status_code)

from azure.identity import DeviceCodeCredential
got = threading.Event()
def show(uri, code, expires):
    print("device code", uri, len(code), "expires in", round(expires.timestamp() - time.time()) if expires.tzinfo else expires - __import__("datetime").datetime.utcnow()); got.set()
c = DeviceCodeCredential(prompt_callback=show, timeout=900)
threading.Thread(target=lambda: c.authenticate(scopes=["https://management.azure.com/.default"]), daemon=True).start()
print("prompted", got.wait(30)); os._exit(0)

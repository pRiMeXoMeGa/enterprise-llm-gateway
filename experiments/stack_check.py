"""Tries the proposed tools together: FastAPI, Valkey, PostgreSQL and a stand-in AI provider.

An experiment, not product code. It answers one question: do these pieces work together and fast enough?
Needs an empty database with schema.sql, and an empty Valkey (or Redis) that saves every write to disk.
Run: ADMIN_DSN=postgresql://... VALKEY_URL=redis://127.0.0.1:6390 python experiments/stack_check.py
Set VALKEY_RESTART to a command that kills Valkey without warning and starts it again.
"""
import asyncio, contextlib, hashlib, json, os, statistics, subprocess, sys, time, uuid

import httpx, psycopg
import redis.asyncio as valkey
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, StreamingResponse

DSN, STORE = os.environ["ADMIN_DSN"], os.environ["VALKEY_URL"]
GATEWAY, PROVIDER = "http://127.0.0.1:8701", "http://127.0.0.1:8702"
U = lambda n: f"00000000-0000-0000-0000-{n:012d}"
ORG, USER, PROJECT, DEPLOYMENT = U(1), U(2), U(3), U(8)
KEY = "gw_uae_experiment"
COST = 100  # each call, in millionths of a dollar: whole numbers, so nothing is lost to rounding

# --- Stand-in provider: 50 ms per reply, or 20 parts 10 ms apart -------------------------------------------
provider = FastAPI()


@provider.post("/v1/chat/completions")
async def answer(r: Request):
    if not (await r.json()).get("stream"):
        await asyncio.sleep(0.05)
        return {"choices": [{"message": {"content": "Hello"}}], "usage": {"prompt_tokens": 100, "completion_tokens": 10}}

    async def parts():
        for i in range(20):
            yield f'data: {{"part": {i}}}\n\n'
            await asyncio.sleep(0.01)
        yield "data: [DONE]\n\n"
    return StreamingResponse(parts(), media_type="text/event-stream")

# --- Gateway: no database. Settings come from the fast store and stay in memory ------------------------------
RESERVE = """local spent = tonumber(redis.call('GET', KEYS[1]) or '0')
if spent + tonumber(ARGV[1]) > tonumber(ARGV[2]) then return 0 end
redis.call('INCRBY', KEYS[1], ARGV[1]) return 1"""


@contextlib.asynccontextmanager
async def start(app):
    app.store = valkey.from_url(STORE)
    app.settings = json.loads(await app.store.get("settings"))
    app.reserve = app.store.register_script(RESERVE)
    app.http = httpx.AsyncClient(limits=httpx.Limits(max_connections=500, max_keepalive_connections=500), timeout=60)
    yield

gateway = FastAPI(lifespan=start)


@gateway.post("/v1/chat/completions")
async def chat(r: Request):
    t0 = time.perf_counter()
    key = gateway.settings["keys"].get(hashlib.sha256(r.headers.get("authorization", "")[7:].encode()).hexdigest())
    if not key: return JSONResponse({"error": {"code": "invalid_key"}}, 401)
    if not await gateway.reserve(keys=["budget"], args=[COST, key["budget"]]): return JSONResponse({"error": {"code": "budget_reached"}}, 402)
    body = await r.json(); rid = str(uuid.uuid4())

    async def record():
        ms = int((time.perf_counter() - t0) * 1000)
        await gateway.store.xadd("usage", {"r": json.dumps({"id": rid, "ms": ms, "stream": bool(body.get("stream"))})})
    if body.get("stream"):
        up = await gateway.http.send(gateway.http.build_request("POST", PROVIDER + "/v1/chat/completions", json=body), stream=True)

        async def parts():
            async for part in up.aiter_raw(): yield part
            await record()
        return StreamingResponse(parts(), media_type="text/event-stream", headers={"x-request-id": rid})
    up = await gateway.http.post(PROVIDER + "/v1/chat/completions", json=body)
    await record()
    return JSONResponse(up.json(), headers={"x-request-id": rid})

# --- Worker: saves first, then removes from the queue. A repeat is ignored ---------------------------------------


async def work(name, until, crash_before_confirm=False):
    store = valkey.from_url(STORE)
    with contextlib.suppress(valkey.ResponseError): await store.xgroup_create("usage", "worker", "0", mkstream=True)
    async with await psycopg.AsyncConnection.connect(DSN) as db:
        while True:
            _, old, *_ = await store.xautoclaim("usage", "worker", name, min_idle_time=200, count=500)
            new = await store.xreadgroup("worker", name, {"usage": ">"}, count=500, block=300)
            batch = old + (new[0][1] if new else [])
            if not batch and until(): return
            rows = [json.loads(f[b"r"]) for _, f in batch]
            async with db.transaction(), db.cursor() as c:
                await c.execute("set local role app_worker"); await c.execute(f"set local app.organization_id = '{ORG}'")
                await c.executemany("""insert into usage.requests (organization_id, id, project_id, user_id, kind, source, api_format, gateway_environment, requested_name,
                    outcome, gateway_status, started_at, total_ms, is_streaming, attempt_count, input_tokens, output_tokens, cost_usd, run_id)
                    values (%s,%s,%s,%s,'chat','api','chat_completions','production','chat-default','success',200,now(),%s,%s,1,100,10,%s,'r') on conflict (id) do nothing""",
                    [(ORG, r["id"], PROJECT, USER, r["ms"], r["stream"], COST / 1e6) for r in rows])
                await c.executemany("""insert into usage.attempts (organization_id, id, request_id, attempt_number, stage, deployment_id, processing_location, succeeded, provider_status, started_at, model_ms, cost_usd)
                    values (%s,%s,%s,1,'first',%s,'uae-1',true,200,now(),%s,%s) on conflict do nothing""",
                    [(ORG, str(uuid.uuid4()), r["id"], DEPLOYMENT, r["ms"], COST / 1e6) for r in rows])
            if crash_before_confirm: return len(rows)
            if batch: await store.xack("usage", "worker", *[i for i, _ in batch]); await store.xdel("usage", *[i for i, _ in batch])

# --- The checks -----------------------------------------------------------------------------------------------------
failed = 0


def check(name, ok, note=""):
    global failed
    failed += not ok
    print(("PASS  " if ok else "FAIL  ") + name + (f"  ({note})" if note else ""))


def prepare():
    with psycopg.connect(DSN) as db:
        db.execute(f"""insert into ops.approved_locations values ('uae-1','UAE',now(),'https://example.com');
        insert into identity.users(id,display_name,contact_email,status) values ('{USER}','U','u@example.com','active');
        insert into tenancy.organizations(id,name,slug) values ('{ORG}','O','o');
        insert into tenancy.organization_members(organization_id,user_id) values ('{ORG}','{USER}');
        insert into tenancy.projects(organization_id,id,name,owner_id) values ('{ORG}','{PROJECT}','P','{USER}');
        insert into catalog.providers(id,code,name) values ('{U(4)}','p','P');
        insert into catalog.models(id,provider_id,name,made_by,kind) values ('{U(5)}','{U(4)}','m','M','chat');
        insert into gateway.provider_subscriptions(organization_id,id,provider_id,name) values ('{ORG}','{U(6)}','{U(4)}','S');
        insert into gateway.provider_accounts(organization_id,id,subscription_id,name,connection_type,endpoint_host,owner_id) values ('{ORG}','{U(7)}','{U(6)}','A','openai','x','{USER}');
        insert into gateway.deployments(organization_id,id,account_id,model_id,provider_model_name,accepts_formats,processing_location,status,approved_by) values ('{ORG}','{DEPLOYMENT}','{U(7)}','{U(5)}','m','{{chat_completions}}','uae-1','enabled','{USER}');""")


def saved():
    with psycopg.connect(DSN) as db:
        return db.execute("select count(*), count(distinct id), (select count(*) from usage.attempts) from usage.requests").fetchone()


async def main():
    prepare()
    store = valkey.from_url(STORE)
    set_budget = lambda n: store.set("settings", json.dumps({"keys": {hashlib.sha256(KEY.encode()).hexdigest(): {"budget": n}}}))
    await set_budget(10**12)
    # The server must keep idle connections longer than its callers do (5 seconds here).
    # With equal limits, a caller sometimes reuses a connection that is just being closed.
    run = lambda app, port: subprocess.Popen([sys.executable, "-m", "uvicorn", f"stack_check:{app}", "--port", str(port), "--log-level", "error",
                                           "--timeout-keep-alive", "65"], cwd=os.path.dirname(os.path.abspath(__file__)))
    apps = [run("provider", 8702), run("gateway", 8701)]
    http = httpx.AsyncClient(limits=httpx.Limits(max_connections=200), timeout=120, headers={"Authorization": "Bearer " + KEY})
    body = {"model": "chat-default", "messages": [{"role": "user", "content": "Hello"}]}
    call = lambda base=GATEWAY, **k: http.post(base + "/v1/chat/completions", json=body, **k)
    try:
        for base in (GATEWAY, PROVIDER):
            for _ in range(100):
                try: await http.get(base + "/openapi.json"); break
                except httpx.HTTPError: await asyncio.sleep(0.1)
        check("A wrong key is refused", (await call(headers={"Authorization": "Bearer wrong"})).status_code == 401)

        async def times(base, n=300):
            out = []
            for _ in range(n):
                t = time.perf_counter(); (await call(base)).raise_for_status(); out.append((time.perf_counter() - t) * 1000)
            return statistics.quantiles(out, n=20)
        direct, through = await times(PROVIDER), await times(GATEWAY)
        mid, slow = through[9] - direct[9], through[18] - direct[18]
        check("The Gateway adds little delay", mid < 20, f"{mid:.1f} ms typical, {slow:.1f} ms at the 95th percentile")

        t = time.perf_counter(); arrivals = []
        async with http.stream("POST", GATEWAY + "/v1/chat/completions", json={**body, "stream": True}) as r:
            async for _ in r.aiter_raw(): arrivals.append(time.perf_counter() - t)
        check("A stream arrives part by part, not all at the end", len(arrivals) > 10 and arrivals[0] < arrivals[-1] / 3, f"first part after {arrivals[0] * 1000:.0f} ms, last after {arrivals[-1] * 1000:.0f} ms")

        gate = asyncio.Semaphore(100)
        async def one():
            async with gate: return (await call()).status_code
        t = time.perf_counter(); codes = await asyncio.gather(*[one() for _ in range(5000)]); took = time.perf_counter() - t
        check("A full day of traffic, 5,000 requests, works with 100 at a time", codes == [200] * 5000, f"{took:.0f} seconds")

        n = await work("one", lambda: True, crash_before_confirm=True)
        check("A Worker saved some records, then stopped before confirming them", n > 0, f"{n} records")
        if os.environ.get("VALKEY_RESTART"):
            waiting = await store.xlen("usage"); await store.aclose()
            subprocess.run(os.environ["VALKEY_RESTART"], shell=True, check=True); await asyncio.sleep(1)
            store = valkey.from_url(STORE)
            check("The queue survives a sudden stop of the fast store", await store.xlen("usage") == waiting, f"{waiting} records")
        await asyncio.sleep(0.3); t = time.perf_counter(); await work("two", lambda: True); took = time.perf_counter() - t
        rows = saved()
        check("Every request is saved exactly once", rows == (5301, 5301, 5301) and await store.xlen("usage") == 0, f"{rows[0]} saved, {took:.1f} seconds to clear the queue")

        apps[1].terminate(); apps[1].wait(); await store.set("budget", 0); await set_budget(COST * 50); apps[1] = run("gateway", 8701)
        for _ in range(100):
            try: await http.get(GATEWAY + "/openapi.json"); break
            except httpx.HTTPError: await asyncio.sleep(0.1)
        codes = await asyncio.gather(*[one() for _ in range(200)])
        check("A budget for 50 calls allows exactly 50 of 200 sent together", (codes.count(200), codes.count(402)) == (50, 150), f"{codes.count(200)} allowed")
    finally:
        for a in apps: a.terminate()
    print("All checks passed" if not failed else f"{failed} failed")
    raise SystemExit(bool(failed))

if __name__ == "__main__":
    asyncio.run(main())

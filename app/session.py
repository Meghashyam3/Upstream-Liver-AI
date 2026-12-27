"""Short-lived browser and legacy API sessions shared across workers."""
import os
from hashlib import sha256
from urllib.parse import urlsplit

from fastapi import HTTPException
from redis import Redis

if os.getenv("UPSTREAM_LOCAL_DIR"):
    from fakeredis import FakeRedis
    store = FakeRedis()
else:
    store = Redis.from_url(os.environ.get("REDIS_URL","redis://redis:6379/0"),socket_timeout=3)
IDLE = 1800
COOKIE = "upstream_session"


def browser_request(request):
    return request.headers.get("x-upstream") == "portal"


def same_site(request):
    origin = request.headers.get("origin")
    return (browser_request(request)
            and request.headers.get("sec-fetch-site","same-origin") == "same-origin"
            and (not origin or urlsplit(origin).netloc == request.headers.get("host")))


def limits(request,email):
    keys=[]
    for label,value,limit in (("ip",request.client.host,60),("login",email.strip().lower(),10)):
        key="auth:"+label+":"+sha256(value.encode()).hexdigest()
        count=store.incr(key)
        if count==1:
            store.expire(key,600)
        if count>limit:
            raise HTTPException(429,"Too many sign-in attempts. Try again in 10 minutes.")
        keys.append(key)
    return keys


def start(token,uid,keys):
    store.delete(keys[-1])
    store.decr(keys[0])
    store.setex("active:"+sha256(token.encode()).hexdigest(),IDLE,str(uid))


def check(session_id,uid,request):
    key="active:"+session_id
    # Polling alone must not keep an unattended session open.
    value=store.get(key) if request.headers.get("x-background")=="1" else store.getex(key,ex=IDLE)
    if value!=str(uid).encode():
        raise HTTPException(401,"Session expired. Sign in again.")


def end(session_id):
    store.delete("active:"+session_id)

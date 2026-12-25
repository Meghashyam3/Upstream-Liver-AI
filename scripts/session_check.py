"""Disposable account in SQLite with random Redis keys. Run inside worker."""
import os
from uuid import uuid4
os.environ["DATABASE_URL"]="sqlite:///:memory:"
from app import api,session,review
from database import Doctor,Base,engine,SessionLocal
from starlette.requests import Request
from fastapi import HTTPException
import numpy as np
assert engine.url.database==":memory:"
Base.metadata.create_all(engine)
uid=uuid4().hex
request=Request(dict(type="http",method="POST",scheme="https",path="/auth/login",
    client=(uid,0),headers=[(b"host",b"example.org"),(b"x-upstream",b"portal")]))
with SessionLocal() as db:
    person=Doctor(full_name="Fixture",email=uid+"@example.org",hashed_password=api.hash_password(uid))
    db.add(person)
    db.commit()
    reply=api.login(request,api.DoctorLogin(email=person.email,password=uid),db)
    cookie=reply.headers["set-cookie"]
    assert all(s in cookie.lower() for s in ("secure","httponly","samesite=lax"))
    assert b"access_token" not in reply.body
    token=cookie.split(";")[0].split("=",1)[1]
    req=Request(dict(type="http",method="GET",path="/workspace",headers=[(b"cookie",cookie.split(";")[0].encode())]))
    assert api.get_current_doctor(req,None,db).id==person.id
    session.end(req.state.session_id)
    for method,status in [("POST",403),("GET",401)]:
        req.scope["method"]=method
        try: api.get_current_doctor(req,None,db)
        except HTTPException as e: assert e.status_code==status
        else: raise AssertionError(method)
    for _ in range(10): session.limits(request,person.email)
    try: session.limits(request,person.email)
    except HTTPException as e: assert e.status_code==429
    else: raise AssertionError("Missing throttle")
a=np.ones((4,4,4),bool)
assert any("boundary" in s for s in review.quality(a,a,np.eye(4),"mm"))
print("Cookie, logout, CSRF, throttling and boundary checks passed")

"""Verify a live read-only dump in a network-isolated RAM-backed PostgreSQL copy."""
import subprocess as sp
import time
from uuid import uuid4

def docker(*args, data=None):
    return sp.run(["docker",*args],input=data,stdout=sp.PIPE,stderr=sp.DEVNULL,check=True).stdout

name="upstream-restore-"+uuid4().hex
source=["compose","exec","-T","db"]
image=docker("inspect","--format","{{.Image}}",docker("compose","ps","-q","db").decode().strip()).decode().strip()
docker("run","--rm","-d","--name",name,"--network","none","--tmpfs",
       "/var/lib/postgresql/data:rw,size=512m","-e","POSTGRES_USER=oncology",
       "-e","POSTGRES_DB=oncology_db","-e","POSTGRES_HOST_AUTH_METHOD=trust",image)
try:
    copy=["exec","-i",name]
    for _ in range(45):
        try:
            docker(*copy,"pg_isready","-h","127.0.0.1","-U","oncology","-d","oncology_db")
            break
        except sp.CalledProcessError:
            time.sleep(1)
    else: raise RuntimeError("Restore instance unavailable")
    def sql(instance,query):
        return docker(*instance,"psql","-X","-v","ON_ERROR_STOP=1","-U","oncology","-d","oncology_db","-Atc",query)
    if int(sql(source,"SELECT pg_database_size(current_database())"))>125000000:
        raise RuntimeError("Use a larger isolated restore environment")
    archive=docker(*source,"pg_dump","-U","oncology","-Fc","oncology_db")
    docker(*copy,"pg_restore","--exit-on-error","-U","oncology","-d","oncology_db",data=archive)
    counts="""SELECT relname, (xpath('/row/n/text()',query_to_xml(
        format('SELECT count(*) AS n FROM public.%I',relname),false,true,'')))[1]::text
        FROM pg_stat_user_tables WHERE schemaname='public' ORDER BY relname"""
    original=sql(source,counts)
    if not original or original!=sql(copy,counts):
        raise RuntimeError("Row counts differ. Check for concurrent writes.")
    sql(copy,"BEGIN; ALTER TABLE scans ADD COLUMN restore_probe boolean; ROLLBACK;")
    assert sql(copy,"SELECT count(*) FROM information_schema.columns WHERE table_name='scans' AND column_name='restore_probe'").strip()==b"0"
    print("PostgreSQL restore, table counts and transactional DDL rollback passed")
finally:
    docker("stop","-t","5",name)

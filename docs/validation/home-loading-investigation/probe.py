import json,time,functools
from unittest.mock import patch
from django.db import connection,transaction
from django.contrib.auth import get_user_model
from django.core.cache.backends.locmem import LocMemCache
from django.core.serializers.json import DjangoJSONEncoder
from matching import home,home_candidates,home_cache,home_market
local=LocMemCache('home-investigation',{})
stages=[]
def instrument(module,name):
    original=getattr(module,name)
    @functools.wraps(original)
    def wrapped(*args,**kwargs):
        start=time.perf_counter()
        try:return original(*args,**kwargs)
        finally:stages.append([name,round((time.perf_counter()-start)*1000,2)])
    setattr(module,name,wrapped)
for module,names in [(home,['recent_home_feed','home_feed','category_counts','market_data','feed_response']), (home_candidates,['current_video_groups','current_candidates']), (home_cache,['catalog_revision','catalog_deadline'])]:
    for name in names:instrument(module,name)
with transaction.atomic(),patch.object(home_candidates,'cache',local),patch.object(home_cache,'cache',local):
    with connection.cursor() as c:
        c.execute('SET TRANSACTION READ ONLY')
        c.execute("SET LOCAL statement_timeout = '20s'")
    user=get_user_model()(pk=-1, is_active=True)
    if user is None:
        print('NO_COMPANY_USER',flush=True)
    else:
        for section in ['feed','topics','analysis']:
            for attempt in range(3):
                stages.clear(); queries=[]
                def measure(execute,sql,params,many,context):
                    start=time.perf_counter()
                    try:return execute(sql,params,many,context)
                    finally:queries.append(round((time.perf_counter()-start)*1000,2))
                start=time.perf_counter()
                with connection.execute_wrapper(measure):data=home.home_data(user,section)
                elapsed=(time.perf_counter()-start)*1000
                start=time.perf_counter(); payload=json.dumps(data,cls=DjangoJSONEncoder).encode(); serialization=(time.perf_counter()-start)*1000
                print(json.dumps(dict(section=section,attempt=attempt,ms=round(elapsed,2),db_ms=round(sum(queries),2),queries=len(queries),slowest_ms=sorted(queries,reverse=True)[:5],stages=stages,bytes=len(payload),serialize_ms=round(serialization,2),items=len(data.get('feed',{}).get('items',[])),totals={k:v for k,v in data.get('market',{}).items() if isinstance(v,int)})),flush=True)

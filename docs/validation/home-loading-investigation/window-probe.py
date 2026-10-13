import json,time
from django.db import connection,transaction
from django.contrib.auth import get_user_model
from matching import home
from matching.ppl import canonical_evidence,video_membership_plan
from matching.home_market import topic_match_q
with transaction.atomic():
    with connection.cursor() as c:
        c.execute('SET TRANSACTION READ ONLY');c.execute("SET LOCAL statement_timeout = '20s'")
    user=get_user_model()(pk=-1,is_active=True)
    evidence=canonical_evidence(home.feed_evidence(home.home_entries(user)))
    matches={'topic_match':topic_match_q(evidence,'category:beauty')}
    queries=[]
    def measure(execute,sql,params,many,context):
        at=time.perf_counter()
        try:return execute(sql,params,many,context)
        finally:queries.append(((time.perf_counter()-at)*1000,sql,params))
    class Captured(Exception): pass
    captured=[]
    def capture(execute,sql,params,many,context):
        captured.extend([sql,params]);raise Captured()
    try:
        with connection.execute_wrapper(capture):video_membership_plan(evidence,matches=matches)
    except Captured:pass
    sql,params=captured
    baseline=None
    for mode in ['default','window_prototype']:
        with connection.cursor() as c:
            if mode=='window_prototype':
                from matching.ppl import video_relations_sql
                base,params,_=video_relations_sql(evidence,matches)
                sql=f"""WITH eligible AS MATERIALIZED ({base}),
                ranked AS (SELECT *, max(published) OVER (PARTITION BY video_key) AS best_published,
                    bool_or(topic_match) OVER (PARTITION BY video_key) AS matched FROM eligible)
                SELECT published,count(DISTINCT video_key),array_agg(relation_pk)
                FROM ranked WHERE matched AND published IS NOT DISTINCT FROM best_published
                GROUP BY published ORDER BY published DESC NULLS LAST"""
            at=time.perf_counter();c.execute(sql,params);rows=c.fetchall();elapsed=(time.perf_counter()-at)*1000
            normalized=sorted([(str(day),count,sorted(ids)) for day,count,ids in rows])
            if baseline is None:baseline=normalized
            print(json.dumps(dict(mode=mode,ms=round(elapsed,2),same_membership=baseline==normalized,buckets=len(rows),videos=sum(row[1] for row in rows))),flush=True)

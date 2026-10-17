"""새 수집 run으로 미완료 판정만 원자적으로 인계한다. 호출/영수증은 재생성하지 않는다."""

import json


def inherit_analysis(store, run, algorithm_version, progress=lambda: None):
    db = store.connection
    count = 0
    for (payload,) in db.execute("SELECT payload FROM runs WHERE id<>?", (run["id"],)).fetchall():
        source = json.loads(payload)
        if source.get("algorithm_version") != algorithm_version or source.get(
            "policy_version"
        ) != run.get("policy_version"):
            continue
        cursor = 0
        while rows := db.execute(
            "SELECT rowid,key,payload FROM jobs WHERE run_id=? AND rowid>? ORDER BY rowid LIMIT 250",
            (source["id"], cursor),
        ).fetchall():
            progress()
            with db:
                for sequence, key, payload in rows:
                    page = json.loads(payload)
                    direct_scan = key.startswith("scan:paid-v1:")
                    if (
                        page.get("done")
                        or page.get("transferred_to")
                        or key.startswith("scan:")
                        and not direct_scan
                        or not (
                            "records" in page
                            or page.get("outbox")
                            or page.get("pending_record")
                            or key.startswith("refresh:")
                            and page.get("ids")
                            or direct_scan
                        )
                    ):
                        continue
                    # 충돌한 새 원문/영수증을 덮어쓰지 않는다. 같은 영상은 원장 지문으로 재사용한다.
                    target = key
                    if store.job(run["id"], key) is not None:
                        if direct_scan:
                            target = key + ":inherited:" + source["id"]
                        else:
                            prefix = "refresh:" if key.startswith("refresh:") else "analysis:"
                            target = prefix + "inherited:" + source["id"] + ":" + key
                    current = {**page, "key": target}
                    db.execute(
                        "INSERT INTO jobs VALUES (?,?,?)",
                        (run["id"], target, json.dumps(current, ensure_ascii=False)),
                    )
                    store._index_job(run["id"], current)
                    # 진행 중인 Batch의 결과도 인계한 페이지로 돌아온다.
                    if db.execute(
                        "SELECT 1 FROM sqlite_master WHERE name='llm_batch_items'"
                    ).fetchone():
                        for call_id, item_payload in db.execute(
                            "SELECT id,payload FROM llm_batch_items "
                            "WHERE json_extract(payload,'$.run_id')=? AND json_extract(payload,'$.page')=?",
                            (source["id"], key),
                        ).fetchall():
                            item = json.loads(item_payload)
                            item.update(run_id=run["id"], page=target)
                            db.execute(
                                "UPDATE llm_batch_items SET payload=? WHERE id=?",
                                (json.dumps(item), call_id),
                            )
                    page.update(done=True, transferred_to={"run_id": run["id"], "key": target})
                    db.execute(
                        "UPDATE jobs SET payload=? WHERE run_id=? AND key=?",
                        (json.dumps(page, ensure_ascii=False), source["id"], key),
                    )
                    store._index_job(source["id"], page)
                    if (
                        direct_scan
                        and db.execute(
                            "SELECT 1 FROM sqlite_master WHERE name='automatic_cache'"
                        ).fetchone()
                    ):
                        # 새 run에서 같은 검색을 cache로 다시 복제하지 않는다.
                        db.execute(
                            "UPDATE automatic_cache SET payload=json_set(payload,'$.done',json('true')) "
                            "WHERE key=?",
                            ("discovery:" + key,),
                        )
                    count += 1
            cursor = rows[-1][0]
    return count

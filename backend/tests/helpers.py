from harness import db


def make_job(conn, job_id="j1", brand_id="b1", status="running"):
    if not conn.execute("SELECT 1 FROM brand WHERE id=?", (brand_id,)).fetchone():
        conn.execute("INSERT INTO brand(id, company_name, brand_name) VALUES (?,?,?)", (brand_id, "Co", "Brand"))
    conn.execute("INSERT INTO campaign(id, brand_id, brief) VALUES (?,?,?)", (f"c_{job_id}", brand_id, "{}"))
    conn.execute(
        "INSERT INTO job(id, campaign_id, idempotency_key, status, created_at) VALUES (?,?,?,?,?)",
        (job_id, f"c_{job_id}", f"k_{job_id}", status, db.now()),
    )
    return job_id

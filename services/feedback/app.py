"""Patient feedback: patients rate their visit, administrators see the summary. Free text is stored escaped and length limited."""
import html, re
from fastapi import Depends
from pydantic import BaseModel, Field
from common import telemetry
from common.auth import Principal, require_role
from common.service import Service
from common.store import new_id, now

CATS = "(service|doctor|reception|facilities|billing|other)"


class FeedbackIn(BaseModel):
    rating: int = Field(ge=1, le=5)
    category: str = Field(default="service", pattern=f"^{CATS}$")
    comment: str = Field(default="", max_length=500)


def clean(s: str) -> str:
    s = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", s)
    return html.escape(re.sub(r"<[^>]*>", "", s).strip())


def create_app():
    svc = Service("feedback"); app, store = svc.app, svc.store

    @app.post("/v1/feedback", status_code=201)
    def add(b: FeedbackIn, p: Principal = Depends(require_role("patient"))):
        fid = new_id("FB"); doc = {"id": fid, "patient_id": p.patient_id, "rating": b.rating, "category": b.category, "comment": clean(b.comment), "created": now()}
        with store.begin() as t:
            t.insert("feedback", fid, doc); t.audit(p.sub, p.role, "feedback.create", f"feedback/{fid}", "quality")
        telemetry.counter("sh.feedback.received", rating=str(b.rating))
        return doc

    @app.get("/v1/feedback")
    def mine_or_all(p: Principal = Depends(require_role("patient", "administrator"))):
        rows = store.find("feedback")
        if p.role == "patient":
            rows = [r for r in rows if r["patient_id"] == p.patient_id]
        return sorted(rows, key=lambda r: r["created"], reverse=True)

    @app.get("/v1/summary")
    def summary(p: Principal = Depends(require_role("administrator"))):
        rows = store.find("feedback"); n = len(rows)
        by = {}
        for r in rows: by.setdefault(r["category"], []).append(r["rating"])
        return {"count": n, "average": round(sum(r["rating"] for r in rows) / n, 2) if n else 0,
                "by_category": {k: {"count": len(v), "average": round(sum(v) / len(v), 2)} for k, v in by.items()}}

    return svc.register()

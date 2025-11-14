from fastapi import FastAPI, HTTPException
from pydantic import BaseModel
from typing import Optional
import os

from dotenv import load_dotenv
load_dotenv()

from app.orchestrator import propose_fix

app = FastAPI()


class RepairRequest(BaseModel):
    query: str
    namespace: Optional[str] = None


@app.post("/repair")
def repair(req: RepairRequest):
    try:
        res = propose_fix(req.query, namespace=req.namespace)
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))
    return res
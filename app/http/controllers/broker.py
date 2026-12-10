"""Choosing the country, which is the same as choosing the broker."""

from __future__ import annotations


from fastapi import HTTPException, Request

from app import brokers
from app.models import accounts
from app.http.kernel import _broker_info, _json, _switch_country, _token_info, api



@api.get("/broker")
async def broker_get():
    info = _broker_info()
    return {**info, "countries": brokers.choices(), "token": _token_info(),
            "robinhood_connected": accounts.robinhood_file().exists() or accounts.robinhood_login_file().exists(),
            "groww_connected": accounts.groww_file().exists()}


@api.post("/broker/country")
async def broker_country(request: Request):
    body = await _json(request)
    wanted = str(body.get("country") or "").strip()
    known = {code.lower() for code in brokers.COUNTRIES}
    known |= {c["label"].lower() for c in brokers.choices()} | {c["broker"].lower() for c in brokers.choices()}
    if wanted.lower() not in known:
        raise HTTPException(status_code=400, detail="Choose United States or India")
    info = await _switch_country(wanted)
    return {**info, "token": _token_info()}

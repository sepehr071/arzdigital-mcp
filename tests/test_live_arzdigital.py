import pytest

pytestmark = [pytest.mark.live, pytest.mark.anyio]


async def test_public_chart(client):
    async def get(tool, **args):
        r = await client.call_tool("azd_" + tool, args)
        assert not r.is_error, r.content
        return r.structured_content

    coin = (await get("market", query="BTC"))["assets"][0]
    assert coin["symbol"] == "BTC" and coin["toman"] > coin["usd"] > 0
    records = await get("lookup", query="BTC", limit=3)
    assert records["total"] >= 1 and all(r["symbol"] == "BTC" for r in records["assets"])
    btc = (await get("lookup", by="slug", query="bitcoin"))["assets"][0]
    assert btc["asset_id"] == coin["asset_id"] and btc["updated_at"]
    assert (await get("market", page=2, limit=1))["assets"][0]["rank"] == 51
    movers = await get("movers", direction="losers")
    assert all(x["change_24h_pct"] < 0 and x["change_currency"] == "usd" for x in movers["assets"])
    history = await get("history", asset_id=coin["asset_id"], period="7d", samples=4)
    assert history["observations"] >= 4 and len(history["points"]) == 4
    cap = await get("market_cap", samples=2)
    assert cap["current_usd"] > 0 and cap["high_usd"] >= cap["low_usd"] > 0

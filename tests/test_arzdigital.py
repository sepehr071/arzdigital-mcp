import pytest
from conftest import fixture

from arzdigital_mcp.arzdigital import chart
from arzdigital_mcp.http import ApiError


@pytest.mark.anyio
async def test_market(client, api):
    api["/web/api/v1/pub/coins"] = fixture("ranking")
    response = (await client.call_tool("azd_market", {"query": "btc"})).structured_content
    coin = response["assets"][0]
    assert coin["asset_id"] == 1 and coin["rank"] == 1
    assert coin["toman"] == 13457768646.945131 and coin["change_24h_pct"] < 0
    assert coin["updated_at"] and response["catalog_total"] == 7800
    assert dict(api.calls[0].url.params) == {"offset": "0", "limit": "50"}
    assert (await client.call_tool("azd_market", {"query": "اتریوم"})).structured_content["assets"][0][
        "asset_id"
    ] == 1013
    losers = (await client.call_tool("azd_movers", {"direction": "losers", "currency": "toman"})).structured_content
    assert [x["symbol"] for x in losers["assets"]] == ["ETH", "BTC", "USDT"]
    assert losers["assets"][0]["change_24h_pct"] == -4.682724769916879
    assert all(x["change_currency"] == "toman" for x in losers["assets"])
    assert len(api.calls) == 1


@pytest.mark.anyio
async def test_lookup(client, api):
    api["/web/api/v1/pub/coins"] = fixture("duplicate")
    result = (await client.call_tool("azd_lookup", {"query": "BTC", "limit": 2})).structured_content
    assert result["total"] == 9
    assert [row["slug"] for row in result["assets"]] == ["bitcoin", "bitcoin-second-chance"]
    assert dict(api.calls[0].url.params) == {"symbol": "BTC", "offset": "0", "limit": "2"}
    assert (await client.call_tool("azd_lookup", {"query": "  "})).is_error
    assert (await client.call_tool("azd_lookup", {"query": "ETH"})).is_error
    api["/web/api/v1/pub/coins"] = {"status": "success", "meta": {"count": 0}, "data": []}
    missing = (await client.call_tool("azd_lookup", {"query": "missing", "by": "slug"})).structured_content
    assert missing == {"total": 0, "assets": []}
    assert api.calls[-1].url.params["slug"] == "missing"


@pytest.mark.anyio
@pytest.mark.parametrize("query", ["بیت\u200cکوین", "بیتکوین", "بيت   كوين"])
async def test_persian_bitcoin_variants(client, api, query):
    api["/web/api/v1/pub/coins"] = fixture("ranking")
    result = await client.call_tool("azd_market", {"query": query})
    assert [coin["asset_id"] for coin in result.structured_content["assets"]] == [1]


@pytest.mark.anyio
async def test_history(client, api):
    api["/muninn/v1/chart"] = fixture("coin")
    api["/web/api/v1/pub/coins/chart/total-marketcap"] = fixture("cap")
    data = (await client.call_tool("azd_history", {"asset_id": 1, "samples": 2})).structured_content
    assert data["observations"] == 3 and len(data["points"]) == 2
    assert data["points"][-1]["usd"] == fixture("coin")["data"][-1][1]
    assert data["high_usd"] == fixture("coin")["data"][1][1]
    assert dict(api.calls[0].url.params) == {"id": "1", "range": "1d"}
    assert (await client.call_tool("azd_market_cap", {})).structured_content["current_usd"] == fixture("cap")["meta"][
        "total_market_cap"
    ]
    assert (await client.call_tool("azd_history", {"asset_id": -1})).is_error


def test_invalid_chart():
    for raw in [[], [[1, -1]], [[2, 1], [1, 1]], [[2, float("nan")]], [[10**18, 1]], [[2, True]]]:
        with pytest.raises(ApiError):
            chart({"status": "success", "data": raw}, 3)


@pytest.mark.anyio
@pytest.mark.parametrize("total", [None, "invalid", -1, True])
async def test_reject_invalid_total(api, client, total):
    data = fixture("cap")
    data["meta"]["total_market_cap"] = total
    api["/web/api/v1/pub/coins/chart/total-marketcap"] = data
    result = await client.call_tool("azd_market_cap", {})
    assert result.is_error and "market cap" in result.content[0].text

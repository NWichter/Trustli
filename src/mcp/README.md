# TrustRoom MCP server

The TrustRoom tools as a Model Context Protocol server, so any bank can attach them to its own agent.
Streamable HTTP on port 8001, endpoint `/mcp`.

The server contains no logic of its own. It imports the backend modules (`tools`, `ledger`, `categorize`,
`docpipeline`), so the MCP tools and the TrustRoom agent compute exactly the same numbers. Customer data is
read only through the banking API (`BANKING_API_BASE_URL`, default `http://banking-api:8000/api`). The egress
allow-list of the process contains the banking API host and nothing else. All tools are read-only.

## Tools

| Tool | Purpose |
| --- | --- |
| `get_accounts` | Accounts with current balances (CHF) |
| `get_bookings` | Bookings with filters (`date_from`, `date_to`, `q` with `a\|b` alternatives, `account`, amounts, `direction`) |
| `get_upcoming_payments` | Standing orders, bills, card statements, loan interest due soon, with total |
| `compute_spending` | Deterministic sum / count / avg / min / max, grouped by none, month (gap-free series), counterparty or transaction type. Every figure carries the booking ids it was computed from |
| `categorize_bookings` | Deterministic spending categories per booking with the matching rule; unplaced bookings are reported, not guessed |
| `classify_document` | Document type and extracted fields with evidence snippets from document text (no token needed) |

Each customer tool takes the customer's bearer token as `token`, or reads it from an `Authorization: Bearer ...`
header of the MCP connection. Get a token with `POST {banking api}/auth/login`, using a demo login from the ti&m starter docs.

## Start

Local (from `src/mcp`, needs `pip install -r requirements.txt`):

```bash
BANKING_API_BASE_URL=https://trustli-api.apertool.ch/api python server.py
```

Docker (build context is `src`, because the image contains `backend/app`):

```bash
docker build -f src/mcp/Dockerfile -t trustroom-mcp src
docker run --rm -p 8001:8001 -e BANKING_API_BASE_URL=http://host.docker.internal:8000/api trustroom-mcp
```

In the compose stack the service is called `mcp` and is reachable only inside the network as
`http://mcp:8001/mcp`; it has no public port.

## Example client

```python
import asyncio
import httpx
from fastmcp import Client

API = "https://trustli-api.apertool.ch/api"

async def main():
    token = httpx.post(f"{API}/auth/login", json={"username": "<username>", "password": "<password>"}).json()["token"]
    async with Client("http://localhost:8001/mcp", auth=token) as client:  # token as Authorization header
        print([t.name for t in await client.list_tools()])
        print((await client.call_tool("get_accounts", {})).data)
        spend = await client.call_tool(
            "compute_spending",
            {"date_from": "2026-08-01", "date_to": "2026-10-31", "group_by": "month"},
        )
        print(spend.data["total"], spend.data["groups"])

asyncio.run(main())
```

## Test

```bash
cd src/mcp
python -m pytest test_server.py
```

The tests list the tools and run them against a mocked banking API. They import the backend modules from
`../backend`.

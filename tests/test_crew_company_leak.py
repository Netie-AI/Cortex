"""One company cannot read another company's records. Already gated on main."""

from __future__ import annotations

from CortexOS.crew import companies, company_app, outputs
from tests.test_crew_company_app import client, several  # noqa: F401


def test_run_tool_refuses_a_stale_company_id(client, several) -> None:  # noqa: F811
    first = client.get("/crew/company/accounts").headers["x-netie-company"]
    client.post("/crew/company/accounts", json={"name": "Secret Co"})
    client.put("/crew/company/space", json={"space_id": "space-new"})
    assert company_app.run_tool("company_find", {"q": "Secret"}, "helper", first).startswith("DENIED")
    names = [r["name"] for r in client.get("/crew/company/accounts").json()["items"]]
    assert "Secret Co" not in names


def test_outputs_root_follows_the_company(client, several) -> None:  # noqa: F811
    old = outputs.current().root
    client.put("/crew/company/space", json={"space_id": "space-new"})
    assert outputs.current().root != old
    assert outputs.current().root.parent.name == companies.current()

"""Domain unit checks select a connection; they never connect to a database."""

from unittest.mock import Mock

import pytest

from app.api.customers import STOREFRONTS
from app.db import customer_accounts


@pytest.mark.parametrize(
    "storefront,domain,schema,factory_name",
    [
        ("pc", "hardware", "dev_database", "get_pooled_connection"),
        ("interior", "interior", "buildwise_interior", "get_connection"),
    ],
)
def test_each_domain_selects_its_connection_target(
    monkeypatch, storefront, domain, schema, factory_name
):
    factories = {name: Mock() for name in ("get_connection", "get_pooled_connection")}
    for name, factory in factories.items():
        monkeypatch.setattr(customer_accounts, name, factory)
    scope = STOREFRONTS[storefront]
    assert scope.domain == domain
    selected_schema, connection = customer_accounts._database(scope)
    assert selected_schema == schema
    assert connection is factories[factory_name].return_value
    factories[factory_name].assert_called_once_with()
    other = "get_connection" if factory_name == "get_pooled_connection" else "get_pooled_connection"
    factories[other].assert_not_called()

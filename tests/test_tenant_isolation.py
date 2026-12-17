import pytest
from sqlalchemy import select

from app.db import repo
from app.db import session as dbsession
from app.db.models import Conversation, Customer


def test_cross_tenant_conversation_read_is_refused(app_env):
    with dbsession.session_scope() as db:
        customer = Customer(org_id=app_env["org_id"], wa_id="27820000001")
        db.add(customer)
        db.flush()
        convo = Conversation(org_id=app_env["org_id"], customer_id=customer.id)
        db.add(convo)
        db.flush()
        convo_id = convo.id

    with dbsession.session_scope() as db:
        with pytest.raises(repo.TenantViolation):
            repo.get_conversation(db, app_env["other_org_id"], convo_id)
        assert repo.list_conversations(db, app_env["other_org_id"]) == []
        assert [c.id for c in repo.list_conversations(db, app_env["org_id"])] == [convo_id]


def test_customer_records_are_scoped_per_org(app_env):
    with dbsession.session_scope() as db:
        repo.ensure_customer(db, app_env["org_id"], "27820000002", "Thabo")
        repo.ensure_customer(db, app_env["other_org_id"], "27820000002", "Thabo")
    with dbsession.session_scope() as db:
        rows = db.scalars(select(Customer)).all()
        assert len(rows) == 2
        assert {r.org_id for r in rows} == {app_env["org_id"], app_env["other_org_id"]}

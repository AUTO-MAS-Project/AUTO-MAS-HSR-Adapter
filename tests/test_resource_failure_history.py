"""Device failures use the history session bound to the current account lease."""
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from hsr_adapter import expander as module


@pytest.mark.asyncio
async def test_account_resource_failure_uses_history_session(monkeypatch):
    expander = object.__new__(module.HSRExpander)
    user = SimpleNamespace(info=SimpleNamespace(user_id=str(uuid4()), name="account"))
    config = SimpleNamespace(game=SimpleNamespace(game_id="independent"), _ui_visibility=lambda *_args: module.UiVisibility.SHOW)
    expander.accounts = [(user, config)]
    expander.managed_assignments = {}
    expander._update_aborted = lambda: False
    expander.task_info = SimpleNamespace(uid=uuid4())
    expander.script_info = SimpleNamespace(current=SimpleNamespace(log=""), info=SimpleNamespace(name="script"))
    expander.history = SimpleNamespace(save_user_history=AsyncMock())
    expander.record_user_state = AsyncMock()
    monkeypatch.setattr(module, "acquire_configured_device", AsyncMock(side_effect=RuntimeError("resource unavailable")))
    await expander.dispatch_users([user])
    save = expander.history.save_user_history
    save.assert_awaited_once()
    args, kwargs = save.call_args
    assert args[0][0].status == "error"
    assert "resource unavailable" in args[0][0].message
    assert kwargs["user"] is user
    assert kwargs["collect_attachments"] is False

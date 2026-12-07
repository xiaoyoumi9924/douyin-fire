"""稳定会话 ID（conversation_id）绑定、消歧与防串聊核对测试。"""
from __future__ import annotations

import json

import pytest

from app import contacts
from app.config import ConfigError, parse_task
from app.douyin import DouyinChat, RecipientChangedError, RecipientIdentityError
from app.models import Settings
from test_contacts_api import http_request, page, server


async def test_collect_contacts_exports_unique_identities_and_skips_ambiguous(page) -> None:
    await page.set_content(
        """
        <div data-e2e="conversation-item" data-conversation-id="conv-101">
          <span data-e2e="conversation-title">唯一好友</span>
        </div>
        <div data-e2e="conversation-item" data-conversation-id="conv-201">
          <span data-e2e="conversation-title">同名好友</span>
        </div>
        <div data-e2e="conversation-item" data-conversation-id="conv-202">
          <span data-e2e="conversation-title">同名好友</span>
        </div>
        """
    )
    result = await contacts.collect_contacts(page)
    assert result["contacts"] == [
        {"name": "唯一好友", "selectable": True, "reason": ""},
        {"name": "同名好友", "selectable": False, "reason": "同名会话，请手动核对"},
    ]
    assert result["identities"] == {"唯一好友": "conv-101"}


def test_merge_contacts_persists_identities_and_parse_task_reads_them(tmp_path) -> None:
    config = {"friends": ["原有好友"], "messages": [{"type": "text", "value": "早安"}]}
    cache = {
        "scanId": "scan-id",
        "contacts": [{"name": "小林", "selectable": True}, {"name": "小周", "selectable": True}],
        "identities": {"小林": "conv-xiaolin"},
    }
    updated, added = contacts.merge_contacts(config, cache, ["小林", "小周"], "scan-id")
    assert added == 2
    assert updated["friend_identities"] == {"小林": "conv-xiaolin"}

    settings = Settings(tmp_path / "config.json", None, None, True, None, tmp_path / "artifacts", False)
    task = parse_task(updated, settings)
    assert task.targets[0].conversation_id is None
    assert task.targets[1].name == "小林"
    assert task.targets[1].conversation_id == "conv-xiaolin"
    assert task.targets[2].name == "小周"
    assert task.targets[2].conversation_id is None


def test_parse_task_rejects_invalid_friend_identities(tmp_path) -> None:
    settings = Settings(tmp_path / "config.json", None, None, True, None, tmp_path / "artifacts", False)
    bad = {"friends": ["小林"], "messages": [{"type": "text", "value": "hi"}], "friend_identities": {"小林": ""}}
    with pytest.raises(ConfigError, match="会话标识"):
        parse_task(bad, settings)


async def test_search_result_disambiguates_same_name_with_conversation_id(page) -> None:
    await page.set_content(
        """
        <div class="SearchPanelitembox" data-conversation-id="conv-aaa">
          <span class="SearchPanelitemname">秘密好友</span>
          <button class="SearchPanelitemchat_btn" data-btn="aaa">发消息</button>
        </div>
        <div class="SearchPanelitembox" data-conversation-id="conv-bbb">
          <span class="SearchPanelitemname">秘密好友</span>
          <button class="SearchPanelitemchat_btn" data-btn="bbb">发消息</button>
        </div>
        """
    )
    chat = DouyinChat(page)
    # 未绑定时同名必须拒绝
    with pytest.raises(RecipientIdentityError):
        await chat._search_result("秘密好友")

    # 绑定了 conv-bbb 时应精准命中第二个按钮
    button = await chat._search_result("秘密好友", conversation_id="conv-bbb")
    assert button is not None
    assert await button.get_attribute("data-btn") == "bbb"


async def test_search_result_rejects_mismatched_conversation_id_without_leaking(page) -> None:
    await page.set_content(
        """
        <div class="SearchPanelitembox" data-conversation-id="conv-other">
          <span class="SearchPanelitemname">真名张三</span>
          <button class="SearchPanelitemchat_btn">发消息</button>
        </div>
        """
    )
    with pytest.raises(RecipientIdentityError) as exc_info:
        await DouyinChat(page)._search_result("真名张三", conversation_id="conv-expected")
    msg = str(exc_info.value)
    assert "真名张三" not in msg
    assert "conv-expected" not in msg
    assert "conv-other" not in msg


async def test_search_result_falls_back_to_name_when_dom_lacks_conversation_id(page) -> None:
    await page.set_content(
        """
        <div class="SearchPanelitembox">
          <span class="SearchPanelitemname">老朋友</span>
          <button class="SearchPanelitemchat_btn" data-btn="legacy">发消息</button>
        </div>
        """
    )
    button = await DouyinChat(page)._search_result("老朋友", conversation_id="conv-bound")
    assert button is not None
    assert await button.get_attribute("data-btn") == "legacy"


async def test_assert_recipient_detects_conversation_id_change_in_header(page) -> None:
    await page.set_content(
        """
        <div class="RightPanelHeader" data-conversation-id="conv-1">
          <div class="RightPanelHeadertitle">同名好友</div>
        </div>
        <div contenteditable="true" class="messageEditorinputArea"></div>
        """
    )
    chat = DouyinChat(page, confirm_timeout_ms=100)
    await chat._confirm_opened("同名好友", timeout_ms=0, conversation_id="conv-1")
    chat._recipient_name = "同名好友"
    chat._recipient_id = "conv-1"
    await chat.assert_recipient()

    # 模拟后台切换成另一个同名人的会话（标题相同但 data-conversation-id 变了）
    await page.evaluate("document.querySelector('.RightPanelHeader').setAttribute('data-conversation-id', 'conv-2')")
    with pytest.raises(RecipientChangedError):
        await chat.assert_recipient()


def test_friends_api_renames_and_prunes_identities_and_exposes_friend_bound(server, http_request) -> None:
    cfg = {
        "friends": ["原有好友", "未绑定好友"],
        "messages": [{"type": "text", "value": "默认消息"}],
        "friend_identities": {"原有好友": "conv-orig"},
    }
    server.write_json(server.CONFIG, cfg)

    status, state = http_request("/api/state?accountId=main")
    assert status == 200
    assert state["friendBound"] == {"原有好友": True, "未绑定好友": False}

    # 改名迁移 identity
    status, renamed_state = http_request(
        "/api/friends",
        {"accountId": "main", "friends": ["新备注", "未绑定好友"], "renamedFrom": "原有好友", "renamedTo": "新备注"},
    )
    assert status == 200
    assert renamed_state["friendBound"] == {"新备注": True, "未绑定好友": False}
    assert json.loads(server.CONFIG.read_text(encoding="utf-8"))["friend_identities"] == {"新备注": "conv-orig"}

    # 删除好友清理 identity
    status, pruned_state = http_request("/api/friends", {"accountId": "main", "friends": ["未绑定好友"]})
    assert status == 200
    assert pruned_state["friendBound"] == {"未绑定好友": False}
    assert json.loads(server.CONFIG.read_text(encoding="utf-8"))["friend_identities"] == {}

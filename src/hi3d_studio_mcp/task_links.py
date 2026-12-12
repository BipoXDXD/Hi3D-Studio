"""A working download link for a finished 3D task.

The OAuth server keeps the link it signed when the task finished and does not renew
it. About a day later the CDN answers HTTP 403 for that link, and the server's own
model_task_id lookup fails with it ("asset download failed"), for texture, split and
multicolor quotes alike. Checked on 2026-12-12 against fourteen tasks: every 3D link
older than a day was refused, while the website's record of the same task, signed on
each read, was accepted by the CDN and by the server as model_url.

Nothing here spends points: it reads one record of the signed-in website account,
and only after checking that it is the same account as the OAuth one.
"""
from __future__ import annotations

from typing import Any

from hi3d_studio_mcp.oauth_bridge import OAuthToolError
from hi3d_studio_mcp.protocol import ToolError
from hi3d_studio_mcp.security import validate_https_url
from hi3d_studio_mcp.web_records import _owner, read_completed_record

WEBSITE_LINK = "website_link"
NOTE = ("The server could not fetch this task's model, because the download link it stores expires "
        "about a day after the task finishes. The website's fresh link for the same task was used.")
REMEDY = ("Sign in to the website with the same account (auth_login_web) and try again, "
          "or download the task's GLB and pass it as mesh.")


class TaskLinks:
    def __init__(self, oauth: Any, web: Any) -> None:
        self.oauth, self.web = oauth, web

    def fresh_model_url(self, task_id: str, *, expected_user_id: str | None = None) -> str:
        """The website's current GLB link for a finished 3D task of this account."""
        account = self.oauth.call_tool("get_account_context", {}).get("user_id")
        profile = self.web.ensure_web_profile()
        owner = _owner(account)
        if not owner or owner != _owner(profile.get("userId")) or (
                expected_user_id is not None and owner != _owner(expected_user_id)):
            raise ToolError("The website session is not signed in to the same account as OAuth")
        record = read_completed_record(task_id, profile_name=profile["name"], expected_user_id=account)
        return validate_https_url(record["url"])

    def quote(self, tool: str, payload: dict[str, Any], *, timeout_s: int = 180) -> dict[str, Any]:
        """Ask for a free quote; if the server cannot fetch model_task_id, ask again with a fresh link."""
        try:
            return self.oauth.call_tool(tool, payload, timeout_s=timeout_s)
        except OAuthToolError as refusal:
            task_id = payload.get("model_task_id")
            if not task_id or (refusal.details or {}).get("code") != "INPUT_REJECTED":
                raise
            try:
                url = self.fresh_model_url(task_id)
            except ToolError as exc:
                raise ToolError(f"{refusal}\n{NOTE.split(' The website')[0]} "
                                f"A fresh link could not be read from the website: {exc}. {REMEDY}") from None
            again = {key: value for key, value in payload.items() if key != "model_task_id"}
            quote = self.oauth.call_tool(tool, {"model_url": url, **again}, timeout_s=timeout_s)
            return {**quote, "model_source": WEBSITE_LINK, "model_task_id": task_id, "model_source_note": NOTE}


def quote_model(links: TaskLinks | None, oauth: Any, tool: str, payload: dict[str, Any]) -> dict[str, Any]:
    return links.quote(tool, payload) if links is not None else oauth.call_tool(tool, payload, timeout_s=180)

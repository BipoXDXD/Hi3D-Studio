"""A finished task whose stored download link has expired still works.

The OAuth server keeps the link it signed when the task finished. About a day later
the CDN refuses that link, and the server's own model_task_id lookup fails with it
(seen on 2026-12-12). The website signs a new link on every read of the same record.
"""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from hi3d_studio_mcp.oauth_bridge import OAuthToolError
from hi3d_studio_mcp.oauth_processing import OAuthProcessing
from hi3d_studio_mcp.paths import WorkspaceContext
from hi3d_studio_mcp.protocol import ToolError
from hi3d_studio_mcp.registry import build_default_registry
from hi3d_studio_mcp.retexture_oauth import OAuthRetexture
from hi3d_studio_mcp.security import HttpsDownloadError
from hi3d_studio_mcp.task_links import TaskLinks

TASK = "a" * 32
FRESH = "https://cdn.example.com/target/model/original/GLB0.glb?auth_key=fresh&t=2"
STALE = "https://cdn.example.com/target/model/original/GLB0.glb?auth_key=stale&t=1"
STALE_COVER = "https://cdn.example.com/target/cover/webp/0.webp?auth_key=stale&t=1"
STALE_PREVIEW = "https://cdn.example.com/target/preview/model/original/GLB0.glb?auth_key=stale&t=1"
IMAGES = [{"task_id": "existing-image", "image_index": 0}]


def refused(tool, code="INPUT_REJECTED"):
    details = {"code": code, "message": "asset download failed", "retryable": False, "request_id": "req_fixture"}
    return OAuthToolError(tool, details, json.dumps(details))


class Fixture(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.ctx = WorkspaceContext(self.tmp.name)
        self.oauth, self.web, self.blender = Mock(), Mock(), Mock()
        self.account = "c_one"
        self.web.ensure_web_profile.side_effect = lambda: {"name": "main", "userId": "one", "mode": "web"}
        self.refusal_code = "INPUT_REJECTED"
        dns = patch("hi3d_studio_mcp.security.socket.getaddrinfo",
                    return_value=[(2, 1, 6, "", ("93.184.216.34", 443))])
        dns.start()
        self.addCleanup(dns.stop)
        self.record = Mock(return_value={"task_id": TASK, "url": FRESH})
        reader = patch("hi3d_studio_mcp.task_links.read_completed_record", self.record)
        reader.start()
        self.addCleanup(reader.stop)
        self.oauth.call_tool.side_effect = self.rpc
        self.oauth.upload_local_image.return_value = "image-uploaded"
        self.links = TaskLinks(self.oauth, self.web)

    def rpc(self, name, args, **kwargs):
        if name == "get_account_context":
            return {"user_id": self.account}
        if name.startswith("quote_"):
            if "model_task_id" in args and self.refusal_code:
                raise refused(name, self.refusal_code)
            return {"quote_id": "quote-1", "estimated_points": 20}
        raise AssertionError(name)

    def quotes(self):
        return [call.args[1] for call in self.oauth.call_tool.call_args_list if call.args[0].startswith("quote_")]


class ExpiredLinkQuoteTests(Fixture):
    def services(self):
        return (
            ("split", OAuthProcessing("split", self.oauth, self.blender, self.ctx, links=self.links), {}),
            ("multicolor", OAuthProcessing("multicolor", self.oauth, self.blender, self.ctx, links=self.links), {}),
            ("texture", OAuthRetexture(self.oauth, self.blender, self.ctx, links=self.links), {"source_images": IMAGES}),
        )

    def test_refused_task_is_quoted_again_with_the_website_link(self):
        for label, service, extra in self.services():
            with self.subTest(service=label):
                self.oauth.call_tool.reset_mock()
                self.record.reset_mock()
                quote = service({"model_task_id": TASK, **extra})
                first, second = self.quotes()
                self.assertEqual(first["model_task_id"], TASK)
                self.assertNotIn("model_task_id", second)
                self.assertEqual(second["model_url"], FRESH)
                self.assertEqual({k: v for k, v in first.items() if k != "model_task_id"},
                                 {k: v for k, v in second.items() if k != "model_url"})
                self.record.assert_called_once_with(TASK, profile_name="main", expected_user_id="c_one")
                self.assertEqual(quote["quote_id"], "quote-1")
                self.assertFalse(quote["submitted"])
                self.assertEqual(quote["model_source"], "website_link")
                self.assertEqual(quote["model_task_id"], TASK)
                self.assertNotIn("auth_key", json.dumps(quote))

    def test_accepted_task_never_touches_the_website(self):
        self.refusal_code = None
        for label, service, extra in self.services():
            with self.subTest(service=label):
                self.oauth.call_tool.reset_mock()
                quote = service({"model_task_id": TASK, **extra})
                self.assertEqual(len(self.quotes()), 1)
                self.assertNotIn("model_source", quote)
        self.record.assert_not_called()
        self.web.ensure_web_profile.assert_not_called()

    def test_other_refusals_are_not_retried(self):
        self.refusal_code = "INSUFFICIENT_POINTS"
        for label, service, extra in self.services():
            with self.subTest(service=label):
                self.oauth.call_tool.reset_mock()
                with self.assertRaises(OAuthToolError):
                    service({"model_task_id": TASK, **extra})
                self.assertEqual(len(self.quotes()), 1)
        self.record.assert_not_called()

    def test_a_refused_address_or_upload_is_not_retried(self):
        def rpc(name, args, **kwargs):
            if name.startswith("quote_"):
                raise refused(name)
            return self.rpc(name, args, **kwargs)
        self.oauth.call_tool.side_effect = rpc
        service = OAuthProcessing("split", self.oauth, self.blender, self.ctx, links=self.links)
        for source in ({"model_url": "https://cdn.example.com/own.glb"}, {"model_file_token": "token"}):
            with self.subTest(source=list(source)[0]):
                self.oauth.call_tool.reset_mock()
                with self.assertRaises(OAuthToolError):
                    service(dict(source))
                self.assertEqual(len(self.quotes()), 1)
        self.record.assert_not_called()

    def test_without_a_website_session_the_error_says_what_to_do(self):
        self.web.ensure_web_profile.side_effect = ToolError("No hi3d.ai web subscription profile found.")
        service = OAuthProcessing("split", self.oauth, self.blender, self.ctx, links=self.links)
        with self.assertRaises(ToolError) as raised:
            service({"model_task_id": TASK})
        text = str(raised.exception)
        self.assertIn("INPUT_REJECTED", text)
        self.assertIn("auth_login_web", text)
        self.assertIn("mesh", text)
        self.assertEqual(len(self.quotes()), 1)
        self.record.assert_not_called()

    def test_another_account_on_the_website_is_never_used(self):
        self.account = "c_two"
        service = OAuthProcessing("split", self.oauth, self.blender, self.ctx, links=self.links)
        with self.assertRaisesRegex(ToolError, "same account"):
            service({"model_task_id": TASK})
        self.record.assert_not_called()
        self.assertEqual(len(self.quotes()), 1)

    def test_website_link_must_be_public_https(self):
        for url in ("http://cdn.example.com/GLB0.glb", "https://127.0.0.1/GLB0.glb"):
            with self.subTest(url=url):
                self.oauth.call_tool.reset_mock()
                self.record.return_value = {"task_id": TASK, "url": url}
                service = OAuthProcessing("split", self.oauth, self.blender, self.ctx, links=self.links)
                with self.assertRaises(ToolError):
                    service({"model_task_id": TASK})
                self.assertEqual(len(self.quotes()), 1)

    def test_service_without_links_keeps_the_server_answer(self):
        with self.assertRaises(OAuthToolError):
            OAuthProcessing("split", self.oauth, self.blender, self.ctx)({"model_task_id": TASK})
        self.record.assert_not_called()

    def test_registered_tools_use_the_website_link(self):
        registry, _ = build_default_registry(ctx=self.ctx, oauth=self.oauth, blender=self.blender, web=self.web)
        for name, extra in (("cloud_split_model", {}), ("cloud_multicolor_model", {}),
                            ("retexture_model", {"source_images": IMAGES})):
            with self.subTest(tool=name):
                self.oauth.call_tool.reset_mock()
                quote = registry.get(name).handler({"model_task_id": TASK, **extra})
                self.assertEqual(quote["model_source"], "website_link")
                self.assertEqual(self.quotes()[-1]["model_url"], FRESH)


class ExpiredLinkDownloadTests(Fixture):
    def setUp(self):
        super().setUp()
        self.outputs = {"task_id": TASK, "task_type": "model3d", "status": "succeeded",
                        "assets": [{"name": "0.webp", "format": "WEBP", "url": STALE_COVER},
                                   {"name": "GLB0.glb", "format": "GLB", "url": STALE},
                                   {"name": "GLB0.glb", "format": "GLB", "url": STALE_PREVIEW}]}
        self.registry, _ = build_default_registry(ctx=self.ctx, oauth=self.oauth, blender=self.blender, web=self.web)
        self.status = 403
        self.downloaded = []

    def rpc(self, name, args, **kwargs):
        if name in ("get_task", "get_task_outputs"):
            return json.loads(json.dumps(self.outputs))
        return super().rpc(name, args, **kwargs)

    def download(self, url, dest, **kwargs):
        if url == STALE_COVER:
            raise HttpsDownloadError(403, url)  # the cover is optional and its failure is ignored
        self.downloaded.append(url)
        if url == STALE:
            raise HttpsDownloadError(self.status, url)
        Path(dest).write_bytes(b"glTF")
        return Path(dest)

    def fetch(self, tool="get_task_outputs"):
        with patch("hi3d_studio_mcp.tools_cloud.download_https_file", side_effect=self.download):
            return self.registry.get(tool).handler({"task_id": TASK, "download": True, "allow_cached": False})

    def test_refused_model_link_is_downloaded_through_the_website(self):
        result = self.fetch()
        self.assertEqual(self.downloaded, [STALE, FRESH])
        self.assertTrue(Path(result["model_file"]).is_file())
        self.assertEqual(result["download_source"], "website_link")
        self.record.assert_called_once_with(TASK, profile_name="main", expected_user_id="c_one")

    def test_a_working_link_never_touches_the_website(self):
        self.outputs["assets"][1]["url"] = FRESH
        result = self.fetch()
        self.assertEqual(self.downloaded, [FRESH])
        self.assertNotIn("download_source", result)
        self.record.assert_not_called()

    def test_other_download_failures_are_reported_as_they_are(self):
        self.status = 500
        with self.assertRaisesRegex(ToolError, "HTTP 500"):
            self.fetch()
        self.assertEqual(self.downloaded, [STALE])
        self.record.assert_not_called()

    def test_without_a_website_session_the_download_error_says_what_to_do(self):
        self.web.ensure_web_profile.side_effect = ToolError("No hi3d.ai web subscription profile found.")
        with self.assertRaises(ToolError) as raised:
            self.fetch()
        self.assertIn("HTTP 403", str(raised.exception))
        self.assertIn("auth_login_web", str(raised.exception))
        self.assertEqual(self.downloaded, [STALE])


class DownloadErrorTests(unittest.TestCase):
    def test_download_error_carries_the_status_and_hides_the_signature(self):
        error = HttpsDownloadError(403, STALE)
        self.assertIsInstance(error, ToolError)
        self.assertEqual(error.status, 403)
        self.assertIn("HTTP 403", str(error))
        self.assertIn("cdn.example.com", str(error))
        self.assertNotIn("auth_key", str(error))
        self.assertNotIn("stale", str(error))


if __name__ == "__main__":
    unittest.main()

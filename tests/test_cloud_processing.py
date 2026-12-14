"""Offline checks for the paid cloud split, multicolor and relief tools (OAuth route)."""
import base64
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from hi3d_studio_mcp.oauth_processing import OAuthProcessing
from hi3d_studio_mcp.paths import WorkspaceContext
from hi3d_studio_mcp.protocol import ToolError, ToolInputError
from hi3d_studio_mcp.registry import build_default_registry

CREATE = {"split": "create_split", "multicolor": "create_multicolor", "relief": "create_relief"}
QUOTE = {"split": "quote_split", "multicolor": "quote_multicolor", "relief": "quote_relief"}
SOURCE = {
    "split": {"model_task_id": "existing-model"},
    "multicolor": {"model_task_id": "existing-model"},
    "relief": {"file_tokens": ["existing-image"]},
}


class CloudProcessingTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.ctx = WorkspaceContext(self.tmp.name)
        self.oauth, self.blender, self.web = Mock(), Mock(), Mock()
        self.seq = 0
        # URL checks resolve the host name; answer with a public address so no test touches the network.
        dns = patch("hi3d_studio_mcp.security.socket.getaddrinfo",
                    return_value=[(2, 1, 6, "", ("93.184.216.34", 443))])
        dns.start()
        self.addCleanup(dns.stop)

        def rpc(name, args, **kwargs):
            if name == "upload_model":
                return {"model_file_token": "model-uploaded"}
            if name in QUOTE.values():
                self.seq += 1
                return {"quote_id": f"quote-{self.seq}", "estimated_points": 20}
            if name in CREATE.values():
                return {"task_id": "task-created"}
            raise AssertionError(name)

        self.oauth.call_tool.side_effect = rpc
        self.oauth.upload_local_image.return_value = "image-uploaded"

    def tool(self, kind):
        return OAuthProcessing(kind, self.oauth, self.blender, self.ctx)

    def called(self):
        return [call.args[0] for call in self.oauth.call_tool.call_args_list]

    def test_default_action_only_quotes(self):
        for kind in QUOTE:
            with self.subTest(kind=kind):
                self.oauth.call_tool.reset_mock()
                quote = self.tool(kind)(dict(SOURCE[kind]))
                self.assertFalse(quote["submitted"])
                self.assertEqual(quote["action"], "quote")
                self.assertEqual(self.called(), [QUOTE[kind]])

    def test_quote_sends_exactly_the_chosen_fields(self):
        cases = (
            ("split", {"model_task_id": "m"},
             {"model_task_id": "m", "license": "private", "split_type": "character"}),
            ("split", {"model_url": "https://example.com/a.glb", "template": "e"},
             {"model_url": "https://example.com/a.glb", "license": "private",
              "split_type": "character", "template": "e"}),
            ("split", {"model_file_token": "t", "split_type": "general", "level": "high",
                       "license": "cc-by-4.0"},
             {"model_file_token": "t", "license": "cc-by-4.0", "split_type": "general", "level": "high"}),
            ("multicolor", {"model_task_id": "m"}, {"model_task_id": "m", "license": "private"}),
            ("relief", {"file_tokens": ["i"], "remove_background": False},
             {"file_tokens": ["i"], "license": "private", "remove_background": False}),
            ("relief", {"source_images": [{"task_id": "t", "image_index": 2}]},
             {"source_images": [{"task_id": "t", "image_index": 2}], "license": "private",
              "remove_background": True}),
        )
        for kind, args, payload in cases:
            with self.subTest(kind=kind, args=args):
                self.oauth.call_tool.reset_mock()
                self.tool(kind)(args)
                self.assertEqual(self.oauth.call_tool.call_args.args, (QUOTE[kind], payload))

    def test_invalid_input_is_refused_before_any_upload_or_server_call(self):
        cases = (
            ("split", {"model_task_id": "m", "split_type": "general", "template": "a"}),
            ("split", {"model_task_id": "m", "level": "low"}),
            ("split", {"model_task_id": "m", "template": "z"}),
            ("split", {"model_task_id": "m", "split_type": "other"}),
            ("split", {"model_task_id": "m", "model_url": "https://example.com/a.glb"}),
            ("split", {"model_task_id": "m", "license": "public"}),
            ("split", {"model_task_id": "m", "remove_background": False}),
            ("multicolor", {"model_task_id": "m", "template": "a"}),
            ("multicolor", {"model_task_id": "m", "mesh": "also.glb"}),
            ("relief", {}),
            ("relief", {"file_tokens": ["a", "b", "c", "d", "e"]}),
            ("relief", {"file_tokens": ["a"], "source_images": [{"task_id": "t"}]}),
            ("relief", {"file_tokens": ["a"], "model_task_id": "m"}),
            ("relief", {"file_tokens": ["a"], "remove_background": "yes"}),
            ("relief", {"image": "missing.png"}),
        )
        for kind, args in cases:
            with self.subTest(kind=kind, args=args):
                with self.assertRaises(ToolInputError):
                    self.tool(kind)(args)
        self.oauth.call_tool.assert_not_called()
        self.oauth.upload_local_image.assert_not_called()
        self.blender.call.assert_not_called()

    def test_a_model_address_that_is_not_https_is_refused_before_any_server_call(self):
        for args in ({"model_url": "http://example.com/a.glb"}, {"mesh": "http://example.com/a.glb"},
                     {"model_url": "https://127.0.0.1/a.glb"}):
            with self.subTest(args=args):
                with self.assertRaises(ToolError):
                    self.tool("split")(args)
        self.oauth.call_tool.assert_not_called()

    def test_local_model_is_uploaded_then_quoted(self):
        model = self.root / "part.glb"
        model.write_bytes(b"glTF fixture")
        self.tool("multicolor")({"mesh": str(model)})
        calls = self.oauth.call_tool.call_args_list
        self.assertEqual(self.called(), ["upload_model", "quote_multicolor"])
        self.assertEqual(calls[0].args[1]["filename"], "part.glb")
        self.assertEqual(base64.b64decode(calls[0].args[1]["model_base64"]), model.read_bytes())
        self.assertEqual(calls[1].args[1], {"model_file_token": "model-uploaded", "license": "private"})

    def test_unsupported_model_file_is_refused_before_upload(self):
        model = self.root / "part.fbx"
        model.write_bytes(b"fixture")
        with self.assertRaises(ToolInputError):
            self.tool("split")({"mesh": str(model)})
        self.oauth.call_tool.assert_not_called()

    def test_without_a_model_the_blender_scene_is_exported_to_a_temporary_file(self):
        def export(operation, args):
            Path(args["path"]).write_bytes(b"glTF fixture")

        self.blender.call.side_effect = export
        self.tool("split")({})
        self.assertEqual(self.blender.call.call_args.args[0], "export")
        self.assertFalse(Path(self.blender.call.call_args.args[1]["path"]).exists())
        self.assertEqual(self.called(), ["upload_model", "quote_split"])

    def test_upload_without_a_token_stops_before_the_quote(self):
        model = self.root / "part.glb"
        model.write_bytes(b"glTF fixture")
        self.oauth.call_tool.side_effect = lambda *a, **kw: {}
        with self.assertRaises(ToolError):
            self.tool("split")({"mesh": str(model)})
        self.assertEqual(self.oauth.call_tool.call_count, 1)

    def test_relief_uploads_a_local_image(self):
        image = self.root / "photo.png"
        image.write_bytes(b"image fixture")
        self.tool("relief")({"image": str(image)})
        self.oauth.upload_local_image.assert_called_once_with(image.resolve())
        self.assertEqual(self.oauth.call_tool.call_args.args[1]["file_tokens"], ["image-uploaded"])

    def test_submit_needs_the_action_the_quote_and_the_confirmation(self):
        for kind in QUOTE:
            with self.subTest(kind=kind):
                self.oauth.call_tool.reset_mock()
                quote = self.tool(kind)(dict(SOURCE[kind]))
                for args in ({"action": "submit", "quote_id": quote["quote_id"]},
                             {"confirmed": True, **SOURCE[kind]},
                             {"quote_id": quote["quote_id"], **SOURCE[kind]},
                             {"action": "submit", "quote_id": quote["quote_id"], "confirmed": "true"}):
                    with self.assertRaises(ToolInputError):
                        self.tool(kind)(args)
                self.assertEqual(self.called(), [QUOTE[kind]])

    def test_submit_sends_only_the_quote_and_the_confirmation(self):
        for kind in QUOTE:
            with self.subTest(kind=kind):
                quote = self.tool(kind)(dict(SOURCE[kind]))
                result = self.tool(kind)(
                    {"action": "submit", "quote_id": quote["quote_id"], "confirmed": True})
                self.assertTrue(result["submitted"])
                self.assertEqual(result["task_id"], "task-created")
                self.assertEqual(self.oauth.call_tool.call_args.args,
                                 (CREATE[kind], {"quote_id": quote["quote_id"], "confirmed": True}))

    def test_unknown_quote_is_refused(self):
        with self.assertRaises(ToolInputError):
            self.tool("split")({"action": "submit", "quote_id": "unknown", "confirmed": True})
        self.oauth.call_tool.assert_not_called()

    def test_a_quote_of_one_tool_cannot_be_submitted_by_another(self):
        quote = self.tool("multicolor")({"model_task_id": "m"})
        with self.assertRaises(ToolInputError):
            self.tool("split")({"action": "submit", "quote_id": quote["quote_id"], "confirmed": True})
        self.assertEqual(self.called(), ["quote_multicolor"])

    def test_a_quote_is_submitted_at_most_once_across_instances(self):
        quote = self.tool("split")({"model_task_id": "m"})
        args = {"action": "submit", "quote_id": quote["quote_id"], "confirmed": True}
        self.assertTrue(self.tool("split")(args)["submitted"])
        with self.assertRaises(ToolError):
            self.tool("split")(args)
        self.assertEqual(self.called().count("create_split"), 1)

    def test_an_unclear_submit_failure_is_never_replayed(self):
        quote = self.tool("relief")({"file_tokens": ["i"]})
        args = {"action": "submit", "quote_id": quote["quote_id"], "confirmed": True}
        self.oauth.call_tool.side_effect = TimeoutError("response lost")
        with self.assertRaises(TimeoutError):
            self.tool("relief")(args)
        with self.assertRaises(ToolError) as raised:
            self.tool("relief")(args)
        self.assertIn("do not resubmit", str(raised.exception))
        self.assertEqual(self.called().count("create_relief"), 1)

    def test_quoted_parameters_cannot_change_on_submit(self):
        quote = self.tool("split")({"model_task_id": "m"})
        with self.assertRaises(ToolInputError):
            self.tool("split")({"action": "submit", "quote_id": quote["quote_id"],
                                "confirmed": True, "template": "b"})
        self.assertEqual(self.called(), ["quote_split"])

    def test_a_quote_without_an_id_is_an_error(self):
        self.oauth.call_tool.side_effect = lambda *a, **kw: {"estimated_points": 20}
        with self.assertRaises(ToolError):
            self.tool("multicolor")({"model_task_id": "m"})


class CloudProcessingRegistryTests(unittest.TestCase):
    NAMES = {"cloud_split_model": "quote_split", "cloud_multicolor_model": "quote_multicolor",
             "cloud_image_to_relief": "quote_relief"}

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.oauth, self.web, self.blender = Mock(), Mock(), Mock()
        self.registry, _ = build_default_registry(
            ctx=WorkspaceContext(self.tmp.name), oauth=self.oauth, web=self.web, blender=self.blender)

    def test_the_three_tools_are_registered_and_quote_on_the_oauth_route(self):
        self.assertEqual(len(self.registry.list_tools()), 60)
        for name, upstream in self.NAMES.items():
            with self.subTest(tool=name):
                self.oauth.call_tool.reset_mock()
                self.oauth.call_tool.return_value = {"quote_id": f"quote-{name}", "estimated_points": 10}
                tool = self.registry.get(name)
                self.assertFalse(tool.input_schema["additionalProperties"])
                self.assertEqual(tool.input_schema["properties"]["action"]["default"], "quote")
                args = {"file_tokens": ["i"]} if name == "cloud_image_to_relief" else {"model_task_id": "m"}
                self.assertFalse(tool.handler(args)["submitted"])
                self.assertEqual(self.oauth.call_tool.call_args.args[0], upstream)
        self.web.split_model.assert_not_called()
        self.web.multicolor_model.assert_not_called()
        self.web.image_to_relief.assert_not_called()

    def test_a_failed_follow_up_keeps_the_task_id_and_says_not_to_resubmit(self):
        tool = self.registry.get("cloud_split_model")
        self.oauth.call_tool.return_value = {"quote_id": "quote-follow", "estimated_points": 20}
        quote = tool.handler({"model_task_id": "m"})

        def rpc(name, args, **kwargs):
            if name == "create_split":
                return {"task_id": "task-created"}
            raise TimeoutError("status lost")

        self.oauth.call_tool.side_effect = rpc
        result = tool.handler({"action": "submit", "quote_id": quote["quote_id"],
                               "confirmed": True, "poll": True})
        self.assertEqual(result["task_id"], "task-created")
        self.assertIn("follow_up_error", result)
        self.assertIn("never resubmit", result["recovery"])

    def test_the_free_local_tools_keep_their_names(self):
        for name in ("split_model", "multicolor_model", "image_to_relief"):
            self.assertIsNotNone(self.registry.get(name))


if __name__ == "__main__":
    unittest.main()

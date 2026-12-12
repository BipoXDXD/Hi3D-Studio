"""Offline regression checks for model choices reported by OAuth capabilities."""
import tempfile
import unittest
from unittest.mock import Mock

from hi3d_studio_mcp.paths import WorkspaceContext
from hi3d_studio_mcp.protocol import ToolInputError
from hi3d_studio_mcp.registry import build_default_registry


class CurrentCatalogTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.oauth, self.web, self.blender = Mock(), Mock(), Mock()
        self.registry, _ = build_default_registry(
            ctx=WorkspaceContext(self.tmp.name), oauth=self.oauth,
            web=self.web, blender=self.blender,
        )

    CURRENT_IMAGE_MODELS = (
        'Nano-Banana 2', 'Nano-Banana-Pro', 'Nano-Banana 3', 'Seedream v5.5',
        'GPT Image 2.6 Flare', 'GPT Image 2.6 Sunburst',
    )
    # Retired name -> a current model its refusal must name.
    RETIRED_IMAGE_MODELS = {
        'GPT Image 2': 'GPT Image 2.6 Sunburst',
        'GPT Image 2.5': 'GPT Image 2.6 Sunburst',
        'Seedream v4.5': 'Seedream v5.5',
    }

    def test_current_image_models_are_exposed_and_forwarded(self):
        for name in ('quote_image_generation', 'generate_image', 'edit_image'):
            tool = self.registry.get(name)
            choices = tool.input_schema['properties']['model_name']['enum']
            self.assertEqual(tuple(choices), self.CURRENT_IMAGE_MODELS)
            for model in ('Seedream v5.5', 'GPT Image 2.6 Flare', 'GPT Image 2.6 Sunburst'):
                with self.subTest(tool=name, model=model):
                    self.oauth.call_tool.reset_mock()
                    self.oauth.call_tool.return_value = {'task_id': 'fixture'}
                    tool.handler({'prompt': 'fixture', 'model_name': model})
                    self.assertEqual(self.oauth.call_tool.call_args.args[1]['model_name'], model)

    def test_retired_image_models_are_refused_before_any_server_call(self):
        for name in ('quote_image_generation', 'generate_image', 'edit_image'):
            for model, replacement in self.RETIRED_IMAGE_MODELS.items():
                with self.subTest(tool=name, model=model):
                    self.oauth.call_tool.reset_mock()
                    with self.assertRaises(ToolInputError) as raised:
                        self.registry.get(name).handler({'prompt': 'fixture', 'model_name': model})
                    self.assertIn(replacement, str(raised.exception))
                    self.assertIn('Nothing was sent', str(raised.exception))
                    self.oauth.call_tool.assert_not_called()
                    self.oauth.upload_local_image.assert_not_called()

    def test_text_to_3d_refuses_retired_and_single_view_image_models(self):
        for model in ('GPT Image 2.5', 'Seedream v5.5'):
            with self.subTest(model=model):
                self.oauth.call_tool.reset_mock()
                with self.assertRaises(ToolInputError):
                    self.registry.get('text_to_3d').handler(
                        {'prompt': 'fixture', 'confirmed': True, 'image_model': model})
                self.oauth.call_tool.assert_not_called()

    def test_current_multiview_models_are_exposed(self):
        choices = self.registry.get('text_to_3d').input_schema['properties']['image_model']['enum']
        self.assertEqual(tuple(choices), (
            'Nano-Banana 2', 'Nano-Banana-Pro', 'Nano-Banana 3',
            'GPT Image 2.6 Flare', 'GPT Image 2.6 Sunburst'))

    def test_website_only_model_is_refused_on_the_oauth_route_before_any_server_call(self):
        # Nano-Banana 3 is in the website's model list but not in the OAuth server's (2026-12-12).
        calls = (
            ('quote_image_generation', {'prompt': 'fixture', 'model_name': 'Nano-Banana 3'}),
            ('generate_image', {'prompt': 'fixture', 'model_name': 'Nano-Banana 3', 'image_transport': 'oauth'}),
            ('edit_image', {'prompt': 'fixture', 'model_name': 'Nano-Banana 3'}),
            ('text_to_3d', {'prompt': 'fixture', 'confirmed': True, 'image_model': 'Nano-Banana 3'}),
        )
        for name, args in calls:
            with self.subTest(tool=name):
                with self.assertRaises(ToolInputError) as raised:
                    self.registry.get(name).handler(args)
                self.assertIn("image_transport='web_native'", str(raised.exception))
                self.assertIn('Nothing was sent', str(raised.exception))
        self.oauth.call_tool.assert_not_called()
        self.oauth.upload_local_image.assert_not_called()

    def test_model_check_follows_the_route(self):
        from hi3d_studio_mcp.catalog import check_image_model
        self.assertEqual(check_image_model('Nano-Banana 3', transport='web_native'), 'Nano-Banana 3')
        self.assertEqual(check_image_model('Nano-Banana 3', transport='web_native', multi_view_only=True),
                         'Nano-Banana 3')
        self.assertEqual(check_image_model('GPT Image 2.6 Sunburst', transport='oauth'),
                         'GPT Image 2.6 Sunburst')
        for name, transport in (('GPT Image 2.5', 'web_native'), ('Seedream v4.5', 'web_native'),
                                ('Nano-Banana 3', 'oauth'), ('Unknown Model', 'web_native')):
            with self.subTest(name=name, transport=transport):
                with self.assertRaises(ToolInputError):
                    check_image_model(name, transport=transport)

    def test_3d_quality_levels_use_the_current_product_names(self):
        for name in ('quote_generation', 'text_to_3d'):
            level = self.registry.get(name).input_schema['properties']['model_type']
            with self.subTest(tool=name):
                self.assertEqual(level['default'], 'quality')
                self.assertEqual(level['enum'][:4], ['quality', 'master', 'flash', 'balanced'])
                # Older names the server still accepts keep working.
                self.assertLessEqual({'high_quality', 'fast'}, set(level['enum']))

    def test_quote_generation_forwards_the_quality_level_unchanged(self):
        self.oauth.call_tool.return_value = {'quote_id': 'fixture'}
        for level in ('quality', 'master', 'flash', 'high_quality'):
            with self.subTest(level=level):
                self.registry.get('quote_generation').handler(
                    {'file_tokens': ['fixture'], 'model_type': level})
                self.assertEqual(self.oauth.call_tool.call_args.args[1]['model_type'], level)

    def test_image_tools_offer_no_quality_or_resolution_setting(self):
        # The server has none (checked 2026-12-12); the tools must not pretend otherwise.
        for name in ('quote_image_generation', 'generate_image', 'edit_image'):
            properties = self.registry.get(name).input_schema['properties']
            with self.subTest(tool=name):
                self.assertFalse({'quality', 'resolution', 'size'} & set(properties))
                self.assertIn('no quality or resolution setting', self.registry.get(name).description)

    def test_auth_adapters_with_mock_bridges_only(self):
        self.web.login_web.return_value = {'mock_login': True}
        self.oauth.login.return_value = {'mock_login': True}
        self.oauth.logout.return_value = {'mock_logout': True}
        self.registry.get('auth_login_web').handler({'profile': 'fixture', 'timeout_s': 5})
        self.web.login_web.assert_called_once_with(profile_name='fixture', timeout_s=5)
        self.registry.get('oauth_login').handler({'open_browser': False, 'timeout_s': 5})
        self.oauth.login.assert_called_once_with(open_browser=False, timeout_s=5)
        self.registry.get('oauth_logout').handler({})
        self.oauth.logout.assert_called_once_with()
        self.oauth.call_tool.assert_not_called()

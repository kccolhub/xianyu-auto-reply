"""外部供货凭证和卡券配置回归。"""
import json
import unittest

from common.services.card_api import CardApiConfigurationError
from common.services.supplier_fulfillment import supplier_card_config, supplier_public_config
from common.services.supplier_proof import proof_template, render_supplier_proof


class SupplierProofTest(unittest.TestCase):
    def test_legacy_and_cleared_cards(self):
        old = dict(provider="external", supplier_id=1, supplier_sku="A")
        for config in (old, dict(old, shipping_proof_template="  ")):
            self.assertEqual(supplier_public_config(config), old)
            self.assertEqual(proof_template(config), "")

    def test_template_round_trip_keeps_only_public_fields(self):
        template = "{item_title} 已发至聊天"
        config = dict(provider="external", supplier_id=1, supplier_sku="A",
                      shipping_proof_template=template)
        stored = supplier_card_config(json.dumps(dict(config, token="private")))
        self.assertEqual(supplier_public_config(stored), config)

    def test_invalid_templates(self):
        for value in ("{foo}", "{{order_id}}", "{buyer_id", "}", 123):
            with self.subTest(value=value), self.assertRaises(CardApiConfigurationError):
                proof_template({"shipping_proof_template": value})

    def test_plain_or_masked_proof_does_not_copy_full_codes(self):
        codes = ["0123456789", "0123"]
        context = {"order_id": "0001", "buyer_name": "{DELIVERY_CONTENT}"}
        self.assertEqual(render_supplier_proof("已发到聊天", context, "A", codes), "已发到聊天")
        self.assertEqual(render_supplier_proof(
            "{order_id} {buyer_name} {supplier_sku} ×{quantity}\n{MASKED_DELIVERY_CONTENT}",
            context, "A", codes), "0001 {DELIVERY_CONTENT} A ×2\n****6789\n****")

    def test_explicit_full_content_preserves_codes_and_never_expands_them(self):
        self.assertEqual(render_supplier_proof(
            "{order_id}\n{DELIVERY_CONTENT}", {"order_id": "001"}, "A",
            ["00123", "a{order_id}b"]), "001\n00123\na{order_id}b")

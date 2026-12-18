"""Regression coverage for full-SKU updates and the platform's zero-stock restriction."""
import unittest
import sys
from decimal import Decimal
from types import ModuleType, SimpleNamespace
from unittest.mock import AsyncMock, patch

from common.services import item_stock_sync as sync
from common.services.card_api import CardApiError
from common.models.user import UserRole


def snapshot(quantities):
    return {
        "itemStatus": "0", "itemId": "test-item",
        "itemSkuList": [
            {"skuId": str(i), "priceInCent": str(i), "quantity": str(quantity),
             "propertyList": [{"propertyText": "面额", "valueText": str(i)}]}
            for i, quantity in enumerate(quantities, 1)
        ],
    }


class StockSyncTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.item = SimpleNamespace(item_id="test-item", owner_id=1)
        self.account = SimpleNamespace(account_id="test-account", cookie="test-cookie")
        self.config = SimpleNamespace(max_stock=None)
        self.session = SimpleNamespace(scalar=AsyncMock(side_effect=[UserRole.ADMIN, None]))
        edit_service = ModuleType("common.services.xianyu_item_edit_service")
        self.fetch = edit_service.fetch_seller_item_snapshot = AsyncMock()
        self.edit = edit_service.submit_seller_item_snapshot = AsyncMock()
        self.enterContext(patch.dict(sys.modules, {edit_service.__name__: edit_service}))

    async def test_positive_update_includes_every_sku(self):
        self.fetch.side_effect = [("test-cookie", snapshot([1, 2]), None), ("test-cookie", snapshot([1, 3]), None)]
        with patch.object(sync, "_supplier_for_row", AsyncMock(side_effect=[None, (1, "2", "endpoint", "token")])), \
             patch.object(sync, "query_supplier_stock", AsyncMock(return_value=3)), \
             patch.object(sync, "update_seller_item_price", AsyncMock(return_value={"success": True})) as update, \
             patch.object(sync, "_refresh_catalog_inventory", AsyncMock()):
            result = await sync._verify_and_sync(self.session, self.item, self.account, self.config)
            self.assertIn("库存同步成功", result)
            self.assertEqual(update.await_args.kwargs["sku_list"], [
                {"sku_id": "1", "price": 0.01, "quantity": 1},
                {"sku_id": "2", "price": 0.02, "quantity": 3},
            ])
            self.edit.assert_not_awaited()

    async def test_zero_stock_never_submits_full_edit(self):
        self.fetch.return_value = ("test-cookie", snapshot([1, 2]), None)
        with patch.object(sync, "_supplier_for_row", AsyncMock(side_effect=[(1, "1", "endpoint", "token"), None])), \
             patch.object(sync, "query_supplier_stock", AsyncMock(return_value=0)), \
             patch.object(sync, "update_seller_item_price", AsyncMock()) as update:
            with self.assertRaisesRegex(CardApiError, "存在零库存规格"):
                await sync._verify_and_sync(self.session, self.item, self.account, self.config)
            update.assert_not_awaited()
            self.edit.assert_not_awaited()

    async def test_existing_zero_stock_prevents_unrelated_full_edit(self):
        self.fetch.return_value = ("test-cookie", snapshot([0, 2]), None)
        with patch.object(sync, "_supplier_for_row", AsyncMock(side_effect=[None, (1, "2", "endpoint", "token")])), \
             patch.object(sync, "query_supplier_stock", AsyncMock(return_value=3)), \
             patch.object(sync, "update_seller_item_price", AsyncMock()) as update:
            with self.assertRaisesRegex(CardApiError, "存在零库存规格"):
                await sync._verify_and_sync(self.session, self.item, self.account, self.config)
            update.assert_not_awaited()
            self.edit.assert_not_awaited()

    async def test_single_zero_fails_without_platform_write(self):
        single = {"itemStatus": "0", "itemPriceDTO": {"priceInCent": "10"}, "quantity": "1"}
        self.fetch.return_value = ("test-cookie", single, None)
        with patch.object(sync, "_supplier_for_row", AsyncMock(return_value=(1, "1", "endpoint", "token"))), \
             patch.object(sync, "query_supplier_stock", AsyncMock(return_value=0)), \
             patch.object(sync, "update_seller_item_price", AsyncMock()) as update:
            with self.assertRaises(CardApiError):
                await sync._verify_and_sync(self.session, self.item, self.account, self.config)
            update.assert_not_awaited()
            self.edit.assert_not_awaited()

    def test_defaults_and_zero_snapshot(self):
        self.assertEqual(sync.serialize_stock_sync(None)["interval_seconds"], 600)
        self.assertEqual(sync._sku_rows(snapshot([0]))[0]["price"], Decimal("0.01"))
        self.assertEqual(sync._sku_rows(snapshot([0]))[0]["quantity"], 0)

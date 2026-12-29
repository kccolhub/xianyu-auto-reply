"""Seller catalog state reconciliation. Run with PYTHONPATH=backend-web:."""
import json
import unittest
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from common.models.xy_catalog_item import XYCatalogItem
from common.services.item_service import ItemService
from common.services import xianyu_seller_item_client as seller


def page(*ids, status=-2, more=False):
    return {"success": True, "res": {"data": {"data": {
        "success": True, "hasNextPage": more,
        "itemSearchResponseList": [
            {"itemId": i, "itemStatus": status, "itemStatusDesc": {-2: "下架", -9: "审核中", 0: "在卖"}[status],
             "title": "cup", "reservePrice": "0.1"} for i in ids
        ],
    }}}}


class OfflineSyncTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        engine = create_engine("sqlite://")
        self.addCleanup(engine.dispose)
        XYCatalogItem.__table__.create(engine)
        db = self.db = Session(engine, expire_on_commit=False)
        self.addCleanup(db.close)
        self.account = SimpleNamespace(id=8, owner_id=2, account_id="shop", unb="shop", cookie="test")
        for pk, item_id, account_pk, owner_id in [
            (1, "cup", 8, 2), (2, "other", 8, 2), (3, "cup", 9, 2), (4, "cup", 8, 3)
        ]:
            db.add(XYCatalogItem(
                id=pk, item_id=item_id, account_pk=account_pk, owner_id=owner_id,
                title="original", price="0.01", created_at=datetime.now(),
                metadata_json={"is_multi_spec": True, "description": "keep", "detail": json.dumps({
                    "item_status": 0, "item_status_desc": "在卖", "quantity": 23,
                    "idle_item_sku_list": [{"sku_id": "A"}],
                })},
            ))
        db.commit()
        session = SimpleNamespace(**{
            name: AsyncMock(side_effect=getattr(db, name)) for name in ("scalars", "execute", "commit", "rollback")
        })
        self.svc = ItemService(session)
        self.svc._fish_shop_cache["shop"] = True
        self.api = self.enterContext(patch.object(seller, "mtop_call", new_callable=AsyncMock))
        self.enterContext(patch("common.services.item_service.asyncio.sleep", new_callable=AsyncMock))

    def row(self, pk):
        self.db.expire_all()
        return self.db.get(XYCatalogItem, pk)

    def label(self, pk):
        return self.svc._serialize_item(self.row(pk), "shop")["item_status_desc"]

    async def sync(self, *pages, **kwargs):
        self.api.side_effect = pages
        return await self.svc._fetch_all_items_from_account_impl(self.account, sync_listing_statuses=True, **kwargs)

    async def test_external_offline_keeps_local_fields_and_other_accounts(self):
        result = await self.sync(page(), page("unrelated", more=True), page("cup"), page())
        self.assertEqual(result["status_updated_count"], 1)
        self.assertEqual(result["items"], [])
        self.assertEqual([c.kwargs["data"]["itemStatus"] for c in self.api.await_args_list], ["0", "-2", "-2", "-9"])
        self.assertEqual([self.label(i) for i in range(1, 5)], ["下架", "在卖", "在卖", "在卖"])
        item = self.row(1)
        self.assertEqual((item.title, item.price, item.metadata_json["description"]), ("original", "0.01", "keep"))
        self.assertTrue(item.metadata_json["is_multi_spec"])
        detail = json.loads(item.metadata_json["detail"])
        self.assertEqual((detail["item_status"], detail["quantity"], detail["idle_item_sku_list"]), (-2, 23, [{"sku_id": "A"}]))
        self.assertEqual(self.db.query(XYCatalogItem).count(), 4)
        self.assertEqual(await self.svc.mark_items_offline(self.account, {"cup"}), 0)

    async def test_relisted_item_restores_status_and_active_list_wins(self):
        await self.svc.mark_items_offline(self.account, {"cup"})
        result = await self.sync(page("cup", status=0), page("cup", "other"), stop_when_page_all_existing=True)
        self.assertEqual([i["id"] for i in result["items"]], ["cup"])
        self.assertEqual((self.label(1), self.label(2)), ("在卖", "下架"))

    async def test_no_inference_from_missing_or_malformed_or_truncated_list(self):
        for response in ({"success": False}, {"success": True, "res": {}}, page("unrelated", more=True)):
            result = await self.sync(page(), response, max_pages=1)
            self.assertTrue(result["status_sync_incomplete"])
            self.assertEqual(self.label(1), "在卖")
        result = await self.sync(page(), page("cup", status=0), page())
        self.assertEqual(result["status_updated_count"], 0)
        self.assertEqual(self.label(1), "在卖")

    async def test_repeated_page_stops_and_unrelated_ids_are_not_imported(self):
        result = await self.sync(page(), page("foreign", more=True), page("foreign", more=True))
        self.assertTrue(result["status_sync_incomplete"])
        self.assertEqual(self.api.await_count, 3)
        self.assertEqual(self.db.query(XYCatalogItem).count(), 4)

    async def test_under_review_is_not_offline_and_not_counted_as_on_sale(self):
        result = await self.sync(page(), page("other"), page("cup", status=-9))
        self.assertEqual(result["status_updated_count"], 2)
        self.assertEqual(result["total_count"], 0)
        self.assertEqual((self.label(1), self.label(2)), ("审核中", "下架"))

    async def test_default_fetch_does_not_request_offline_list(self):
        self.api.return_value = page()
        result = await self.svc._fetch_all_items_from_account_impl(self.account)
        self.assertTrue(result["success"])
        self.assertEqual(self.api.await_count, 1)
        self.assertEqual(self.label(1), "在卖")

    async def test_batch_writes_only_confirmed_ids(self):
        from app.api.routes import items
        result = {"suc_count": 1, "fail_count": 1, "results": [
            {"success": True, "item_id": "cup"}, {"success": False, "item_id": "other"},
        ]}
        with patch.object(items, "batch_offline_items_from_xianyu", AsyncMock(return_value=result)):
            reply = await items.batch_offline_items(
                items.ItemBatchOfflineRequest(cookie_id="shop", item_ids=["cup", "other"]),
                SimpleNamespace(id=2, role="USER"),
                SimpleNamespace(get_account_for_user=AsyncMock(return_value=self.account)), self.svc,
            )
        self.assertTrue(reply.success)
        self.assertEqual((self.label(1), self.label(2)), ("下架", "在卖"))

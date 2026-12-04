"""换机批次领域规则的无服务器单元测试（stdlib unittest，不依赖 pytest/httpx）。

运行：cd backend && .venv/bin/python -m unittest tests.test_replacement_domain -v
完整 HTTP 场景核验见 /workspace/verify/verify_scenario.py（51 项断言）。
"""
from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path

# 必须在导入 app.store（模块底部即实例化 Store）之前指定独立临时库
_TMP_DB = Path(tempfile.mkdtemp(prefix="wb-unit-")) / "workbench.sqlite3"
os.environ["WORKBENCH_DB"] = str(_TMP_DB)

import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.services import replacement as domain  # noqa: E402


class ReplacementScenarioTest(unittest.TestCase):
    def test_seed_fixture(self):
        sw605 = domain._batch("SW-605")
        sw606 = domain._batch("SW-606")
        self.assertIsNotNone(sw605)
        self.assertEqual(sw605["受理号"], "SL-20261204-605")
        self.assertEqual(len(sw605["lines"]), 2)
        self.assertEqual(sw606["lines"][0]["旧设备编号"], "MD-611")
        self.assertEqual(sw606["lines"][0]["新设备编号"], "MD-614")
        # 同名测位
        self.assertEqual(len(domain.store.rows("measure_point")), 3)

    def test_ambiguous_same_name_point(self):
        with self.assertRaises(domain.BatchError) as ctx:
            domain.create_batch({"测位名称": "后缘主裂缝位移测位",
                                 "items": [{"旧设备编号": "MD-610"}]})
        self.assertEqual(ctx.exception.code, "AMBIGUOUS_POINT")
        self.assertIn("CD-601", ctx.exception.message)
        self.assertIn("CD-602", ctx.exception.message)

    def test_cross_point_and_stopped_device_rejections_name_device(self):
        with self.assertRaises(domain.BatchError) as ctx:
            domain.create_batch({"测点编号": "CD-602", "items": [{"旧设备编号": "MD-610"}]})
        self.assertEqual(ctx.exception.code, "DEVICE_POINT_MISMATCH")
        self.assertIn("MD-610", ctx.exception.message)

        with self.assertRaises(domain.BatchError) as ctx:
            domain.create_batch({"测点编号": "CD-601", "items": [{"旧设备编号": "MD-25005"}]})
        self.assertEqual(ctx.exception.code, "DEVICE_STOPPED")
        self.assertIn("MD-25005", ctx.exception.message)

    def test_replay_is_idempotent(self):
        payload = {"批次编号": "SW-605", "测点编号": "CD-601",
                   "items": [{"旧设备编号": "MD-610", "新设备编号": "MD-612"},
                             {"旧设备编号": "MD-611", "新设备编号": "MD-613"}]}
        first = domain.create_batch(payload)
        second = domain.create_batch(payload)
        self.assertTrue(first["replayed"])
        self.assertTrue(second["replayed"])
        self.assertEqual(len(domain.store.rows("replacement_batch")), 2)

    def test_full_narrative_effective_truth_and_attribution(self):
        # 1) 中断 SW-605，中断期间不能确认
        domain.interrupt_batch("SW-605", {"reason": "中断工作台"})
        with self.assertRaises(domain.BatchError) as ctx:
            domain.confirm_batch("SW-605", effective_time="2026-12-04 13:00")
        self.assertEqual(ctx.exception.code, "WORK_BENCH_INTERRUPTED")

        # 2) SW-606 到场切换 MD-611 @09:30，实际办成
        r606 = domain.confirm_batch("SW-606", effective_time="2026-12-04 09:30")
        self.assertEqual(len(r606["completed"]), 1)
        self.assertEqual(r606["completed"][0]["新设备编号"], "MD-614")
        self.assertEqual(domain._device("MD-611")["status"], "已停用")
        self.assertEqual(domain._device("MD-614")["status"], "正常运行")

        # 3) 受理表设备判定
        self.assertEqual(domain.resolve_device(point="CD-601", device="MD-611",
                                              time_value="2026-12-04 08:30")["valid_device"], "MD-611")
        self.assertEqual(domain.resolve_device(device="MD-611",
                                              time_value="2026-12-04 10:00")["valid_device"], "MD-614")

        # 4) 补录交割前旧读数，锁定原设备原时段
        sup = domain.supplement_reading({
            "设备编号": "MD-611", "采集时间": "2026-12-04 08:30",
            "水平位移": "6.8mm/d", "垂直位移": "-2.1mm/d"})
        self.assertEqual(sup["reading"]["关联设备"], "MD-611")
        self.assertEqual(sup["reading"]["入账类别"], "旧设备迟报")
        with self.assertRaises(domain.BatchError):
            domain.supplement_reading({"设备编号": "MD-611", "采集时间": "2026-12-04 10:30"})

        # 5) 恢复 SW-605 并确认：MD-611 冲突（SW-606 已办成），MD-610 等复校
        domain.resume_batch("SW-605")
        r = domain.confirm_batch("SW-605", effective_time="2026-12-04 14:00")
        by_line = {x["line_id"]: x for x in r["results"]}
        self.assertEqual(by_line["SW-605-L2"]["outcome"], "conflict")
        self.assertEqual(by_line["SW-605-L2"]["winner"]["批次编号"], "SW-606")
        self.assertEqual(by_line["SW-605-L1"]["outcome"], "waiting")
        self.assertIn("MD-612", by_line["SW-605-L1"]["wait_for"])
        self.assertIn("MD-611", r["message"])
        self.assertIn("MD-610", r["message"])
        self.assertIn("复校", r["message"])

        # 6) MD-610 新机复校完成 → 续作成功
        domain.mark_line_ready("SW-605", "SW-605-L1", True, "复校完成")
        r2 = domain.confirm_batch("SW-605", effective_time="2026-12-04 15:20",
                                 line_ids=["SW-605-L1"])
        self.assertEqual(r2["completed"][0]["旧设备编号"], "MD-610")
        self.assertEqual(r2["completed"][0]["新设备编号"], "MD-612")
        self.assertEqual(domain._device("MD-610")["status"], "已停用")
        self.assertEqual(domain._device("MD-612")["status"], "正常运行")

        # 7) 最终生效真相：两组对应，SW-605 没有 MD-611→MD-613 重复
        forms = domain.list_forms(point="CD-601", status="有效")
        self.assertEqual(len(forms), 2)
        sw605_forms = domain.list_forms(batch="SW-605")
        self.assertEqual([h["旧设备编号"] for h in sw605_forms], ["MD-610"])

        # 8) 分账
        ledger = domain.ledger("CD-601")
        self.assertGreaterEqual(ledger["accounts"]["old_device_late"]["count"], 2)
        self.assertIn("MD-614", {i["关联设备"] for i in ledger["accounts"]["new_device_collection"]["items"]})


if __name__ == "__main__":
    unittest.main(verbosity=2)

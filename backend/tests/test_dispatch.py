"""现场调度清单测试：门岗到场核销、窗口改期换版、重复报到查回原回执。"""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app.services import dispatch as engine
from app.store import store


class DispatchTestCase(unittest.TestCase):
    """每个用例都从种子数据重建仓库，避免改期和盖戳互相污染。"""

    def setUp(self):
        store.__init__()

    # ---------- 清单内容 ----------

    def test_manifest_carries_period_and_only_session_vehicles(self):
        """清单写明展期和本场次可入场运输单，不夹带其它场次车辆。"""
        manifest = engine.manifest_payload("SESS-0001")
        self.assertTrue(manifest["ok"])
        self.assertEqual(manifest["展期"], "2026-09-10 ~ 2026-09-20")
        self.assertEqual(manifest["可入场运输单"], ["VEH-0001", "VEH-0002"])
        self.assertEqual(manifest["清单版本"], "V1")
        self.assertTrue(manifest["是否当前有效"])
        self.assertEqual(manifest["vehicle_count"], 2)

    def test_manifest_period_follows_current_schedule(self):
        """展期取当前生效排期；排期改期后清单随之更新。"""
        schedule = store.find("schedule", 1)
        schedule["撤展截止"] = "2026-09-25"
        self.assertEqual(engine.manifest_payload("SESS-0001")["展期"],
                         "2026-09-10 ~ 2026-09-25")

    # ---------- 验放 ----------

    def test_gate_cannot_use_manifest_for_other_session(self):
        """门岗不能用某场清单给未列名的车次验放。"""
        result = engine.verify_admission("SESS-0001", "VEH-0003", at="09:30")
        self.assertFalse(result["ok"])
        self.assertTrue(result.get("wrong_session"))
        self.assertEqual(result["counted"], 0)

    def test_gate_rejects_vehicle_not_listed(self):
        """本场次清单未列名的车次不能验放。"""
        result = engine.verify_admission("SESS-0002", "VEH-0001", at="13:30")
        self.assertFalse(result["ok"])
        self.assertTrue(result.get("wrong_session"))

    def test_valid_credentials_admitted_inside_window(self):
        """窗口内甲车新放行；乙车已有 09:05 的入场章，重复报到查回原回执。"""
        first = engine.verify_admission("SESS-0001", "VEH-0001", at="09:10")
        second = engine.verify_admission("SESS-0001", "VEH-0002", at="09:12")
        self.assertTrue(first["ok"])
        self.assertFalse(first["duplicate"])
        self.assertEqual(first["counted"], 1)
        self.assertIn("东门", first["receipt"]["入场章"])

        self.assertTrue(second["ok"])
        self.assertTrue(second["duplicate"])
        self.assertEqual(second["receipt"]["回执编号"], "RCPT-0001")
        self.assertEqual(second["counted"], 0)

    # ---------- 改期换版 ----------

    def test_reschedule_supersedes_old_manifest(self):
        """入口改到 10:00 后，旧清单失效并生成 V2；V1 不能再验放。"""
        result = engine.reschedule_session("SESS-0001", "10:00")
        self.assertTrue(result["ok"])
        self.assertEqual(result["previous_version"], "V1")
        self.assertEqual(result["current_version"], "V2")

        old_payload = engine.manifest_payload("SESS-0001", "V1")
        self.assertFalse(old_payload["是否当前有效"])

        blocked = engine.verify_admission("SESS-0001", "VEH-0001", version="V1", at="10:05")
        self.assertFalse(blocked["ok"])
        self.assertTrue(blocked.get("superseded"))
        self.assertEqual(blocked["current_version"], "V2")
        self.assertEqual(blocked["counted"], 0)

    def test_reschedule_delays_appointment_before_new_window(self):
        """改到 10:00 后，09:00 预约的车推迟到 10:00 才能放行。"""
        engine.reschedule_session("SESS-0001", "10:00")
        manifest = engine.manifest_payload("SESS-0001")
        self.assertEqual(manifest["清单版本"], "V2")
        delayed = {item["车次编号"]: item for item in manifest["车辆"]}
        self.assertEqual(delayed["VEH-0001"]["入场状态"], "推迟")
        self.assertEqual(delayed["VEH-0001"]["可入场时刻"], "10:00")

        early = engine.verify_admission("SESS-0001", "VEH-0001", at="09:30")
        self.assertFalse(early["ok"])
        self.assertTrue(early.get("delayed"))
        self.assertEqual(early["delayed_until"], "10:00")

        on_time = engine.verify_admission("SESS-0001", "VEH-0001", at="10:05")
        self.assertTrue(on_time["ok"])

    def test_two_versions_for_same_entry(self):
        """同一次入场存在两份不同版本清单，可分别追溯。"""
        engine.reschedule_session("SESS-0001", "10:00")
        versions = [row["清单版本"] for row in engine.session_manifests("SESS-0001")]
        self.assertEqual(sorted(versions), ["V1", "V2"])
        windows = {row["清单版本"]: row["布展窗口"] for row in engine.session_manifests("SESS-0001")}
        self.assertEqual(windows["V1"], "09:00-12:00")
        self.assertEqual(windows["V2"], "10:00-12:00")

    # ---------- 现场状态 ----------

    def test_status_reports_valid_credentials_delayed_and_stamps(self):
        """现场查此刻有效凭据、推迟车次和此前盖过的入场章。"""
        engine.reschedule_session("SESS-0001", "10:00")
        engine.verify_admission("SESS-0002", "VEH-0003", at="13:40")  # 另一场照常

        status = engine.session_status("SESS-0001", at="10:05")
        self.assertTrue(status["ok"])
        valid_codes = [item["车次编号"] for item in status["有效凭据"]]
        self.assertIn("VEH-0001", valid_codes)
        # VEH-0002 在种子里已有 09:05 的旧入场章，应视为已核销凭据。
        self.assertIn("VEH-0002", valid_codes)

        # 09:30 时 09:00 预约的甲车因改期被推迟；乙车已核销，不再算推迟。
        before = engine.session_status("SESS-0001", at="09:30")
        self.assertEqual({item["车次编号"] for item in before["推迟车次"]}, {"VEH-0001"})
        stamps = [item["车次编号"] for item in before["此前入场章"]]
        self.assertEqual(stamps, ["VEH-0002"])
        ready = {item["车次编号"]: item["凭据状态"] for item in before["全部车次"]}
        self.assertEqual(ready["VEH-0001"], "推迟")
        self.assertEqual(ready["VEH-0002"], "已核销")

    # ---------- 重复报到 ----------

    def test_duplicate_report_from_new_manifest_returns_original_receipt(self):
        """甲车先按 V1 放行，改期后拿 V2 再报到，识别重复并查回原回执。"""
        first = engine.verify_admission("SESS-0001", "VEH-0001", version="V1", at="09:20")
        self.assertTrue(first["ok"])
        original_receipt = first["receipt"]["回执编号"]

        engine.reschedule_session("SESS-0001", "10:00")
        again = engine.verify_admission("SESS-0001", "VEH-0001", version="V2", at="10:10")
        self.assertTrue(again["ok"])
        self.assertTrue(again["duplicate"])
        self.assertEqual(again["receipt"]["回执编号"], original_receipt)
        self.assertEqual(again["counted"], 0)
        self.assertEqual(again["receipt"]["清单版本"], "V1")

        # 同一车次在同一场次只留一张回执，不重复计次。
        receipts = [r for r in store.rows("dispatch_receipt")
                    if r["场次编号"] == "SESS-0001" and r["车次编号"] == "VEH-0001"]
        self.assertEqual(len(receipts), 1)

    def test_duplicate_report_without_version_also_deduped(self):
        """不带版本重复报到同样查回原回执。"""
        first = engine.verify_admission("SESS-0001", "VEH-0002", at="09:30")
        self.assertTrue(first["ok"])
        again = engine.verify_admission("SESS-0001", "VEH-0002", at="09:45")
        self.assertTrue(again["duplicate"])
        self.assertEqual(again["receipt"]["回执编号"], first["receipt"]["回执编号"])
        self.assertEqual(again["counted"], 0)

    def test_seeded_stamp_counts_as_prior_receipt(self):
        """种子里 09:05 已给 VEH-0002 盖过章，再报到应查回该回执。"""
        result = engine.verify_admission("SESS-0001", "VEH-0002", at="09:20")
        self.assertTrue(result["duplicate"])
        self.assertEqual(result["receipt"]["回执编号"], "RCPT-0001")
        self.assertEqual(result["counted"], 0)


if __name__ == "__main__":
    unittest.main(verbosity=2)

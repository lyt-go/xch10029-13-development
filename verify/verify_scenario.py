#!/usr/bin/env python3
"""换机批次场景端到端核验：启动真实 uvicorn + 临时 SQLite，按任务叙述走完整条业务链。

用法：/workspace/backend/.venv/bin/python /workspace/verify/verify_scenario.py
只依赖标准库 + 后端已安装的 fastapi/uvicorn。
"""
from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

BACKEND = Path("/workspace/backend")
PORT = int(os.environ.get("VERIFY_PORT", "8011"))
DB = Path(os.environ.get("VERIFY_DB", "/tmp/wb-scenario-verify.sqlite3"))
BASE = f"http://127.0.0.1:{PORT}"

failures: list[str] = []
checks = 0


def check(name: str, cond: bool, detail: str = "") -> None:
    global checks
    checks += 1
    mark = "PASS" if cond else "FAIL"
    print(f"[{mark}] {name}" + (f" — {detail}" if detail and not cond else ""))
    if not cond:
        failures.append(f"{name}: {detail}")


def call(method: str, path: str, payload=None, *, raw_query: str | None = None):
    url = BASE + path
    if raw_query:
        url += ("&" if "?" in url else "?") + raw_query
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8") if payload is not None else None
    req = urllib.request.Request(
        url, data=data, method=method,
        headers={"Content-Type": "application/json; charset=utf-8"},
    )
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            body = resp.read().decode("utf-8")
            return resp.status, json.loads(body) if body else {}
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8")
        try:
            return exc.code, json.loads(body)
        except json.JSONDecodeError:
            return exc.code, {"_raw": body}


def wait_health(proc: subprocess.Popen, timeout: float = 40) -> None:
    deadline = time.time() + timeout
    while time.time() < deadline:
        if proc.poll() is not None:
            raise RuntimeError(f"uvicorn 提前退出，code={proc.returncode}")
        try:
            status, body = call("GET", "/api/health")
            if status == 200 and body.get("ok"):
                print(f"服务器就绪：{body}")
                return
        except Exception:
            pass
        time.sleep(0.5)
    raise RuntimeError("服务器健康检查超时")


def main() -> int:
    if DB.exists():
        DB.unlink()
    env = dict(os.environ)
    env["WORKBENCH_DB"] = str(DB)
    proc = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", str(PORT)],
        cwd=str(BACKEND), env=env,
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
    )
    try:
        wait_health(proc)
        run_scenario()
    finally:
        proc.send_signal(signal.SIGTERM)
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()
        if failures:
            print("\n==== 失败明细（服务器日志尾部）====")
            if proc.stdout:
                try:
                    tail = proc.stdout.read()[-4000:]
                    print(tail)
                except Exception:
                    pass
        print(f"\n共 {checks} 项核验，失败 {len(failures)} 项")
        return 1 if failures else 0


def run_scenario() -> None:
    # ── A. 初始夹具：SW-605 整组已领受理号、未切换；SW-606 单台碰撞 ──
    _, health = call("GET", "/api/health")
    check("健康检查且模块数=21（含3个新模块）", health.get("modules") == 21, str(health))

    _, batches = call("GET", "/api/replacement/batches?keyword=SW-605")
    sw605 = next((b for b in batches["items"] if b["批次编号"] == "SW-605"), None)
    check("SW-605 批次存在", sw605 is not None)
    if sw605:
        check("SW-605 已领整组受理号 SL-20261204-605", sw605.get("受理号") == "SL-20261204-605", str(sw605.get("受理号")))
        check("SW-605 初始状态=已受理/办理中", sw605.get("status") == "已受理" and sw605.get("工作台状态") == "办理中",
              f"{sw605.get('status')}/{sw605.get('工作台状态')}")
        codes = [(l["旧设备编号"], l["新设备编号"], l["新机状态"]) for l in sw605["lines"]]
        check("SW-605 含 MD-610→MD-612(复校中) 与 MD-611→MD-613(已到场) 两行",
              ("MD-610", "MD-612", "复校中") in codes and ("MD-611", "MD-613", "已到场") in codes, str(codes))

    _, d606 = call("GET", "/api/replacement/batches/SW-606")
    sw606 = d606.get("batch") or {}
    check("SW-606 为单台批次且只换 MD-611→MD-614",
          sw606.get("受理号") == "SL-20261204-606" and len(sw606.get("lines", [])) == 1
          and sw606["lines"][0]["旧设备编号"] == "MD-611" and sw606["lines"][0]["新设备编号"] == "MD-614",
          str(sw606)[:300])

    _, points = call("GET", "/api/replacement/points")
    pmap = {p["测点编号"]: p for p in points["items"]}
    check("同名测位陷阱夹具：CD-601 与 CD-602 同名「后缘主裂缝位移测位」分属 HP-25001/HP-25002",
          pmap.get("CD-601", {}).get("测位名称") == "后缘主裂缝位移测位"
          and pmap.get("CD-602", {}).get("测位名称") == "后缘主裂缝位移测位"
          and pmap["CD-601"]["关联隐患点"] == "HP-25001" and pmap["CD-602"]["关联隐患点"] == "HP-25002",
          str([(p["测点编号"], p["测位名称"], p["关联隐患点"]) for p in points["items"]]))

    # ── B. 三类办不了的试转，必须明确是哪一台/哪个测位 ──
    _, r = call("POST", "/api/replacement/batches", {
        "测位名称": "后缘主裂缝位移测位",
        "items": [{"旧设备编号": "MD-610"}],
    })
    check("仅给同名测位名称→歧义拒绝并列出 CD-601/CD-602",
          r.get("ok") is False and r.get("code") == "AMBIGUOUS_POINT"
          and "CD-601" in r.get("message", "") and "CD-602" in r.get("message", ""), str(r)[:400])

    _, r = call("POST", "/api/replacement/batches", {
        "测点编号": "CD-602",
        "items": [{"旧设备编号": "MD-610"}],
    })
    check("把 CD-601 的 MD-610 转到另一隐患点同名测位→明确 MD-610 属 CD-601 办不了",
          r.get("ok") is False and r.get("code") == "DEVICE_POINT_MISMATCH"
          and "MD-610" in r.get("message", "") and "CD-601" in r.get("message", ""), str(r)[:400])

    _, r = call("POST", "/api/replacement/batches", {
        "测点编号": "CD-601",
        "items": [{"旧设备编号": "MD-25005"}],
    })
    check("已停用设备 MD-25005→明确该设备已停用办不了",
          r.get("ok") is False and r.get("code") == "DEVICE_STOPPED"
          and "MD-25005" in r.get("message", "") and "已停用" in r.get("message", ""), str(r)[:400])

    _, r = call("POST", "/api/replacement/batches", {
        "测点编号": "CD-601",
        "items": [{"旧设备编号": "MD-9999"}],
    })
    check("不存在设备 MD-9999→明确设备不存在",
          r.get("ok") is False and "MD-9999" in r.get("message", ""), str(r)[:300])

    _, r = call("POST", "/api/replacement/batches", {
        "批次编号": "SW-605", "测点编号": "CD-601",
        "items": [
            {"旧设备编号": "MD-610", "新设备编号": "MD-612"},
            {"旧设备编号": "MD-611", "新设备编号": "MD-613"},
        ],
    })
    _, blist = call("GET", "/api/replacement/batches")
    check("批次重投 SW-605→幂等回查、replayed、受理号不变、不新建批次",
          r.get("ok") is True and r.get("replayed") is True
          and r["batch"].get("受理号") == "SL-20261204-605" and blist["total"] == 2,
          f"replay={r.get('replayed')}, total={blist['total']}, msg={r.get('message')}")

    # ── C. SW-605 收到受理号后中断工作台；中断期间禁止确认 ──
    _, r = call("POST", "/api/replacement/batches/SW-605/interrupt", {"reason": "收到受理号后中断工作台"})
    check("中断 SW-605→工作台状态=已中断", r.get("ok") and r["batch"]["工作台状态"] == "已中断" and r["batch"]["status"] == "已中断",
          str(r)[:300])

    _, r = call("POST", "/api/replacement/batches/SW-605/confirm", {"effective_time": "2026-12-04 13:00"})
    check("中断状态下确认 SW-605→拒绝并提示先恢复",
          r.get("ok") is False and r.get("code") == "WORK_BENCH_INTERRUPTED" and "恢复" in r.get("message", ""),
          str(r)[:300])

    # ── D. 确认 SW-606 已到场并切换 MD-611（09:30 实际生效）──
    _, r = call("POST", "/api/replacement/batches/SW-606/confirm", {
        "effective_time": "2026-12-04 09:30", "remark": "确认 SW-606 已到场并要切换",
    })
    check("SW-606 确认→MD-611→MD-614 实际办成",
          r.get("ok") and len(r.get("completed", [])) == 1
          and r["completed"][0]["旧设备编号"] == "MD-611" and r["completed"][0]["新设备编号"] == "MD-614"
          and r["completed"][0]["生效起始时间"] == "2026-12-04 09:30"
          and r["batch"]["status"] == "已完成",
          str(r)[:500])

    _, d7 = call("GET", "/api/monitor_device/7")
    _, d10 = call("GET", "/api/monitor_device/10")
    check("联动设备档案：旧机 MD-611 已停用、新机 MD-614 正常运行",
          d7.get("status") == "已停用" and d10.get("status") == "正常运行",
          f"MD-611={d7.get('status')}, MD-614={d10.get('status')}")

    _, forms = call("GET", "/api/replacement/forms?point=CD-601")
    check("受理表落账 1 行有效对应 MD-611→MD-614",
          forms["total"] == 1 and forms["items"][0]["status"] == "有效"
          and forms["items"][0]["批次编号"] == "SW-606", str(forms)[:300])

    # ── E. 位移监测读受理表判定读数设备有效性 ──
    _, r1 = call("GET", "/api/replacement/resolve-device",
                 raw_query="point=CD-601&time=2026-12-04%2008:30&device=MD-611")
    check("08:30 的 MD-611 读数→受理表判定仍在旧机 MD-611 有效",
          r1.get("valid_device") == "MD-611" and r1.get("reported_device_valid") is True, str(r1)[:400])

    _, r2 = call("GET", "/api/replacement/resolve-device",
                 raw_query="device=MD-611&time=2026-12-04%2010:00")
    check("10:00 的 MD-611 读数→应在新机 MD-614 上有效",
          r2.get("valid_device") == "MD-614", str(r2)[:400])

    _, r3 = call("GET", "/api/replacement/resolve-device",
                 raw_query="point=CD-601&time=2026-12-04%2010:00&reported_device=MD-611")
    check("10:00 挂在 MD-611 的笔→reported_device_valid=false，依据 SW-606 受理号",
          r3.get("valid_device") == "MD-614" and r3.get("reported_device_valid") is False
          and (r3.get("correspondence") or {}).get("批次编号") == "SW-606", str(r3)[:500])

    _, r4 = call("GET", "/api/replacement/resolve-device",
                 raw_query="device=MD-614&time=2026-12-04%2010:00")
    check("MD-614 新设备读数→自身有效", r4.get("valid_device") == "MD-614", str(r4)[:300])

    # ── F. 补录交割前旧读数：锁定原设备/原时段，入旧设备迟报账 ──
    _, sup = call("POST", "/api/replacement/supplement-reading", {
        "设备编号": "MD-611", "采集时间": "2026-12-04 08:30",
        "水平位移": "6.8mm/d", "垂直位移": "-2.1mm/d", "方向角": "N52°E", "数据质量": "优良",
        "备注说明": "补到的 SW-606 交割前旧读数",
    })
    reading = sup.get("reading") or {}
    check("补录旧读数保留原设备 MD-611 与原采集时间 08:30，类别=旧设备迟报",
          sup.get("ok") and reading.get("关联设备") == "MD-611"
          and reading.get("采集时间") == "2026-12-04 08:30" and reading.get("入账类别") == "旧设备迟报"
          and (sup.get("attribution") or {}).get("valid_device") == "MD-611", str(sup)[:500])
    supp_id = reading.get("id")

    _, bad = call("POST", "/api/replacement/supplement-reading", {
        "设备编号": "MD-611", "采集时间": "2026-12-04 10:30",
        "水平位移": "1mm/d", "垂直位移": "0mm/d",
    })
    check("补录时间晚于切换生效→拒绝（该时段旧机已无效）",
          bad.get("ok") is False and bad.get("code") == "PERIOD_AFTER_SWITCH", str(bad)[:300])

    _, ledger = call("GET", "/api/replacement/ledger?point=CD-601")
    acc = ledger.get("accounts", {})
    old_late = acc.get("old_device_late", {})
    new_col = acc.get("new_device_collection", {})
    late_ids = {it.get("id") for it in old_late.get("items", [])}
    new_devs = {it.get("关联设备") for it in new_col.get("items", [])}
    check("分账：旧设备迟报账含种子迟报与本次补录",
          old_late.get("count", 0) >= 2 and supp_id in late_ids
          and all(it.get("关联设备") in ("MD-610", "MD-611") for it in old_late["items"]),
          f"late count={old_late.get('count')} ids={late_ids}")
    check("分账：新设备采集账含 MD-614 切换后首笔",
          new_col.get("count", 0) >= 1 and "MD-614" in new_devs, f"new devices={new_devs}")

    # ── G. 恢复 SW-605；确认时冲突裁决：办成的一台 vs 另一台等什么 ──
    _, r = call("POST", "/api/replacement/batches/SW-605/resume")
    check("恢复 SW-605→办理中", r.get("ok") and r["batch"]["工作台状态"] == "办理中", str(r)[:200])

    _, r = call("POST", "/api/replacement/batches/SW-605/confirm", {"effective_time": "2026-12-04 14:00"})
    results = {x["line_id"]: x for x in r.get("results", [])}
    l2 = results.get("SW-605-L2", {})
    l1 = results.get("SW-605-L1", {})
    msg = r.get("message", "")
    check("SW-605 确认裁决：MD-611 行冲突，在先由 SW-606 实际办成 MD-611→MD-614@09:30",
          r.get("ok") and l2.get("outcome") == "conflict"
          and (l2.get("winner") or {}).get("批次编号") == "SW-606"
          and (l2.get("winner") or {}).get("新设备编号") == "MD-614"
          and (l2.get("winner") or {}).get("生效起始时间") == "2026-12-04 09:30", str(r)[:600])
    check("SW-605 确认裁决：MD-610 行仍等 MD-612 复校",
          l1.get("outcome") == "waiting" and l1.get("reason") == "new_recalibrating"
          and "MD-612" in l1.get("wait_for", ""), str(l1))
    check("回执文本同时给出实际办成的一台(MD-611/SW-606)与另一台等待(MD-610/复校)",
          "MD-611" in msg and "SW-606" in msg and "MD-614" in msg
          and "MD-610" in msg and "MD-612" in msg and "复校" in msg, msg)

    _, r = call("POST", "/api/replacement/batches/SW-605/lines/SW-605-L1/readiness",
                {"ready": True, "note": "MD-612 复校完成，现场可切换"})
    check("MD-610 新仪器复校完成→行就绪（未办设备续作入口）",
          r.get("ok") and r["line"]["新机状态"] == "复校完成" and r["line"]["行状态"] == "待切换", str(r)[:300])

    _, r = call("POST", "/api/replacement/batches/SW-605/confirm", {
        "effective_time": "2026-12-04 15:20", "line_ids": ["SW-605-L1"],
    })
    check("续作 SW-605 的 MD-610 行→MD-610→MD-612 于 15:20 办成",
          r.get("ok") and len(r.get("completed", [])) == 1
          and r["completed"][0]["旧设备编号"] == "MD-610" and r["completed"][0]["新设备编号"] == "MD-612"
          and r["completed"][0]["生效起始时间"] == "2026-12-04 15:20"
          and r["batch"]["status"] == "部分移交", str(r)[:500])

    _, d6 = call("GET", "/api/monitor_device/6")
    _, d8 = call("GET", "/api/monitor_device/8")
    check("联动：MD-610 旧机停用、MD-612 新机正常运行",
          d6.get("status") == "已停用" and d8.get("status") == "正常运行",
          f"MD-610={d6.get('status')}, MD-612={d8.get('status')}")

    # ── H. 同一测点哪笔真正生效 + 全时段归属回查 ──
    _, forms = call("GET", "/api/replacement/forms?point=CD-601")
    pairs = sorted((h["旧设备编号"], h["新设备编号"], h["批次编号"], h["生效起始时间"]) for h in forms["items"])
    check("受理表最终只有两组有效对应且无 MD-611→MD-613 重复移交",
          forms["total"] == 2 and ("MD-611", "MD-614", "SW-606", "2026-12-04 09:30") in pairs
          and ("MD-610", "MD-612", "SW-605", "2026-12-04 15:20") in pairs
          and not any(p[0] == "MD-611" and p[2] == "SW-605" for p in pairs), str(pairs))

    for t, dev, expect in [
        ("2026-12-04 08:00", "MD-610", "MD-610"),
        ("2026-12-04 08:00", "MD-611", "MD-611"),
        ("2026-12-04 10:00", "MD-610", "MD-610"),
        ("2026-12-04 10:00", "MD-611", "MD-614"),
        ("2026-12-04 16:00", "MD-610", "MD-612"),
        ("2026-12-04 16:00", "MD-611", "MD-614"),
    ]:
        _, rr = call("GET", "/api/replacement/resolve-device",
                     raw_query=f"device={dev}&time={t.replace(' ', '%20')}")
        check(f"时段归属 {t} {dev}→有效设备 {expect}", rr.get("valid_device") == expect, str(rr)[:250])

    _, detail = call("GET", "/api/replacement/points/CD-601")
    dd = detail
    dev_codes = {d["设备编号"] for d in dd.get("devices", [])}
    batch_codes = {b["批次编号"] for b in dd.get("batches", [])}
    check("测点详情按测点关联：设备/批次/受理表/位移/时间线齐全，原测位资料可回查",
          {"MD-610", "MD-611", "MD-612", "MD-613", "MD-614"} <= dev_codes
          and {"SW-605", "SW-606"} <= batch_codes
          and len(dd.get("forms", [])) == 2 and len(dd.get("readings", [])) >= 7
          and len(dd.get("timeline", [])) >= 5,
          f"devices={dev_codes}, batches={batch_codes}, readings={len(dd.get('readings', []))}, timeline={len(dd.get('timeline', []))}")

    _, chain = call("GET", "/api/chain/hazard_point/HP-25001")
    rel = chain.get("related_data", {})
    chain_devs = {d["设备编号"] for d in rel.get("monitor_device", [])}
    chain_disp_devs = {d["关联设备"] for d in rel.get("displacement_data", [])}
    check("隐患点数据链路也按关联隐患点聚合到新机/旧机与位移",
          {"MD-610", "MD-611", "MD-614"} <= chain_devs and "MD-611" in chain_disp_devs
          and "MD-614" in chain_disp_devs, f"devs={chain_devs}")

    _, r = call("POST", "/api/replacement/batches", {
        "批次编号": "SW-605", "测点编号": "CD-601",
        "items": [{"旧设备编号": "MD-610", "新设备编号": "MD-612"}],
    })
    _, f605 = call("GET", "/api/replacement/forms?batch=SW-605")
    check("再次重投 SW-605 仍幂等，SW-605 受理表只有 MD-610 一行（冲突行未新建）",
          r.get("replayed") is True and f605["total"] == 1 and f605["items"][0]["旧设备编号"] == "MD-610",
          f"replayed={r.get('replayed')}, forms={f605['total']}")

    # ── I. 通用模块接口兼容（含原先动作回执 ok 变量问题）──
    q = urllib.parse.urlencode({"批次编号": "SW-605"})
    _, gb = call("GET", f"/api/replacement_batch?{q}")
    check("通用模块列表 /api/replacement_batch 可按批次编号过滤",
          gb.get("total", 0) >= 1 and gb["items"][0]["批次编号"] == "SW-605", str(gb)[:200])

    _, ga = call("POST", "/api/replacement_batch/1/actions", {"action": "受理"})
    check("通用动作接口对 SW-605 受理幂等成功（ActionResult.ok 正确）",
          ga.get("ok") is True and "SL-20261204-605" in ga.get("message", ""), str(ga)[:300])

    _, ga2 = call("POST", "/api/monitor_device/4/actions", {"action": "安装注册"})
    check("既有监测设备动作接口（安装注册）正常返回 ok", ga2.get("ok") is True, str(ga2)[:300])

    # ── J. 独立点位上的“一批两行：一台办成、一台等复校”通用裁决 ──
    _, rp = call("POST", "/api/measure_point", {"values": {
        "测点编号": "CD-700", "测位名称": "复测裁决点位", "关联隐患点": "HP-25003", "监测类型": "位移监测"}})
    check("通用登记新测点 CD-700", rp.get("ok") is True, str(rp)[:200])
    for code in ("MD-700", "MD-701"):
        _, rd = call("POST", "/api/monitor_device", {"values": {
            "设备编号": code, "设备类型": "GNSS位移计", "安装位置": f"CD-700 {code}",
            "关联隐患点": "HP-25003", "测点编号": "CD-700"}})
        check(f"通用登记旧设备 {code}", rd.get("ok") is True, str(rd)[:200])

    _, r = call("POST", "/api/replacement/batches", {
        "批次编号": "SW-700", "测点编号": "CD-700", "auto_accept": True,
        "items": [
            {"旧设备编号": "MD-700", "新机状态": "已到场"},
            {"旧设备编号": "MD-701", "新机状态": "复校中"},
        ],
    })
    check("SW-700 建批并自动受理", r.get("ok") and r["batch"].get("受理号"), str(r)[:300])
    _, r = call("POST", "/api/replacement/batches/SW-700/confirm", {"effective_time": "2026-12-04 16:00"})
    check("整批确认返回：实际办成 1 台(MD-700)，另一台 MD-701 仍等新仪器复校",
          r.get("ok") and len(r.get("completed", [])) == 1 and r["completed"][0]["旧设备编号"] == "MD-700"
          and len(r.get("waiting", [])) == 1 and r["waiting"][0]["旧设备编号"] == "MD-701"
          and "实际办成 1 台" in r.get("message", "") and "MD-701" in r.get("message", "") and "复校" in r.get("message", ""),
          str(r)[:700])

    _, ov = call("GET", "/api/replacement/overview")
    pending_devices = {(p["batch"], p["device"]) for p in ov.get("pending_lines", [])}
    check("工作台总览：3 组有效对应，待办行保留 SW-605/MD-611 冲突与 SW-700/MD-701 复校",
          ov.get("effective_correspondences") == 3
          and ("SW-605", "MD-611") in pending_devices and ("SW-700", "MD-701") in pending_devices,
          f"ov={ov}")


if __name__ == "__main__":
    sys.exit(main())

# -*- coding: utf-8 -*-
"""check_seeds.py CLI 入口测试（mock check_all，不联网）。

workflow `seed-health` 直接跑 `python check_seeds.py`，它的退出码就是
「异常即失败通知」的唯一信号——这里锁住 exit code 与配置转发。
"""

import io
import os
import sys
import unittest
from contextlib import redirect_stdout
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import check_seeds  # noqa: E402
from screener.seed_health import SourceHealth  # noqa: E402


def _ok(name="a"):
    return SourceHealth(name, "u", "alive", "2/2 行匹配", 2, 2)


def _dead(name="b"):
    return SourceHealth(name, "u", "dead", "请求失败或超时（已试 3 次：HTTP 429）")


class TestCheckSeedsMain(unittest.TestCase):
    def test_all_alive_returns_0(self):
        with mock.patch.object(check_seeds, "check_all",
                               return_value=[_ok()]), \
                redirect_stdout(io.StringIO()):
            self.assertEqual(check_seeds.main(), 0)

    def test_any_bad_returns_1(self):
        with mock.patch.object(check_seeds, "check_all",
                               return_value=[_ok(), _dead()]), \
                redirect_stdout(io.StringIO()):
            self.assertEqual(check_seeds.main(), 1)

    def test_forwards_config(self):
        """新增的 retries / retry_delay 必须从 config 转发到 check_all。"""
        cfg = check_seeds.config.DEFAULT_CONFIG
        with mock.patch.object(check_seeds, "check_all",
                               return_value=[_ok()]) as m, \
                redirect_stdout(io.StringIO()):
            check_seeds.main()
        args, kwargs = m.call_args
        self.assertEqual(args[0], cfg["seed_sources"])
        self.assertEqual(args[1], cfg["seed_check_timeout"])
        self.assertEqual(args[2], cfg["seed_check_sample_lines"])
        self.assertEqual(kwargs["retries"], cfg["seed_check_retries"])
        self.assertEqual(kwargs["retry_delay"],
                         cfg["seed_check_retry_delay"])

    def test_prints_report(self):
        buf = io.StringIO()
        with mock.patch.object(check_seeds, "check_all",
                               return_value=[_ok(), _dead()]), \
                redirect_stdout(buf):
            check_seeds.main()
        out = buf.getvalue()
        self.assertIn("# 源健康检查报告", out)
        self.assertIn("存活 1，异常 1", out)
        self.assertIn("[dead]", out)


if __name__ == "__main__":
    unittest.main()

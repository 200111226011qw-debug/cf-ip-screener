# -*- coding: utf-8 -*-
"""种子源健康检查模块测试（纯函数，monkeypatch _fetch_head，不联网）。"""

import unittest
from unittest import mock

from screener import seed_health
from screener.seed_health import (SourceHealth, check_all, check_source,
                                  format_report)


def _patch_fetch(result):
    """把 _fetch_head 换成返回固定 (text, err) 或 side_effect 列表。"""
    if isinstance(result, list):
        return mock.patch.object(
            seed_health, "_fetch_head", side_effect=result)
    return mock.patch.object(
        seed_health, "_fetch_head",
        side_effect=lambda url, timeout: result)


def _src(fmt="ip_port"):
    return {"name": "x", "url": "u", "expected_format": fmt}


class TestSniffFormat(unittest.TestCase):
    def test_ip_port_ok(self):
        text = "104.16.1.1:443#US\n104.16.2.2:8443#HK\n"
        matched, ok, total = seed_health._sniff_format(
            text, "ip_port", 20)
        self.assertTrue(matched)
        self.assertEqual(ok, 2)
        self.assertEqual(total, 2)

    def test_ipv6_bracket_port(self):
        text = "[2606:4700:3037:e1:a64b:6580:941f:e09]:80#JP\n"
        matched, ok, total = seed_health._sniff_format(
            text, "ip_port", 20)
        self.assertTrue(matched)
        self.assertEqual(ok, 1)

    def test_cidr_ok(self):
        text = "173.245.48.0/20\n103.21.244.0/22\n"
        matched, ok, _ = seed_health._sniff_format(text, "cidr", 20)
        self.assertTrue(matched)
        self.assertEqual(ok, 2)

    def test_cidr_bare_ip_fallback(self):
        text = "104.16.1.1\n172.67.2.2\n"
        matched, ok, _ = seed_health._sniff_format(text, "cidr", 20)
        self.assertTrue(matched)
        self.assertEqual(ok, 2)

    def test_html_flagged(self):
        text = "<!DOCTYPE html><html><body>hello</body></html>\n"
        matched, ok, total = seed_health._sniff_format(text, "ip_port", 20)
        self.assertFalse(matched)
        self.assertEqual(ok, 0)
        self.assertGreater(total, 0)

    def test_format_mismatch(self):
        # 期望 ip_port，实际全是裸 CIDR
        text = "173.245.48.0/20\n103.21.244.0/22\n"
        matched, ok, _ = seed_health._sniff_format(text, "ip_port", 20)
        self.assertFalse(matched)
        self.assertEqual(ok, 0)

    def test_text_only_accepts_anything(self):
        text = "随便什么非空内容\n"
        matched, ok, _ = seed_health._sniff_format(text, "text_only", 20)
        self.assertTrue(matched)
        self.assertEqual(ok, 1)

    def test_empty_text(self):
        matched, ok, total = seed_health._sniff_format("", "ip_port", 20)
        self.assertFalse(matched)
        self.assertEqual(ok, 0)
        self.assertEqual(total, 0)


class TestCheckSource(unittest.TestCase):
    def test_alive(self):
        with _patch_fetch(("104.16.1.1:443\n104.16.2.2:8443\n", None)):
            r = check_source(_src(), 15, 20)
        self.assertEqual(r.status, "alive")
        self.assertEqual(r.sample_ok, 2)
        self.assertEqual(r.detail, "2/2 行匹配")  # 无重试时无后缀

    def test_dead(self):
        err = (True, "TimeoutError: timed out")
        with _patch_fetch((None, err)):
            r = check_source(_src(), 15, 20, retry_delay=0)
        self.assertEqual(r.status, "dead")
        self.assertIn("超时", r.detail)
        self.assertIn("已试 3 次", r.detail)
        self.assertIn("TimeoutError", r.detail)

    def test_html_returned(self):
        with _patch_fetch(
                ("<!DOCTYPE html><html><body>404</body></html>", None)):
            r = check_source(_src(), 15, 20)
        self.assertEqual(r.status, "html_returned")

    def test_format_changed(self):
        with _patch_fetch(("173.245.48.0/20\n", None)):
            r = check_source(_src(), 15, 20)
        self.assertEqual(r.status, "format_changed")
        self.assertIn("ip_port", r.detail)

    def test_text_only_alive(self):
        with _patch_fetch(("非 HTML 文本\n", None)):
            r = check_source(_src("text_only"), 15, 20)
        self.assertEqual(r.status, "alive")


class TestRetry(unittest.TestCase):
    def test_transient_then_alive(self):
        """瞬时失败一次后恢复 → alive，且备注重试次数。"""
        seq = [(None, (True, "URLError: connection reset")),
               ("104.16.1.1:443\n", None)]
        with _patch_fetch(seq) as p:
            r = check_source(_src(), 15, 20, retries=2, retry_delay=0)
        self.assertEqual(r.status, "alive")
        self.assertEqual(p.call_count, 2)
        self.assertIn("重试 1 次后成功", r.detail)

    def test_permanent_error_not_retried(self):
        """404 等永久错误不重试，一次即判 dead 并带状态码。"""
        seq = [(None, (False, "HTTP 404"))] * 5
        with _patch_fetch(seq) as p:
            r = check_source(_src(), 15, 20, retries=2, retry_delay=0)
        self.assertEqual(r.status, "dead")
        self.assertEqual(p.call_count, 1)
        self.assertIn("HTTP 404", r.detail)
        self.assertNotIn("已试", r.detail)

    def test_transient_exhausted(self):
        """瞬时失败重试耗尽 → dead，detail 带次数与最后原因。"""
        err = (True, "HTTP 429")
        with _patch_fetch((None, err)) as p:
            r = check_source(_src(), 15, 20, retries=2, retry_delay=0)
        self.assertEqual(r.status, "dead")
        self.assertEqual(p.call_count, 3)
        self.assertIn("已试 3 次", r.detail)
        self.assertIn("HTTP 429", r.detail)

    def test_retries_zero_means_single_attempt(self):
        with _patch_fetch((None, (True, "HTTP 503"))) as p:
            r = check_source(_src(), 15, 20, retries=0, retry_delay=0)
        self.assertEqual(r.status, "dead")
        self.assertEqual(p.call_count, 1)

    def test_backoff_sequence(self):
        """退避为 retry_delay × 2^n：1s、2s。"""
        with _patch_fetch((None, (True, "HTTP 503"))) as p, \
                mock.patch.object(seed_health.time, "sleep") as sl:
            check_source(_src(), 15, 20, retries=2, retry_delay=1.0)
        self.assertEqual(p.call_count, 3)
        self.assertEqual([c.args[0] for c in sl.call_args_list], [1.0, 2.0])


class TestFetchHeadClassification(unittest.TestCase):
    def _raise(self, exc):
        return mock.patch.object(
            seed_health.urllib.request, "urlopen", side_effect=exc)

    def test_http_404_permanent(self):
        e = seed_health.urllib.error.HTTPError("http://x", 404, "Not Found",
                                               {}, None)
        with self._raise(e):
            text, err = seed_health._fetch_head("http://x", 5)
        self.assertIsNone(text)
        self.assertEqual(err, (False, "HTTP 404"))

    def test_http_429_retryable(self):
        e = seed_health.urllib.error.HTTPError("http://x", 429, "Too Many",
                                               {}, None)
        with self._raise(e):
            text, err = seed_health._fetch_head("http://x", 5)
        self.assertEqual(err, (True, "HTTP 429"))

    def test_urlerror_retryable(self):
        e = seed_health.urllib.error.URLError("connection reset")
        with self._raise(e):
            text, err = seed_health._fetch_head("http://x", 5)
        self.assertIsNone(text)
        self.assertTrue(err[0])
        self.assertIn("URLError", err[1])
        self.assertIn("connection reset", err[1])

    def test_ok_returns_text_no_error(self):
        class _Resp:
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def read(self, n):
                return b"1.1.1.0/24\n"

        with mock.patch.object(seed_health.urllib.request, "urlopen",
                               return_value=_Resp()):
            text, err = seed_health._fetch_head("http://x", 5)
        self.assertEqual(text, "1.1.1.0/24\n")
        self.assertIsNone(err)


class TestCheckAllAndReport(unittest.TestCase):
    def test_check_all_mixes(self):
        with _patch_fetch(("1.1.1.1:443\n", None)):
            results = check_all(
                [{"name": "a", "url": "u1", "expected_format": "ip_port"},
                 {"name": "b", "url": "u2", "expected_format": "ip_port"}],
                15, 20)
        self.assertEqual(len(results), 2)
        self.assertTrue(all(r.status == "alive" for r in results))

    def test_check_all_forwards_retries(self):
        with _patch_fetch((None, (True, "HTTP 503"))) as p:
            results = check_all(
                [{"name": "a", "url": "u1", "expected_format": "ip_port"}],
                15, 20, retries=1, retry_delay=0)
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0].status, "dead")
        self.assertEqual(p.call_count, 2)

    def test_report_counts_and_sections(self):
        results = [
            SourceHealth("a", "u1", "alive", "2/2 行匹配", 2, 2),
            SourceHealth("b", "u2", "dead", "请求失败或超时"),
            SourceHealth("c", "u3", "format_changed", "格式不符预期 ip_port"),
        ]
        report = format_report(results)
        self.assertIn("总计 3 源，存活 1，异常 2", report)
        self.assertIn("## 异常源", report)
        self.assertIn("[dead] b: 请求失败或超时", report)
        self.assertIn("[format_changed] c: 格式不符预期 ip_port", report)
        self.assertIn("## 存活源", report)
        self.assertIn("- a: 2/2 行匹配", report)


if __name__ == "__main__":
    unittest.main()

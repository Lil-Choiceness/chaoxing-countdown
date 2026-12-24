# -*- coding: utf-8 -*-
"""vendor/xuexitong_client.py 纯解析函数的离线单测（stdlib unittest，禁止联网）。

只测纯函数：不实例化 ChaoxingClient、不发任何 HTTP 请求。
假 HTML 按真实页面结构手工构造，覆盖学习通常见的几种字段布局。

运行：
    D:\\chaoxing\\.venv\\Scripts\\python.exe -m unittest tests.test_parsers -v
"""
from __future__ import annotations

import sys
import unittest
from datetime import date, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from vendor.xuexitong_client import (  # noqa: E402
    hidden_value,
    is_homework_pending,
    nearest_datetime_for,
    parse_courses,
    parse_homework_detail,
    strip_tags,
)

# ---------------------------------------------------------------- 假数据

COURSELIST_HTML = """
<!DOCTYPE html>
<html><head><meta charset="utf-8"><title>我的课程</title></head>
<body>
<div class="course-list">
  <div class="course-item" id="course_210000001_30000001">
    <a class="course-cover" target="_blank"
       href="https://mooc2-ans.chaoxing.com/visit/stucoursemiddle?courseid=210000001&clazzid=30000001&cpi=100001">
      <img src="cover1.jpg" alt="">
    </a>
    <div class="course-info">
      <span class="course-name" title="高等数学（下）">高等数学（下）</span>
      <p class="line2 color3" title="张伟">张伟</p>
      <p class="line1 color2" title="示例大学">示例大学</p>
    </div>
  </div>
  <div class="course-item" id="course_210000002_30000002">
    <a class="course-cover" target="_blank"
       href="https://mooc2-ans.chaoxing.com/visit/stucoursemiddle?courseid=210000002&clazzid=30000002&cpi=100002">
      <img src="cover2.jpg" alt="">
    </a>
    <div class="course-info">
      <span class="course-name" title="大学英语（三）">大学英语（三）</span>
      <p class="line2 color3" title="李娜">李娜</p>
      <p class="line1 color2" title="示例大学">示例大学</p>
    </div>
  </div>
</div>
<!-- 同一门课在“最近访问”里又出现一次，应被 (courseid, clazzid, cpi) 去重 -->
<div class="recent">
  <a href="https://mooc2-ans.chaoxing.com/visit/stucoursemiddle?courseid=210000001&clazzid=30000001&cpi=100001">
    <span class="course-name" title="高等数学（下）">高等数学（下）</span>
    <p class="line2 color3" title="张伟">张伟</p>
  </a>
</div>
</body></html>
"""

# 旧版页面：没有 course-name title，用 overHidden2 兜底老师名；课程名含 HTML 实体
COURSELIST_LEGACY_HTML = """
<div class="course-item">
  <a href="https://mooc1.chaoxing.com/visit/stucoursemiddle?courseid=9001&clazzid=8001&cpi=7001"></a>
  <span class="course-name" title="概率论 &amp; 数理统计">概率论 &amp; 数理统计</span>
  <p class="overHidden2">王强</p>
</div>
"""

DETAIL_HTML = """
<!DOCTYPE html>
<html><head><meta charset="utf-8"><title>作业详情</title></head>
<body>
<div class="page-head">作业详情</div>
<div class="work-title">实验4 整体调试实验报告</div>
<div class="meta">
  <span>题量: 1</span>
  <span>满分: 100</span>
</div>
<div class="time">作答时间: 06-21 18:51 至 07-01 18:51</div>
<div class="analysis"><script>var _hmt = [];</script>智能分析 68 分</div>
</body></html>
"""

# 没有"作答时间"（截止未知）的详情页，解析器不能崩
DETAIL_NO_DEADLINE_HTML = """
<!DOCTYPE html>
<html><head><title>作业详情</title></head>
<body>
<div>作业详情</div>
<div>课后练习：矩阵</div>
<div>题量: 5</div>
<div>满分: 50</div>
<div>暂无作答时间限制</div>
</body></html>
"""

# 只有"得分"没有"智能分析"的旧版详情页
DETAIL_SCORE_LEGACY_HTML = """
<div>作业详情</div>
<div>第二次作业</div>
<div>题量：3</div>
<div>满分：30</div>
<div>作答时间：11-01 08:00 至 11-20 23:59</div>
<div>得分：25.5 分</div>
"""


# ---------------------------------------------------------------- parse_courses

class TestParseCourses(unittest.TestCase):
    """课程列表：2 门课 / course-name title / 老师 line2 color3 / 去重。"""

    def test_two_courses(self):
        courses = parse_courses(COURSELIST_HTML)
        self.assertEqual(len(courses), 2, f"应解析出 2 门课，实际: {courses}")
        self.assertEqual([c["name"] for c in courses],
                         ["高等数学（下）", "大学英语（三）"])
        self.assertEqual([c["teacher"] for c in courses], ["张伟", "李娜"])

    def test_course_ids(self):
        courses = parse_courses(COURSELIST_HTML)
        self.assertEqual(courses[0]["courseid"], "210000001")
        self.assertEqual(courses[0]["clazzid"], "30000001")
        self.assertEqual(courses[0]["cpi"], "100001")
        self.assertEqual(courses[1]["courseid"], "210000002")

    def test_teacher_not_school(self):
        """老师取 line2 color3，不能把 line1 color2 的学校名当老师。"""
        courses = parse_courses(COURSELIST_HTML)
        self.assertNotIn("示例大学", [c["teacher"] for c in courses])

    def test_dedup_same_course(self):
        """同一 (courseid, clazzid, cpi) 出现多次只保留一条。"""
        courses = parse_courses(COURSELIST_HTML)
        keys = [(c["courseid"], c["clazzid"], c["cpi"]) for c in courses]
        self.assertEqual(len(keys), len(set(keys)), f"课程未去重: {keys}")
        self.assertEqual(len(courses), 2)

    def test_empty_html(self):
        self.assertEqual(parse_courses(""), [])
        self.assertEqual(parse_courses("<html><body>没有课程</body></html>"), [])

    def test_legacy_overhidden2_teacher_and_unescape(self):
        """旧版页面用 overHidden2 兜底老师名，课程名中的 &amp; 要还原。"""
        courses = parse_courses(COURSELIST_LEGACY_HTML)
        self.assertEqual(len(courses), 1)
        self.assertEqual(courses[0]["name"], "概率论 & 数理统计")
        self.assertEqual(courses[0]["teacher"], "王强")


# ---------------------------------------------------------------- parse_homework_detail

class TestParseHomeworkDetail(unittest.TestCase):
    """作业详情：题量 / 满分 / 作答时间区间 / 智能分析分数。"""

    def test_fields(self):
        info = parse_homework_detail(DETAIL_HTML)
        self.assertEqual(info["title"], "实验4 整体调试实验报告")
        self.assertEqual(info["question_count"], 1)
        self.assertEqual(info["full_score"], 100)
        self.assertEqual(info["start_time"], "06-21 18:51")
        self.assertEqual(info["deadline"], "07-01 18:51")
        self.assertEqual(info["score"], "68")

    def test_no_deadline_is_none_and_not_crash(self):
        """没有作答时间信息时 deadline/start_time 为 None，其余照常解析。"""
        info = parse_homework_detail(DETAIL_NO_DEADLINE_HTML)
        self.assertIsNone(info["deadline"])
        self.assertIsNone(info["start_time"])
        self.assertIsNone(info["score"])
        self.assertEqual(info["title"], "课后练习：矩阵")
        self.assertEqual(info["question_count"], 5)
        self.assertEqual(info["full_score"], 50)

    def test_legacy_score_keyword_and_fullwidth_colon(self):
        info = parse_homework_detail(DETAIL_SCORE_LEGACY_HTML)
        self.assertEqual(info["title"], "第二次作业")
        self.assertEqual(info["question_count"], 3)
        self.assertEqual(info["full_score"], 30)
        self.assertEqual(info["start_time"], "11-01 08:00")
        self.assertEqual(info["deadline"], "11-20 23:59")
        self.assertEqual(info["score"], "25.5")

    def test_garbage_input(self):
        info = parse_homework_detail("")
        self.assertIsNone(info["title"])
        self.assertIsNone(info["deadline"])
        info = parse_homework_detail("<html><body>登录失效</body></html>")
        self.assertIsNone(info["deadline"])


# ---------------------------------------------------------------- hidden_value

class TestHiddenValue(unittest.TestCase):
    """页面隐藏 input 的 value 提取。"""

    def test_standard_order(self):
        html = '<input type="hidden" id="courseId" name="courseId" value="210000001">'
        self.assertEqual(hidden_value(html, "courseId"), "210000001")

    def test_value_before_id(self):
        html = '<input type="hidden" value="token-abc" id="token" />'
        self.assertEqual(hidden_value(html, "token"), "token-abc")

    def test_missing_returns_empty(self):
        self.assertEqual(hidden_value("<div>no input</div>", "courseId"), "")
        self.assertEqual(hidden_value("", "courseId"), "")

    def test_empty_value(self):
        html = '<input type="hidden" id="enc" value="">'
        self.assertEqual(hidden_value(html, "enc"), "")

    def test_special_chars_in_value(self):
        html = '<input type="hidden" id="url" value="https://mooc1.chaoxing.com/x?a=1&amp;b=2">'
        # 注意：hidden_value 只做正则提取、不做 HTML 实体反转义（与 vendor 实现一致）
        self.assertEqual(hidden_value(html, "url"),
                         "https://mooc1.chaoxing.com/x?a=1&amp;b=2")


# ---------------------------------------------------------------- nearest_datetime_for

class TestNearestDatetimeFor(unittest.TestCase):
    """只有 MM-DD HH:MM 的截止时间补年份，跨年要选最近的年份。"""

    def test_same_year(self):
        got = nearest_datetime_for("03-15 12:30", date(2026, 3, 1))
        self.assertEqual(got, datetime(2026, 3, 15, 12, 30))
        self.assertIsNone(got.tzinfo)

    def test_cross_year_forward(self):
        """12-30 的今天看 01-02：应补成明年（最近）。"""
        got = nearest_datetime_for("01-02 18:00", date(2025, 12, 30))
        self.assertEqual(got, datetime(2026, 1, 2, 18, 0))

    def test_cross_year_backward(self):
        """01-02 的今天看 12-30：应补成去年（最近）。"""
        got = nearest_datetime_for("12-30 18:00", date(2026, 1, 2))
        self.assertEqual(got, datetime(2025, 12, 30, 18, 0))

    def test_year_boundary_pick_nearest(self):
        """12-31 今天看 12-31：今年只差 1 天，不应跳到明年。"""
        got = nearest_datetime_for("12-31 23:59", date(2025, 12, 30))
        self.assertEqual(got, datetime(2025, 12, 31, 23, 59))

    def test_invalid_returns_none(self):
        today = date(2026, 3, 1)
        for bad in ("", "无", "2026-03-15", "02-30 10:00", "13-45 99:99"):
            self.assertIsNone(nearest_datetime_for(bad, today), f"输入 {bad!r} 应返回 None")

    def test_single_digit_fields(self):
        got = nearest_datetime_for("6-21 8:05", date(2026, 6, 1))
        self.assertEqual(got, datetime(2026, 6, 21, 8, 5))


# ---------------------------------------------------------------- is_homework_pending

class TestIsHomeworkPending(unittest.TestCase):
    """完成态判断：待提交/未提交/空算待办；已完成/已提交/待批阅不算。"""

    def test_pending_statuses(self):
        for status in ("待提交", "未提交", "进行中", "已截止", "  待提交  ", "", None):
            self.assertTrue(is_homework_pending(status), f"{status!r} 应视为未完成")

    def test_done_statuses(self):
        for status in ("已完成", "已提交", "待批阅", "已批阅", "已批改"):
            self.assertFalse(is_homework_pending(status), f"{status!r} 不应再倒计时")


# ---------------------------------------------------------------- 附带：strip_tags

class TestStripTags(unittest.TestCase):
    """parse_homework_detail 依赖的重文本清洗。"""

    def test_removes_tags_scripts_entities(self):
        html = "<div>题量: 1</div><script>var a=1;</script><b>满分&amp;及格</b>"
        self.assertEqual(strip_tags(html), "题量: 1 满分&及格")

    def test_collapses_whitespace(self):
        self.assertEqual(strip_tags("<div>  a\n\n   b  </div>"), "a b")


if __name__ == "__main__":
    unittest.main(verbosity=2)

# -*- coding: utf-8 -*-
"""真实数据控制器：学习通登录、扫描未交作业、结果落盘（供 UI 直接调用）。

依赖 vendor/xuexitong_client.py 的只读接口；所有公开方法都不向外抛异常，
scan() 无论如何都返回 ScanResult，便于工作线程直接使用。
"""
from __future__ import annotations

import json
import os
import sys
import time
from typing import Callable, Optional

from core import cache as cache_mod
from core import credentials as cred_mod
from core import qrlog as qrlog_mod
from core import qrlogin as qr_mod
from core import settings as settings_mod
from core.models import (
    QR_CONFIRMED,
    QR_ERROR,
    Assignment,
    Controller,
    LoginState,
    QrCode,
    QrStatus,
    ScanProgress,
    ScanResult,
    make_uid,
    now_cn,
)

# vendor/ 没有 __init__.py（不是标准包）：先按命名空间包导入，失败再把目录塞进 sys.path
try:
    from vendor.xuexitong_client import (
        ChaoxingClient,
        is_homework_pending,
        nearest_datetime_for,
        parse_homework_detail,
    )
except ImportError:  # pragma: no cover - 仅在直接运行 core/service.py 等场景触发
    _VENDOR_DIR = os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "vendor")
    if _VENDOR_DIR not in sys.path:
        sys.path.insert(0, _VENDOR_DIR)
    from xuexitong_client import (  # type: ignore[no-redef]
        ChaoxingClient,
        is_homework_pending,
        nearest_datetime_for,
        parse_homework_detail,
    )

__all__ = ["ChaoxingController", "COURSE_LIMIT", "DETAIL_LIMIT"]

COURSE_LIMIT = 40          # 单次扫描最多课程数
DETAIL_LIMIT = 80          # 单次扫描最多详情请求数
COURSE_SLEEP = 0.8         # 课程之间的节流（秒）
DETAIL_SLEEP = 0.3         # 详情请求之间的节流（秒）
COOKIE_FILENAME = "session_cookies.json"

_NETWORK_HINTS = ("timeout", "timed out", "connection", "network", "proxy",
                  "ssl", "max retries", "httpsconnectionpool", "connect")


# ---------------------------------------------------------------- 文案/乱码工具

def _cjk_count(text: str) -> int:
    """统计中文汉字个数（用于判断乱码修复是否有效）。"""
    return sum(1 for ch in text if "\u4e00" <= ch <= "\u9fff")


def _repair_text(value) -> str:
    """尽力修复乱码：学习通偶尔把 GBK/UTF-8 文本按错误编码塞进响应。

    只尝试常见的「字节被误解码」组合，修复后中文更多才采用，否则保持原样。
    """
    text = str(value or "").strip()
    if not text:
        return ""
    combos = (("latin-1", "utf-8"), ("cp1252", "utf-8"), ("gbk", "utf-8"),
              ("latin-1", "gbk"), ("cp1252", "gbk"))
    best = text
    best_score = _cjk_count(best)
    for _ in range(2):   # 最多修两轮（二次误解码偶尔能救回来）
        changed = False
        for src, dst in combos:
            try:
                cand = best.encode(src).decode(dst)
            except (UnicodeEncodeError, UnicodeDecodeError):
                continue
            score = _cjk_count(cand)
            if score > best_score:
                best, best_score = cand, score
                changed = True
        if not changed:
            break
    return best.replace("\ufffd", "").strip()


def _is_antispider_text(value) -> bool:
    """响应/异常文本是否指向学习通 9010 反爬拦截。"""
    text = _repair_text(value).lower()
    return "9010" in text or "antispider" in text or "反爬" in text


def _clean_field(value) -> str:
    """资料字段清洗：占位符 "?" 视为空。"""
    text = _repair_text(value)
    return "" if text in ("?", "None", "null") else text


def _friendly_login_error(value) -> str:
    """把登录失败响应（可能是乱码）翻成人话，绝不把原始乱码丢给用户。"""
    text = _repair_text(value)
    low = text.lower()
    if not text:
        return "登录失败：账号或密码错误，或需要验证码"
    if ("验证码" in text or "身份验证" in text or "滑块" in text
            or "captcha" in low or "validate" in low):
        return "登录需要验证码/身份验证，请先在浏览器打开学习通完成验证后再试"
    if any(k in low for k in _NETWORK_HINTS):
        return "网络连接失败，请检查网络后重试"
    if "频繁" in text or "限制" in text or "锁定" in text or "冻结" in text:
        return "登录尝试过于频繁，请稍后再试"
    if "用户名" in text or "账号" in text or (
            "密码" in text and ("错误" in text or "不正确" in text or "无效" in text)):
        return "账号或密码错误，请检查后重试"
    # 兜底：无论编码/内容多奇怪，都给用户一个可行动的提示
    return "登录失败：账号或密码错误，或需要验证码"


def _friendly_scan_error(value) -> str:
    """登录态/扫描失败原因 → 扫描结果里给人看的提示。"""
    text = _repair_text(value)
    low = text.lower()
    if _is_antispider_text(text):
        return "登录被学习通反爬拦截（9010），请稍后重试或先在浏览器打开学习通完成验证"
    if any(k in low for k in _NETWORK_HINTS):
        return "网络连接失败，请检查网络后重试"
    if "未提供凭据" in text or "未登录" in text:
        return "尚未登录，请先在设置里登录学习通"
    return "登录状态已失效，请重新登录学习通"


def _short_error(exc) -> str:
    """异常 → 一行简短人话（用于 ScanResult.message）。"""
    text = " ".join(_repair_text(exc).split())
    low = text.lower()
    if _is_antispider_text(text):
        return "被学习通风控拦截（9010），请稍后重试"
    if any(k in low for k in _NETWORK_HINTS):
        return "网络连接失败，请检查网络后重试"
    return text[:120] if text else "未知错误"


def _cookie_file() -> str:
    """vendor 客户端的 cookie 落盘路径（与 config_dir 一致）。"""
    return os.path.join(settings_mod.DATA_DIR, COOKIE_FILENAME)


def _cookie_present() -> bool:
    """本地 session_cookies.json 是否有非空内容（不联网判断登录态）。"""
    try:
        path = _cookie_file()
        if not os.path.exists(path):
            return False
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        return isinstance(data, dict) and bool(data)
    except Exception:
        return False


# ---------------------------------------------------------------- 控制器

class ChaoxingController(Controller):
    """实现 core.models.Controller 的真实控制器。"""

    def __init__(self) -> None:
        try:
            settings_mod.ensure_dirs()
        except Exception:
            pass
        self.settings: dict = settings_mod.load_settings()
        self._cached: Optional[ScanResult] = cache_mod.load_result()
        self._qr_session = None   # 扫码登录临时会话（UI 打开扫码弹窗时才有）
        self._sync_autostart()
        self._client = self._new_client()

    # ---------------- 内部工具 ----------------

    def _sync_autostart(self) -> None:
        """开机自启项与设置保持一致（失败不影响启动）。"""
        try:
            want = bool(self.settings.get("autostart"))
            if want != settings_mod.is_autostart_enabled():
                settings_mod.apply_autostart(want)
        except Exception:
            pass

    def _credentials(self):
        """读本地加密凭据，返回 (phone, password) 或 None。"""
        try:
            return cred_mod.load_credentials()
        except Exception:
            return None

    def _new_client(self):
        """按当前凭据创建 vendor 客户端（config_dir 固定 data/，显式传账号密码）。"""
        creds = self._credentials()
        phone = creds[0] if creds else None
        password = creds[1] if creds else None
        try:
            return ChaoxingClient(config_dir=str(settings_mod.DATA_DIR),
                                  phone=phone, password=password)
        except Exception:
            return None

    @staticmethod
    def _report(progress, stage: str, current: int, total: int,
                message: str) -> None:
        """安全地上报进度：UI 回调异常不能影响扫描。"""
        if not progress:
            return
        try:
            progress(ScanProgress(stage=stage, current=current,
                                  total=total, message=message))
        except Exception:
            pass

    @staticmethod
    def _sleep(seconds: float, is_cancelled: Callable[[], bool]) -> bool:
        """可被取消打断的节流 sleep；返回 False 表示期间被取消。"""
        end = time.time() + max(0.0, float(seconds))
        while time.time() < end:
            if is_cancelled():
                return False
            time.sleep(min(0.1, max(0.01, end - time.time())))
        return not is_cancelled()

    # ---------------- Controller 接口 ----------------

    def get_cached(self) -> Optional[ScanResult]:
        """读本地缓存的上次扫描结果（不联网）。"""
        if self._cached is None:
            self._cached = cache_mod.load_result()
        return self._cached

    def scan(self,
             progress: Optional[Callable[[ScanProgress], None]] = None,
             cancelled: Optional[Callable[[], bool]] = None) -> ScanResult:
        """扫描全部课程的待交作业；任何异常都消化为 ScanResult。"""
        started = time.time()
        is_cancelled = cancelled or (lambda: False)

        def finish(result: ScanResult) -> ScanResult:
            if result.scanned_at is None:
                result.scanned_at = now_cn()
            result.duration_s = round(time.time() - started, 2)
            return result

        result = ScanResult()
        try:
            self._report(progress, "courses", 0, 0, "正在检查登录状态…")
            if is_cancelled():
                result.message = "扫描已取消"
                return finish(result)

            # 扫码登录成功后本地只有 cookie、没有账号密码凭据；
            # 因此「无凭据」不等于「未登录」，只要 cookie 文件存在就继续尝试。
            if not self._credentials() and not _cookie_present():
                result.need_login = True
                result.message = "尚未登录，请先在设置里登录学习通"
                return finish(result)

            client = self._client or self._new_client()
            if client is None:
                result.need_login = True
                result.message = "登录组件初始化失败，请重启程序后重试"
                return finish(result)
            self._client = client

            try:
                auth = client.ensure_login()
            except Exception as exc:
                result.need_login = True
                result.message = _friendly_scan_error(exc)
                return finish(result)
            if not getattr(auth, "ok", False):
                result.need_login = True
                result.message = _friendly_scan_error(getattr(auth, "msg", ""))
                return finish(result)

            self._report(progress, "courses", 0, 0, "正在获取课程列表…")
            courses = client.fetch_courses() or []
            courses = [c for c in courses
                       if isinstance(c, dict) and str(c.get("name") or "").strip()]
            truncated_courses = len(courses) > COURSE_LIMIT
            courses = courses[:COURSE_LIMIT]   # 上限保护：课程 ≤ 40 门
            result.course_count = len(courses)
            total = len(courses)

            assignments: list[Assignment] = []
            errors: list[str] = []
            details_used = 0
            details_skipped = 0
            detail_failed = 0
            antispider_hit = False
            was_cancelled = False
            today = now_cn().date()

            for idx, course in enumerate(courses, 1):
                if is_cancelled():
                    was_cancelled = True
                    break
                course_name = str(course.get("name") or "?").strip()
                self._report(progress, "homework", idx, total,
                             f"正在扫描第 {idx}/{total} 门课程…")
                try:
                    homework = client.fetch_homework(course)
                except Exception as exc:
                    # 单课失败只记课程名，不中断整轮扫描
                    errors.append(course_name)
                    if _is_antispider_text(exc):
                        antispider_hit = True
                    if idx < total and not self._sleep(COURSE_SLEEP, is_cancelled):
                        was_cancelled = True
                        break
                    continue

                items = homework.get("items") if isinstance(homework, dict) else None
                for item in items or []:
                    if not isinstance(item, dict):
                        continue
                    if is_cancelled():
                        was_cancelled = True
                        break
                    status = str(item.get("status") or "")
                    if not is_homework_pending(status):
                        continue   # 已完成/已提交/待批阅不取详情
                    title = str(item.get("title") or "").strip() or "未命名作业"
                    url = str(item.get("url") or "").strip()
                    try:
                        item_index = int(item.get("index") or 0)
                    except (TypeError, ValueError):
                        item_index = 0

                    deadline_raw = ""
                    if url.startswith("http"):
                        if details_used >= DETAIL_LIMIT:
                            details_skipped += 1   # 超上限：保留作业但截止未知
                        else:
                            if details_used > 0 and not self._sleep(DETAIL_SLEEP, is_cancelled):
                                was_cancelled = True
                                break
                            if is_cancelled():
                                was_cancelled = True
                                break
                            details_used += 1   # 上限保护：详情 ≤ 80 次
                            try:
                                resp = client.get(url)
                                detail = parse_homework_detail(resp.text)
                                deadline_raw = str(detail.get("deadline") or "").strip()
                                detail_title = str(detail.get("title") or "").strip()
                                if detail_title:
                                    title = detail_title
                            except Exception as exc:
                                detail_failed += 1
                                if _is_antispider_text(exc):
                                    antispider_hit = True

                    deadline = nearest_datetime_for(deadline_raw, today) \
                        if deadline_raw else None
                    assignments.append(Assignment(
                        uid=make_uid(course_name, title, deadline_raw),
                        course=course_name,
                        title=title,
                        status=status,
                        deadline=deadline,
                        deadline_raw=deadline_raw,
                        url=url if url.startswith("http") else "",
                        index=item_index,
                    ))

                if was_cancelled:
                    break
                if idx < total and not self._sleep(COURSE_SLEEP, is_cancelled):
                    was_cancelled = True
                    break

            if not was_cancelled and is_cancelled():   # 收尾前再检查一次取消
                was_cancelled = True

            result.assignments = assignments
            result.errors = errors

            # 用户资料：联网失败不阻塞，退回本地缓存（姓名/学校只用于展示）
            profile: dict = {}
            if not was_cancelled:
                try:
                    profile = client.fetch_profile() or {}
                    name = _clean_field(profile.get("name"))
                    school = _clean_field(profile.get("school"))
                    if name or school:
                        cache_mod.save_profile(name, school)
                except Exception:
                    profile = {}
            if isinstance(profile, dict) and profile:
                result.user_name = _clean_field(profile.get("name"))
                result.school = _clean_field(profile.get("school"))
            if not (result.user_name or result.school):
                cached_profile = cache_mod.load_profile() or {}
                result.user_name = str(cached_profile.get("user_name") or "")
                result.school = str(cached_profile.get("school") or "")

            if was_cancelled:
                result.message = "扫描已取消"
                return finish(result)

            notes = []
            if truncated_courses:
                notes.append(f"课程较多，仅扫描前 {COURSE_LIMIT} 门")
            if details_skipped:
                notes.append(f"还有 {details_skipped} 份作业超出详情上限，截止时间未知")
            if detail_failed:
                notes.append(f"{detail_failed} 份作业详情未能获取，截止时间可能未知")
            if antispider_hit:
                notes.append("部分请求被学习通风控拦截（9010），数据可能不完整，请稍后重试")
            if errors:
                notes.append(f"{len(errors)} 门课程拉取失败")
            result.message = "；".join(notes)

            # 落盘前固定扫描时间/耗时（finish 里再兜底一次）
            if result.scanned_at is None:
                result.scanned_at = now_cn()
            result.duration_s = round(time.time() - started, 2)
            cache_mod.save_result(result)   # 失败不影响本次结果返回
            self._cached = result           # 让 get_cached() 立刻返回新结果
            self._report(progress, "done", total, total,
                         f"扫描完成，共 {len(assignments)} 个待交作业")
            return finish(result)
        except Exception as exc:
            result.message = "扫描失败：" + _short_error(exc)
            return finish(result)

    def login(self, phone: str, password: str) -> LoginState:
        """账号密码登录；成功保存加密凭据 + 缓存资料。"""
        phone = str(phone or "").strip()
        password = str(password or "")
        if not phone or not password:
            return LoginState(False, "请填写手机号/学号和密码")
        self.qr_login_cancel()   # 密码登录开始，丢弃未完成的扫码会话
        client = self._client or self._new_client()
        if client is None:
            return LoginState(False, "登录组件初始化失败，请重启程序后重试")
        try:
            auth = client.login(phone, password)
        except Exception as exc:
            return LoginState(False, "登录请求失败：" + _short_error(exc))
        if not getattr(auth, "ok", False):
            return LoginState(False, _friendly_login_error(getattr(auth, "msg", "")))

        saved = cred_mod.save_credentials(phone, password)
        name = school = ""
        try:
            profile = client.fetch_profile() or {}
            name = _clean_field(profile.get("name"))
            school = _clean_field(profile.get("school"))
            if name or school:
                cache_mod.save_profile(name, school)
        except Exception:
            pass
        # 用刚保存的凭据重建客户端（新会话会自动载入文件里的 cookie）
        self._client = self._new_client()
        message = "登录成功"
        if not saved:
            message = "登录成功（凭据保存失败，下次启动可能需要重新登录）"
        return LoginState(True, message, name, school)

    # ---------------- 扫码登录 ----------------

    def qr_login_start(self) -> QrCode:
        """开始扫码登录：拉登录页并生成二维码图片（失败返回 error 人话）。"""
        try:
            self.qr_login_cancel()   # 丢弃上一次未完成的扫码会话
            self._qr_session = qr_mod.QRLoginSession()
            code = self._qr_session.start()
            qrlog_mod.log(
                "start ok uuid=%s png=%dB" % (code.uuid[:8], len(code.image_png))
                if not code.error else "start error: %s" % code.error[:160])
            return code
        except Exception as exc:
            self._qr_session = None
            qrlog_mod.log("start exception: " + _short_error(exc)[:160])
            return QrCode(error="获取二维码失败：" + _short_error(exc))

    def qr_login_poll(self) -> QrStatus:
        """轮询一次扫码状态；confirmed 时完成 cookie 落盘与登录态校验。"""
        session = getattr(self, "_qr_session", None)
        if session is None:
            return QrStatus(QR_ERROR, "请先获取二维码")
        try:
            status = session.poll()
        except Exception as exc:
            qrlog_mod.log("poll exception: " + _short_error(exc)[:160])
            return QrStatus(QR_ERROR, "扫码状态查询失败：" + _short_error(exc))
        if status.state != QR_CONFIRMED:
            qrlog_mod.log("poll state=%s msg=%s" % (status.state, (status.message or "")[:100]))
            return status
        qrlog_mod.log("poll confirmed nickname=%s" % (status.nickname or ""))
        return self._finish_qr_login(session, status)

    def qr_login_refresh(self) -> QrCode:
        """二维码过期后刷新，返回新二维码。"""
        session = getattr(self, "_qr_session", None)
        if session is None:
            return self.qr_login_start()
        try:
            code = session.refresh()
            qrlog_mod.log("refresh ok uuid=%s" % (code.uuid[:8] if not code.error else code.error[:100]))
            return code
        except Exception as exc:
            qrlog_mod.log("refresh exception: " + _short_error(exc)[:160])
            return QrCode(error="刷新二维码失败：" + _short_error(exc))

    def qr_login_cancel(self) -> None:
        """取消扫码登录并释放临时 HTTP 会话。"""
        session = getattr(self, "_qr_session", None)
        self._qr_session = None
        if session is not None:
            try:
                session.cancel()
            except Exception:
                pass

    @staticmethod
    def _save_cookie_file(cookies: dict) -> bool:
        """把 cookies 写成 data/session_cookies.json（{name: value}，与 vendor 一致）。"""
        try:
            settings_mod.ensure_dirs()
            path = _cookie_file()
            tmp = path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump({str(k): str(v) for k, v in (cookies or {}).items()},
                          f, ensure_ascii=False)
            os.replace(tmp, path)
            return True
        except OSError:
            return False

    @staticmethod
    def _remove_cookie_file() -> None:
        """删除 cookie 文件（扫码登录后半段校验失败时用，避免留下半登录态）。"""
        try:
            path = _cookie_file()
            if os.path.exists(path):
                os.remove(path)
        except OSError:
            pass

    def _profile_login_state(self, client, nickname: str = "") -> LoginState:
        """cookie 已可用：取姓名/学校（失败用本地缓存兜底）。"""
        name = school = ""
        try:
            profile = client.fetch_profile() or {}
            name = _clean_field(profile.get("name"))
            school = _clean_field(profile.get("school"))
        except Exception as exc:
            qrlog_mod.log("profile fetch failed: " + _short_error(exc)[:120])
        if name or school:
            cache_mod.save_profile(name, school)
        if not (name or school):
            cached = cache_mod.load_profile() or {}
            name = str(cached.get("user_name") or "")
            school = str(cached.get("school") or "")
        return LoginState(True, "登录成功", name or _clean_field(nickname), school)

    def _probe_login(self, nickname: str = "") -> LoginState:
        """用新建的 vendor 客户端验证 cookie 登录态，并取姓名/学校存 profile。

        手机确认后服务端 cookie 生效可能有几秒延迟：重试 3 次；每次再兜底拉一次
        课程列表（能拉到课程也说明登录态有效），避免误判登录失败。
        """
        try:
            client = self._client or self._new_client()
            if client is None:
                return LoginState(False, "登录组件初始化失败，请重试")
            last_msg = ""
            for attempt in range(3):
                if attempt:
                    time.sleep(0.35)
                try:
                    auth = client.ensure_login(force=True)
                    if getattr(auth, "ok", False):
                        qrlog_mod.log("probe ok (attempt %d)" % (attempt + 1))
                        return self._profile_login_state(client, nickname)
                    last_msg = str(getattr(auth, "msg", "") or "")
                    qrlog_mod.log("probe attempt %d ensure_login failed: %s"
                                  % (attempt + 1, _short_error(last_msg)[:120]))
                except Exception as exc:
                    last_msg = _short_error(exc)
                    qrlog_mod.log("probe attempt %d exception: %s"
                                  % (attempt + 1, last_msg[:120]))
                # 兜底：能拉到课程列表 = cookie 有效
                try:
                    courses = client.fetch_courses() or []
                    if courses:
                        qrlog_mod.log("probe attempt %d fetch_courses ok (%d)"
                                      % (attempt + 1, len(courses)))
                        return self._profile_login_state(client, nickname)
                except Exception as exc:
                    qrlog_mod.log("probe attempt %d fetch_courses exception: %s"
                                  % (attempt + 1, _short_error(exc)[:120]))
            return LoginState(False, "扫码登录后校验失败：" + (last_msg or "请稍后刷新重试"))
        except Exception as exc:
            qrlog_mod.log("probe fatal: " + _short_error(exc)[:160])
            return LoginState(False, "扫码登录后校验失败：" + _short_error(exc))

    def _finish_qr_login(self, session, status: QrStatus) -> QrStatus:
        """手机确认后：完成跳转 → cookie 落盘 → 切 cookie 登录模式 → 校验登录态。"""
        nickname = status.nickname or ""
        try:
            ok, message = session.finalize()
            if not ok:
                qrlog_mod.log("finalize failed: " + str(message)[:160])
                return QrStatus(QR_ERROR, message or "扫码登录未完成，请重试",
                                nickname=nickname)
            cookies = session.cookies_dict()
            qrlog_mod.log("finalize ok cookies=%d" % len(cookies))
            if not cookies:
                return QrStatus(QR_ERROR, "未获取到登录信息，请刷新二维码后重试",
                                nickname=nickname)
            if not self._save_cookie_file(cookies):
                qrlog_mod.log("save cookie file failed")
                return QrStatus(QR_ERROR, "登录信息保存失败，请检查磁盘权限后重试",
                                nickname=nickname)
            try:
                cred_mod.clear_credentials()   # 扫码成功后切到 cookie 登录模式
            except Exception:
                pass
            self._client = self._new_client()
            time.sleep(0.2)                    # 等 cookie 在服务端生效
            login_state = self._probe_login(nickname)
            if not login_state.logged_in:
                # 保留已保存的 cookie（可能只是校验瞬时失败），让用户稍后刷新重试
                qrlog_mod.log("probe failed, keep cookies: " + login_state.message[:120])
                return QrStatus(QR_ERROR,
                                login_state.message or "登录校验失败，请稍后点刷新重试",
                                nickname=nickname)
            self.qr_login_cancel()   # 登录完成，释放临时会话
            qrlog_mod.log("qr login confirmed: " + login_state.user_name)
            return QrStatus(QR_CONFIRMED, "登录成功",
                            nickname=nickname, login_state=login_state)
        except Exception as exc:
            qrlog_mod.log("finish exception: " + _short_error(exc)[:160])
            return QrStatus(QR_ERROR, "扫码登录失败：" + _short_error(exc),
                            nickname=nickname)

    def status(self) -> LoginState:
        """当前登录态：只看本地 cookie / 凭据 / 资料缓存，不联网。"""
        try:
            profile = cache_mod.load_profile() or {}
            name = str(profile.get("user_name") or "")
            school = str(profile.get("school") or "")
            if _cookie_present():
                return LoginState(True, "已登录（本地会话）", name, school)
            if cred_mod.has_credentials():
                return LoginState(False, "已保存账号，刷新时自动登录", name, school)
            if name or school:
                return LoginState(False, "登录已失效，请重新登录", name, school)
            return LoginState(False, "未登录")
        except Exception:
            return LoginState(False, "未登录")

    def logout(self) -> None:
        """本地退出：清加密凭据、资料缓存与 cookie 文件，并丢弃内存会话。"""
        self.qr_login_cancel()
        try:
            cred_mod.clear_credentials()
        except Exception:
            pass
        try:
            cache_mod.clear_profile()
        except Exception:
            pass
        try:
            cookie = _cookie_file()
            if os.path.exists(cookie):
                os.remove(cookie)
        except OSError:
            pass
        try:
            self._client = self._new_client()
        except Exception:
            self._client = None

    def save_settings(self, changes: dict) -> dict:
        """合并保存设置；autostart 变化时同步写注册表。"""
        try:
            old = dict(self.settings or {})
            merged = settings_mod.save_settings(
                changes if isinstance(changes, dict) else {})
            self.settings = merged
            want = bool(merged.get("autostart"))
            if want != bool(old.get("autostart")) or \
                    want != settings_mod.is_autostart_enabled():
                settings_mod.apply_autostart(want)
            return dict(merged)
        except Exception:
            return dict(self.settings or {})

    def close(self) -> None:
        """释放资源（扫码临时会话要显式关闭，requests.Session 交给 GC）。"""
        self.qr_login_cancel()

import argparse
import json
import copy
import ctypes
from ctypes import wintypes
import io
import math
import os
import queue
import re
import secrets
import shutil
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
import webbrowser
from urllib.parse import quote
import zipfile
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tkinter import BOTH, END, LEFT, RIGHT, TOP, X, BooleanVar, Canvas, Checkbutton, Entry, Frame, Label, Listbox, Radiobutton, StringVar, Text, Tk, TclError, filedialog, messagebox, ttk
from tkinter import Toplevel as TkToplevel
from tkinter import font as tkfont

from PIL import Image, ImageTk
from character_portraits import portrait, rotation_characters

from image_matcher import TemplateMatcher
from session_logs import create_session_log, prune_session_logs
from tasks.reward_orb_scan import REWARD_SEARCH_SECONDS, orb_confidence
from tasks.models import TaskNeedsReview
from tasks.combat_4c_entrance import BOSS_AVATARS, BossChallengeEntrance
from tasks.guide_challenges import FORGERY_ZONES
from windows_client import ClientWindowController
from display_environment import FILTER_GUIDANCE, display_findings, read_game_display
from desktop_pet import DesktopPet
from chat_history import ChatHistory
from update_manager import (create_update_work, download_asset, refresh_release_asset, prepare_update, install_script,
                            signal_update_ready)
from update_routes import github_open
from update_auth import open_update_request
from update_auth import (StoredUpdateToken, TokenCheckResult, check_update_token, load_update_auth,
                         load_update_token, mask_update_token, normalize_update_token, save_update_token,
                         token_expiry_text, update_error_text, update_request_headers)
from local_settings import (apply_import, bootstrap_own_settings, default_search_roots,
                            discover_latest, discovery_needed, prepare_import, save_discovery_state,
                            snapshot_settings, describe_import, save_import_receipt, verify_import_receipt, changed_settings, excluded_settings_source)
from combat_rotation import ACTION_SPECS, COMBAT_MODES, SLOT_NAMES, SWITCH_ACTIONS, active_modules, default_store, load_store, new_module, save_store, validate_store
from combat_seed import decode_seed, export_seed, import_seed
from seed_library import (
    MAX_AUTHOR_LENGTH,
    MAX_DESCRIPTION_LENGTH,
    download_seed,
    like_seed,
    load_seed_likes,
    normalize_author,
    normalize_description,
    save_seed_likes,
    search_seeds,
    upload_seed,
)
from rain_effect import RAIN_MODES, RAIN_LEVELS, RAIN_STRENGTHS, load_rain_settings, normalize_rain_settings
from rain_overlay import DesktopRain
from rain_music import RainMusic
from boss_rain import BossRainWatcher
from ui_controls import on_accent, cached_font, paint_round, paint_round_points, RoundedButton, ThinScrollbar, CenteredToplevel as Toplevel, ParentDialogs, show_ready_main_window
from tasks import (
    DAILY_ZONE_NAMES,
    DAILY_ZONE_TEMPLATES,
    DEFAULT_GROUP_NAME,
    AdbClient,
    ConfigStore,
    Step,
    TaskRunner,
    WeeklyTask,
)
from daniya_persona import (
    CHARACTER_PROMPT as daniya_character_prompt,
    DIALOGUE_PROMPT as daniya_dialogue_prompt,
    PERSONALITY_PROMPT as daniya_personality_prompt,
    SYSTEM_PROMPT as daniya_system_prompt,
    event_line as daniya_event_line,
    idle_line as daniya_idle_line,
    respond_to_user as daniya_respond_to_user,
)
from aemeath_persona import (
    CHARACTER_PROMPT as aemeath_character_prompt,
    DIALOGUE_PROMPT as aemeath_dialogue_prompt,
    PERSONALITY_PROMPT as aemeath_personality_prompt,
    SYSTEM_PROMPT as aemeath_system_prompt,
    event_line as aemeath_event_line,
    idle_dialogue as aemeath_idle_dialogue,
    record_departure as record_aemeath_departure,
    respond_to_user as aemeath_respond_to_user,
    welcome_dialogue as aemeath_welcome_dialogue,
)
from jingran_persona import (
    CHARACTER_PROMPT as jingran_character_prompt,
    DIALOGUE_PROMPT as jingran_dialogue_prompt,
    PERSONALITY_PROMPT as jingran_personality_prompt,
    SYSTEM_PROMPT as jingran_system_prompt,
    event_line as jingran_event_line,
    idle_line as jingran_idle_line,
    respond_to_user as jingran_respond_to_user,
    welcome_dialogue as jingran_welcome_dialogue,
)
from cartethyia_persona import (
    CHARACTER_PROMPT as cartethyia_character_prompt,
    DIALOGUE_PROMPT as cartethyia_dialogue_prompt,
    PERSONALITY_PROMPT as cartethyia_personality_prompt,
    SYSTEM_PROMPT as cartethyia_system_prompt,
    event_line as cartethyia_event_line,
    idle_line as cartethyia_idle_line,
    respond_to_user as cartethyia_respond_to_user,
    welcome_dialogue as cartethyia_welcome_dialogue,
)
import xiuan_persona
import orange_persona
from local_agent import (AgentReply, LocalAgentConfig, LocalCartethyiaAgent,
                         discover_local_models, list_service_models, service_base)
from sillytavern_bridge import PORT as SILLYTAVERN_BRIDGE_PORT, SillyTavernBridge


APP_DIR = Path(__file__).resolve().parent
messagebox = ParentDialogs(messagebox)
filedialog = ParentDialogs(filedialog)
USER_SETTINGS_DIR = Path(sys.executable).resolve().parent if getattr(sys, "frozen", False) else APP_DIR
BUNDLED_DEFAULT_CONFIG = APP_DIR / "weekly_tasks.json"
DEFAULT_CONFIG = USER_SETTINGS_DIR / "weekly_tasks.json"
TEMPLATES_DIR = APP_DIR / "templates"
DEFAULT_GROUP_KEY = "default"
APP_ICON = APP_DIR / "wwbs.ico"
def _load_bundled_version() -> tuple[str, int]:
    version, build = "1.7.2", 4
    try:
        data = json.loads((APP_DIR / "wwbs-version.json").read_text(encoding="utf-8"))
        if isinstance(data, dict):
            if isinstance(data.get("version"), str) and data["version"].strip():
                version = data["version"].strip()
            if isinstance(data.get("build"), int) and data["build"] > 0:
                build = data["build"]
    except Exception:
        pass
    return version, build


APP_VERSION, APP_BUILD = _load_bundled_version()
FREE_NOTICE = "B站作者：屑饼干吃腻了，本工具完全免费，请勿付费购买，谨防诈骗"
COMBAT_PRESETS_CONFIG = (Path(sys.executable).resolve().parent
                         if getattr(sys, "frozen", False) else APP_DIR) / "combat-presets.json"
RUN_NOTICE_DIR = APP_DIR / "assets" / "run-notice"
RUN_NOTICES = {
    "daily": (
        "一键日常启动页面",
        RUN_NOTICE_DIR / "daily-start.jpg",
    ),
    "weekly": (
        "一键周常启动页面",
        RUN_NOTICE_DIR / "weekly-start.jpg",
    ),
    "combat_4c": (
        "4C刷取启动页面",
        RUN_NOTICE_DIR / "combat-4c-start.jpg",
    ),
    "tower": ("深塔挑战启动页面", RUN_NOTICE_DIR / "tower-start.png"),
}


def is_running_as_admin() -> bool:
    """Return whether the current Windows process is elevated."""
    if os.name != "nt":
        return False
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def apply_windows_taskbar_icon(window, icon_path: Path) -> bool:
    """Apply an .ico to the real top-level HWND used by the Windows taskbar."""
    if os.name != "nt" or not icon_path.exists():
        return False
    try:
        window.update_idletasks()
        child_hwnd = int(window.winfo_id())
        parent_hwnd = int(ctypes.windll.user32.GetParent(child_hwnd))
        hwnd = parent_hwnd or child_hwnd
        image_icon = 1
        load_from_file = 0x0010
        wm_seticon = 0x0080
        handles = []
        for size, slot in ((16, 0), (32, 1)):
            handle = ctypes.windll.user32.LoadImageW(
                None,
                str(icon_path),
                image_icon,
                size,
                size,
                load_from_file,
            )
            if handle:
                ctypes.windll.user32.SendMessageW(hwnd, wm_seticon, slot, handle)
                handles.append(handle)
        if handles:
            # Windows needs these handles to remain alive for the lifetime of the window.
            window._wwbs_native_icon_handles = handles
            return True
    except Exception:
        pass
    return False
THEME_CONFIG = USER_SETTINGS_DIR / "theme-settings.json"
PET_CONFIG = USER_SETTINGS_DIR / "pet-settings.json"
PET_DISPLAY_CONFIG = USER_SETTINGS_DIR / "pet-display-settings.json"
COMBAT_CONFIG = USER_SETTINGS_DIR / "combat-settings.json"
DAILY_CONFIG = USER_SETTINGS_DIR / "daily-settings.json"
UI_CONFIG = USER_SETTINGS_DIR / "ui-settings.json"
APP_SETTINGS_CONFIG = USER_SETTINGS_DIR / "app-settings.json"
CONNECTION_CONFIG = USER_SETTINGS_DIR / "connection-settings.json"
UPDATE_AUTH_CONFIG = USER_SETTINGS_DIR / "github-update-auth.json"
RAIN_CONFIG = USER_SETTINGS_DIR / 'rain-settings.json'
RAIN_MUSIC_ASSET = APP_DIR / 'assets' / 'rain' / '雨爱.mp3'
UPDATE_NOTICE_CONFIG = COMBAT_PRESETS_CONFIG.with_name('update-notice.json')
CARTETHYIA_AGENT_CONFIG = USER_SETTINGS_DIR / "cartethyia-agent-settings.json"
DANIYA_THEME_PACK = APP_DIR / "optional-themes" / "daniya-theme.wwbstheme"
AEMEATH_THEME_PACK = APP_DIR / "optional-themes" / "aemeath-theme.wwbstheme"
JINGRAN_THEME_PACK = APP_DIR / "optional-themes" / "jingran-theme.wwbstheme"
CARTETHYIA_THEME_PACK = APP_DIR / "optional-themes" / "cartethyia-theme.wwbstheme"
XIUAN_THEME_PACK = APP_DIR / "optional-themes" / "xiuan-theme.wwbstheme"
UPDATE_API_URL = "https://api.github.com/repos/ybpan34-prog/WWBS/releases/latest"
UPDATE_ASSET_NAME = "wwbs-exe.zip"
ABOUT_BILIBILI_URL = "https://www.bilibili.com/video/BV1aPuo6uE9r/"
ABOUT_GITHUB_URL = "https://github.com/ybpan34-prog/WWBS"
UPDATE_NOTICE = """v1.3.5 更新内容
1. 新增循环点击回退验证，下一张模板多次未出现时会检查上一张是否仍在画面。
2. 若上一张仍存在，程序会自动补点；最后一轮也会确认末模板消失后再停止。
3. 回退验证最多执行 2 次，累计 5 次仍未找到下一张时自动停止。
4. 保留原有循环次数、随机点击和随机间隔逻辑。

使用前请确认
1. 请以管理员身份运行。
2. 请将游戏窗口调整为 1920*1080p 或等比例缩放。
3. 请先完成周本的新手教程，并将速度调整至 MAX。"""
UPDATE_HISTORY = [
    ('v1.7.3', (APP_DIR / 'release-notes-v1.7.3.md').read_text(encoding='utf-8').strip()),
    ('v1.7.1', (APP_DIR / 'release-notes-v1.7.1.md').read_text(encoding='utf-8').strip()),
    ('v1.7.1-beta5', (APP_DIR / 'release-notes-v1.7.1-beta5.md').read_text(encoding='utf-8').strip()),
    ('v1.7.1-beta4', (APP_DIR / 'release-notes-v1.7.1-beta4.md').read_text(encoding='utf-8').strip()),
    ('v1.7.1-beta2', (APP_DIR / 'release-notes-v1.7.1-beta2.md').read_text(encoding='utf-8').strip()),
    ('v1.7.1-beta1', (APP_DIR / 'release-notes-v1.7.1-beta1.md').read_text(encoding='utf-8').strip()),
    ('v1.7.0', (APP_DIR / 'release-notes-v1.7.0.md').read_text(encoding='utf-8').strip()),
    ('v1.6.9', (APP_DIR / 'release-notes-v1.6.9.md').read_text(encoding='utf-8').strip()),
    ('v1.6.8', (APP_DIR / 'release-notes-v1.6.8.md').read_text(encoding='utf-8').strip()),
    ('v1.6.7', (APP_DIR / 'release-notes-v1.6.7.md').read_text(encoding='utf-8').strip()),
    ('v1.6.6', (APP_DIR / 'release-notes-v1.6.6.md').read_text(encoding='utf-8').strip()),
    ('v1.6.5', '### 构建 1\n\n- 快捷任务新增「第二索拉：未名之梦」，推进学院日程并领取限时奖励。\n- 学院商店按可用学院徽记选择低价商品，支持从活动页或已有进度继续。\n- 学年总结支持右上角跳过，守岸人后日谈提示可自动确认。\n- 验收目标为限时奖励 14/14 和「第二索拉毕业季」印章。\n\n### 构建 2\n\n- 修复一键日常从终端进入索拉指南时的识别顺序，并延长页面复核时间。\n- 任务运行时自动隐藏桌宠，任务结束后恢复。原来隐藏的桌宠保持隐藏。\n\n### 构建 3\n\n- 「深塔挑战」更名为「自动战斗」，新增指定快捷任务和自动战斗快捷键，三组快捷键均可自定义。\n- 战斗排轴模块之间加入默认 0.3 秒间隔，旧排轴无需修改。\n- 移除「周常拿满星声」快捷任务。\n- 修复任务结束时桌宠提示丢失、日常失败误报周常和旧排轴缺少驻场时间时的报错。\n\n### 构建 4\n\n- 程序内更新公告累计显示 1.6.5 各构建的变更。\n\n### 构建 5\n\n- 第二索拉等待特别委托引导结束，再继续学院地图流程。\n- 修复回家未推进及「黑暗沉重的秘密」选项卡住。\n- 任务首次遇到运行异常时自动重试，15 秒内再次异常则停止。\n\n### 构建 6\n\n- 修复学院剧情单句推进点击位置，并扩大台词变化的识别范围。\n- 修复「第二索拉：未名之梦」新档反复点击锁定选项的问题。'),
    ('v1.6.4', (APP_DIR / 'release-notes-v1.6.4-summary.md').read_text(encoding='utf-8').strip()),
    ('v1.6.4beta', 'WWBS 1.6.4 beta\n一键日常战后依次检查领取窗口、跟随箭头、寻找光球。\n每次向光球移动0.75秒，置信度相对下降超过30%时停步向身后找。'),
    ('v1.6.3', 'WWBS 1.6.3 正式版\n无音区选行自动滚动露出按钮，重开后直接接战。\n4C 自定义刷取支持副本与大世界，新增凝素领域刷取和剧情跳过对话。'),
    ('v1.6.2', 'WWBS 1.6.2 正式版\n日常奖励标志只用于转向。每识别三次光球重新复核箭头，纯向下的箭头触发水平左转。\n进场先用当前角色开打。排轴发送切人键后直接继续执行。'),
    ('v1.6.1', 'WWBS 1.6.1 正式版\n周常误打开频率晶体详情时，点击卡片外空白处，确认关闭后接续原步骤。menu2 单次识别未命中后，继续复核棋盘与选卡页面。\n一键日常进场已确认首发角色时，直接开始排轴，减少重复截图。'),
    ('v1.6.0', 'WWBS 1.6.0 正式版\n日常奖励按宝箱箭头自适应转向，连续两帧确认无箭头后才找光球，搜索上限180秒。\n无音消除暂时找不到合法交换时持续重读当前棋盘，找到后继续，识别到结算或手动停止时结束。\n幻梦游园重开时等待短暂黑屏，连续确认进入下一轮后再计轮。设置中可开启周常测试模式。'),
    ('v1.6.0beta', 'WWBS 1.6.0beta\n合入日常光球及标志箭头导航、幻梦游园顺序复核与精确点击、分辨率提醒、报错截图和窗口恢复重绘。\n日常先按奖励标志箭头转向，连续确认无箭头后才寻找光球。搜索上限由75秒延长到120秒。\n测试版可从右上角检查后续测试版及正式版。'),
    ('v1.5.9', 'WWBS 1.5.9 本地测试包（构建8）\nmenu2每轮仅识别一次，后续邻近复核不再反复寻找menu2。\n主窗口最小化恢复后重新绘制整窗与子控件，保留当前页面、预设和滚动位置。\n日常按奖励标志箭头方向转动视角；光球达到设置置信度时优先直接靠近光球，低于阈值才使用标志导航。'),
    ('v1.5.9', 'WWBS 1.5.9 本地测试包（构建7）\nmenu99只在底部识别重新挑战，并独立复核按钮文字；点击后必须确认截图变化、结算按钮消失及连续两张下一轮页面，才计为完成。\nmenu4增加文字校验，跨轮复核同时检查menu99；第二轮按已确认的实际入口继续，不强制重复已跳过的起始页面。\n点击无效重新定位补点，最多3次，未确认成功不开始下一轮。'),
    ('v1.5.9', 'WWBS 1.5.9 本地测试包（构建6）\nmenu96改为仅在右上角退出按钮区域精确识别，避开宝石和感叹号。\n点击前连续两次新截图确认退出中心，复核窗口位置和实际光标；偏移、窗口移动或目标超出屏幕时不发送点击。\n保留此前按顺序接续、奖励标志、分辨率提醒和截图显示修复。'),
    ('v1.5.9', 'WWBS 1.5.9 本地测试包（构建5）\n修复商店已关闭后卡在menu94的问题：通过进入商店确认94完成，通过连续截图确认95关闭，按顺序接续96。\n前后模板匹配仅供复核，较早的常驻按钮不阻止已确认的顺序进度；未确认完成的步骤不会跳过。\n保留此前本地构建的日常、截图、分辨率和阶段弹窗修复。'),
    ('v1.5.9', 'WWBS 1.5.9 本地测试包（构建4）\n修复menu2已点击却未确认完成：用连续新截图确认menu3后更新步骤，避免回退重复点击。\n周常识别失败时检查当前模板及前后各2个模板，重新运行可按确认后的相邻状态接续；诊断不再只查menu1。\n保留构建3的阶段目标弹窗、奖励标志、分辨率提醒和报错截图修复。'),
    ('v1.5.9', 'WWBS 1.5.9 本地测试包（构建3）\n日常先按奖励标志寻找领取位置，避免追逐环境亮光。\n周常反复出现的阶段目标弹窗自动确认，连续截图复核关闭后继续。\n非1920×1080时提示分辨率，等比缩放仍可使用。\n识别报错后仍显示截图，并保存报错时画面。'),
    ('v1.5.9', 'WWBS 1.5.9 正式版（构建2）\n修复进入队伍页时沿用上一页坐标误点三号位：点击前重新截图核对页面、窗口位置和按钮，仅允许点击开启挑战。\n排轴新增“点击F键处决”：轮到该模块时点击一次 F。\n新增“施放技能（按次数）”与“施放大招（按次数）”，每次驻场执行指定次数，默认一次，可设置1–20次；保留原有按间隔循环模块。\n含新模块的种子使用WWBS5格式，继续兼容所有旧种子。'),
    ('v1.5.8', 'WWBS 1.5.8 正式版\n修复一键日常进入队伍页后卡住：优先识别右下角快速编队与开启挑战按钮，不依赖角色头像，使用当前任意队伍继续挑战。\n深塔挑战新增战斗入口判断：无光球且识别到敌方血条时直接执行深塔排轴；挑战成功后仍保留结算页面。'),
    ('v1.5.7', 'WWBS 1.5.7 正式版（构建3）\n每轮结算复核本周游历值，连续截图确认“已达到上限”后停止，不再重新挑战，保留当前结算页。\n周常menu96／menu97的不规则退出按钮改为中心点击，避免随机落在无效边缘。\n退出后单独等待并复核，过渡期间按钮消失时不盲点；点击未生效时重新定位中心，最多补点3次，最长等待18秒，识别到下一页立即继续。其他周常步骤与单一缩放比例缓存保持不变。'),
    ('v1.5.7', 'WWBS 1.5.7 正式版（构建2）\n修复乐园商店遮挡时，误点后方退出图标并卡在menu97的问题。先确认商店标题和关闭按钮，关闭后复核，再接续原版周常流程。\n周常按实际截图分辨率锁定缩放比例，后续只测该比例；窗口改变大小时自动重新确定。缓存缩放模板，每帧截图仍保持更新。'),
    ('v1.5.7', 'WWBS 1.5.7 正式版\n周常任务完整恢复1.5.0原版流程、识别器、模板与步骤，其他任务保持当前逻辑。\n日常找光球达到所选置信度即前往，取消固定80%门槛和整圈方向比较；保留12次未命中后的螺旋搜索与战斗复核。\n电台领取后返回索拉指南，连续截图检查周度游历，未完成时接入原版周常，完成勾明确后才跳过。\n无音消除优先消除更低位置的棋子，同等位置再比较收益；保留漏拖重试与换步，不设20步上限。'),
    ('v1.5.6', '''WWBS 1.5.6 正式版（构建6）
无音消除拖动未生效时不再报错退出：重新读取棋盘，反向稍慢重试，连续无响应则换另一合法交换。
只有一次合法交换可选时也会重新确认后继续尝试；取消程序20步限制，不按累计操作次数停止。
短暂无法读取拖动结果时继续等待恢复；结算、剩余回合耗尽、停止快捷键和原有总时限仍生效。'''),
    ('v1.5.6', '''WWBS 1.5.6 正式版（构建5）
无音消除遇到新棋子时按未知占位格继续，不再因少数格未识别而拒绝整盘。
仅使用已知格计算合法交换，未知格不拖动、不假定参与同色消除；大片遮挡仍等待恢复。
补充本次真实终极棋子样式；按能量瓶三次周围消除、释放80能量的规则调整优先级。
连续识别到“挑战成功”与“退出关卡”即完成并停留结算，不依赖文字识别组件，不再找棋盘。
修复消除动画打断后沿用旧稳定计时的问题，减少重复复核日志。'''),
    ('v1.5.6', '''WWBS 1.5.6 正式版（构建4）
修复先约电台奖励标签和关闭按钮的识别；已经领取完时继续，并复核返回终端。
光球按F后必须确认实际领取界面；提示闪过或未按到时重新寻找一次光球并再次交互。
无音消除新增带爱心目标棋子的识别，按当前棋盘计算交换，不把目标当普通颜色拖动。
未确认棋盘或中途停止会明确显示任务未完成，不再输出完成任务或触发完成处理。'''),
    ('v1.5.6', '''WWBS 1.5.6 正式版（构建3）
新增快捷任务「无音消除」：从完整棋盘启动，计算交换，消除稳定后重新读取；结算不继续点下一关。
日常保持1.5.4路线，每个导航和领取步骤增加目标页面复核，未生效会重新定位并有限重试。
修复无音清剿已选中却误报未选中，加入反馈截图中的文字样式与右侧无音区列表交叉核对。
修复本地设置选择来源窗口无法点击；排除当前安装及构建、测试目录。
Ctrl+Alt+S运行时立即停止输入并释放按键，空闲时重跑上次任务，防止长按导致误启动。'''),
    ('v1.5.6', '''WWBS 1.5.6 正式版（构建2）
日常除战斗与光球领取外，恢复1.5.4正式版的进本、重开、退出、活跃度及电台领取流程。
保留已复现的菜单文字核对，防止把活跃度白色任务卡当成“无音清剿已选中”。
本地继承可按目录查看键位来源；确认后同步当前键位并防止旧窗口保存覆盖，重启后记录实际键位。
更新新增项目下载中转、线路测速、慢连接切换与4MB分段续传；仍校验GitHub提供的SHA256。'''),
    ('v1.5.6', '''WWBS 1.5.6 正式版
新增日常光球置信度选项（设置中45%～95%，默认45%），保存并随本地设置继承。
日常单次转向从120增至300；连续12次未超过阈值时，改为向外螺旋移动搜索。
每小段检查领取提示与战斗状态，发现清理目标或首领血条时恢复战斗，不再盲目搜索。
切人确认超时记录提示并跳过本次角色模块，继续下一角色；结算与停止仍立即中断。
Boss击败后增加2.5秒动画宽限，提示出现立即吸收；截图暂时失败会有限重试。
包含本地设置同版本继承、手选目录与实际变化预览。'''),
    ('v1.5.5', '''WWBS 1.5.5 正式版（构建8）
修复检测本地设置：允许继承其他同版本安装目录，增加手动选择旧版本文件夹。
确认前列出实际变化和来源缺失的项目；设置完全相同时明确提示，不再无效重启。
主题、键位、轴与预设仍需确认后才覆盖，保留此前日常结算与更新修复。'''),
    ('v1.5.5', '''WWBS 1.5.5 正式版（构建7）
修复日常已到挑战成功页仍切人普攻：结算标题和退出／重新挑战文字共同确认，并接入开局、切人、后台战斗检查与奖励获取。
后台确认结束立即关闭普攻并中断长动作；已在结算页不再找光球或再次按F。
重开／退出按当前结算文字定位，确认页面变化；重开未生效不会把旧结算页算作下一轮。战斗界面未确认时不再强制切人。
优化更新前等待：优先查询最新正式版，异常时只查最近10版；两分钟内确认安装不再重复查版本。
更新包支持GitHub官方服务器4路分段下载、跨次断点续传、完整SHA256校验；服务器不支持分段时回退普通下载。
显示真实下载速度及预计剩余时间；减少慢连接下进度长时间不刷新。取消后保留断点，旧程序继续可用。
日常找光球的单次水平转向从80增至120；保留转满一圈选最高置信度、超过0.80直接前往。
4C吸收改为向外螺旋搜索：逐段左转并逐渐扩大半径，每段前进不超过220毫秒，出现吸收立即停止移动并按F。
修复日常领取后仍在索拉指南就点击电台的问题：识别实际关闭图标，连续确认回到终端，才进入电台与切换标签；电台领完也确认返回终端。
修复一键日常回到终端后未进入索拉指南就点击活跃行迹的问题：识别图标与名称定位入口，不再按固定坐标盲点。
入口连续三次稳定才点击；点击后至少等待1.5秒并确认目的页面。仍在终端时隔1.8秒重新定位，最多点击3次。
索拉指南、先约电台和结算后二次进入指南共用确认逻辑。页面未确认时不继续领取或点击宝箱。
修复周常把MAX／×5.0倍速误识别成“关闭”：核对按钮文字及原生截图字形，保留缩放兼容。
点击无响应时排除原模板并重新识别其他页面，再确认是否继续；一次点击只发送一套鼠标事件。
周常开始后发现倍速非MAX时，日志和桌宠提醒手动改为MAX，不自动切换倍速。
右上角检查更新可从现有1.5.5构建1／2／3／4／5／6更新至本次构建7。
合入#26：战歌OCR先读取内存并释放截图文件后返回；等级选中避开左侧图标。
合入#25：拆分任务执行层；保留HDR诊断和周常逐步定位、过渡恢复修复。
汇总1.5.5测试阶段的功能与修复。
新增游戏所在屏幕HDR诊断、游戏滤镜排查提示，移除操作目标、窗口标题及模板基准修改入口。
修复周常过渡页面连续未匹配时过早停止：有时限重新定位，每次仍确认页面与点击响应。
周常每一步重新判断当前页面，支持中途接续；结合剩余天数和卡片变化处理重复选卡。当前模板最多5次，附近模板各2次。
在线种子库打开即显示最新上传，每条种子独立卡片，可直接下载并新增导入；旧种子继续兼容。
采用指定18模块默认战斗轴，保留已编辑的轴与任务分配；切人确认期间持续普攻。
新增Boss战自动播放雨爱、战歌重奏自动刷取，保留日常领取及150以上活跃度识别修复。
先显示主窗口，再弹每版本首次更新公告；软件下载更新保留进度、重试、校验与设置继承。
本版本为正式版，可通过软件内检查更新获取。完整说明见release-notes-v1.5.5.md。'''),
    ('v1.5.5 beta2', '''v1.5.5 beta2
启动时先显示完整主窗口，再在程序中央显示首次更新公告，不再关掉公告才能看到程序。
在线种子库改为独立圆角卡片，显示名称、模块数和上传时间；每张卡片可直接下载并导入，支持滚动浏览和名称搜索。
周常每一步按当前页面重新定位，可中途接续；结合剩余天数和卡片内容处理重复选卡，不强制从小漂泊者开始。当前模板识别5次，附近模板各2次。
保留最新上传自动加载、导入新增预设和历史种子兼容。
今后测试版改动递增beta序号，软件内更新仍只检查正式版。'''),
    ("v1.5.5 beta1", """v1.5.5 beta1 · Boss战自动播放雨爱
本次修复：种子支持【名字】WWBS4.…，继续兼容【名字】4.…及前三代；加入用户反馈种子的完整导入验证。
切人确认期间持续普攻，边识别边攻击；确认成功、战斗结束或停止时切回正常模块。
软件内下载更新增加居中进度条、百分比与下载大小，校验和安装准备显示实际阶段，可取消下载。
修复下载与校验失败：刷新包信息，连接中断支持重试和断点续传，SHA256不符重新下载。
修复150及更高活跃度识别，分离黄色装饰线；确认达到100后直接领取奖励，不再重复刷无音区。
新增独立快捷任务「战歌重奏自动刷取」，支持三个Boss、80／90级和次数设置。
进本每个页面连续确认后再继续，失败有限重试；正常游戏HUD与Boss长血条共同确认开战。原有4C入口保留。
以后软件内更新仅检查正式版，自动跳过beta、alpha、rc及GitHub预发布；测试包可从GitHub手动下载。
设置页主题设置上方新增“关闭 / 持续下雨 / Boss战自动”三档开关，每次启动默认关闭。
雨幕覆盖整个桌面，显示玻璃水滴、水痕与细雨，支持鼠标穿透，不抢焦点。
持续模式在任务期间照常下雨；首次按居中双层血条确认Boss。确认后主血条还在就持续播放，连续消失8秒才停止。
下雨时循环播放内置的固定曲目《雨爱》，可调整雨量、清晰度与音量，关闭雨幕同时停止歌曲。
日常找奖励光球先转完整一圈，再选择最高置信度方向；途中超过0.80就直接前往。
雨幕参数支持本地设置继承；保留1.5.4的日常领取、本地设置检测、种子兼容与更新修复。
完整说明见 release-notes-v1.5.5-beta1.md。"""),
    ("v1.5.4", """v1.5.4 正式版 · 本地设置继承与在线种子库
日常领取取消分数拦截：进入活跃行迹、领取上方任务奖励后，直接领取100宝箱，超过100或数字识别失败不再跳过。
修复检测本地设置按钮无响应：启动完成后检测，立即显示可取消的检测进度；检测结果、错误与超时会明确反馈。
本次修复：设置检测跳过只有默认任务配置的空安装目录；确认前显示实际主题、键位与预设名称，重启后核对导入文件。
启动先完成布局与绘制再显示主窗口，修复打开时短暂黑块。
新增“检测本地设置”：寻找其他本地最新版本，确认后转换键位、主题、桌宠、轴与预设等设置，并重启；执行后无法撤回。
ZIP首次启动自动检测；更新后自动继承原设置。设置保存在EXE旁边，避免更新替换运行文件时丢失。
下载增加官方入口重试、进度与分阶段错误提示；更新后正常显示新版窗口，并保留失败恢复。
种子以【种子名】开头，名称最多10字；默认轴缩至32字符，仍保留原预设名并兼容三代旧种子。
新增种子上传、名称搜索与下载导入；公开分享仅含轴数据，下载新增预设而不覆盖已有轴。
4C次数及其他弹窗统一居中；简约主题初始1280×1320，角色主题1280×1410，小屏幕自动适配。
汇总beta阶段的日常活跃度、周常响应、普攻衔接和光球45%置信度修复。
完整说明见 release-notes-v1.5.4.md。"""),
    ("v1.5.4 beta4", """v1.5.4 beta4 · 光球识别置信度
光球定位最低置信度改为45%（0.45），定位与靠近搜索使用同一阈值。
完整说明见 release-notes-v1.5.4-beta4.md。"""),
    ("v1.5.4 beta3", """v1.5.4 beta3 · 活跃度识别与默认尺寸
活跃度100改为检查左下当前分数的三个黄色数字，排除背景和宝箱刻度；领取后重复复核刷新，连续确认后领取100宝箱。
默认窗口改为1010×1100，小屏幕自动收缩到可见工作区，仍可手动缩放。
默认桌宠大小改为原来的70%；已有自定义大小继续使用保存的设置。
保留beta2的周常响应确认、外观兼容、可缩放更新窗口和beta更新检测。
完整说明见 release-notes-v1.5.4-beta3.md。"""),
    ("v1.5.4 beta2", """v1.5.4 beta2 · 周常推进与小人外观兼容
周常每次点击后先确认画面响应，目标须在连续两张新截图中稳定，才点击下一步。
过渡中位置变化、遮罩颜色不符或上一点击未响应时不继续推进；保留限次重新识别和停止反馈。
开始游戏及进入下一天只匹配按钮文字区域，排除小人和装饰，不按小漂泊者性别限制运行。
点击移到按钮中部并减少随机偏移；保留0.5识别阈值，实际点击最短等待约0.3秒。
更新窗口限制在屏幕可见范围，可滚动、调整大小和关闭；检查更新同时包含beta测试版。
完整说明见 release-notes-v1.5.4-beta2.md。"""),
    ("v1.5.4 beta1", """v1.5.4 beta1 · 日常领取和普攻衔接修复
修复0活跃度误认为100：只匹配左下当前分数，连续复核，先领取上方黄色任务奖励再判断宝箱。
黄色领取按钮合并文字和花纹造成的断段，点击按钮中央；领取页加载和奖励弹层关闭后都等待页面稳定。
先约电台点击左侧图标中心，连续确认标签已选中，失败重试；不会跳过第一个免费奖励标签。
启用空闲普攻时，技能、大招和声骸按键释放后恢复普攻，继续并行查询模块，去除叠加的固定待机。
显式等待、实际施放、切人和结算仍暂停普攻。
页面切换减少导航重绘，隐藏截图暂停处理，日志分批刷新；圆角大小沿用原样式，修复按钮边框缺口。
大招过渡期间血条隐藏不判结束；发现吸收立即中断战斗长按，继续吸收及剩余4C轮次。
完整说明见 release-notes-v1.5.4-beta1.md。"""),
    ("v1.5.3", """v1.5.3 正式版 · 战斗轴分享与执行提速
角色整列可拖动排序，模块支持快速删除；技能、大招和声骸按间隔循环，离场继续计时。
新增深塔挑战和独立预设分配；战斗轴可生成短种子互换，导入新增预设并保留原名，兼容三代旧种子。
沉心域、烬心域置顶，改进名称和同行按钮识别。4C结束后直接进入吸收，不再调整视角。
开局去除重复切人确认，头像识别只处理小区域；前台截图缩短等待，切人保留确认与失败重试。
修复滚轮空白、窗口居中和公告弹出；快捷任务默认直接运行。完整说明见 release-notes-v1.5.3.md。"""),
    ("v1.5.3 beta6", """v1.5.3 beta6 · 切人确认与日常识别修复
切人后检查头像栏并重试，确认角色上场后才开始驻场计时；失败会停止，不跳过二号位执行一号位。
日志记录启动时的轴名、角色顺序及驻场时间，运行中保存会提示下次启动生效。
新无音区兼容原始与缩放字体，识别同一行前往／直接挑战按钮；按钮未完整出现时小幅滚动再识别。
新建排轴输入窗口居中；快捷任务取消开始确认，公告仅在当前版本首次启动时自动显示。
保留三代旧种子兼容检查。完整说明见 release-notes-v1.5.3-beta6.md。"""),
    ("v1.5.3 beta5", """v1.5.3 beta5 · 深塔挑战与更短种子
沉心域、烬心域无音区移到选择列表最上方，已保存的选择保留。
新增深塔挑战快捷任务：靠近光球，识别开始挑战后按F，持续执行专属排轴；只用挑战成功结算判断完成。
排轴增加深塔预设分配，可单独选择预设；结算后停止操作，不点击确认成绩，不自动关机。
默认轴种子约40字符，使用固定字典继续压缩；保留名字、精确参数、独立标识及校验，兼容前两种种子。
完整说明见 release-notes-v1.5.3-beta5.md。"""),
    ("v1.5.3 beta4", """v1.5.3 beta4 · 短种子与直接导入
改用紧凑的种子编码，默认轴约105字符，保留完整排轴、独立标识和完整性校验；兼容旧长种子导入。
种子生成与导入窗口居中于程序，创建时隐藏再定位，避免先闪到屏幕左上角。
粘贴种子即可直接导入，预览改为可选；修改输入后会校验并导入当前内容，不再强制重新预览。
继续新增独立预设、保留原名加“（导入）”，同名追加编号。
完整说明见 release-notes-v1.5.3-beta4.md。"""),
    ("v1.5.3 beta3", """v1.5.3 beta3 · 战斗轴种子分享
战斗排轴新增“生成种子”和“导入种子”，离线文字码携带角色顺序、驻场时间及全部模块参数。
每次生成有独立标识，可一键复制；导入先预览，再选择仅新增或用于4C、日常。
导入保留原轴名字并加“（导入）”，重复导入追加编号；新增独立预设，不覆盖已有轴。
提供完整性与参数校验，长名字保留开头与后缀显示，种子复制换行也可导入。
新增沉心域、烬心域无音区及对应名称识别，校准同一行前往按钮位置。
完整说明见 release-notes-v1.5.3-beta3.md。"""),
    ("v1.5.3 beta2", """v1.5.3 beta2 · 角色卡排序与吸收流程
每个角色的整列战斗轴显示为圆角卡片，拖动标题前的三点调整顺序；按从左到右轮换，开战先切到首个非空角色。
模块箭头左侧新增×，点击快速删除；保留拖动排序与点击修改。
修复短模块列表滚动后顶部出现空白的问题。
4C战斗中出现吸收提示立即转入吸收；吸收流程未出现提示时向前走一小段再检查，不再转头或调整视角。
日常光球保留水平搜索、靠近和领取，去除抬高与降低视角。
完整说明见 release-notes-v1.5.3-beta2.md。"""),
    ("v1.5.3 beta1", """v1.5.3 beta1 · 循环施放与4C结束识别
技能、大招和声骸按间隔循环施放，取消次数参数；驻场内按卡片顺序检查，未到间隔则跳过。
默认驻场改为25／15／5秒，技能5秒、大招15秒、声骸20秒；一号位每20次普攻穿插重击，保留三号位回血流程。
排轴三列随窗口高度伸展，修复最大化后下方留白。
4C左侧出现“领取奖励”时停止战斗并进入声骸吸收；没有提示时保留首领名字与血条消失复核。
周常流程模板阈值改为0.5，旧配置也生效；首个匹配成功的尺度立即返回，减少重复计算。
完整说明见 release-notes-v1.5.3-beta1.md。"""),
    ("v1.5.2", """v1.5.2 正式版 · 自定义战斗排轴与界面统一
- 新增三列战斗排轴：每个角色独立设置驻场秒数、模块参数和顺序，支持拖动排序、跨列移动、预设新建与切换；4C与日常分别分配预设。
- 普攻可选按次数、按秒数或空闲持续输出，恢复跳跃普攻。默认技能10秒、大招15秒，一号位每15次普攻穿插重击；三号位补齐可编辑回血连段。
- 普攻与战斗截图独立执行，减少识别造成的待机；修复驻场时间点击与保存、添加模块误弹窗、拖动卡死及浮层不跟手。
- 周常点击额外等待缩短到约0.06至0.10秒；目标丢失按本次、上一张、下一张、本次各2次重新识别，匹配成功才点击，仍未匹配则停止并反馈。
- 修复日常结算后再次打开索拉指南，素材获取页被误认成周度游历并报错的问题，按正常结算收尾。
- 模板、设置、概率、日志、聊天记录和输入窗口统一圆角控件、细滚动条与主题配色；按钮换行与整页滚动改善放大字体和窄窗口显示。
- 保留已有自定义预设及模式分配；仅未修改的旧默认战斗轴自动补齐。
完整更新说明与使用方法见安装包内 release-notes-v1.5.2.md。
"""),
    ("v1.5.2 beta9", """v1.5.2 beta9 更新内容
- 周常点击后的额外等待缩短为约0.06至0.10秒，旧配置也自动应用。
- 找不到目标时，重新截图依次识别：本次2次、上一张2次、下一张2次、本次再2次。
- 只在新识别匹配成功后点击；匹配到下一张时从下一步接续，仍未匹配则停止并反馈具体模板。
- 保留周常上限检测、最后一轮确认和任务停止响应。
"""),
    ("v1.5.2 beta8", """v1.5.2 beta8 更新内容
- 战斗截图识别独立执行，不再阻塞跳跃普攻、技能、切人和驻场计时。
- 默认三号位回血连段后继续空闲普攻，缩短重复切人等待；显式等待模块接管技能和声骸的收招时间，避免重复等待。
- 战斗结束仍暂停攻击并复核，截图检查失败会停止任务并报告原因。
- 未修改的旧默认轴自动更新，自定义模块、等待时间和模式分配保留。
"""),
    ("v1.5.2 beta7", """v1.5.2 beta7 更新内容
- 修复驻场时间输入框被下拉菜单覆盖、关闭菜单后无法获得输入焦点的问题。
- 下拉菜单优先缩短并向下展开，同时只保留一个菜单；切换页面会关闭菜单。
- 默认战斗轴补回三号位回血流程：技能、两组跳跃普攻、声骸Q及动作等待，三号位默认驻场8秒。
- 未修改的旧默认轴自动补齐回血模块，已自定义的战斗轴保留原设置。
"""),
    ("v1.5.2 beta3", """v1.5.2 beta3 更新内容
- 修复排轴拖动时浮层停止跟随光标；模块列表支持滚轮，滚动条与卡片样式统一到开始页。
- 移除固定“三号位回血”模块与开关；每个模块都可指定一、二、三号位，执行前自动切换。
- 4C 与一键日常可分别选用预设；切换编辑中的预设不会改变模式分配。
- 默认大招间隔改为15秒，默认持续普攻在15次普攻后穿插一次重击。
- 兼容旧预设文件：保留自建预设与排序，移除旧回血模块，为旧模块补齐一号位。
"""),
    ("v1.5.2 beta2", """v1.5.2 beta2 更新内容
- 新增“战斗排轴”：日常与4C共用可切换的战斗预设，可添加、移除和拖动圆角模块，并编辑普攻时长、重击次数、技能次数与触发间隔。
- 默认预设延续原有战斗节奏；战斗结束判断、领奖和安全停止仍由原任务流程处理。
- 调整顶部导航、任务卡、按钮、选择器和设置说明文字的布局，修复放大字体时显示不全。
- “概率”页改为随主题配色的圆角分区布局，并支持窄窗口滚动查看。
"""),
    ("v1.5.2 beta1", """v1.5.2 beta1 更新内容
- 修复一键日常结算后的素材获取页被误认成周度游历：改为识别选中标签的“周度游历”文字，避免点击错误入口并报告识别超时。
- 日常结算后再次进入索拉指南，若显示素材获取页，按正常结算结束，不再尝试点击幻梦游园入口或报告超时。
"""),
    ("v1.5.1", """v1.5.1 更新内容
- 新增 SillyTavern 酒馆桥接扩展和四位桌宠角色卡，保留角色剧情与项目原有后续关系设定。
- 桌宠 Agent 增加 DeepSeek API 与 OpenAI 兼容 API；填写密钥后获取服务模型，在下拉框直接选择。
- 增加本机模型检测：发现 Ollama、LM Studio 常用本地服务与默认模型目录，区分可用模型和需启动服务的模型。
- 检测结果可直接选用并填入连接信息，模型名仍可手动填写；原有 Ollama 设置保持兼容。
- API Key 由 Windows 加密保存，重启后自动载入。API 模式不会发送 Ollama 预热或卸载请求。
- 聊天输入框显示历史消息，桌宠右键可查看记录；按角色在本机保留最近500条，重启后仍可查看。
- 开启 Agent 时停止随机自言自语，只回复聊天与任务消息；关闭后恢复原有主动发言。
- 4C“30次”入口改为自定义次数，自动记住上次输入；保留10次快捷入口。
- 移除面向用户的 ADB、设备ID、任务配置路径与调试工具控件，内部使用默认配置。
- 周常识别“已达到上限”后返回主页、关闭游园并返回周度游历；从右向左选择带红点的发光宝箱，领取后确认对勾，跳过已领取宝箱。
- 一键日常改为在索拉指南左侧栏精确识别交叉武器“战斗”按钮，新手日志等额外入口不会再造成固定位置错点。
- 修复索拉指南记住上次“素材获取”页面时，一键日常误以为活跃度已完成并跳过无音区的问题。
- 进入“战斗”分类后按文字定位并复核“无音清剿”子菜单，避免固定点击落在行边缘。
- 修复圆角下拉菜单贴近屏幕底部时跑出可视区域并拦截其他控件；现可向上展开、点外部关闭。
- 快捷任务卡拖动时跟随光标显示，列表保留落点提示；左侧三点使用小手光标。
- 4C技能、大招、日常回血和完成后关机移动到开始页左侧任务设置；移除“保存键位”按钮，修改后自动保存并在重启后恢复。
- 修复绿色结晶材料已消耗但体力仍不足时不继续黄色材料的问题；补充窗口仍存在就继续第二种安全材料，始终不使用星声。
- 4C 和日常战斗改为每10秒尝试施放大招，持续普攻每10次穿插一次长按重击；三号位按Q前后增加收招时间，避免过早切人。
- “快捷任务”页改为圆角整行可点击卡片、细滚动条、扁平导航与紧凑状态栏；右侧实时截图和运行状态分卡呈现，预览缩小，主题颜色保持不变。
- 更新器修复中文路径脚本编码；安装前校验并解压完整运行库，替换前备份，失败保留日志并尝试回滚，不覆盖用户配置和聊天记录。
"""),
    ("v1.5.0", """v1.5.0 更新内容
- 新增卡提希娅Q版桌宠、专属冰蓝潮汐主题、16向鼠标注视和完整人格对话，桌宠与程序主题可独立切换。
- 本地 Agent 正式扩展到达妮娅、爱弥斯、景燃与卡提希娅；右键桌宠即可聊天，四位分别载入自己的完整人格并用桌宠气泡回复。
- 支持用明确自然语言启动日常、周常、周常星声、4C、停止与诊断白名单任务，回复会明确说明正在执行的目标。
- 桌宠聊天可安全修改三号位回血、任务完成自动关机，以及景燃/卡提希娅的盯鼠标和定时跳跃开关。
- 新增“任务正常完成后自动关机”选项，默认关闭；手动停止、执行失败和预演不会关机，触发时保留30秒取消时间。
- 输入框打开时后台预热 Ollama 模型，移除发送后的等待占位气泡；连续聊天复用模型60秒，自动任务开始前立即释放显存。
- “你是谁”“年龄多少”等稳定角色事实改为专属本地回答，避免小模型把不同问题重复成同一句或编造年龄。
- 景燃与卡提希娅新增鼠标注视、定时向前跳跃及右键开关；空中持续保持跳跃姿态，落地蹲姿延长并轻微缩小。
- 修复四款桌宠所有大小档位的透明边缘与缩放毛边，并修复长角色名气泡徽章遮挡。
- 修复一键日常结束后的周常页面判断，未进入周度游历页时按本周已完成处理，不再误报。
"""),
    ("v1.4.13", """v1.4.13 更新内容
- 本地 Agent 扩展到达妮娅、爱弥斯、景燃与卡提希娅四位桌宠；四位均可从右键菜单直接聊天，并通过自己的桌宠气泡回复。
- 四位桌宠分别载入历史版本中已经建立的人格文本，聊天时不会串角色；达妮娅补齐完整的系统、角色、性格与对话四层提示词。
- 为四位桌宠分别制作日常、周常、周常星声、4C、停止与诊断回复，任务气泡会明确说明正在处理的目标。
- 聊天输入框会随当前角色切换专属配色、标题与开场提示；四位共享同一套 Ollama 地址、模型和显存释放策略。
"""),
    ("v1.4.12", """v1.4.12 更新内容
- 将系统默认聊天输入框替换为卡提希娅冰蓝主题对话框，使用完整中文标题与“发送/取消”按钮，支持回车发送、Shift+Enter换行，并自动显示在桌宠附近。
- 优化 qwen3:4b 回复速度：关闭思考模式、限制短回复长度、缩短短期历史，并让连续聊天复用模型60秒。
- 首次聊天以及模型重新载入时，都会自动携带完整的卡提希娅角色设定；连续聊天保留最近三轮上下文。
- 日常、周常与4C等任务开始前仍会立即卸载模型，避免与《鸣潮》争抢显存；连接检测结束后同样立即释放。
"""),
    ("v1.4.11", """v1.4.11 更新内容
- 本地 Agent 每次回复后立即卸载 Ollama 模型，执行日常、周常、4C等任务前也会再次释放，避免与《鸣潮》争抢显存。
- 移除独立的 Agent 聊天窗口和设置页“打开聊天”按钮；现在从卡提希娅桌宠右键选择聊天，输入后由桌宠气泡直接回复。
- 调整任务指令回复，使卡提希娅明确说出正在执行的日常、周常、星声或4C目标，不再使用含糊的通用开场白。
"""),
    ("v1.4.10", """v1.4.10 更新内容
- 修复 qwen3.5:9b 等大型本地模型首次冷启动时，检测按钮20秒即误报 timed out 的问题；检测与聊天现在最多等待180秒。
- Ollama 对话成功后让模型保持热加载30分钟，减少连续聊天时反复载入造成的等待。
- 本地 Agent 超时提示改为中文，并明确给出首次加载、内存和小模型排查建议。
- 卡提希娅聊天窗口改为微信风格：角色消息左侧白色气泡、用户消息右侧绿色气泡，系统提示居中显示，并支持滚动浏览。
"""),
    ("v1.4.9", """v1.4.9 更新内容
- 新增卡提希娅Q版桌宠、16向鼠标注视、专属台词与冰蓝潮汐主题。
- 修复四款桌宠在 Windows 透明窗口中的黑边、杂色与缩放边缘模糊，覆盖全部大小档位。
- 修复单独切换桌宠后被当前主题强制改回的问题，桌宠与程序主题现在可独立选择。
- 景燃与卡提希娅新增“盯鼠标”和“定时跳跃”开关，设置页与桌宠右键菜单双向同步。
- 跳跃会沿当前朝向向前腾空，空中保持跳跃动画，接地后播放落地缓冲动作。
- 定时跳跃首次使用默认开启，每45至90秒尝试触发一次；已经保存的开关选择保持不变。
- 精简桌宠右键菜单，移除“检测游戏窗口”；主程序原有窗口检测功能保持不变。
- 完善卡提希娅人格、分级称呼、亲密与守护对话，并严格区分日常卡提希娅与低频芙露德莉斯形态。
- 重做景燃人格与对话：强化寻幽客、怪谈讲述、《寻幽记》写作及剧情后的同行者关系，危险时会切换为简短可靠的表达。
- 提高景燃主动说话频率，双击会立即说出台词；景燃与卡提希娅双击高跳时，腾空阶段固定使用真正的跳跃姿态。
- 新增卡提希娅本地 Agent 试用：用户可选择是否连接自行部署的 Ollama 兼容模型，通过聊天调用受限的日常、周常、4C、停止与诊断白名单。
- 修复一键日常结束后的周常检查：未自动进入周度游历页时直接判定周常已完成，不再等待错误页面并报错。
- 桌宠气泡姓名徽章改为自适应宽度与顶部留白，修复“卡提希娅”等长名字被遮挡。
"""),
    ("v1.4.8", """v1.4.8 更新内容
- 修复日常完成后索拉指南自动切换到周度游历时的衔接超时。
- 修复日常诊断错误提示缺少 menu1.png，分别检查日常与周常模板。
- 管理员模式自动重启后跳过更新公告，仅记录“检测到未开启管理员模式，已通过管理员模式打开”。
- 日常战斗结束检查改为每1秒一次，不再将白色怪物或技能特效作为奖励光球结束信号。
- 加长目标消失复核间隔；奖励搜索发现清怪目标仍在时恢复战斗，减少误判打断。
"""),
    (
        "v1.4.7",
        """v1.4.7 更新内容
- 4C刷取次数调整为10次和30次。
- 桌宠隐藏状态会自动保存并在下次启动时恢复，自动任务反馈不再强制显示桌宠。
- 日常战斗新增奖励光球/领取提示结束判定，修复目标文字残留时一直攻击的问题；三号位回血也不再阻塞收尾。
- 大招改为每5秒检查右下角状态，只在彩色完整亮环就绪时施放；灰蓝完整圈、暗圈、残缺圈和倒计时均不会触发。
""",
    ),
    (
        "v1.4.6",
        """v1.4.6 更新内容
- 新增景燃深色青金主题，使用专属头图与角色台词。
- 新增景燃Q版桌宠及完整基础动作；空闲动作随机轮播并支持16向视线。
- 景燃桌宠支持一键日常、周常拿满奖励、周常拿满星声、4C刷取与运行诊断。
- 原版简约主题保持默认，选择桌宠不再连带修改程序主题。
""",
    ),
    (
        "v1.4.5",
        """v1.4.5 更新内容
- 任务执行报错且检测到程序未使用管理员权限时，自动请求管理员权限并重启。
- 修复部分 Windows 环境中底部任务栏仍显示 Tk 羽毛图标的问题。
- 4C刷取按钮固定使用内置4C模板，不再需要手动切换模板组。
- 日常奖励光球最低置信度由0.25提高到0.65，减少误判。
- 周本祝福只以“＋ / 选择祝福”判断空槽；任意已装备祝福均可直接开始，不再要求第一个祝福。
""",
    ),
    (
        "v1.4.4",
        """v1.4.4 更新内容
- 活跃度已满时跳过无音区，但仍会继续检查并执行尚未完成的周度游历。
- 修复“＋ / 选择祝福”空槽被误判为已有技能的问题，单独周常与日常衔接周常均生效。
""",
    ),
    (
        "v1.4.3",
        """v1.4.3 更新内容
- 一键日常完成领奖后会检查周度游历，未完成时自动进入幻梦游园并执行15轮周常。
- 一键日常、一键周常和4C刷取按钮旁新增圆圈问号，可查看16:9启动页面示例。
- 修复桌宠及底部任务栏图标显示异常。
""",
    ),
    (
        "v1.4.2",
        """v1.4.2 更新内容
1. 修复第二轮挑战结束后点击“退出副本”，卡在“确认离开”二次提示的问题。
2. 程序会验证中央白色弹窗与左右两个黑色按钮同时存在，再点击右侧“确认”。
3. 未出现二次提示时不会盲点固定坐标，会继续按原流程等待返回大世界。
4. 修复补充体力界面加载稍慢时未识别绿色结晶单质为0、没有及时切换黄色结晶溶剂的问题。
5. 进入补充界面后会多帧确认资源数量；绿色为0或确认后仍停留在补充界面时立即改用黄色，仍绝不选择星声。""",
    ),
    (
        "v1.4.1",
        """v1.4.1 更新内容
1. 修复日常战斗结束后镜头过低、水平转向仍找不到奖励光球的问题。
2. 奖励搜索改为分层扫描：先保持当前高度寻找，连续未找到才逐级抬高，最后恢复初始高度，避免正常视角被抬得过高。
3. 设置页新增“日常战斗回血”，默认关闭；开启后定时切换三号位执行回血连段，并自动切回一号位继续战斗。
4. 日常回血会暂停一号位持续普攻，连段完成后再恢复，避免角色切换期间产生误操作。""",
    ),
    (
        "v1.4.0",
        """v1.4.0 更新内容
1. “一键日常”转为正式功能：滑动选择指定无音区，自动完成两轮挑战与双倍领取。
2. 体力不足时仅按顺序使用结晶单质、结晶溶剂；绿色资源为0或补充后仍不足时自动改用溶剂，绝不消耗星声。
3. 优化无音区列表滚动、进入战斗后一号位确认、战斗结束复核、奖励光球搜索与靠近逻辑。
4. 奖励光球最低置信度提高至0.65；靠近后置信度未提升会立即转向重新寻找。
5. 自动领取活跃度100宝箱及先约电台免费奖励，并完善大世界、终端与页面切换确认。
6. 优化日常流程的界面识别区域与轮询速度，识别成功后立即执行下一步，同时保留加载超时保护。
7. 改进4C声骸搜索与吸收验证，排除广告牌等相似目标，并在目标停滞时主动换向。
8. 修复角色开大时误判战斗结束，以及全局 Ctrl + Alt + S 停止快捷键失效的问题。
9. 桌宠可直接启动周常拿满奖励、周常拿满星声和一键日常。""",
    ),
    (
        "v1.3.9",
        """v1.3.9 更新内容
1. 新增“群声共振模拟域”实验任务与独立模板组。
2. 用户自行选择关卡后，程序从场景选择页点击“开始模拟”。
3. 进入场景后，在固定镜头下识别蓝色守岸人，并用 W/A/S/D 短按逐步靠近。
4. 出现“F / 守岸人”提示后立即释放方向键并按 F 交互。
5. 新增独立“4C刷取”：一号位以0.15秒固定节奏持续普攻，每10秒技能并额外每20秒按Q；每9秒切三号位执行回血连段。
6. 战斗中每2秒无打断检查首领名字和血条；疑似消失时暂停攻击并快速复核3次，确认击败后才进入吸收流程。
7. 提供5次和10次两个循环档位；4C技能键和大招键支持键盘单键、鼠标侧键1或鼠标侧键2。
8. 修复模板组只切换图片却没有切换任务的问题；幻梦游园与群声现在会同步启用和停用。
9. 加入失焦、连续识别失败、超时与全局停止保护；吸收阶段会核验“吸收”文字，不再把“领取奖励”误判为吸收。
10. 桌宠支持多档大小调整，选择后立即生效并自动保存。
11. 重制多尺寸高清程序图标，改善任务栏小图标的清晰度。""",
    ),
    (
        "v1.3.8",
        """v1.3.8 更新内容
1. PC 窗口标题默认改为“自动”，同时识别国服“鸣潮”和国际服 Steam 版“Wuthering Waves”。
2. 修复误选 199x34 等同名启动器或辅助小窗口的问题，优先选择真实 Unreal 游戏窗口。
3. 修复任务识别阶段把模板缩放固定为 1.0、导致实际上只有 1920x1080 可用的问题。
4. 模板匹配改用更耐缩放的灰度抗锯齿识别，保持原阈值，减少缩放后的漏识别与误点风险。
5. 已验证 1920x1080、1600x900、1536x864 和 1280x720 等 16:9 分辨率。""",
    ),
    (
        "v1.3.7",
        """v1.3.7 更新内容
1. 新增第二款桌宠“爱弥斯”及专属动画、气泡语言、主动闲聊与欢迎反馈。
2. 新增可选“爱弥斯主题”；主题与对应桌宠自动绑定，同时保留达妮娅主题和原版简约主题。
3. 达妮娅与爱弥斯会更自然地称呼用户为“漂泊者”，并保留各自独立人格。
4. 自动任务无法启动或运行失败时，桌宠会直接诊断管理员权限、窗口比例、模板与正确起始界面。
5. 优化失败反馈速度，并补充“鼠标未移动成功”等运行错误的即时可爱提醒。
6. 图像匹配改为内置 NumPy 实现，不再依赖 SciPy，避免诊断时报缺少模块。
7. 默认程序窗口调整为 1280×1280，并继续支持全局停止快捷键 Ctrl + Alt + S。""",
    ),
    (
        "v1.3.6",
        """v1.3.6 更新内容
1. 加入 Q 版桌宠“达妮娅”，支持状态动作、可爱气泡、主动闲聊和运行诊断。
2. 加入可选“达妮娅主题”，使用粉色界面与星海背景横幅。
3. 保留原版简约主题，可在“设置 → 程序主题”中随时切换。
4. 达妮娅主题以独立压缩包保存，程序直接读取，额外占用约 49 KB。
5. 新增全局停止快捷键 Ctrl + Alt + S，焦点在游戏窗口时也能请求停止任务。
6. 桌宠触发自动任务时不再显示重复的开始确认窗口。""",
    ),
    ("v1.3.5", UPDATE_NOTICE.split("\n使用前请确认", 1)[0]),
    (
        "v1.3.4",
        """v1.3.4 更新内容
1. 恢复更新公告记录中的 v1.3.1。
2. 更新公告历史改为按版本追加，旧公告不再被覆盖。
3. 新增“关于”功能，可查看版本号并跳转至作者的 B 站视频和 GitHub 仓库。
4. 保留随机点击、随机间隔和稳定游戏截图逻辑。""",
    ),
    (
        "v1.3.3",
        """v1.3.3 更新内容
1. 图像识别点击会在模板方框内部随机选择安全落点。
2. 保留每个模板原有的点击偏移，并避开方框边缘。
3. 每次点击后的间隔会在原固定值上下 0.2 秒内随机。
4. 保留 v1.3.2 的稳定游戏截图与坐标映射逻辑。""",
    ),
    (
        "v1.3.2",
        """v1.3.2 更新内容
1. PC 客户端优先使用不受其他窗口遮挡的窗口捕获。
2. DirectX 窗口不支持离屏捕获时，自动置前游戏并截取完整客户区。
3. 检测游戏窗口、制作模板和执行识别统一使用同一套稳定截图逻辑。
4. 保留原有截图坐标到游戏客户区、屏幕坐标的映射方式。""",
    ),
    (
        "v1.3.1",
        """v1.3.1 更新内容
1. 新增抽取概率计算，可以分别填写角色水位和武器水位。
2. 新增“现在是否拥有大保底”选项，角色概率可按当前保底状态计算。
3. 优化小概率显示，不再把极低概率显示成 0.00%。
4. 保留原有自动周历、模板识别和循环点击功能。""",
    ),
]
LOCAL_TZ = timezone(timedelta(hours=8))
PREVIEW_ASPECT = 16 / 9
PREVIEW_MAX_HEIGHT = 300
PREVIEW_MIN_HEIGHT = 170
THEME_BANNER_HEIGHT = 176
STOP_HOTKEY_ID = 0xB136
STOP_HOTKEY_LABEL = "Ctrl + Alt + S"
MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_NOREPEAT = 0x4000
HOTKEY_MODIFIERS = {"CTRL": (MOD_CONTROL, 0x11), "ALT": (MOD_ALT, 0x12),
                    "SHIFT": (0x0004, 0x10), "WIN": (0x0008, 0x5B)}
HOTKEY_DEFAULTS = (STOP_HOTKEY_LABEL, "Ctrl + Alt + T", "Ctrl + Alt + B")
HOTKEY_KEYS = {**{key: ord(key) for key in "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789"},
               **{f"F{index}": 0x6F + index for index in range(1, 25)},
               "SPACE": 0x20, "TAB": 0x09, "ENTER": 0x0D, "ESC": 0x1B,
               "INSERT": 0x2D, "DELETE": 0x2E, "HOME": 0x24, "END": 0x23,
               "PAGEUP": 0x21, "PAGEDOWN": 0x22, "LEFT": 0x25, "UP": 0x26, "RIGHT": 0x27, "DOWN": 0x28}


def parse_task_hotkey(text):
    parts = [part.strip().upper() for part in text.split("+")]
    modifiers = parts[:-1]
    if (parts[-1] not in HOTKEY_KEYS or len(set(modifiers)) != len(modifiers)
            or any(part not in HOTKEY_MODIFIERS for part in modifiers)):
        raise ValueError("请输入类似 Ctrl + Alt + S 或 F8 的快捷键。")
    return sum(HOTKEY_MODIFIERS[part][0] for part in modifiers), HOTKEY_KEYS[parts[-1]]
WM_HOTKEY = 0x0312
WM_QUIT = 0x0012
DIAGNOSTIC_START_TEMPLATE = "menu1.png"
FONT_FAMILY = "Microsoft YaHei UI"
MONO_FONT = "Consolas"
SIMPLE_COLORS = {
    "app_bg": "#f5f5f7",
    "panel": "#ffffff",
    "panel_alt": "#fbfbfd",
    "line": "#d2d2d7",
    "line_soft": "#e5e5ea",
    "text": "#1d1d1f",
    "muted": "#6e6e73",
    "primary": "#007aff",
    "primary_hover": "#0a84ff",
    "danger": "#ff3b30",
    "preview": "#111318",
}
DANIYA_COLORS = {
    "app_bg": "#fff4f8",
    "panel": "#fffafd",
    "panel_alt": "#fff0f6",
    "line": "#e9b9cf",
    "line_soft": "#f3d9e5",
    "text": "#402c39",
    "muted": "#806474",
    "primary": "#d65f98",
    "primary_hover": "#e976ab",
    "danger": "#c94f73",
    "preview": "#241d2d",
}
AEMEATH_COLORS = {
    "app_bg": "#fff7fb",
    "panel": "#fffdfd",
    "panel_alt": "#fff0f7",
    "line": "#e8b7ce",
    "line_soft": "#f3d9e6",
    "text": "#43303f",
    "muted": "#856778",
    "primary": "#d95d9d",
    "primary_hover": "#ee78b4",
    "danger": "#c84e78",
    "preview": "#252336",
}
JINGRAN_COLORS = {
    "app_bg": "#0a1117",
    "panel": "#101a22",
    "panel_alt": "#15232c",
    "line": "#31515c",
    "line_soft": "#243a43",
    "text": "#edf4f4",
    "muted": "#9ab0b5",
    "primary": "#42c8dc",
    "primary_hover": "#6edbe8",
    "danger": "#d17a58",
    "preview": "#050a0f",
}
CARTETHYIA_COLORS = {
    "app_bg": "#edf4ff",
    "panel": "#f9fbff",
    "panel_alt": "#e3edfb",
    "line": "#9db6d8",
    "line_soft": "#cbd9ec",
    "text": "#1c2c4a",
    "muted": "#587096",
    "primary": "#315faf",
    "primary_hover": "#4778ca",
    "danger": "#9d5366",
    "preview": "#09152b",
}
XIUAN_COLORS = {
    "app_bg": "#080f21",
    "panel": "#121c32",
    "panel_alt": "#172640",
    "line": "#46648a",
    "line_soft": "#304661",
    "text": "#eef7ff",
    "muted": "#b4c9e3",
    "primary": "#559be0",
    "primary_hover": "#73b7f1",
    "danger": "#ec909b",
    "preview": "#050c1a",
}
SIGRIKA_COLORS = {
    "app_bg": "#fff4e5", "panel": "#fffdfa", "panel_alt": "#ffeed8",
    "line": "#cb9366", "line_soft": "#ebceb0", "text": "#46271f",
    "muted": "#80543f", "primary": "#b34c17", "primary_hover": "#953b12",
    "danger": "#b62e39", "preview": "#1f1721",
}
THEME_DEFINITIONS = {
    "orange": {
        "pack": APP_DIR / "optional-themes" / "sigrika-theme.wwbstheme",
        "manifest_id": "sigrika-sunrise", "name": "西格莉卡主题",
        "colors": SIGRIKA_COLORS, "banner_title": "西格莉卡",
        "banner_subtitle": "“西格莉卡”，又或者是……“未来的秘日六席”？\n对于你来说，更喜欢哪个名字呢？",
        "banner_overlay": (255, 242, 218, 230), "banner_text": "#723011",
        "banner_muted": "#563629", "focus_y": 0.49,
    },
    "daniya": {
        "pack": DANIYA_THEME_PACK,
        "manifest_id": "daniya-pink",
        "name": "达妮娅主题",
        "colors": DANIYA_COLORS,
        "banner_title": "达妮娅",
        "banner_subtitle": "我不太擅长战斗啦……可以申请偷懒吗？",
        "banner_overlay": (24, 18, 42, 34),
        "banner_text": "#fff7fb",
        "banner_muted": "#f5c9dd",
        "focus_y": 0.38,
    },
    "aemeath": {
        "pack": AEMEATH_THEME_PACK,
        "manifest_id": "aemeath-pink-tech",
        "name": "爱弥斯主题",
        "colors": AEMEATH_COLORS,
        "banner_title": "爱弥斯",
        "banner_subtitle": "拯救什么这种事，本来就很酷，很美好啊。",
        "banner_overlay": (255, 244, 250, 28),
        "banner_text": "#4a3043",
        "banner_muted": "#8a5d77",
        "focus_y": 0.24,
    },
    "jingran": {
        "pack": JINGRAN_THEME_PACK,
        "manifest_id": "jingran-cyan-night",
        "name": "景燃主题",
        "colors": JINGRAN_COLORS,
        "banner_title": "景燃",
        "banner_subtitle": "行于阴阳未判之处，踏遍祸福未卜之途，借阴路而行，自也向死地而生。",
        "banner_overlay": (3, 9, 15, 72),
        "banner_text": "#f3f7f4",
        "banner_muted": "#b9eaf0",
        "focus_y": 0.48,
    },
    "cartethyia": {
        "pack": CARTETHYIA_THEME_PACK,
        "manifest_id": "cartethyia-fate-tide",
        "name": "卡提希娅主题",
        "colors": CARTETHYIA_COLORS,
        "banner_title": "卡提希娅",
        "banner_subtitle": "“即便身处命运的漩涡，我也有想要坚持的事。”——卡提希娅",
        "banner_overlay": (4, 16, 42, 92),
        "banner_text": "#f8fbff",
        "banner_muted": "#d9e8ff",
        "focus_y": 0.43,
    },
    "xiuan": {
        "pack": XIUAN_THEME_PACK,
        "manifest_id": "xiuan-blue-night",
        "name": "守岸人主题",
        "colors": XIUAN_COLORS,
        "banner_title": "守岸人",
        "banner_subtitle": xiuan_persona.SIGNATURE_LINE,
        "banner_overlay": (5, 14, 33, 72),
        "banner_text": "#f8fbff",
        "banner_muted": "#daeeff",
        "focus_y": 0.37,
    },
}
# Keep the original appearance until the user chooses a mode.
APPEARANCE_PALETTES = {
    "orange": ("light", SIGRIKA_COLORS, {
        "app_bg": "#19141d", "panel": "#271e28", "panel_alt": "#352731",
        "line": "#96654f", "line_soft": "#594048", "text": "#fff3de",
        "muted": "#e5bea3", "primary": "#ffac63", "primary_hover": "#ffc186",
        "danger": "#ff9498", "preview": "#100d16",
    }),
    "simple": ("light", SIMPLE_COLORS,
        {
            "app_bg": "#111419", "panel": "#1a1e25", "panel_alt": "#222832",
            "line": "#4b5869", "line_soft": "#343f4e", "text": "#f0f3f7",
            "muted": "#b4becd", "primary": "#73b6ff", "primary_hover": "#90c6ff",
            "danger": "#ff9691", "preview": "#090c10",
        }),
    "daniya": ("light", DANIYA_COLORS,
        {
            "app_bg": "#21151f", "panel": "#2c1c29", "panel_alt": "#392537",
            "line": "#6d4960", "line_soft": "#53364a", "text": "#fff1f8",
            "muted": "#dbb8cd", "primary": "#f29ac8", "primary_hover": "#ffb3d9",
            "danger": "#ff9cae", "preview": "#170f17",
        }),
    "aemeath": ("light", AEMEATH_COLORS,
        {
            "app_bg": "#221324", "panel": "#2d1930", "panel_alt": "#39213d",
            "line": "#72517d", "line_soft": "#573859", "text": "#fff0fa",
            "muted": "#d9b9db", "primary": "#ee9cdb", "primary_hover": "#ffb4eb",
            "danger": "#ff9fae", "preview": "#140e1c",
        }),
    "jingran": ("dark", JINGRAN_COLORS,
        {
            "app_bg": "#eaf5f3", "panel": "#f9fdfc", "panel_alt": "#dceeed",
            "line": "#86adb0", "line_soft": "#bed8d8", "text": "#172d35",
            "muted": "#45626b", "primary": "#176577", "primary_hover": "#227789",
            "danger": "#9e452d", "preview": "#0a171e",
        }),
    "cartethyia": ("light", CARTETHYIA_COLORS,
        {
            "app_bg": "#0c1528", "panel": "#131f36", "panel_alt": "#1a2a48",
            "line": "#47668e", "line_soft": "#344b71", "text": "#edf5ff",
            "muted": "#b0c6e6", "primary": "#88b6ff", "primary_hover": "#a3c8ff",
            "danger": "#f5a2b7", "preview": "#070e1c",
        }),
    "xiuan": ("dark", XIUAN_COLORS,
        {
            "app_bg": "#edf6ff", "panel": "#fafcff", "panel_alt": "#e1eefb",
            "line": "#8ca9cb", "line_soft": "#c2d6ea", "text": "#172e4d",
            "muted": "#486487", "primary": "#2265a4", "primary_hover": "#2c73b7",
            "danger": "#a73b55", "preview": "#0b172a",
        }),
}


def theme_palette(theme_id: str, preferred_mode: str | None) -> tuple[str, dict[str, str]]:
    default_mode, default_colors, alternate_colors = APPEARANCE_PALETTES.get(
        theme_id, APPEARANCE_PALETTES["simple"])
    mode = preferred_mode if preferred_mode in ("light", "dark") else default_mode
    return mode, default_colors if mode == default_mode else alternate_colors


PET_DEFINITIONS = {
    "orange": {
        "name": "西格莉卡", "frames": APP_DIR / "pet-assets" / "orange-chibi" / "frames",
        "scale": 1.0, "alpha_cutoff": 128,
        "event_line": orange_persona.event_line, "idle_line": orange_persona.idle_line,
        "welcome_dialogue": lambda: "前辈，你回来啦！",
        "bubble_palette": {"body":"#fff7e6","outline":"#df8f43","badge":"#cd6124",
                           "text":"#663416","shadow":"#ae734d","badge_outline":"#bd541d"},
    },
    "daniya": {
        "name": "达妮娅",
        "frames": APP_DIR / "pet-assets" / "pink-lace-chibi" / "frames",
        "scale": 1.15,
        "alpha_cutoff": 128,
        "event_line": daniya_event_line,
        "idle_line": daniya_idle_line,
        "bubble_palette": {},
    },
    "aemeath": {
        "name": "爱弥斯",
        "frames": APP_DIR / "pet-assets" / "aemeath-chibi" / "frames-sharp",
        "scale": 1.0,
        "alpha_cutoff": 128,
        "event_line": aemeath_event_line,
        "idle_line": aemeath_idle_dialogue,
        "welcome_dialogue": aemeath_welcome_dialogue,
        "bubble_palette": {
            "shadow": "#cdb8dc",
            "body": "#fffafd",
            "outline": "#df8fbc",
            "badge": "#d75f9d",
            "badge_outline": "#bd4f89",
            "ornament": "#70ddeb",
            "ornament_outline": "#36bcca",
            "text": "#54384f",
        },
    },
    "jingran": {
        "name": "景燃",
        "frames": APP_DIR / "pet-assets" / "jingran-chibi" / "frames",
        "look_spritesheet": APP_DIR / "pet-assets" / "jingran-chibi" / "spritesheet.webp",
        "scale": 1.0,
        "alpha_cutoff": 128,
        "event_line": jingran_event_line,
        "idle_line": jingran_idle_line,
        "welcome_dialogue": jingran_welcome_dialogue,
        "bubble_palette": {
            "shadow": "#071015",
            "body": "#111d25",
            "outline": "#4ac8d8",
            "badge": "#b99455",
            "badge_outline": "#d2b273",
            "ornament": "#60d8e6",
            "ornament_outline": "#2b9eb0",
            "text": "#edf7f7",
        },
    },
    "cartethyia": {
        "name": "卡提希娅",
        "frames": APP_DIR / "pet-assets" / "cartethyia-chibi" / "frames",
        "look_spritesheet": APP_DIR / "pet-assets" / "cartethyia-chibi" / "spritesheet.webp",
        "scale": 1.0,
        "alpha_cutoff": 128,
        "event_line": cartethyia_event_line,
        "idle_line": cartethyia_idle_line,
        "welcome_dialogue": cartethyia_welcome_dialogue,
        "bubble_palette": {
            "shadow": "#17233d",
            "body": "#f8fbff",
            "outline": "#6687c7",
            "badge": "#315baf",
            "badge_outline": "#d1b978",
            "ornament": "#7fc9ee",
            "ornament_outline": "#3e75bb",
            "text": "#24324e",
        },
    },
    "xiuan": {
        "name": "守岸人",
        "frames": APP_DIR / "pet-assets" / "xiuan-chibi" / "frames",
        "scale": 1.0,
        "alpha_cutoff": 128,
        "event_line": xiuan_persona.event_line,
        "idle_line": xiuan_persona.idle_line,
        "welcome_dialogue": xiuan_persona.welcome_dialogue,
        "bubble_palette": {
            "shadow": "#101d38",
            "body": "#f3f9ff",
            "outline": "#749cce",
            "badge": "#27548c",
            "badge_outline": "#426da6",
            "ornament": "#72cafa",
            "ornament_outline": "#3882bc",
            "text": "#203b61",
        },
    },
}

PET_AGENT_PROMPT_LAYERS = {
    "orange": orange_persona.PROMPTS,
    "daniya": (daniya_system_prompt, daniya_character_prompt, daniya_personality_prompt, daniya_dialogue_prompt),
    "aemeath": (aemeath_system_prompt, aemeath_character_prompt, aemeath_personality_prompt, aemeath_dialogue_prompt),
    "jingran": (jingran_system_prompt, jingran_character_prompt, jingran_personality_prompt, jingran_dialogue_prompt),
    "cartethyia": (
        cartethyia_system_prompt,
        cartethyia_character_prompt,
        cartethyia_personality_prompt,
        cartethyia_dialogue_prompt,
    ),
    "xiuan": (
        xiuan_persona.SYSTEM_PROMPT,
        xiuan_persona.CHARACTER_PROMPT,
        xiuan_persona.PERSONALITY_PROMPT,
        xiuan_persona.DIALOGUE_PROMPT,
    ),
}

PET_AGENT_FALLBACKS = {
    "orange": orange_persona.reply,
    "daniya": daniya_respond_to_user,
    "aemeath": lambda message: aemeath_respond_to_user(message).text,
    "jingran": lambda message: jingran_respond_to_user(message).text,
    "cartethyia": lambda message: cartethyia_respond_to_user(message).text,
    "xiuan": xiuan_persona.respond_to_user,
}

AGENT_TASK_LABELS = {
    "run_daily": "一键日常（2轮双倍）",
    "run_weekly_rewards": "周常拿满奖励（15轮）",
    "run_4c_30": "4C刷取（30次）",
    "stop_task": "停止当前任务",
    "diagnose": "运行诊断",
}

PET_AGENT_DIALOG_THEMES = {
    "orange": {
        "background": "#fff8eb", "header": "#ffe4ba", "title": "#68351e", "muted": "#885537",
        "border": "#e6aa6f", "editor": "#ffffff", "accent": "#af4e14", "accent_active": "#903906",
        "cancel": "#ffeacc", "cancel_text": "#63371e", "subtitle": "前辈，今天想一起探索什么？",
    },
    "daniya": {
        "background": "#fff3fa", "header": "#f7dbea", "title": "#713954", "muted": "#9b6480",
        "border": "#df8fbc", "editor": "#fffafd", "accent": "#d75f9d", "accent_active": "#bd4f89",
        "cancel": "#f3e1eb", "cancel_text": "#765469", "subtitle": "嗯……想和我说什么？",
    },
    "aemeath": {
        "background": "#f5fbff", "header": "#e4f6fb", "title": "#365b76", "muted": "#668ba2",
        "border": "#70ddeb", "editor": "#ffffff", "accent": "#d75f9d", "accent_active": "#bd4f89",
        "cancel": "#e3f2f7", "cancel_text": "#4e7187", "subtitle": "漂泊者，今天想和我聊什么？",
    },
    "jingran": {
        "background": "#101a22", "header": "#162732", "title": "#edf7f7", "muted": "#8db3ba",
        "border": "#4ac8d8", "editor": "#1b2b35", "accent": "#b99455", "accent_active": "#9f7b40",
        "cancel": "#243640", "cancel_text": "#c2d7d9", "subtitle": "有话直说，我听着。",
    },
    "cartethyia": {
        "background": "#eef7ff", "header": "#dceeff", "title": "#173d6b", "muted": "#56779d",
        "border": "#8ab9e8", "editor": "#ffffff", "accent": "#4a91d2", "accent_active": "#397fbe",
        "cancel": "#e5eef7", "cancel_text": "#476582", "subtitle": "义人，想和我说些什么？",
    },
    "xiuan": {
        "background": "#f0f7ff", "header": "#dbeafe", "title": "#203b61", "muted": "#4c678a",
        "border": "#91b0d5", "editor": "#ffffff", "accent": "#2e63a0", "accent_active": "#254f81",
        "cancel": "#e2edfa", "cancel_text": "#3c5c82", "subtitle": "我在。想聊些什么？",
    },
}

COLORS = dict(SIMPLE_COLORS)
ADDABLE_ROTATION_ACTIONS = {kind: spec for kind, spec in ACTION_SPECS.items()
                           if kind not in {"skill", "ultimate", "echo"}}
def needs_style_guide(folder):
    return not any((folder/name).exists() for name in (
        "style-guide.done", "local-settings-import.json", "local-settings-discovery.json",
        "theme-settings.json", "pet-settings.json", "pet-display-settings.json", "update-notice.json"))


def _active_persona(ui):
    return getattr(ui, "_sigrika", None) or getattr(ui, "_shouanren", None)


class App:
    def __init__(self, root: Tk, cli_request=None):
        self._first_style = needs_style_guide(USER_SETTINGS_DIR)
        self._cli_run_request = cli_request
        self.root = root
        try:
            self._settings_import_receipt = verify_import_receipt(USER_SETTINGS_DIR)
        except (OSError, ValueError, TypeError, KeyError, AttributeError) as exc:
            self._settings_import_receipt = {'failed': [str(exc)]}
        preferred_pet_id = self._load_pet_preference()
        self.theme_id = self._load_theme_preference()
        self.pet_id = self._select_startup_pet(preferred_pet_id, self.theme_id)
        self.pet_definition = PET_DEFINITIONS[self.pet_id]
        self.pet_name = str(self.pet_definition["name"])
        self._sigrika = (orange_persona.Persona(USER_SETTINGS_DIR / orange_persona.STATE_FILE)
                         if self.pet_id == "orange" else None)
        self._shouanren = (xiuan_persona.Persona(USER_SETTINGS_DIR / xiuan_persona.STATE_FILE)
                          if self.pet_id == "xiuan" else None)
        self.appearance_mode, palette = theme_palette(
            self.theme_id, self._load_appearance_preference())
        COLORS.update(palette)
        self.root.title(f"wwbs {APP_VERSION}（构建 {APP_BUILD}）")
        self._app_icon_photo = None
        if APP_ICON.exists():
            self.root.iconbitmap(str(APP_ICON))
            try:
                with Image.open(APP_ICON) as icon_image:
                    self._app_icon_photo = ImageTk.PhotoImage(icon_image.convert("RGBA"))
                self.root.iconphoto(True, self._app_icon_photo)
            except Exception:
                pass
        apply_windows_taskbar_icon(self.root, APP_ICON)
        self.root.after(250, lambda: apply_windows_taskbar_icon(self.root, APP_ICON))
        self._configure_main_window_size()
        self.config_path = StringVar(value=str(DEFAULT_CONFIG))
        self.target_mode = StringVar(value="client")
        self.window_title = StringVar(value="自动")
        self.expected_resolution = StringVar(value="1920x1080")
        self.adb_path = StringVar(value="adb")
        self.device_id = StringVar(value="")
        try:
            saved_connection = json.loads(CONNECTION_CONFIG.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            saved_connection = {}
        if isinstance(saved_connection, dict):
            for key in ('adb_path', 'device_id'):
                value = saved_connection.get(key)
                if isinstance(value, str):
                    getattr(self,key).set(value)
        self.combat_skill_key = StringVar(value=self._load_combat_skill_key())
        self.combat_ultimate_key = StringVar(value=self._load_combat_ultimate_key())
        boss_options = self._load_boss_challenge_settings()
        self.boss_challenge_target = StringVar(value=boss_options["target"])
        self.boss_challenge_level = StringVar(value=boss_options["level"])
        self.boss_challenge_count = StringVar(value=str(boss_options["count"]))
        self.daily_zone = StringVar(value=self._load_daily_zone())
        try:
            orb_value = json.loads(DAILY_CONFIG.read_text(encoding='utf-8')).get('orb_confidence', .45)
        except (OSError, ValueError, AttributeError):
            orb_value = .45
        self.daily_orb_confidence = StringVar(value=f'{orb_confidence(orb_value):.0%}')
        self.auto_shutdown_enabled = BooleanVar(value=self._load_app_flag("shutdown_after_task"))
        self.auto_close_game_enabled = BooleanVar(value=self._load_app_flag("close_game_after_task"))
        self.weekly_test_mode = BooleanVar(value=self._load_app_flag("weekly_test_mode"))
        self.story_skip_enabled = BooleanVar(value=False)
        self.four_c_location = StringVar(value="副本")
        self.skip_4c_absorb = BooleanVar(value=self._read_ui_preferences().get("skip_4c_absorb") is True)
        self.auto_4c_revive = BooleanVar(value=self._read_ui_preferences().get("auto_4c_revive") is True)
        self.forgery_target = StringVar(value=FORGERY_ZONES[0])
        saved_gadget = str(self._read_ui_preferences().get("dice_duel_gadget_key", "T") or "T").strip()
        if saved_gadget not in ("T", "E", "G", "Z", "X", "禁用"):
            saved_gadget = "T"
        self.dice_duel_gadget_key = StringVar(value=saved_gadget)
        self.forgery_count = StringVar(value="1")
        self.pet_size = StringVar(value=f"{self._load_pet_size_percent()}%")
        self.pet_visible = self._load_pet_visible()
        self.pet_supports_look_controls = self.pet_id in {"jingran", "cartethyia"}
        self.pet_look_enabled = BooleanVar(
            value=(
                self._load_pet_feature_enabled(self.pet_id, "look_at_pointer", True)
                if self.pet_supports_look_controls
                else False
            )
        )
        self.pet_auto_jump_enabled = BooleanVar(
            value=self._load_pet_feature_enabled(self.pet_id, "auto_jump", True)
        )
        agent_config = LocalAgentConfig.load(CARTETHYIA_AGENT_CONFIG)
        if not agent_config.bridge_token:
            agent_config = replace(agent_config, bridge_token=secrets.token_urlsafe(24))
        self.sillytavern_bridge = SillyTavernBridge(agent_config.bridge_token)
        self.cartethyia_agent_enabled = BooleanVar(value=agent_config.enabled)
        self.cartethyia_agent_endpoint = StringVar(value=agent_config.endpoint)
        self.cartethyia_agent_model = StringVar(value=agent_config.model)
        self.agent_provider = StringVar(value={"openai": "OpenAI 兼容 API", "deepseek": "DeepSeek API", "sillytavern": "SillyTavern 酒馆"}.get(agent_config.provider, "Ollama 本地"))
        self.agent_api_key = StringVar(value=agent_config.api_key)
        self.cartethyia_agent_endpoint.trace_add('write', lambda *_: self.agent_api_key.set(""))
        self.agent_bridge_token = StringVar(value=agent_config.bridge_token)
        saved_update_auth = load_update_auth(UPDATE_AUTH_CONFIG)
        self.github_update_token = StringVar(value=saved_update_auth.token)
        self.github_update_status = StringVar(value=self._github_update_status_text(saved_update_auth))
        self._update_token_checking = False
        self._update_token_check_id = 0
        self.agent_discovered_choice = StringVar()
        self._discovered_models = {}
        self._model_scan_busy = False
        self.cartethyia_agent_status = StringVar(
            value="已启用，等待连接测试" if agent_config.enabled else "未启用，不会发送聊天请求或下载模型"
        )
        persona_prompt = "\n\n".join(PET_AGENT_PROMPT_LAYERS[self.pet_id])
        self.cartethyia_agent = LocalCartethyiaAgent(
            agent_config,
            persona_prompt,
            character_name=self.pet_name,
            fallback_reply=PET_AGENT_FALLBACKS[self.pet_id],
            bridge=self.sillytavern_bridge,
            **({"persona_context": _active_persona(self).context,
                "reply_filter": orange_persona.allow_reply if self._sigrika else xiuan_persona.allow_reply} if _active_persona(self) else {}),
        )
        self._agent_chat_busy = False
        self.chat_history = ChatHistory(USER_SETTINGS_DIR / "pet-chat-history.json")
        self.dry_run = BooleanVar(value=True)
        self.status = StringVar(value="准备就绪")
        rain_settings = load_rain_settings(RAIN_CONFIG)
        self.rain_mode = StringVar(value='关闭')  # Every launch is explicitly off.
        self.rain_level = StringVar(value=rain_settings['level'])
        self.rain_strength = StringVar(value=rain_settings['strength'])
        self.rain_volume = StringVar(value=f"{rain_settings['volume']}%")
        self.rain_status = StringVar(value='雨幕已关闭')
        self.rain_overlay = None
        self.rain_music = RainMusic()
        self._boss_rain_watcher = None
        self._boss_rain_active = False
        self._rain_music_error = ''
        self.device_status = StringVar(value="窗口未检测")
        self.template_status = StringVar(value="尚未启动任务")
        self.prob_astrite = StringVar(value="0")
        self.prob_pulls = StringVar(value="0")
        self.prob_character_pity = StringVar(value="0")
        self.prob_character_guaranteed = BooleanVar(value=False)
        self.prob_weapon_pity = StringVar(value="0")
        self.prob_character_target = StringVar(value="0")
        self.prob_weapon_target = StringVar(value="0")
        self.prob_result = StringVar(value="输入星声、角色水位、武器水位和目标数量后，点击计算。")
        self.rotation_choice = StringVar()
        self._syncing_probability_inputs = False
        self.prob_astrite.trace_add("write", self._sync_pulls_from_astrite)
        self.prob_pulls.trace_add("write", self._sync_astrite_from_pulls)
        self.log_queue: queue.Queue[str] = queue.Queue()
        self._log_lock = threading.Lock()
        self._log_directory = USER_SETTINGS_DIR / "logs"
        self._session_log_path = None
        try:
            self._session_log_path = create_session_log(self._log_directory)
            prune_session_logs(self._log_directory)
        except OSError as exc:
            self._log(f"运行日志文件夹处理失败：{exc}")
        try:
            self.rotation_store = load_store(COMBAT_PRESETS_CONFIG)
        except (OSError, ValueError, TypeError) as exc:
            self.rotation_store = default_store()
            self._log(f"战斗排轴配置读取失败，已使用默认轴：{exc}")
        self.tasks: list[WeeklyTask] = []
        self.stop_event = threading.Event()
        self._manual_stop_requested = False
        self.worker: threading.Thread | None = None
        self.max_cycles: int | None = None
        self.preview_photo = None
        self.preview_source: Path | None = None
        self.preview_title = ""
        self.desktop_pet: DesktopPet | None = None
        self.theme_status = StringVar(value=self._theme_status_text())
        self.pet_status = StringVar(value=f"当前：{self.pet_name}")
        self.theme_banner_photo = None
        self.theme_banner_source = None
        self._theme_banner_resize_job = None
        self._load_task_hotkeys()
        self._hotkey_thread_id: int | None = None
        self._hotkey_registered = False
        self._hotkey_ready = threading.Event()
        self._hotkey_triggered = threading.Event()
        self._hotkey_stop_only = threading.Event()
        self._hotkey_shutdown = threading.Event()
        self._hotkey_status_reported = False
        self._hotkey_poll_job = None
        self._hotkey_was_down = False
        self._last_hotkey_stop_at = 0.0
        self._last_mouse_admin_warning_at = 0.0
        self._admin_restart_requested = False
        self._preflight_running = False
        self._last_started_tasks: list[WeeklyTask] = []
        self._last_task_started_at = 0.0
        self._last_job_options = {}
        self._active_runner = None
        self._active_controller = None

        self._build_ui()
        for key in ('target_mode','window_title','expected_resolution','adb_path','device_id'):
            getattr(self,key).trace_add('write', self._save_connection_settings)
        self._load_config(silent=True)
        self._drain_logs()
        self.root.protocol("WM_DELETE_WINDOW", self._close_app)
        self._start_stop_hotkey()
        self.root.after(800, self._scan_local_models)
        if "--admin-restarted" in sys.argv and is_running_as_admin():
            self._log("检测到未开启管理员模式，已通过管理员模式打开")

    def _on_main_window_ready(self) -> None:
        """Schedule modal startup UI only after the opaque main frame is visible."""
        if getattr(self, '_startup_ui_scheduled', False):
            return
        self._startup_ui_scheduled = True
        signal_update_ready()
        self.root.after(160, self._start_desktop_pet)
        self.root.after(200, self._report_settings_import)
        if self._schedule_cli_task():
            return
        if not ('--admin-restarted' in sys.argv and is_running_as_admin()):
            self.root.after(300, self._show_startup_notice_once)
        if getattr(sys, 'frozen', False) and not os.environ.get('WWBS_UPDATE_READY'):
            if (Path(os.environ.get("LOCALAPPDATA", ".")) / "WWBS" / "desktop-health.txt").is_file():
                try:
                    subprocess.Popen([str(APP_DIR / "WWBSDesktop.exe"), "--boot"])
                except OSError:
                    self._log("未能启动分身环境诊断。")
            self.root.after(1200, self._startup_detect_local_settings)
            self.root.after(2500, lambda: self._check_for_updates(automatic=True))

    def _schedule_cli_task(self) -> bool:
        request = getattr(self, '_cli_run_request', None)
        if request is None or request.run is None:
            return False
        self._cli_run_request = None
        task = self._quick_task_commands.get(request.run)
        if request.run == 'weekly_entry_check':
            def check_entry():
                self.dry_run.set(False)
                self._start_worker([WeeklyTask(name='周常入口检查', steps=[Step(action='weekly_entry_check')])])
            task = ('周常入口检查（仅确认进度，不开局）', check_entry)
        if task is None:
            options = '、'.join(sorted(self._quick_task_commands))
            self._log(f'命令行任务未知：{request.run}。可用任务：{options}。')
            return False
        if self.target_mode.get() != 'client':
            self._log('命令行快捷任务需要在设置中选择 PC 客户端模式。')
            return False

        title, run_task = task
        if request.run == 'combat_4c_custom':
            run_task = lambda: self._start_custom_4c(ask_count=False)
        deadline = time.monotonic() + request.run_wait
        detected_at = None
        self._log(f'命令行任务「{title}」已排队。' if request.run == 'launch_game' else f'命令行任务「{title}」已排队，等待游戏窗口。')

        def poll_window():
            nonlocal detected_at
            if getattr(self, '_update_installing', False) or (self.worker and self.worker.is_alive()):
                self._log(f'命令行任务「{title}」已取消：程序正在执行其他操作。')
                return
            try:
                if request.run != 'launch_game':
                    ClientWindowController(self.window_title.get()).connect()
            except RuntimeError:
                detected_at = None
                if time.monotonic() >= deadline:
                    self._log(f'命令行任务「{title}」未启动：等待游戏窗口超时。')
                    return
            else:
                now = time.monotonic()
                if detected_at is None:
                    detected_at = now
                if now - detected_at >= request.run_delay:
                    self._log(f'正在启动命令行任务「{title}」。')
                    run_task()
                    return
            self.root.after(250, poll_window)

        self.root.after_idle(poll_window)
        return True

    @staticmethod
    def _theme_pack_valid(theme_id: str, path: Path | None = None) -> bool:
        definition = THEME_DEFINITIONS.get(theme_id)
        if definition is None:
            return False
        candidate = path or Path(definition["pack"])
        try:
            with zipfile.ZipFile(candidate) as archive:
                names = set(archive.namelist())
                if not {"theme.json", "background.webp"}.issubset(names):
                    return False
                manifest = json.loads(archive.read("theme.json").decode("utf-8"))
                return manifest.get("id") == definition["manifest_id"]
        except (OSError, ValueError, KeyError, zipfile.BadZipFile, json.JSONDecodeError):
            return False

    @classmethod
    def _load_theme_preference(cls) -> str:
        try:
            saved = json.loads(THEME_CONFIG.read_text(encoding="utf-8"))
            # Older beta packages stored a character theme beside the executable.
            # When users extracted a new build over that folder, the stale file
            # incorrectly replaced the intended simple default. Only preferences
            # explicitly written by the current build are now restored.
            if saved.get("explicit") is not True or saved.get("source") != "theme-picker":
                return "simple"
            selected = saved.get("theme", "simple")
        except (OSError, ValueError, json.JSONDecodeError):
            selected = "simple"
        if selected in THEME_DEFINITIONS and cls._theme_pack_valid(selected):
            return selected
        return "simple"

    @staticmethod
    def _load_pet_preference() -> str:
        try:
            selected = json.loads(PET_CONFIG.read_text(encoding="utf-8")).get("pet", "daniya")
        except (OSError, ValueError, json.JSONDecodeError):
            selected = "daniya"
        definition = PET_DEFINITIONS.get(selected)
        if definition and Path(definition["frames"]).exists():
            return selected
        return "daniya"

    @staticmethod
    def _select_startup_pet(preferred_pet_id: str, _theme_id: str) -> str:
        """Keep an explicit pet choice independent from the selected program theme."""
        return preferred_pet_id

    @staticmethod
    def _normalize_pet_size_percent(value: object) -> int:
        try:
            percent = int(round(float(str(value).strip().rstrip("%"))))
        except (TypeError, ValueError):
            return 70
        return max(60, min(160, percent))

    @classmethod
    def _load_pet_size_percent(cls) -> int:
        saved = cls._load_pet_display_settings().get("percent", 70)
        return cls._normalize_pet_size_percent(saved)

    @staticmethod
    def _load_pet_display_settings() -> dict[str, object]:
        try:
            saved = json.loads(PET_DISPLAY_CONFIG.read_text(encoding="utf-8"))
        except (OSError, ValueError, json.JSONDecodeError):
            return {}
        return saved if isinstance(saved, dict) else {}

    @classmethod
    def _load_pet_visible(cls) -> bool:
        return cls._load_pet_display_settings().get("visible", True) is not False

    def _save_pet_display_settings(self, **changes: object) -> None:
        saved = self._load_pet_display_settings()
        saved.update(changes)
        PET_DISPLAY_CONFIG.write_text(
            json.dumps(saved, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    @classmethod
    def _load_pet_feature_enabled(
        cls,
        pet_id: str,
        feature: str,
        default: bool,
    ) -> bool:
        saved = cls._load_pet_display_settings().get(feature)
        if not isinstance(saved, dict):
            return default
        value = saved.get(pet_id, default)
        return value if isinstance(value, bool) else default

    def _save_pet_feature_enabled(self, feature: str, enabled: bool) -> None:
        saved = self._load_pet_display_settings()
        feature_settings = saved.get(feature)
        if not isinstance(feature_settings, dict):
            feature_settings = {}
        feature_settings[self.pet_id] = bool(enabled)
        saved[feature] = feature_settings
        PET_DISPLAY_CONFIG.write_text(
            json.dumps(saved, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    def _apply_pet_look_setting(self) -> None:
        if not self.pet_supports_look_controls:
            return
        enabled = bool(self.pet_look_enabled.get())
        self._save_pet_feature_enabled("look_at_pointer", enabled)
        if self.desktop_pet is not None:
            self.desktop_pet.set_look_enabled(enabled)
        state = "开启" if enabled else "关闭"
        self.status.set(f"{self.pet_name}盯鼠标：{state}")

    def _apply_pet_auto_jump_setting(self) -> None:
        if not self.pet_supports_look_controls:
            return
        enabled = bool(self.pet_auto_jump_enabled.get())
        self._save_pet_feature_enabled("auto_jump", enabled)
        if self.desktop_pet is not None:
            self.desktop_pet.set_auto_jump_enabled(enabled)
        state = "开启" if enabled else "关闭"
        self.status.set(f"{self.pet_name}定时跳跃：{state}")

    def _set_pet_look_enabled(self, enabled: bool) -> None:
        self.pet_look_enabled.set(bool(enabled))
        self._apply_pet_look_setting()

    def _set_pet_auto_jump_enabled(self, enabled: bool) -> None:
        self.pet_auto_jump_enabled.set(bool(enabled))
        self._apply_pet_auto_jump_setting()

    def _save_pet_look_from_menu(self, enabled: bool) -> None:
        self.pet_look_enabled.set(bool(enabled))
        self._save_pet_feature_enabled("look_at_pointer", bool(enabled))
        state = "开启" if enabled else "关闭"
        self.status.set(f"{self.pet_name}盯鼠标：{state}")

    def _save_pet_auto_jump_from_menu(self, enabled: bool) -> None:
        self.pet_auto_jump_enabled.set(bool(enabled))
        self._save_pet_feature_enabled("auto_jump", bool(enabled))
        state = "开启" if enabled else "关闭"
        self.status.set(f"{self.pet_name}定时跳跃：{state}")

    def _save_pet_visibility(self, visible: bool) -> None:
        self.pet_visible = bool(visible)
        self._save_pet_display_settings(visible=self.pet_visible)
        persona = _active_persona(self)
        if persona is not None:
            if not self.pet_visible:
                persona.depart()
            elif self.desktop_pet is not None:
                self._show_persona_welcome()

    def _current_cartethyia_agent_config(self) -> LocalAgentConfig:
        return LocalAgentConfig(
            enabled=bool(self.cartethyia_agent_enabled.get()),
            endpoint=self.cartethyia_agent_endpoint.get().strip(),
            model=self.cartethyia_agent_model.get().strip(),
            provider={"OpenAI 兼容 API": "openai", "DeepSeek API": "deepseek", "SillyTavern 酒馆": "sillytavern"}.get(self.agent_provider.get(), "ollama"),
            api_key=self.agent_api_key.get().strip(),
            bridge_token=self.agent_bridge_token.get().strip(),
        )

    def _save_cartethyia_agent_settings(self, announce: bool = True) -> bool:
        config = self._current_cartethyia_agent_config()
        try:
            if config.enabled and config.provider == "sillytavern":
                if not config.bridge_token:
                    raise ValueError("酒馆桥接密钥不能为空。")
                self.sillytavern_bridge.token = config.bridge_token
                self.sillytavern_bridge.start()
            elif config.enabled:
                service_base(config)
                self.sillytavern_bridge.stop()
            else:
                self.sillytavern_bridge.stop()
            config.save(CARTETHYIA_AGENT_CONFIG)
        except (OSError, ValueError) as exc:
            self.cartethyia_agent_status.set(f"保存失败：{exc}")
            if announce:
                messagebox.showerror("保存失败", f"无法保存本地 Agent 设置：\n{exc}", parent=self.root)
            return False
        self.cartethyia_agent.update_config(config)
        state = "已启用，随机发言已暂停" if config.enabled else "未启用，已恢复主动发言；不会发送聊天请求"
        self.cartethyia_agent_status.set(state)
        if announce:
            self.status.set("桌宠 Agent 设置已保存")
            self._log("桌宠 Agent 连接设置已保存。")
        return True

    def _change_agent_provider(self, _event=None) -> None:
        self.agent_model_picker.set_choices(())
        self.cartethyia_agent_model.set("")
        endpoint = self.cartethyia_agent_endpoint.get().strip()
        if self.agent_provider.get() == "SillyTavern 酒馆":
            self.cartethyia_agent_endpoint.set("")
            self.agent_api_key.set("")
            self.cartethyia_agent_status.set("酒馆模式：保持对应角色会话打开，安装并启用 wwbs 桥接扩展。")
            return
        if self.agent_provider.get() == "DeepSeek API":
            self.cartethyia_agent_endpoint.set("https://api.deepseek.com")
        elif endpoint in {"", "http://127.0.0.1:11434", "http://127.0.0.1:1234/v1", "https://api.deepseek.com"}:
            self.cartethyia_agent_endpoint.set(
                "http://127.0.0.1:1234/v1" if self.agent_provider.get() == "OpenAI 兼容 API"
                else "http://127.0.0.1:11434")
        self.agent_api_key.set("")

    def _scan_local_models(self) -> None:
        if self._model_scan_busy:
            return
        self._model_scan_busy = True
        self.agent_discovery_status.set("正在检测本机模型……")
        def finish(models, error):
            self._model_scan_busy = False
            self._discovered_models = {item.label: item for item in models}
            self.agent_discovery_picker.set_choices(tuple(self._discovered_models))
            self.agent_discovered_choice.set(next(iter(self._discovered_models), ""))
            self.agent_discovery_status.set(error or (
                f"发现 {len(models)} 个模型，从本机模型下拉框直接选择即可。" if models
                else "未发现模型；可启动 Ollama/LM Studio 后重试，或手动填写自定义服务地址。"))
            if models and not self.cartethyia_agent_model.get().strip() and self.agent_provider.get() == "Ollama 本地":
                self._use_discovered_model()
        def work():
            try:
                models = discover_local_models()
            except Exception:
                self.root.after(0, lambda: finish([], "本机检测失败，请手动填写服务地址或稍后重试。"))
            else:
                self.root.after(0, lambda: finish(models, None))
        threading.Thread(target=work, name="pet-model-discovery", daemon=True).start()

    def _use_discovered_model(self, _event=None) -> None:
        model = self._discovered_models.get(self.agent_discovered_choice.get())
        if model is None:
            return
        self.agent_provider.set("OpenAI 兼容 API" if model.provider == "openai" else "Ollama 本地")
        self.cartethyia_agent_endpoint.set(model.endpoint)
        self.cartethyia_agent_model.set(model.model)
        self.agent_api_key.set("")
        self.agent_model_picker.set_choices(tuple(item.model for item in self._discovered_models.values()
                                                       if item.endpoint == model.endpoint))
        self.cartethyia_agent_status.set("已填入模型，请保存设置。" if model.available else
                                       "已填入模型；请先启动对应服务。LM Studio 请先载入模型，再获取服务模型列表选择。")

    def _fetch_agent_models(self) -> None:
        config = self._current_cartethyia_agent_config()
        if config.provider == "sillytavern":
            self.cartethyia_agent_status.set("酒馆模式使用当前会话的模型，无需在这里获取模型。")
            return
        self.cartethyia_agent_status.set("正在获取服务模型列表……")
        def finish(names, error=None):
            if config != self._current_cartethyia_agent_config():
                return
            self.agent_model_picker.set_choices(names)
            if names and config.model not in names:
                self.cartethyia_agent_model.set(names[0])
            self.cartethyia_agent_status.set(error or (f"发现 {len(names)} 个模型，请从模型名称下拉框选择。" if names else "服务未返回模型，请手动填写。"))
        def work():
            try:
                names = list_service_models(config)
            except (RuntimeError, ValueError) as exc:
                self.root.after(0, lambda error=str(exc): finish([], error))
            else:
                self.root.after(0, lambda: finish(names))
        threading.Thread(target=work, name="pet-service-models", daemon=True).start()

    def _test_cartethyia_agent(self) -> None:
        if not self._save_cartethyia_agent_settings(announce=False):
            return
        config = self.cartethyia_agent.config
        if not config.enabled:
            self.cartethyia_agent_status.set("请先勾选“启用桌宠 Agent”并保存。")
            return
        self.cartethyia_agent_status.set("正在测试酒馆会话……" if config.provider == "sillytavern" else "正在测试模型连接……本地模型首次载入可能需要较长时间")

        def work() -> None:
            try:
                reply = self.cartethyia_agent.test_connection()
            except Exception as exc:
                error_text = str(exc)
                self.root.after(0, lambda text=error_text: self.cartethyia_agent_status.set(f"连接失败：{text}"))
                return
            self.root.after(0, lambda: self.cartethyia_agent_status.set(f"连接成功：{reply}"))

        threading.Thread(target=work, name="cartethyia-agent-test", daemon=True).start()

    def _record_pet_chat(self, speaker: str, text: str, pet_id: str | None = None) -> None:
        pet_id = pet_id or self.pet_id
        try:
            self.chat_history.append(pet_id, speaker, text)
        except OSError:
            self._log("聊天记录暂存于内存；文件写入失败，请检查程序目录权限。")
        history = getattr(self, '_pet_chat_composer_history', None)
        if pet_id == self.pet_id and history is not None and history.winfo_exists():
            self._refresh_pet_chat_history(history)

    def _chat_avatar(self, size, pet_id=None):
        pet_id = pet_id or self.pet_id
        cache = self.__dict__.setdefault("_chat_avatars", {})
        key = pet_id, size
        if key not in cache:
            folder = Path(PET_DEFINITIONS[pet_id]["frames"]) / "idle"
            try:
                with Image.open(next(iter(sorted(folder.glob("*.png"))))) as source:
                    sprite = source.convert("RGBA")
                    left, top, right, bottom = sprite.getchannel("A").point(lambda a: 255 if a > 96 else 0).getbbox()
                    side = max(right-left, bottom-top) if pet_id == "orange" else round((bottom-top)*.64)
                    x = (left+right-side)//2
                    icon = sprite.crop((x, top, x+side, top+side)).resize((size,size), Image.Resampling.LANCZOS)
                    cache[key] = ImageTk.PhotoImage(icon, master=self.root)
            except (StopIteration, OSError, TypeError):
                return None
        return cache[key]

    def _build_pet_chat_history(self, parent, height: int = 9) -> Text:
        outer, shell = self._rounded_panel(parent, color=COLORS['panel'], outer_color=parent.cget('bg'))
        outer.pack(fill=BOTH, expand=True, pady=(0, 10))
        history = Text(shell, height=height, width=44, wrap="word", relief="flat",
                       font=(FONT_FAMILY, 10), padx=10, pady=8, bg=COLORS["panel"], fg=COLORS["text"], bd=0, highlightthickness=0)
        scrollbar = self._thin_scrollbar(shell, command=history.yview)
        history.configure(yscrollcommand=scrollbar.set)
        history.pack(side=LEFT, fill=BOTH, expand=True)
        scrollbar.pack(side=RIGHT, fill="y")
        history.tag_configure("user", justify="right", foreground=COLORS["primary"], spacing3=12)
        history.tag_configure("pet", justify="left", foreground=COLORS["text"], spacing3=12)
        self._refresh_pet_chat_history(history)
        return history

    def _refresh_pet_chat_history(self, history: Text) -> None:
        history.configure(state="normal")
        history.delete("1.0", END)
        records = self.chat_history.messages(self.pet_id)
        avatar = self._chat_avatar(28)
        for item in records:
            speaker = item["speaker"]
            if speaker not in ("你", "系统"):
                if self.pet_id == "orange" and speaker == "橘滚滚":
                    speaker = self.pet_name
                if avatar:
                    history.image_create(END, image=avatar, padx=4, align="center")
            history.insert(END, f"{speaker}\n{item['text']}\n\n", "user" if speaker == "你" else "pet")
        if not records:
            history.insert(END, "还没有聊天记录。")
        history.configure(state="disabled")
        history.see(END)

    def _show_pet_chat_history(self) -> None:
        window = Toplevel(self.root)
        window.title(f"{self.pet_name} · 聊天记录")
        window.geometry("520x560")
        window.configure(bg=COLORS['panel'])
        Label(window, image=self._chat_avatar(42), compound=LEFT, text=f"  {self.pet_name} · 本机保留最近500条记录", pady=8,
              bg=COLORS['panel'], fg=COLORS['muted']).pack(fill=X)
        self._build_pet_chat_history(window, height=20)

    def _show_pet_chat_composer(self) -> None:
        window = getattr(self, '_pet_chat_composer', None)
        if window is not None and window.winfo_exists():
            window.deiconify()
            window.lift()
            self._pet_chat_editor.focus_set()
            return

        theme = PET_AGENT_DIALOG_THEMES[self.pet_id]
        dialog = TkToplevel(self.root)
        dialog.withdraw()
        dialog.title(f"和{self.pet_name}聊天")
        dialog.configure(bg=theme["background"])
        dialog.resizable(False, False)
        dialog.attributes("-topmost", True)
        if APP_ICON.exists():
            try:
                dialog.iconbitmap(str(APP_ICON))
            except Exception:
                pass

        header = Frame(dialog, bg=theme["header"], padx=18, pady=13)
        header.pack(fill=X)
        Label(header, image=self._chat_avatar(54), bg=theme["header"], bd=0).pack(side=LEFT, padx=(0,10))
        Label(
            header,
            text=self.pet_name,
            font=(FONT_FAMILY, 13, "bold"),
            fg=theme["title"],
            bg=theme["header"],
        ).pack(anchor="w")
        Label(
            header,
            text=theme["subtitle"],
            font=(FONT_FAMILY, 9),
            fg=theme["muted"],
            bg=theme["header"],
        ).pack(anchor="w", pady=(2, 0))

        body = Frame(dialog, bg=theme["background"], padx=18, pady=14)
        body.pack(fill=BOTH, expand=True)
        self._pet_chat_composer_history = self._build_pet_chat_history(body)
        input_shell, input_border = self._rounded_panel(body, padding=6,
            color=theme['editor'], outer_color=theme['background'])
        input_shell.pack(fill=X)
        editor = Text(
            input_border,
            width=44,
            height=3,
            wrap="word",
            font=(FONT_FAMILY, 10),
            relief="flat",
            bd=0,
            padx=9,
            pady=7,
            bg=theme["editor"],
            fg=theme["title"],
            insertbackground=theme["accent"],
        )
        editor.pack(fill=X)
        Label(
            body,
            text="Enter 发送 · Shift+Enter 换行",
            font=(FONT_FAMILY, 8),
            fg=theme["muted"],
            bg=theme["background"],
        ).pack(anchor="w", pady=(5, 9))

        actions = Frame(body, bg=theme["background"])
        actions.pack(fill=X)

        def submit(_event=None) -> str:
            message = editor.get("1.0", "end-1c").strip()
            if message and self._send_pet_chat_message(message):
                editor.delete("1.0", END)
            editor.focus_set()
            return "break"

        def handle_enter(event) -> str | None:
            if event.state & 0x0001:
                return None
            return submit(event)

        self._ui_button(
            actions,
            text="关闭",
            width=9,
            command=dialog.destroy,
            bg=theme["cancel"],
            fg=theme["cancel_text"],
            activebackground=theme["border"],
            relief="flat",
            bd=0,
        ).pack(side=RIGHT)
        self._ui_button(
            actions,
            text="发送",
            width=9,
            command=submit,
            bg=theme["accent"],
            fg="white",
            activebackground=theme["accent_active"],
            activeforeground="white",
            relief="flat",
            bd=0,
        ).pack(side=RIGHT, padx=(0, 9))

        def on_destroy(event):
            if event.widget is dialog:
                self._pet_chat_composer = None
                self._pet_chat_editor = None
                self._pet_chat_composer_history = None
                self._pet_chat_dialog_open = False

        dialog.bind("<Destroy>", on_destroy)
        dialog.bind("<Escape>", lambda _event: dialog.destroy())
        editor.bind("<Return>", handle_enter)
        dialog.update_idletasks()
        width = max(440, dialog.winfo_reqwidth())
        height = max(240, dialog.winfo_reqheight())
        screen_w = dialog.winfo_screenwidth()
        screen_h = dialog.winfo_screenheight()
        if self.desktop_pet is not None:
            anchor_x = self.desktop_pet.window.winfo_x() + self.desktop_pet.width // 2
            anchor_y = self.desktop_pet.window.winfo_y()
            x = anchor_x - width // 2
            y = anchor_y - height - 12
            if y < 20:
                y = self.desktop_pet.window.winfo_y() + self.desktop_pet.height + 12
        else:
            x = self.root.winfo_x() + max(0, (self.root.winfo_width() - width) // 2)
            y = self.root.winfo_y() + max(0, (self.root.winfo_height() - height) // 2)
        x = max(10, min(screen_w - width - 10, x))
        y = max(10, min(screen_h - height - 50, y))
        dialog.geometry(f"{width}x{height}{x:+d}{y:+d}")
        self._pet_chat_composer = dialog
        self._pet_chat_editor = editor
        self._pet_chat_dialog_open = True
        dialog.deiconify()
        editor.focus_force()

    def _open_cartethyia_chat(self) -> None:
        enabled = self.cartethyia_agent_enabled.get()
        if not enabled and _active_persona(self) is None:
            self._pet_feedback("failed", "本地 Agent 还没有启用，请先到设置页完成配置。", 5200)
            return
        already_open = getattr(self, '_pet_chat_dialog_open', False)
        self._show_pet_chat_composer()
        if enabled and not already_open and not self._agent_chat_busy:
            if self._save_cartethyia_agent_settings(announce=False):
                threading.Thread(target=self.cartethyia_agent.warmup,
                                 name="pet-agent-warmup", daemon=True).start()

    def _send_pet_chat_message(self, message: str) -> bool:
        if self._agent_chat_busy:
            self._pet_feedback("waiting", "我还在整理刚才的话，稍等我一下。", 3200)
            return False
        if not self.cartethyia_agent_enabled.get():
            if _active_persona(self) is not None:
                self._reply_as_persona(message)
                return True
            self._pet_feedback("failed", "本地 Agent 还没有启用，请先到设置页完成配置。", 5200)
            return False
        if not self._save_cartethyia_agent_settings(announce=False):
            if getattr(self, "_sigrika", None):
                self._reply_as_persona(message)
                return True
            self._pet_feedback("failed", self.cartethyia_agent_status.get(), 5200)
            return False
        self._pending_chat_pet = (self.pet_id, self.pet_name)
        if _active_persona(self) is not None:
            self._pending_persona_message = message
            self._pending_persona_mood = _active_persona(self).observe(message)
        self._record_pet_chat("你", message)
        self._agent_chat_busy = True

        def pet_chat_work() -> None:
            try:
                reply = self.cartethyia_agent.respond(message)
            except Exception as exc:
                error_text = str(exc)
                self.root.after(0, lambda text=error_text: self._finish_cartethyia_pet_chat(None, text))
                return
            self.root.after(0, lambda: self._finish_cartethyia_pet_chat(reply, None))

        threading.Thread(target=pet_chat_work, name="cartethyia-pet-chat", daemon=True).start()
        return True

    @staticmethod
    def _agent_reply_with_action(reply: AgentReply) -> str:
        task_label = AGENT_TASK_LABELS.get(reply.tool or "")
        if task_label is None:
            return reply.text
        return f"{reply.text}\n现在执行：{task_label}。"

    def _finish_cartethyia_pet_chat(self, reply: AgentReply | None, error: str | None) -> None:
        self._agent_chat_busy = False
        pet_id, pet_name = getattr(self, "_pending_chat_pet", (self.pet_id, self.pet_name))
        if error is not None:
            if pet_id in {"orange", "xiuan"} and _active_persona(self) is not None:
                self._log(f"{pet_name}已切到本地应答：{error}")
                self._reply_as_persona(self._pending_persona_message, observed=True)
                return
            self._record_pet_chat("系统", error, pet_id)
            self._pet_feedback("failed", error, 7200)
            return
        if reply is None:
            return
        display_text = self._agent_reply_with_action(reply)
        self._record_pet_chat(pet_name, display_text, pet_id)
        duration = max(5200, min(11000, 2600 + len(display_text) * 115))
        mood = getattr(self, "_pending_persona_mood", xiuan_persona.Emotion.NORMAL)
        action = xiuan_persona.ACTIONS[mood] if pet_id == "xiuan" else orange_persona.ACTIONS.get(mood, "waving") if pet_id == "orange" else "waving"
        self._pet_feedback(action, display_text, duration)
        if reply.tool is not None:
            self._execute_cartethyia_agent_tool(reply.tool)

    def _reply_as_persona(self, message: str, *, observed: bool = False) -> None:
        if not observed:
            _active_persona(self).observe(message)
            self._record_pet_chat("你", message)
        reply = _active_persona(self).reply(message)
        self._record_pet_chat(self.pet_name, reply.text)
        duration = max(5200, min(11000, 2600 + len(reply.text) * 115))
        self._pet_feedback(reply.action, reply.text, duration)

    def _execute_cartethyia_agent_tool(self, tool: str) -> None:
        actions = {
            "run_daily": lambda: self._start_daily_routine(require_confirmation=False),
            "run_weekly_rewards": lambda: self._start_enabled_real(15, require_confirmation=False),
            "run_4c_30": lambda: self._start_named_task_real("4C刷取", 30, require_confirmation=False),
            "stop_task": self._stop,
            "diagnose": self._diagnose_runtime,
            "set_auto_shutdown_on": lambda: self._set_auto_shutdown_enabled(True),
            "set_auto_shutdown_off": lambda: self._set_auto_shutdown_enabled(False),
            "set_pointer_look_on": lambda: self._set_pet_look_enabled(True),
            "set_pointer_look_off": lambda: self._set_pet_look_enabled(False),
            "set_auto_jump_on": lambda: self._set_pet_auto_jump_enabled(True),
            "set_auto_jump_off": lambda: self._set_pet_auto_jump_enabled(False),
        }
        action = actions.get(tool)
        if action is None:
            self._pet_feedback("failed", "这个操作不在允许列表中，我不能执行。", 5200)
            return
        self._log(f"{self.pet_name}本地 Agent 调用白名单操作：{tool}")

        if tool.startswith("set_"):
            action()
            return

        def release_then_run() -> None:
            self.cartethyia_agent.unload()
            self.root.after(0, action)

        threading.Thread(
            target=release_then_run,
            name="cartethyia-agent-release-before-task",
            daemon=True,
        ).start()

    def _apply_pet_size(self, _event=None) -> None:
        percent = self._normalize_pet_size_percent(self.pet_size.get())
        self.pet_size.set(f"{percent}%")
        self._save_pet_display_settings(percent=percent)
        if self.desktop_pet is not None:
            base_scale = float(self.pet_definition.get("scale", 1.15))
            self.desktop_pet.set_scale(base_scale * percent / 100.0)
        self.status.set(f"桌宠大小已调整为 {percent}%")
        self._log(f"桌宠大小已调整为 {percent}%，设置已自动保存。")

    def _set_pet_size_percent(self, percent: int) -> None:
        self.pet_size.set(f"{self._normalize_pet_size_percent(percent)}%")
        self._apply_pet_size()

    @staticmethod
    def _load_combat_skill_key() -> str:
        try:
            selected = json.loads(COMBAT_CONFIG.read_text(encoding="utf-8")).get("skill_key", "E")
            normalized = ClientWindowController.normalize_input_binding(str(selected))
            return App._combat_binding_display(normalized)
        except (OSError, ValueError, json.JSONDecodeError):
            return "E"

    @staticmethod
    def _load_combat_ultimate_key() -> str:
        try:
            selected = json.loads(COMBAT_CONFIG.read_text(encoding="utf-8")).get("ultimate_key", "R")
            normalized = ClientWindowController.normalize_input_binding(str(selected))
            return App._combat_binding_display(normalized)
        except (OSError, ValueError, json.JSONDecodeError):
            return "R"

    @staticmethod
    def _load_app_flag(name: str) -> bool:
        try:
            saved = json.loads(APP_SETTINGS_CONFIG.read_text(encoding="utf-8"))
            return isinstance(saved, dict) and saved.get(name) is True
        except (OSError, ValueError):
            return False

    @staticmethod
    def _save_app_flag(name: str, enabled: bool | dict) -> None:
        try:
            saved = json.loads(APP_SETTINGS_CONFIG.read_text(encoding="utf-8"))
            if not isinstance(saved, dict):
                saved = {}
        except (OSError, ValueError):
            saved = {}
        saved[name] = enabled
        APP_SETTINGS_CONFIG.write_text(
            json.dumps(
                saved,
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )

    def _save_auto_shutdown_setting(self) -> None:
        self._save_app_flag("shutdown_after_task", self.auto_shutdown_enabled.get())

    def _save_auto_close_game_setting(self) -> None:
        self._save_app_flag("close_game_after_task", self.auto_close_game_enabled.get())

    def _save_weekly_test_mode(self) -> None:
        try:
            self._save_app_flag("weekly_test_mode", self.weekly_test_mode.get())
        except OSError:
            self.weekly_test_mode.set(self._load_app_flag("weekly_test_mode"))
            messagebox.showerror("保存失败", "无法保存周常测试模式，请检查程序目录权限。", parent=self.root)

    def _start_custom_4c(self, *, ask_count: bool = True) -> None:
        try:
            settings = json.loads(APP_SETTINGS_CONFIG.read_text(encoding="utf-8"))
            if not isinstance(settings, dict):
                settings = {}
        except (OSError, ValueError):
            settings = {}
        saved_count = settings.get("four_c_count", 30)
        if type(saved_count) is not int or not 1 <= saved_count <= 9999:
            saved_count = 30
        saved_absorb_every = settings.get("four_c_absorb_every", 1)
        if type(saved_absorb_every) is not int or not 1 <= saved_absorb_every <= 9999:
            saved_absorb_every = 1
        count = saved_count
        absorb_every = saved_absorb_every
        if ask_count:
            chosen = self._ask_4c_count(saved_count, saved_absorb_every)
            if chosen is None:
                return
            count, absorb_every = chosen
            settings["four_c_count"] = count
            settings["four_c_absorb_every"] = absorb_every
            try:
                APP_SETTINGS_CONFIG.write_text(json.dumps(settings, ensure_ascii=False, indent=2), encoding="utf-8")
            except OSError:
                messagebox.showerror("保存失败", "无法记住刷取次数，请检查程序目录权限。", parent=self.root)
                return
        self._four_c_absorb_every_run = absorb_every
        self._start_named_task_real("4C刷取", count, overworld=self.four_c_location.get() == "大世界")

    def _ask_4c_count(self, initial: int, initial_absorb_every: int | None = None):
        dialog = Toplevel(self.root)
        dialog.title("4C刷取次数")
        dialog.transient(self.root)
        dialog.resizable(False, False)
        dialog.configure(bg=COLORS["app_bg"])
        dialog.geometry("390x305")
        shell, body = self._rounded_panel(dialog, padding=18, outer_color=COLORS["app_bg"])
        shell.pack(fill=BOTH, expand=True, padx=14, pady=14)
        Label(body, text="4C刷取次数", font=(FONT_FAMILY, 13, "bold"),
              bg=COLORS["panel_alt"], fg=COLORS["text"]).pack(anchor="w")
        hint = Label(body, text="要刷取多少次？会自动记住上次的次数（1–9999）。",
                     bg=COLORS["panel_alt"], fg=COLORS["muted"], wraplength=310, justify=LEFT, anchor='w')
        hint.pack(fill=X, pady=(6, 8))
        hint.bind('<Configure>', lambda event: hint.configure(wraplength=max(160, event.width - 4)))
        value = StringVar(value=str(initial))
        input_shell, input_body = self._rounded_panel(body, padding=6,
                                                      color=COLORS["panel"],
                                                      outer_color=COLORS["panel_alt"])
        input_shell.pack(fill=X)
        entry = Entry(input_body, textvariable=value, font=(FONT_FAMILY, 11),
                      bg=COLORS["panel"], fg=COLORS["text"],
                      insertbackground=COLORS["text"], relief="flat", bd=0)
        entry.pack(fill=X, padx=4)

        absorb_hint = Label(body, text="刷取多少次吸收一次？（1 = 每次都吸收，最后一轮也会自动吸收）",
                            bg=COLORS["panel_alt"], fg=COLORS["muted"], wraplength=310, justify=LEFT, anchor='w')
        absorb_hint.pack(fill=X, pady=(10, 6))
        absorb_hint.bind('<Configure>', lambda event: absorb_hint.configure(wraplength=max(160, event.width - 4)))
        absorb_value = StringVar(value=str(initial_absorb_every if initial_absorb_every is not None else 1))
        absorb_shell, absorb_body = self._rounded_panel(body, padding=6,
                                                        color=COLORS["panel"],
                                                        outer_color=COLORS["panel_alt"])
        absorb_shell.pack(fill=X)
        absorb_entry = Entry(absorb_body, textvariable=absorb_value, font=(FONT_FAMILY, 11),
                             bg=COLORS["panel"], fg=COLORS["text"],
                             insertbackground=COLORS["text"], relief="flat", bd=0)
        absorb_entry.pack(fill=X, padx=4)

        error = Label(body, text="", bg=COLORS["panel_alt"], fg=COLORS["primary"])
        error.pack(anchor="w", pady=(4, 0))
        result = {"value": None}

        def accept() -> None:
            try:
                count = int(value.get().strip())
            except ValueError:
                count = 0
            try:
                absorb_every = int(absorb_value.get().strip())
            except ValueError:
                absorb_every = 0
            if not 1 <= count <= 9999:
                error.configure(text="刷取次数请输入 1 到 9999 之间的整数。")
                return
            if not 1 <= absorb_every <= 9999:
                error.configure(text="吸收间隔请输入 1 到 9999 之间的整数。")
                return
            result["value"] = count if initial_absorb_every is None else (count, absorb_every)
            dialog.destroy()

        actions = Frame(body, bg=COLORS["panel_alt"])
        actions.pack(side="bottom", fill=X, pady=(3, 0))
        self._rounded_button(actions, "取消", dialog.destroy, width=84).pack(side=RIGHT)
        self._rounded_button(actions, "确定", accept, width=84, primary=True).pack(side=RIGHT, padx=(0, 8))
        dialog.bind("<Return>", lambda _event: accept())
        dialog.bind("<Escape>", lambda _event: dialog.destroy())
        dialog.protocol("WM_DELETE_WINDOW", dialog.destroy)
        entry.focus_set()
        entry.select_range(0, END)
        dialog.grab_set()
        self.root.wait_window(dialog)
        return result["value"]

    def _apply_auto_shutdown_setting(self) -> None:
        self._save_auto_shutdown_setting()
        state = "开启" if self.auto_shutdown_enabled.get() else "关闭"
        self.status.set(f"任务完成后自动关机：{state}")
        self._log(f"任务正常完成后自动关机已{state}。")

    def _set_auto_shutdown_enabled(self, enabled: bool) -> None:
        self.auto_shutdown_enabled.set(bool(enabled))
        self._apply_auto_shutdown_setting()

    def _apply_auto_close_game_setting(self) -> None:
        self._save_auto_close_game_setting()
        state = "开启" if self.auto_close_game_enabled.get() else "关闭"
        self.status.set(f"任务完成后自动关闭鸣潮：{state}")
        self._log(f"任务完成自动关闭鸣潮已{state}。")

    def _set_auto_close_game_enabled(self, enabled: bool) -> None:
        self.auto_close_game_enabled.set(bool(enabled))
        self._apply_auto_close_game_setting()

    @staticmethod
    def _load_daily_zone() -> str:
        try:
            selected = str(json.loads(DAILY_CONFIG.read_text(encoding="utf-8")).get("zone", ""))
        except (OSError, ValueError, json.JSONDecodeError):
            selected = ""
        return selected if selected in DAILY_ZONE_TEMPLATES else DAILY_ZONE_NAMES[0]

    def _save_daily_zone(self, _event=None) -> None:
        selected = self.daily_zone.get()
        if selected not in DAILY_ZONE_TEMPLATES:
            return
        DAILY_CONFIG.write_text(
            json.dumps({"zone": selected, "orb_confidence": orb_confidence(self.daily_orb_confidence.get())}, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        self.status.set(f"一键日常无音区：{selected}")

    def _scroll_daily_zone(self, event) -> str:
        selected = self.daily_zone.get()
        try:
            index = DAILY_ZONE_NAMES.index(selected)
        except ValueError:
            index = 0
        direction = -1 if event.delta > 0 else 1
        index = max(0, min(len(DAILY_ZONE_NAMES) - 1, index + direction))
        self.daily_zone.set(DAILY_ZONE_NAMES[index])
        self._save_daily_zone()
        return "break"

    @staticmethod
    def _combat_binding_display(binding: str) -> str:
        normalized = str(binding).upper()
        return {
            "XBUTTON1": "鼠标侧键1",
            "XBUTTON2": "鼠标侧键2",
            "SPACE": "空格键",
            "ESC": "Esc",
        }.get(normalized, normalized)

    def _save_combat_settings(self, announce: bool = True) -> None:
        if getattr(self, '_settings_import_committed', False):
            return
        try:
            normalized_skill = ClientWindowController.normalize_input_binding(self.combat_skill_key.get())
            normalized_ultimate = ClientWindowController.normalize_input_binding(self.combat_ultimate_key.get())
        except ValueError as exc:
            messagebox.showerror("键位不可用", str(exc), parent=self.root)
            return
        self.combat_skill_key.set(self._combat_binding_display(normalized_skill))
        self.combat_ultimate_key.set(self._combat_binding_display(normalized_ultimate))
        COMBAT_CONFIG.write_text(
            json.dumps(
                {
                    "skill_key": normalized_skill,
                    "ultimate_key": normalized_ultimate,
                },
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )
        self._log(
            f"战斗技能键位已保存为：{normalized_skill}；大招键位：{normalized_ultimate}。"
        )
        if announce:
            messagebox.showinfo(
                "已保存",
                f"战斗技能键位：{normalized_skill}\n战斗大招键位：{normalized_ultimate}",
                parent=self.root,
            )

    def _autosave_combat_settings(self, _event=None) -> None:
        self._save_combat_settings(announce=False)
        self.status.set("战斗键位已自动保存")

    def _theme_status_text(self) -> str:
        if self.theme_id in THEME_DEFINITIONS:
            return f"当前：{THEME_DEFINITIONS[self.theme_id]['name']}"
        ready = [definition["name"] for key, definition in THEME_DEFINITIONS.items() if self._theme_pack_valid(key)]
        return "当前：原版简约主题" + (f" · 已就绪：{'、'.join(ready)}" if ready else "")

    def _build_ui(self) -> None:
        self._setup_style()
        self.root.configure(bg=COLORS["app_bg"])

        if self.theme_id in THEME_DEFINITIONS:
            self._build_theme_banner()

        self.header = Frame(self.root, padx=24, pady=12, bg=COLORS["app_bg"])
        self.header.pack(side=TOP, fill=X)
        Label(self.header, text="wwbs", font=(FONT_FAMILY, 22, "bold"), fg=COLORS["text"], bg=COLORS["app_bg"]).pack(side=LEFT)
        self._appearance_button = self._ui_button(
            self.header, text=self._appearance_button_text(), command=self._toggle_appearance, width=8)
        self._appearance_button.pack(side=RIGHT)
        self._rounded_button(self.header, "检查更新", self._check_for_updates, width=86).pack(side=RIGHT, padx=(0, 6))
        self._rounded_button(self.header, "关于", self._show_about, width=60).pack(side=RIGHT, padx=(0, 6))
        self._rounded_button(self.header, "更新公告", self._show_update_history, width=86).pack(side=RIGHT, padx=(0, 10))
        Label(self.header, text=FREE_NOTICE, font=(FONT_FAMILY, 9), fg=COLORS["text"],
              bg=COLORS["app_bg"], width=1, anchor="w").pack(side=LEFT, fill=X, expand=True, padx=(10, 8))

        nav = Frame(self.root, padx=24, bg=COLORS["app_bg"])
        nav.pack(side=TOP, fill=X, pady=(0, 8))

        summary_shell, summary = self._rounded_panel(
            self.root, padding=9, color=COLORS["panel"], outer_color=COLORS["app_bg"])
        summary_shell.pack(side=TOP, fill=X, padx=24, pady=(0, 10))
        summary.configure(padx=16)
        self._rounded_button(summary, "桌面分身", self._open_desktop_clone, width=94).pack(side=RIGHT)
        Label(summary, text="●", fg=COLORS["primary"], bg=COLORS["panel"]).pack(side=LEFT)
        Label(summary, textvariable=self.device_status, fg=COLORS["text"],
              bg=COLORS["panel"]).pack(side=LEFT, padx=(4, 22))
        Label(summary, textvariable=self.template_status, fg=COLORS["muted"],
              bg=COLORS["panel"]).pack(side=LEFT, padx=(0, 22))
        Label(summary, text="手动点击后执行", fg=COLORS["muted"],
              bg=COLORS["panel"]).pack(side=LEFT)

        tabs_shell, self.tabs = self._rounded_panel(
            self.root, padding=0, color=COLORS["panel"], outer_color=COLORS["app_bg"])
        tabs_shell.pack(fill=BOTH, expand=True, padx=24, pady=(0, 22))
        self._rotation_page_shell = tabs_shell
        self._rotation_window_chrome = tuple(widget for widget in (
            getattr(self, "theme_banner", None), self.header, nav, summary_shell) if widget is not None)
        self.tabs.columnconfigure(0, weight=1)
        self.tabs.rowconfigure(0, weight=1)

        self.start_tab = Frame(self.tabs, padx=20, pady=18, bg=COLORS["panel"])
        rotation_shell = Frame(self.tabs, bg=COLORS["panel"])
        self.rotation_tab, self.rotation_scroll_canvas = self._create_scrollable_tab(rotation_shell, stretch=True)
        probability_shell = Frame(self.tabs, bg=COLORS["panel"])
        self.probability_tab, self.probability_scroll_canvas = self._create_scrollable_tab(probability_shell)
        settings_shell = Frame(self.tabs, bg=COLORS["panel"])
        self.settings_tab, self.settings_scroll_canvas = self._create_scrollable_tab(settings_shell)
        self.log_tab = Frame(self.tabs, padx=20, pady=18, bg=COLORS["panel"])
        self._tab_panels = (self.start_tab, rotation_shell,
                            probability_shell, settings_shell, self.log_tab)
        self._nav_buttons = []
        nav_font = tkfont.Font(root=self.root, family=FONT_FAMILY, size=11)
        for index, title in enumerate(("快捷任务", "战斗排轴", "概率", "设置", "日志")):
            button = Canvas(nav, width=max(84, nav_font.measure(title) + 34),
                            height=max(48, nav_font.metrics("linespace") + 19),
                            bg=COLORS["app_bg"], highlightthickness=0,
                            cursor="hand2", takefocus=True)
            button._keep_canvas_style = True
            button.pack(side=LEFT, padx=(0, 4))
            button.bind("<Button-1>", lambda _event, position=index: self._select_top_tab(position))
            button.bind("<Return>", lambda _event, position=index: self._select_top_tab(position))
            button.bind("<space>", lambda _event, position=index: self._select_top_tab(position))
            button.bind("<Enter>", lambda _event, position=index: self._draw_nav_button(position, True))
            button.bind("<Leave>", lambda _event, position=index: self._draw_nav_button(position))
            button.bind("<Configure>", lambda _event, position=index: self._draw_nav_button(position))
            self._nav_buttons.append((button, title))
            self._draw_nav_button(index)
        for panel in self._tab_panels:
            panel.grid(row=0, column=0, sticky="nsew")
        self._selected_top_tab = 0
        self._select_top_tab(0)

        self._build_start_tab()
        self._build_rotation_tab()
        self._build_probability_tab()
        self._build_settings_tab()
        self._build_log_tab()
        self._polish_widgets(self.root)

    def _create_scrollable_tab(self, parent: Frame, *, padding: int = 20,
                               modern: bool = True, stretch: bool = False) -> tuple[Frame, Canvas]:
        canvas = Canvas(parent, highlightthickness=0, bg=COLORS["panel"])
        scrollbar = self._thin_scrollbar(parent, orient="vertical", command=canvas.yview)
        canvas.configure(yscrollcommand=scrollbar.set)
        canvas._scrollbar = scrollbar
        content = Frame(canvas, padx=padding, pady=18 if padding else 0, bg=COLORS["panel"])
        content_window = canvas.create_window((0, 0), window=content, anchor="nw")
        canvas.pack(side=LEFT, fill=BOTH, expand=True)
        scrollbar.pack(side=RIGHT, fill="y")

        def resize_content(_event=None):
            options = {'width': max(1, canvas.winfo_width())}
            if stretch:
                options['height'] = max(canvas.winfo_height(), content.winfo_reqheight())
            canvas.itemconfigure(content_window, **options)
            # Prevent short lists from exposing a blank band above their cards.
            bounds = canvas.bbox(content_window)
            if bounds:
                canvas.configure(scrollregion=(0, 0, max(1, canvas.winfo_width()),
                                               max(canvas.winfo_height(), bounds[3])))
                if bounds[3] <= canvas.winfo_height():
                    canvas.yview_moveto(0)
        content.bind('<Configure>', resize_content)
        canvas.bind('<Configure>', resize_content)
        return content, canvas

    @staticmethod
    def _bind_mousewheel_tree(widget, canvas: Canvas) -> None:
        def scroll(event) -> str:
            delta = -1 if event.delta > 0 else 1
            canvas.yview_scroll(delta * 3, "units")
            return "break"

        widget.bind("<MouseWheel>", scroll, add="+")
        for child in widget.winfo_children():
            App._bind_mousewheel_tree(child, canvas)

    def _scroll_start_left(self, event) -> str:
        direction = -1 if getattr(event, "delta", 0) > 0 else 1
        self.start_left_canvas.yview_scroll(direction * 3, "units")
        return "break"

    def _bind_start_left_mousewheel(self, widget) -> None:
        if isinstance(widget, ttk.Combobox) or getattr(widget, "_is_rounded_picker", False):
            return  # Keep the zone picker's own wheel selection behavior.
        widget.bind("<MouseWheel>", self._scroll_start_left, add="+")
        for child in widget.winfo_children():
            self._bind_start_left_mousewheel(child)

    def _update_start_scrollbar(self, first: str, last: str) -> None:
        self._start_scroll_range = (float(first), float(last))
        self.start_left_scrollbar.set(first, last)

    def _draw_start_scrollbar(self) -> None:
        bar = self.start_left_scrollbar
        bar.range = self._start_scroll_range
        bar.draw()

    def _drag_start_scrollbar(self, event) -> None:
        first, last = self._start_scroll_range
        visible = min(1.0, last - first)
        height = max(1, self.start_left_scrollbar.winfo_height())
        thumb = max(24, visible * height)
        travel = max(1, height - thumb)
        self.start_left_canvas.yview_moveto(max(0.0, min(travel, event.y - thumb / 2)) / travel * (1.0 - visible))

    @staticmethod
    def _paint_rounded_card(canvas: Canvas, x0: int, y0: int, x1: int, y1: int,
                            radius: int, color: str) -> None:
        paint_round(canvas, x0, y0, x1, y1, radius, color)

    def _rounded_panel(self, parent, *, padding: int = 12, color: str | None = None,
                       outer_color: str | None = None):
        """Return a rounded shell and a normal Frame for its contents."""
        color = color or COLORS["panel_alt"]
        outer_color = outer_color or COLORS["panel"]
        shell = Frame(parent, bg=outer_color)
        backdrop = Canvas(shell, bg=outer_color, highlightthickness=0, bd=0)
        backdrop.place(relx=0, rely=0, relwidth=1, relheight=1)
        backdrop._keep_canvas_style = True
        content = Frame(shell, bg=color, padx=max(0, padding-6), pady=max(0, padding-6))
        content.pack(fill=BOTH, expand=True, padx=8, pady=8)
        item_ids = [None, None]
        last_state = [None]

        def redraw(event) -> None:
            bg = content.cget("bg")
            line = COLORS["line_soft"]
            state = (event.width, event.height, bg, line)
            if state == last_state[0]:
                return
            prev = last_state[0]
            last_state[0] = state
            if item_ids[0] is None:
                item_ids[0] = paint_round(backdrop, 0, 0, event.width, event.height, 14, line)
                item_ids[1] = paint_round(backdrop, 1, 1, event.width - 1, event.height - 1, 13, bg)
                return
            if prev is None or prev[:2] != state[:2]:
                backdrop.coords(item_ids[0], *paint_round_points(0, 0, event.width, event.height, 14))
                backdrop.coords(item_ids[1], *paint_round_points(1, 1, event.width - 1, event.height - 1, 13))
            if prev is None or prev[3] != line:
                backdrop.itemconfigure(item_ids[0], fill=line)
            if prev is None or prev[2] != bg:
                backdrop.itemconfigure(item_ids[1], fill=bg)

        shell.bind("<Configure>", redraw)
        return shell, content

    def _close_rounded_picker(self) -> None:
        picker = getattr(self, "_active_rounded_picker", None)
        close = getattr(picker, "_popup_close", None)
        if close:
            close()

    def _ui_button(self, parent, *, text, command, width=None, **options):
        primary = options.pop('style', '') == 'Primary.TButton' or options.get('fg') in ('white', '#ffffff')
        colors = dict(COLORS)
        if primary and options.get('bg'):
            colors['primary'] = options['bg']
            colors['primary_hover'] = options.get('activebackground', options['bg'])
        return RoundedButton(parent, text=text, command=command, colors=colors,
                             width=width*9+24 if width else 100, primary=primary,
                             state=options.get('state', 'normal'), font_family=FONT_FAMILY)

    def _thin_scrollbar(self, parent, **options):
        return ThinScrollbar(parent, colors=COLORS, **options)

    def _rounded_entry(self, parent, **options):
        font = options.pop('font', (FONT_FAMILY, 10))
        measure = tkfont.Font(root=self.root, font=font)
        fill = options.pop('bg', COLORS['panel'])
        width = options.pop('width', 20)
        for key in ('relief', 'bd', 'highlightthickness', 'highlightbackground', 'highlightcolor'):
            options.pop(key, None)
        height = max(30, measure.metrics('linespace')+10)
        shell = Canvas(parent, width=measure.measure('0')*width+20, height=height,
                       bg=parent.cget('bg'), highlightthickness=0, bd=0)
        shell._keep_canvas_style = True
        shell._is_rounded_entry = True
        entry = Entry(shell, font=font, bg=fill, relief='flat', bd=0, highlightthickness=0,
                      insertbackground=options.pop('insertbackground', COLORS['text']),
                      fg=options.pop('fg', COLORS['text']), readonlybackground=fill, **options)
        entry._rounded_shell = shell
        entry.place(x=10, y=5, relwidth=1, width=-20, relheight=1, height=-10)

        def draw(_event=None):
            shell.delete('shape')
            w, h = max(20, shell.winfo_width()), max(height, shell.winfo_height())
            self._paint_rounded_card(shell, 0, 0, w, h, 8,
                                     COLORS['primary'] if self.root.focus_get() is entry else COLORS['line'])
            self._paint_rounded_card(shell, 1, 1, w-1, h-1, 7, entry.cget('bg'))

        shell.bind('<Configure>', draw)
        entry.bind('<FocusIn>', draw, add='+')
        entry.bind('<FocusOut>', draw, add='+')
        for method in ('pack', 'pack_configure', 'pack_forget', 'grid', 'grid_configure', 'grid_remove', 'place'):
            setattr(entry, method, getattr(shell, method))
        return entry

    def _card_body(self, parent):
        shell, body = self._rounded_panel(parent, padding=16, color=COLORS['panel_alt'])
        body.pack = shell.pack
        return body

    def _wrap_button_row(self, parent):
        """Keep action labels readable when the window or font size changes."""
        buttons = [child for child in parent.winfo_children()
                   if getattr(child, '_is_rounded_button', False)]
        for button in buttons:
            button.pack_forget()
        previous = {'columns': 0}
        def layout(event=None):
            width = event.width if event else parent.winfo_width()
            cell = max((button.winfo_reqwidth() for button in buttons), default=100)+10
            columns = max(1, min(len(buttons), int(width/cell)))
            if columns == previous['columns']:
                return
            for column in range(max(columns, previous['columns'])):
                parent.columnconfigure(column, weight=0, minsize=0)
            for index, button in enumerate(buttons):
                button.grid(row=index//columns, column=index%columns, sticky='w', padx=(0, 10), pady=4)
            previous['columns'] = columns
        parent.bind('<Configure>', layout, add='+')
        layout()

    @staticmethod
    def _reserve_row_controls(parent, stretch):
        """Allocate action widths before giving remaining space to a picker."""
        stretch = getattr(stretch, '_rounded_shell', stretch)
        children = parent.winfo_children()
        for child in children:
            child.pack_forget()
        for column, child in enumerate(children):
            child.grid(row=0, column=column, sticky='ew', padx=(0, 8))
            parent.columnconfigure(column, weight=1 if child is stretch else 0)

    def _ask_text(self, title, prompt, *, initialvalue='', parent=None):
        owner = parent or self.root
        dialog = Toplevel(owner)
        dialog._centered_by_app = True
        dialog.withdraw()
        dialog.title(title)
        dialog.transient(owner)
        dialog.configure(bg=COLORS['app_bg'])
        dialog.resizable(False, False)
        shell, body = self._rounded_panel(dialog, padding=18, outer_color=COLORS['app_bg'])
        shell.pack(fill=BOTH, expand=True, padx=14, pady=14)
        Label(body, text=prompt, bg=COLORS['panel_alt'], fg=COLORS['text'],
              font=(FONT_FAMILY, 11), wraplength=440, justify=LEFT).pack(anchor='w', pady=(0, 12))
        value = StringVar(value=initialvalue)
        entry = self._rounded_entry(body, textvariable=value, width=34)
        entry.pack(fill=X)
        result = {'value': None}
        def accept():
            result['value'] = value.get()
            dialog.destroy()
        actions = Frame(body, bg=COLORS['panel_alt'])
        actions.pack(fill=X, pady=(14, 0))
        self._rounded_button(actions, '取消', dialog.destroy, width=84).pack(side=RIGHT)
        self._rounded_button(actions, '确定', accept, width=84, primary=True).pack(side=RIGHT, padx=(0, 8))
        dialog.bind('<Return>', lambda _: accept())
        dialog.bind('<Escape>', lambda _: dialog.destroy())
        dialog.update_idletasks()
        width, height = dialog.winfo_reqwidth(), dialog.winfo_reqheight()
        x = owner.winfo_x() + (owner.winfo_width()-width)//2
        y = owner.winfo_y() + (owner.winfo_height()-height)//2
        x = max(owner.winfo_vrootx(), min(x, owner.winfo_vrootx()+owner.winfo_vrootwidth()-width))
        y = max(owner.winfo_vrooty(), min(y, owner.winfo_vrooty()+owner.winfo_vrootheight()-height-32))
        dialog.geometry(f'{width}x{height}{x:+d}{y:+d}')
        dialog.deiconify()
        entry.focus_force()
        entry.select_range(0, END)
        dialog.grab_set()
        self.root.wait_window(dialog)
        return result['value']

    def _rounded_picker(self, parent, variable: StringVar, values, on_change,
                        *, height: int = 31, editable: bool = False) -> Canvas:
        """A rounded selector with a compact scrollable popup and wheel selection."""
        height = max(height, tkfont.Font(root=self.root, family=FONT_FAMILY,
                                         size=13, weight="bold").metrics("linespace") + 8)
        choices = list(values)
        label_font = tkfont.Font(root=self.root, family=FONT_FAMILY, size=10)
        def display_label(value, available):
            if label_font.measure(value) <= available:
                return value
            # Keep both the start of a preset name and its import suffix visible.
            for kept in range(len(value)-1, -1, -1):
                front, back = (kept+1)//2, kept//2
                shortened = value[:front] + "…" + (value[-back:] if back else "")
                if label_font.measure(shortened) <= available:
                    return shortened
            return ""
        picker = Canvas(parent, height=height, bg=parent.cget("bg"),
                        highlightthickness=0, bd=0, cursor="hand2", takefocus=True)
        picker._keep_canvas_style = True
        picker._is_rounded_picker = True
        def set_choices(values):
            self._close_rounded_picker()
            choices[:] = list(values)
        picker.set_choices = set_choices

        def draw(_event=None) -> None:
            picker.delete("all")
            width = max(80, picker.winfo_width())
            self._paint_rounded_card(picker, 0, 0, width, height, 8, COLORS["line"])
            self._paint_rounded_card(picker, 1, 1, width - 1, height - 1, 7, COLORS["panel"])
            picker.create_text(12, height // 2, text=display_label(variable.get(), max(1, width-40)), anchor="w",
                               width=width - 40, fill=COLORS["text"],
                               font=(FONT_FAMILY, 10))
            picker.create_text(width - 17, height // 2, text="⌄", fill=COLORS["muted"],
                               font=(FONT_FAMILY, 13, "bold"))

        def wheel(event) -> str:
            if not choices:
                return 'break'
            try:
                index = choices.index(variable.get())
            except ValueError:
                index = 0
            direction = -1 if event.delta > 0 else 1
            selected = choices[max(0, min(len(choices) - 1, index + direction))]
            if selected != variable.get():
                variable.set(selected)
                on_change()
            return "break"

        def popup(_event=None) -> str:
            previous = getattr(picker, "_popup_window", None)
            if previous is not None and previous.winfo_exists():
                picker._popup_close()
                return "break"
            self._close_rounded_picker()
            window = Toplevel(picker)
            window.overrideredirect(True)
            window.transient(self.root)
            picker._popup_window = window
            self._active_rounded_picker = picker
            width = max(180, picker.winfo_width())
            visible = min(8, len(choices))
            row_height = max(32, tkfont.Font(root=self.root, family=FONT_FAMILY,
                                             size=10).metrics("linespace") + 12)
            entry_height = max(40, row_height + 8) if editable else 0
            screen_left = picker.winfo_vrootx()
            screen_top = picker.winfo_vrooty()
            screen_right = screen_left + picker.winfo_vrootwidth()
            screen_bottom = screen_top + picker.winfo_vrootheight()
            x = max(screen_left + 8, min(picker.winfo_rootx(), screen_right - width - 8))
            below = picker.winfo_rooty() + height + 2
            # A shorter list below the picker keeps controls above it clickable.
            below_rows = (screen_bottom - 8 - below - 8 - entry_height) // row_height
            if below_rows >= 1:
                visible = min(visible, below_rows)
                y = below
            else:
                above_rows = (picker.winfo_rooty() - screen_top - 18 - entry_height) // row_height
                visible = min(visible, max(1, above_rows))
                y = picker.winfo_rooty() - (visible * row_height + 8 + entry_height) - 2
            total_height = visible * row_height + 8 + entry_height
            y = max(screen_top + 8, min(y, screen_bottom - total_height - 8))
            window.geometry(f"{width}x{total_height}{x:+d}{y:+d}")
            outside_binding = None

            def close_popup() -> None:
                nonlocal outside_binding
                if outside_binding is not None:
                    self.root.unbind("<Button-1>", outside_binding)
                    outside_binding = None
                if window.winfo_exists():
                    window.destroy()
                picker._popup_window = None
                picker._popup_close = None
                if getattr(self, "_active_rounded_picker", None) is picker:
                    self._active_rounded_picker = None

            def close_if_outside(event) -> None:
                if not (x <= event.x_root < x + width and y <= event.y_root < y + total_height):
                    close_popup()

            picker._popup_close = close_popup

            def bind_outside() -> None:
                nonlocal outside_binding
                if window.winfo_exists():
                    outside_binding = self.root.bind("<Button-1>", close_if_outside, add="+")

            picker.after_idle(bind_outside)
            surface = Canvas(window, width=width, height=total_height,
                             bg=COLORS["panel"], highlightthickness=0, bd=0)
            surface.pack(fill=BOTH, expand=True)
            try:
                selected_index = choices.index(variable.get())
            except ValueError:
                selected_index = 0
            offset = max(0, min(len(choices) - visible, selected_index - visible // 2))
            custom = None

            def redraw() -> None:
                surface.delete("all")
                self._paint_rounded_card(surface, 0, 0, width, total_height, 9, COLORS["line"])
                self._paint_rounded_card(surface, 1, 1, width - 1, total_height - 1,
                                         8, COLORS["panel"])
                for row, value in enumerate(choices[offset:offset + visible]):
                    top = row * row_height + 4 + entry_height
                    if value == variable.get():
                        self._paint_rounded_card(surface, 5, top, width - 13, top + row_height,
                                                 6, COLORS["panel_alt"])
                    surface.create_text(14, top + row_height // 2, text=display_label(value, width-38), anchor="w",
                                        width=width - 38, fill=COLORS["text"],
                                        font=(FONT_FAMILY, 10))
                if len(choices) > visible:
                    track_top, track_bottom = 8 + entry_height, total_height - 8
                    track_height = track_bottom - track_top
                    thumb_height = max(22, int(track_height * visible / len(choices)))
                    thumb_top = track_top + int((track_height - thumb_height) * offset / (len(choices) - visible))
                    surface.create_line(width - 6, track_top, width - 6, track_bottom,
                                        fill=COLORS["line_soft"], width=2)
                    surface.create_line(width - 6, thumb_top, width - 6, thumb_top + thumb_height,
                                        fill=COLORS["muted"], width=4, capstyle="round")
                if custom is not None:
                    entry_h = max(27, entry_height - 14)
                    surface.create_window(7, (entry_height - entry_h) // 2, window=custom,
                                          anchor="nw", width=width - 20, height=entry_h)

            def scroll_list(event) -> str:
                nonlocal offset
                offset = max(0, min(len(choices) - visible, offset + (-1 if event.delta > 0 else 1)))
                redraw()
                return "break"

            def choose(event) -> None:
                nonlocal offset
                if not 0 <= event.x < width or not 0 <= event.y < total_height:
                    close_popup()
                    return
                if event.x >= width - 13 and len(choices) > visible:
                    offset = max(0, min(len(choices) - visible,
                                        int((event.y - entry_height) / (total_height - entry_height)
                                            * (len(choices) - visible + 1))))
                    redraw()
                    return
                if event.y < entry_height:
                    return
                index = offset + max(0, min(visible - 1,
                                             (event.y - 4 - entry_height) // row_height))
                if 0 <= index < len(choices):
                    variable.set(choices[index])
                    on_change()
                close_popup()

            redraw()
            if editable:
                custom = Entry(surface, font=(FONT_FAMILY, 10), relief="flat", bd=0,
                               bg=COLORS["panel_alt"], fg=COLORS["text"],
                               insertbackground=COLORS["text"])
                custom.insert(0, variable.get())
                redraw()

                def save_custom(_event=None) -> None:
                    variable.set(custom.get().strip())
                    on_change()
                    close_popup()

                custom.bind("<Return>", save_custom)
            surface.bind("<MouseWheel>", scroll_list)
            surface.bind("<Button-1>", choose)
            surface.bind("<B1-Motion>", lambda event: choose(event)
                         if event.x >= width - 13 else None)
            window.bind("<Escape>", lambda _event: close_popup())
            window.protocol("WM_DELETE_WINDOW", close_popup)
            window.lift()
            window.focus_set()
            if editable:
                custom.focus_set()
                custom.select_range(0, END)
            return "break"

        picker.bind("<Configure>", draw)
        picker.bind("<MouseWheel>", wheel)
        picker.bind("<Button-1>", popup)
        picker.bind("<Return>", popup)
        picker.bind("<space>", popup)
        redraw_job = None

        def schedule_draw(*_args):
            nonlocal redraw_job
            if not picker.winfo_exists():
                return
            if redraw_job:
                picker.after_cancel(redraw_job)

            def refresh():
                nonlocal redraw_job
                redraw_job = None
                if picker.winfo_exists():
                    draw()

            redraw_job = picker.after_idle(refresh)

        trace_id = variable.trace_add("write", schedule_draw)

        def dispose(event):
            nonlocal redraw_job
            if event.widget is not picker:
                return
            if redraw_job:
                picker.after_cancel(redraw_job)
                redraw_job = None
            variable.trace_remove("write", trace_id)
            close = getattr(picker, "_popup_close", None)
            if close:
                close()

        picker.bind("<Destroy>", dispose, add="+")
        draw()
        return picker

    def _rounded_button(self, parent, label: str, command, *, width: int = 130,
                        primary: bool = False) -> Canvas:
        measure_font = tkfont.Font(root=self.root, family=FONT_FAMILY, size=10,
                                   weight="bold" if primary else "normal")
        width = max(width, measure_font.measure(label) + 32)
        height = max(42, measure_font.metrics("linespace") + 18)
        button = Canvas(parent, width=width, height=height, bg=parent.cget("bg"),
                        highlightthickness=0, bd=0, cursor="hand2", takefocus=True)
        button._keep_canvas_style = True

        def draw(state: str = "default") -> None:
            button.delete("all")
            actual_width = button.winfo_width() if button.winfo_width() > 1 else width
            actual_height = button.winfo_height() if button.winfo_height() > 1 else height
            fill = (COLORS["primary_hover"] if state == "hover" else COLORS["primary"])
            if not primary:
                fill = COLORS["panel"] if state == "default" else COLORS["panel_alt"]
            if state == "pressed":
                fill = COLORS["line_soft"] if not primary else COLORS["primary"]
            self._paint_rounded_card(button, 0, 0, actual_width, actual_height, 9,
                                     COLORS["primary"] if primary else COLORS["line"])
            self._paint_rounded_card(button, 1, 1, actual_width - 1, actual_height - 1, 8, fill)
            button.create_text(actual_width // 2, actual_height // 2, text=label,
                               fill=on_accent(fill) if primary else COLORS["text"],
                               font=(FONT_FAMILY, 10, "bold" if primary else "normal"))

        button._redraw_on_appearance = draw
        button.bind("<Configure>", lambda _event: draw())
        button.bind("<Enter>", lambda _event: draw("hover"))
        button.bind("<Leave>", lambda _event: draw())
        button.bind("<ButtonPress-1>", lambda _event: draw("pressed"))
        button.bind("<ButtonRelease-1>", lambda event: (
            draw("hover"), command() if 0 <= event.x < button.winfo_width()
            and 0 <= event.y < button.winfo_height() else None
        ))
        button.bind("<Return>", lambda _event: command())
        button.bind("<space>", lambda _event: command())
        draw()
        return button

    @staticmethod
    def _normalize_start_action_order(saved) -> list[str]:
        defaults = ["launch_game", "dice_duel", "weekly_rewards", "daily", "combat_4c_custom",
                    "boss_challenge", "forgery", "tower", "second_solaris"]
        if not isinstance(saved, list):
            return defaults
        ordered = []
        for key in saved:
            if key in defaults and key not in ordered:
                ordered.append(key)
        # First upgrade introducing dice_duel: promote launch_game and dice_duel to the top by default.
        if "dice_duel" not in ordered:
            rest = [key for key in ordered if key not in ("launch_game", "dice_duel")]
            ordered = ["launch_game", "dice_duel"] + rest
        return ordered + [key for key in defaults if key not in ordered]

    def _load_start_action_order(self) -> list[str]:
        return self._normalize_start_action_order(self._read_ui_preferences().get("start_action_order"))

    @staticmethod
    def _read_ui_preferences():
        try:
            saved = json.loads(UI_CONFIG.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return saved if isinstance(saved, dict) else {}

    @staticmethod
    def _load_appearance_preference() -> str | None:
        # Keep a copy in theme-settings.json as well as ui-settings.json. The
        # theme file is part of the established settings migration path and is
        # less likely to be omitted by older installs or portable updates.
        for path in (UI_CONFIG, THEME_CONFIG):
            try:
                saved = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError, json.JSONDecodeError):
                continue
            if isinstance(saved, dict) and saved.get("appearance_mode") in ("light", "dark"):
                return saved["appearance_mode"]
        return None

    @staticmethod
    def _save_theme_appearance_preference(mode: str) -> None:
        try:
            settings = json.loads(THEME_CONFIG.read_text(encoding="utf-8"))
        except (OSError, ValueError, json.JSONDecodeError):
            settings = {}
        if not isinstance(settings, dict):
            settings = {}
        settings["appearance_mode"] = mode
        THEME_CONFIG.parent.mkdir(parents=True, exist_ok=True)
        THEME_CONFIG.write_text(json.dumps(settings, ensure_ascii=False, indent=2), encoding="utf-8")

    def _save_ui_preferences(self, **changes):
        settings = self._read_ui_preferences()
        settings.update(changes)
        UI_CONFIG.parent.mkdir(parents=True, exist_ok=True)
        UI_CONFIG.write_text(json.dumps(settings, ensure_ascii=False, indent=2), encoding="utf-8")

    def _save_start_action_order(self) -> None:
        try:
            self._save_ui_preferences(start_action_order=self._start_action_order)
        except OSError as exc:
            self._log(f"保存快捷任务顺序失败：{exc}")

    def _save_4c_absorb_preference(self) -> None:
        try:
            self._save_ui_preferences(skip_4c_absorb=self.skip_4c_absorb.get())
        except OSError as exc:
            self._log(f"保存「不吸收声骸」设置失败：{exc}")

    def _save_dice_duel_gadget_key(self, *_args) -> None:
        try:
            key = (self.dice_duel_gadget_key.get() or "T").strip()
            self._save_ui_preferences(dice_duel_gadget_key=key)
        except OSError as exc:
            self._log(f"保存「隧铠」键位设置失败：{exc}")

    def _save_4c_revive_preference(self) -> None:
        try:
            self._save_ui_preferences(auto_4c_revive=self.auto_4c_revive.get())
        except OSError as exc:
            self._log(f"保存「自动复苏」设置失败：{exc}")

    def _repack_start_action_cards(self) -> None:
        for card in self._start_action_cards.values():
            card.pack_forget()
        for key in self._start_action_order:
            self._start_action_cards[key].pack(fill=X, pady=(0, 6))
        next(iter(self._start_action_cards.values())).master.update_idletasks()

    def _move_start_action_card(self, key: str, pointer_y: int) -> None:
        order = self._start_action_order
        if key not in order:
            return
        index = order.index(key)
        for other_key in order:
            if other_key == key:
                continue
            other = self._start_action_cards[other_key]
            midpoint = other.winfo_rooty() + other.winfo_height() // 2
            if pointer_y < midpoint:
                target = order.index(other_key)
                if index < target:
                    target -= 1
                if target != index:
                    order.pop(index)
                    order.insert(target, key)
                    self._repack_start_action_cards()
                return
        if index != len(order) - 1:
            order.pop(index)
            order.append(key)
            self._repack_start_action_cards()

    def _activate_start_action_card(self, card: Canvas, event, command,
                                    notice_key: str, with_zone: bool) -> None:
        width = card.winfo_width()
        if not 0 <= event.x < width or not 0 <= event.y < card.winfo_height():
            return
        nb = getattr(card, "_notice_bounds", (width - 82, 0, width - 45, 58))
        header_bottom = getattr(card, "_header_hit_bottom", 65)
        if nb[0] <= event.x <= nb[2] and nb[1] <= event.y <= nb[3]:
            self._show_run_notice(notice_key)
        elif not with_zone or event.y < header_bottom:
            command()

    def _make_start_action_card(self, parent: Frame, key: str, title: str, detail: str,
                                command, notice_key: str, with_zone: bool = False, controls=(), *,
                                warning_text: str = ""):
        if with_zone:
            controls = (("", self.daily_zone, DAILY_ZONE_NAMES, self._save_daily_zone),)
        title_line = tkfont.Font(root=self.root, family=FONT_FAMILY, size=11,
                                 weight="bold").metrics("linespace")
        detail_line = tkfont.Font(root=self.root, family=FONT_FAMILY, size=9).metrics("linespace")
        header_height = max(86, 22 + title_line + detail_line + 14)
        row_step = max(40, detail_line + 22)
        row_top = header_height - 13
        height = header_height + row_step * len(controls)
        card = Canvas(parent, height=height, width=360, bg=COLORS["panel"],
                      highlightthickness=0, cursor="hand2", takefocus=True)
        card._keep_canvas_style = True
        self._start_action_cards[key] = card
        if not hasattr(self, "_quick_task_commands"):
            self._quick_task_commands = {}
        self._quick_task_commands[key] = (title, command)
        control_rows = []
        for index, (label, variable, values, on_change) in enumerate(controls):
            row = Frame(card, bg=COLORS["panel_alt"])
            is_toggle = isinstance(variable, BooleanVar)
            if label and not is_toggle:
                Label(
                    row, text=label, width=4, anchor="w",
                    bg=COLORS["panel_alt"], fg=COLORS["muted"],
                ).pack(side=LEFT)
            if is_toggle:
                widget = Checkbutton(
                    row, text=label, variable=variable, command=on_change, anchor="w",
                    bg=COLORS["panel_alt"], fg=COLORS["text"], activebackground=COLORS["panel_alt"],
                    activeforeground=COLORS["text"], selectcolor=COLORS["panel"],
                )
            elif values is None:
                widget = self._rounded_entry(row, textvariable=variable, width=8)
                widget.bind("<Return>", on_change)
                widget.bind("<FocusOut>", on_change, add="+")

                def focus_entry(event) -> None:
                    # 关闭下拉框后 Windows 可能暂时没有活动控件，需把焦点交还给输入框。
                    self._close_rounded_picker()
                    event.widget.focus_force()

                widget.bind("<Button-1>", focus_entry)
            else:
                widget = self._rounded_picker(row, variable, values, on_change)
            widget.pack(side=LEFT, fill=X, expand=True)
            window = card.create_window(
                55, row_top + index * row_step, window=row, anchor="nw",
            )
            control_rows.append((label, variable, values, widget, window))

        def draw(state: str = "default") -> None:
            nonlocal height
            card.delete("shape")
            width = max(180, card.winfo_width())
            if getattr(card, "_drag_started", False):
                self._paint_rounded_card(card, 1, 1, width - 2, height - 2, 14,
                                         COLORS["line_soft"])
                self._paint_rounded_card(card, 2, 2, width - 3, height - 3, 13,
                                         COLORS["panel"])
                card.create_text(width // 2, height // 2, text="松开即可放到此处",
                                 fill=COLORS["muted"], font=(FONT_FAMILY, 10), tags="shape")
                return
            self._paint_rounded_card(card, 1, 1, width - 2, height - 2, 14,
                                     COLORS["primary"] if state != "default" else COLORS["line_soft"])
            self._paint_rounded_card(card, 2, 2, width - 3, height - 3, 13,
                                     COLORS["line_soft"] if state == "pressed" else
                                     COLORS["panel"] if state == "hover" else COLORS["panel_alt"])
            ui_scale = max(1.0, float(self.root.tk.call("tk", "scaling")) / (96.0 / 72.0))
            q_font = cached_font(card, FONT_FAMILY, 9, "bold")
            q_size = max(22, int(q_font.metrics("linespace")) + 6)
            right_reserve = round(42 * ui_scale) + q_size + round(36 * ui_scale)
            text_x = round(51 * min(ui_scale, 1.35))
            dot_x = round(19 * min(ui_scale, 1.35))
            text_width = max(130, width - text_x - right_reserve + round(24 * min(ui_scale, 1.35)))
            title_item = card.create_text(text_x, 14, text=title, anchor="nw", fill=COLORS["text"],
                                          width=text_width, font=(FONT_FAMILY, 11, "bold"), tags="shape")
            title_box = card.bbox(title_item)
            title_mid = round((title_box[1] + title_box[3]) / 2) if title_box else 31
            dot_gap = max(6, round(title_line * 0.28))
            dot_r = max(3, round(3 * min(ui_scale, 1.4)))
            for offset_y in (title_mid - dot_gap, title_mid, title_mid + dot_gap):
                card.create_oval(dot_x, offset_y - dot_r // 2, dot_x + dot_r, offset_y + dot_r - dot_r // 2,
                                 fill=COLORS["muted"], outline="", tags="shape")
            desc_top = (title_box[3] + 4) if title_box else 38
            description = card.create_text(text_x, desc_top, text=detail, anchor="nw", fill=COLORS["muted"],
                                           width=text_width, font=(FONT_FAMILY, 9), tags="shape")
            desc_box = card.bbox(description)
            content_bottom = desc_box[3] if desc_box else (desc_top + detail_line)
            if warning_text:
                warning = card.create_text(text_x, content_bottom + 4, text=warning_text,
                                           anchor="nw", fill=COLORS["danger"], width=max(130, width - text_x - 20),
                                           font=(FONT_FAMILY, 9), tags="shape")
                warning_box = card.bbox(warning)
                if warning_box:
                    content_bottom = warning_box[3]
            actual_row_top = max(row_top, content_bottom + 10)
            required = (actual_row_top + row_step * len(controls) + 4) if controls else max(header_height, content_bottom + 16)
            if required != height:
                height = required
                card.configure(height=height)
                draw(state)
                return
            icon_y = max(q_size // 2 + 12, title_mid)
            q_cx = width - round(44 * min(ui_scale, 1.45)) - q_size // 2
            card._notice_bounds = (q_cx - q_size // 2 - 6, icon_y - q_size // 2 - 6,
                                   q_cx + q_size // 2 + 6, icon_y + q_size // 2 + 6)
            card._header_hit_bottom = actual_row_top if controls else height
            card.create_oval(q_cx - q_size // 2, icon_y - q_size // 2,
                             q_cx + q_size // 2, icon_y + q_size // 2,
                             outline=COLORS["muted"], width=1, tags="shape")
            card.create_text(q_cx, icon_y, text="?", fill=COLORS["muted"],
                             font=(FONT_FAMILY, 9, "bold"), tags="shape")
            card.create_text(width - round(22 * min(ui_scale, 1.45)), icon_y, text="›", fill=COLORS["text"],
                             font=(FONT_FAMILY, 19), tags="shape")
            for idx, (_label, _variable, _values, _widget, window) in enumerate(control_rows):
                card.coords(window, text_x + 4, actual_row_top + idx * row_step)
                card.itemconfigure(window, width=max(120, width - text_x - 28))
            card.tag_lower("shape")

        card.bind("<Configure>", lambda _event: draw())
        card.bind("<Enter>", lambda _event: draw("hover"))
        card.bind("<Leave>", lambda _event: draw())
        def press(event) -> None:
            card._drag_from_handle = 8 <= event.x <= 34 and 10 <= event.y <= 56
            card._drag_started = False
            card._drag_origin = event.y_root
            card._drag_offset = (event.x_root - card.winfo_rootx(),
                                 event.y_root - card.winfo_rooty())
            card.configure(cursor="hand2")
            draw("pressed")

        def motion(event) -> None:
            if not getattr(card, "_drag_from_handle", False):
                return
            if not card._drag_started and abs(event.y_root - card._drag_origin) >= 5:
                # A floating copy preserves the pointer's position within the card,
                # while the original card becomes the destination placeholder.
                ghost = Toplevel(self.root)
                ghost.withdraw()
                ghost.overrideredirect(True)
                ghost.transient(self.root)
                ghost.attributes("-topmost", True)
                ghost.attributes("-alpha", 0.94)
                surface = Canvas(ghost, width=card.winfo_width(), height=height,
                                 bg=COLORS["panel"], highlightthickness=0, bd=0,
                                 cursor="hand2")
                surface.pack()
                # Repacking the source can change native mouse routing. The
                # floating surface must keep forwarding the same drag gesture.
                surface.bind("<B1-Motion>", motion)
                surface.bind("<ButtonRelease-1>", release)
                for item in card.find_withtag("shape"):
                    kind = card.type(item)
                    options = {name: values[-1] for name, values in card.itemconfigure(item).items()}
                    getattr(surface, "create_" + kind)(*card.coords(item), **options)
                if control_rows:
                    width = card.winfo_width()
                    for index, (label, variable, values, _widget, window) in enumerate(control_rows):
                        top = row_top + index * row_step
                        if isinstance(variable, BooleanVar):
                            mark = "☑" if variable.get() else "☐"
                            surface.create_text(55, top + 16, text=f"{mark} {label}", anchor="w",
                                                fill=COLORS["text"], font=(FONT_FAMILY, 10))
                            card.itemconfigure(window, state="hidden")
                            continue
                        left = 55
                        if label:
                            surface.create_text(
                                55, top + 16, text=label, anchor="w",
                                fill=COLORS["muted"], font=(FONT_FAMILY, 10),
                            )
                            left = 91
                        self._paint_rounded_card(
                            surface, left, top, width - 25, top + 32, 9, COLORS["line"],
                        )
                        self._paint_rounded_card(
                            surface, left + 1, top + 1, width - 26, top + 31, 8,
                            COLORS["panel"],
                        )
                        surface.create_text(
                            left + 12, top + 16, text=variable.get(), anchor="w",
                            fill=COLORS["text"], font=(FONT_FAMILY, 10),
                        )
                        if values is not None:
                            surface.create_text(
                                width - 41, top + 16, text="⌄", fill=COLORS["muted"],
                            )
                        card.itemconfigure(window, state="hidden")
                card._drag_ghost = ghost
                card._drag_started = True
                draw()
                offset_x, offset_y = card._drag_offset
                ghost.geometry(f"{event.x_root-offset_x:+d}{event.y_root-offset_y:+d}")
                ghost.deiconify()
            if card._drag_started:
                offset_x, offset_y = card._drag_offset
                card._drag_ghost.geometry(f"{event.x_root-offset_x:+d}{event.y_root-offset_y:+d}")
                card._drag_ghost.lift()
                top = self.start_left_canvas.winfo_rooty()
                bottom = top + self.start_left_canvas.winfo_height()
                if event.y_root < top + 30:
                    self.start_left_canvas.yview_scroll(-1, "units")
                elif event.y_root > bottom - 30:
                    self.start_left_canvas.yview_scroll(1, "units")
                self._move_start_action_card(key, event.y_root)

        def release(event) -> None:
            card.configure(cursor="hand2")
            was_handle = getattr(card, "_drag_from_handle", False)
            was_dragged = getattr(card, "_drag_started", False)
            card._drag_from_handle = False
            card._drag_started = False
            ghost = getattr(card, "_drag_ghost", None)
            if ghost is not None:
                ghost.destroy()
                card._drag_ghost = None
            for _label, _variable, _values, _widget, window in control_rows:
                card.itemconfigure(window, state="normal")
            draw("hover")
            if was_dragged:
                self._save_start_action_order()
            elif not was_handle:
                self._activate_start_action_card(card, event, command, notice_key, bool(control_rows))

        card.bind("<ButtonPress-1>", press)
        card.bind("<B1-Motion>", motion)
        card.bind("<ButtonRelease-1>", release)
        card.bind("<Return>", lambda _event: command())
        card.bind("<space>", lambda _event: command())
        draw()
        return control_rows[0][3] if control_rows else None

    def _build_theme_banner(self) -> None:
        definition = THEME_DEFINITIONS[self.theme_id]
        try:
            with zipfile.ZipFile(Path(definition["pack"])) as archive:
                image_bytes = archive.read("background.webp")
            with Image.open(io.BytesIO(image_bytes)) as source:
                self.theme_banner_source = source.convert("RGB")
        except (OSError, KeyError, zipfile.BadZipFile) as exc:
            self._log(f"{definition['name']}背景读取失败：{exc}")
            return

        self.theme_banner = Canvas(
            self.root,
            height=THEME_BANNER_HEIGHT,
            bg=COLORS["preview"],
            highlightthickness=0,
        )
        self.theme_banner.pack(side=TOP, fill=X)
        self.theme_banner.bind("<Configure>", self._schedule_theme_banner_render)
        self.root.after_idle(self._render_theme_banner)

    def _schedule_theme_banner_render(self, _event=None) -> None:
        if self._theme_banner_resize_job is not None:
            self.root.after_cancel(self._theme_banner_resize_job)
        self._theme_banner_resize_job = self.root.after(80, self._render_theme_banner)

    def _render_theme_banner(self) -> None:
        self._theme_banner_resize_job = None
        source = self.theme_banner_source
        canvas = getattr(self, "theme_banner", None)
        if source is None or canvas is None or not canvas.winfo_exists():
            return
        width = canvas.winfo_width()
        if self.theme_id not in ("orange", "xiuan"):
            width = max(width, 1100)
        if width <= 1:
            return
        height = THEME_BANNER_HEIGHT
        source_width, source_height = source.size
        definition = THEME_DEFINITIONS[self.theme_id]
        target_ratio = width / height
        source_ratio = source_width / source_height
        if source_ratio < target_ratio:
            crop_height = max(1, round(source_width / target_ratio))
            focus_y = round(source_height * float(definition["focus_y"]))
            top = min(max(0, focus_y - crop_height // 2), source_height - crop_height)
            crop_box = (0, top, source_width, top + crop_height)
        else:
            crop_width = max(1, round(source_height * target_ratio))
            left = max(0, (source_width - crop_width) // 2)
            crop_box = (left, 0, left + crop_width, source_height)

        banner = source.crop(crop_box).resize((width, height), Image.Resampling.LANCZOS).convert("RGBA")
        shade = definition["banner_overlay"]
        title_color, subtitle_color = definition["banner_text"], definition["banner_muted"]
        alternate = self.appearance_mode != APPEARANCE_PALETTES[self.theme_id][0]
        if alternate:
            if self.appearance_mode == "dark":
                shade = (12, 8, 20, 136)
                title_color, subtitle_color = "#fff8ff", "#f0ddec"
            else:
                shade = (235, 247, 255, 207)
                title_color, subtitle_color = COLORS["text"], COLORS["muted"]
        overlay = Image.new("RGBA", banner.size, tuple(shade))
        if alternate:
            # Leave the character at the left visible and build contrast behind the caption.
            opacity = Image.linear_gradient("L").rotate(90).resize(banner.size)
            overlay.putalpha(opacity.point(lambda value: round(24 + (shade[3] - 24) * min(1, value / 177))))
        banner = Image.alpha_composite(banner, overlay).convert("RGB")
        if self.theme_id == "orange":
            # Keep the illustration at its native aspect and reserve space for both lines.
            from PIL import ImageFilter
            dark = self.appearance_mode == "dark"
            tint = (32, 21, 38, 218) if dark else definition["banner_overlay"]
            backdrop = banner.filter(ImageFilter.GaussianBlur(14))
            banner = Image.alpha_composite(backdrop.convert("RGBA"), Image.new("RGBA", banner.size, tint))
            art_width = min(510, max(392, width-390))
            art_height = round(art_width / source_ratio)
            art = source.resize((art_width,art_height),Image.Resampling.LANCZOS)
            fade = Image.linear_gradient("L").rotate(-90).resize(art.size)
            fade = fade.point(lambda v: min(255, v*3))
            banner.paste(art, (0,(height-art_height)//2),fade)
            title_color = "#ffbf75" if dark else definition["banner_text"]
            subtitle_color = "#fff0df" if dark else definition["banner_muted"]
        self.theme_banner_photo = ImageTk.PhotoImage(banner)
        canvas.delete("all")
        canvas.create_image(0, 0, image=self.theme_banner_photo, anchor="nw")
        text_x = width - 38
        banner_title_line = cached_font(canvas, FONT_FAMILY, 22, "bold").metrics("linespace")
        banner_sub_line = cached_font(canvas, FONT_FAMILY, 11).metrics("linespace")
        title_y = max(round(banner_title_line * 0.55) + 12, round(height * (0.30 if self.theme_id == "orange" else 0.36)))
        sub_y = min(height - max(18, round(banner_sub_line * 0.65)), title_y + max(34, round(banner_title_line * 0.72) + round(banner_sub_line * 0.55)))
        canvas.create_text(text_x, title_y, text=definition["banner_title"], anchor="e", fill=title_color, font=(FONT_FAMILY, 22, "bold"))
        canvas.create_text(
            text_x,
            sub_y,
            text=definition["banner_subtitle"], justify=RIGHT,
            anchor="e",
            fill=subtitle_color,
            font=(FONT_FAMILY, 11),
        )

    def _appearance_button_text(self) -> str:
        return "切换浅色" if self.appearance_mode == "dark" else "切换深色"

    def _toggle_appearance(self) -> None:
        mode = "light" if self.appearance_mode == "dark" else "dark"
        self._close_rounded_picker()
        previous = COLORS.copy()
        self.appearance_mode, palette = theme_palette(self.theme_id, mode)
        COLORS.update(palette)
        self._appearance_button.configure(text=self._appearance_button_text())
        errors = []
        try:
            self._save_ui_preferences(appearance_mode=mode)
        except OSError as exc:
            errors.append(str(exc))
        try:
            self._save_theme_appearance_preference(mode)
        except OSError as exc:
            errors.append(str(exc))
        if errors:
            self._log(f"保存浅色／深色设置失败：{'；'.join(errors)}")
        self._setup_style()
        self._recolor_widgets(self.root, previous)
        if hasattr(self, "theme_banner"):
            self._render_theme_banner()

    def _recolor_widgets(self, widget, previous) -> None:
        replacements = {color: COLORS[key] for key, color in previous.items()}
        foregrounds = {previous[key]: COLORS[key]
                       for key in ("text", "muted", "primary", "primary_hover", "danger")}
        self._recolor_widget_tree(widget, replacements, foregrounds)

    def _recolor_widget_tree(self, widget, replacements, foregrounds):
        options = widget.keys()
        updates = {}
        for name in ("background", "activebackground", "highlightbackground", "highlightcolor",
                     "readonlybackground", "disabledbackground", "selectbackground",
                     "selectcolor", "troughcolor"):
            if name in options and (color := widget.cget(name)) in replacements:
                updates[name] = replacements[color]
        for name in ("foreground", "activeforeground", "disabledforeground", "insertbackground"):
            if name in options and (color := widget.cget(name)) in foregrounds:
                updates[name] = foregrounds[color]
        if "selectforeground" in options and updates.get("selectbackground") == COLORS["primary"]:
            updates["selectforeground"] = on_accent(COLORS["primary"])

        if isinstance(widget, (RoundedButton, ThinScrollbar)):
            widget.colors = {key: replacements.get(color, color) for key, color in widget.colors.items()}
            if updates:
                widget.configure(**updates)
            if not updates or isinstance(widget, ThinScrollbar):
                widget.draw()
        else:
            if updates:
                widget.configure(**updates)
            if redraw := getattr(widget, "_redraw_on_appearance", None):
                redraw()
            elif isinstance(widget, Canvas):
                for item in widget.find_all():
                    item_type = widget.type(item)
                    if item_type in ("image", "window", "bitmap"):
                        continue
                    colors = foregrounds if item_type == "text" else replacements
                    for key, state in widget.itemconfigure(item).items():
                        if key in ("fill", "outline", "activefill", "activeoutline", "disabledfill",
                                   "disabledoutline") and state[-1] in colors:
                            widget.itemconfigure(item, **{key: colors[state[-1]]})
            elif isinstance(widget, Text):
                for tag in widget.tag_names():
                    color = widget.tag_cget(tag, "foreground")
                    if color in foregrounds:
                        widget.tag_configure(tag, foreground=foregrounds[color])

        for child in widget.winfo_children():
            self._recolor_widget_tree(child, replacements, foregrounds)

    def _setup_style(self) -> None:
        style = ttk.Style()
        try:
            style.theme_use("clam")
        except Exception:
            pass
        self.root.option_add("*Font", f"{{{FONT_FAMILY}}} 10")
        self.root.option_add("*selectBackground", COLORS["primary"])
        self.root.option_add("*selectForeground", on_accent(COLORS["primary"]))
        self.root.option_add("*foreground", COLORS["text"])
        self.root.option_add("*TCombobox*Listbox.background", COLORS["panel"])
        self.root.option_add("*TCombobox*Listbox.foreground", COLORS["text"])
        style.configure("TNotebook", background=COLORS["app_bg"], borderwidth=0, tabmargins=(0, 0, 0, 0))
        style.configure("TNotebook.Tab", padding=(18, 9), font=(FONT_FAMILY, 10, "bold"), background=COLORS["panel_alt"], foreground=COLORS["muted"], borderwidth=0)
        style.map("TNotebook.Tab", background=[("selected", COLORS["panel"]), ("active", COLORS["panel"])], foreground=[("selected", COLORS["text"]), ("active", COLORS["text"])])
        style.configure("Primary.TButton", padding=(18, 11), font=(FONT_FAMILY, 11, "bold"), background=COLORS["primary"], foreground=on_accent(COLORS["primary"]), borderwidth=0, focusthickness=0)
        style.map("Primary.TButton", background=[("active", COLORS["primary_hover"]), ("pressed", COLORS["primary"])], foreground=[("disabled", COLORS["line_soft"]), ("active", on_accent(COLORS["primary_hover"])), ("!disabled", on_accent(COLORS["primary"]))])
        style.configure("TButton", padding=(12, 7), font=(FONT_FAMILY, 10), background=COLORS["panel"], foreground=COLORS["text"], bordercolor=COLORS["line"], lightcolor=COLORS["panel"], darkcolor=COLORS["line"], focusthickness=0)
        style.map("TButton", background=[("active", COLORS["panel_alt"]), ("pressed", COLORS["line_soft"])])
        style.configure("TRadiobutton", background=COLORS["panel"], foreground=COLORS["text"], font=(FONT_FAMILY, 10))
        style.map("TRadiobutton", background=[("active", COLORS["panel"])])
        style.configure("TCombobox", fieldbackground=COLORS["panel"], foreground=COLORS["text"],
                        background=COLORS["panel_alt"], bordercolor=COLORS["line"], arrowcolor=COLORS["text"])
        style.map("TCombobox", fieldbackground=[("readonly", COLORS["panel"])],
                  foreground=[("readonly", COLORS["text"])])
        style.configure("TProgressbar", background=COLORS["primary"], troughcolor=COLORS["panel"])
        style.configure("Vertical.TScrollbar", background=COLORS["line_soft"], troughcolor=COLORS["panel"], borderwidth=0, arrowcolor=COLORS["muted"])

    def _draw_nav_button(self, index: int, hovered: bool = False) -> None:
        button, title = self._nav_buttons[index]
        selected = index == getattr(self, "_selected_top_tab", 0)
        background = COLORS["panel_alt"] if hovered and not selected else COLORS["app_bg"]
        button.configure(bg=background)
        button.delete("all")
        width = int(button.cget("width"))
        nav_height = max(int(button.cget("height")), button.winfo_height())
        button.create_text(width // 2, nav_height // 2 - 2, text=title,
                           fill=COLORS["primary"] if selected else COLORS["text"],
                           font=(FONT_FAMILY, 11, "bold" if selected else "normal"))
        if selected:
            button.create_line(8, nav_height - 3, width - 8, nav_height - 3,
                               fill=COLORS["primary"], width=2)

    def _select_top_tab(self, index: int) -> None:
        self._close_rounded_picker()
        if index != 1 and getattr(self, "_rotation_overview", False):
            self._rotation_toggle_overview()
        previous = getattr(self, '_visible_top_tab', None)
        if previous == index:
            return
        self._selected_top_tab = index
        # Keep layout allocated: unmapping/remapping a long axis makes Tk lay out
        # and repaint every card again. Only raise the cached page and update the
        # two navigation labels whose state actually changed.
        self._tab_panels[index].tkraise()
        self._visible_top_tab = index
        changed = range(len(self._nav_buttons)) if previous is None else (previous, index)
        for position in changed:
            self._draw_nav_button(position)
        if index == 0 and getattr(self, '_preview_deferred', False):
            self.root.after_idle(lambda: self._resize_preview_canvas(None))

    def _polish_widgets(self, widget) -> None:
        for child in widget.winfo_children():
            klass = child.winfo_class()
            if klass == "Frame":
                current_bg = child.cget("bg")
                if current_bg not in (COLORS["app_bg"], COLORS["panel"], COLORS["panel_alt"]):
                    child.configure(bg=COLORS["panel"])
            elif klass == "Label":
                parent_bg = child.master.cget("bg") if hasattr(child.master, "cget") else COLORS["panel"]
                foreground = child.cget('fg')
                child.configure(bg=parent_bg, fg=COLORS['muted'] if foreground == '#5f6b7a'
                                else COLORS['text'] if foreground in ('SystemButtonText', 'black') else foreground)
                if child.cget('wraplength'):
                    child.pack_configure(fill=X) if child.winfo_manager() == 'pack' else None
                    child.bind('<Configure>', lambda event, label=child:
                               label.configure(wraplength=max(100, event.width-8)), add='+')
            elif klass == "Button":
                child.configure(
                    bg=COLORS["panel"],
                    fg=COLORS["text"],
                    activebackground=COLORS["panel_alt"],
                    activeforeground=COLORS["text"],
                    relief="flat",
                    bd=0,
                    highlightthickness=1,
                    highlightbackground=COLORS["line"],
                    padx=12,
                    pady=7,
                    cursor="hand2",
                )
            elif klass == "Entry":
                if getattr(child, '_rounded_shell', None) is not None:
                    continue
                child.configure(
                    bg=COLORS["panel"],
                    fg=COLORS["text"],
                    insertbackground=COLORS["text"],
                    relief="flat",
                    bd=0,
                    highlightthickness=1,
                    highlightbackground=COLORS["line"],
                    highlightcolor=COLORS["primary"],
                )
            elif klass == "Listbox":
                child.configure(
                    bg=COLORS["panel"],
                    fg=COLORS["text"],
                    selectbackground=COLORS["primary"],
                    selectforeground=on_accent(COLORS["primary"]),
                    relief="flat",
                    bd=0,
                    highlightthickness=0,
                    activestyle="none",
                )
            elif klass == "Text":
                child.configure(
                    bg=COLORS["panel"],
                    fg=COLORS["text"],
                    insertbackground=COLORS["text"],
                    relief="flat",
                    bd=0,
                    highlightthickness=0,
                    padx=10,
                    pady=8,
                )
            elif klass == "Checkbutton":
                parent_bg = child.master.cget("bg") if hasattr(child.master, "cget") else COLORS["panel"]
                child.configure(bg=parent_bg, fg=COLORS["text"], activebackground=parent_bg, activeforeground=COLORS["text"], selectcolor=COLORS["panel"])
            elif klass == "Canvas":
                if getattr(child, '_is_rounded_button', False) or getattr(child, '_is_rounded_entry', False):
                    child.configure(bg=child.master.cget('bg'))
                if (
                    child not in (getattr(self, "preview_canvas", None), getattr(self, "theme_banner", None))
                    and not getattr(child, "_keep_canvas_style", False)
                ):
                    child.configure(bg=COLORS["panel"], highlightthickness=0)
            self._polish_widgets(child)

    def _build_start_tab(self) -> None:
        self.start_tab.columnconfigure(1, weight=5, minsize=380, uniform="start_columns")
        self.start_tab.columnconfigure(2, weight=4, minsize=320, uniform="start_columns")
        self.start_tab.rowconfigure(0, weight=1)

        sidebar = Frame(self.start_tab, bg=COLORS["panel"])
        sidebar.grid(row=0, column=0, sticky="ns", padx=(0, 12))
        left_shell = Frame(self.start_tab, bg=COLORS["panel"])
        left_shell.grid(row=0, column=1, sticky="nsew", padx=(0, 18))
        left_shell.columnconfigure(0, weight=1)
        left_shell.rowconfigure(0, weight=1)
        self.start_left_canvas = Canvas(left_shell, highlightthickness=0, bg=COLORS["panel"])
        self.start_left_scrollbar = self._thin_scrollbar(
            left_shell, orient="vertical",
            command=lambda action, *args: (
                self.start_left_canvas.yview_moveto(args[0])
                if action == "moveto"
                else self.start_left_canvas.yview(action, *args)
            ),
        )
        self.start_left_canvas.configure(yscrollcommand=self._update_start_scrollbar)
        self.start_left_canvas.grid(row=0, column=0, sticky="nsew")
        self.start_left_scrollbar.grid(row=0, column=1, sticky="ns", padx=(4, 0))
        self._start_scroll_range = (0.0, 1.0)
        content = Frame(self.start_left_canvas, bg=COLORS["panel"], padx=4, pady=4)
        left_window = self.start_left_canvas.create_window((0, 0), window=content, anchor="nw")
        content.bind("<Configure>", lambda _event: self.start_left_canvas.configure(scrollregion=self.start_left_canvas.bbox("all")))
        self.start_left_canvas.bind(
            "<Configure>",
            lambda event: self.start_left_canvas.itemconfigure(left_window, width=max(1, event.width)),
        )

        right = Frame(self.start_tab, bg=COLORS["panel"])
        right.grid(row=0, column=2, sticky="nsew")

        self.start_section = StringVar(master=self.root, value="快捷任务")
        self._start_sections = {name: Frame(content, bg=COLORS["panel"])
                                for name in ("快捷任务", "主题/桌宠", "任务设置")}

        def show_section():
            for section in self._start_sections.values():
                section.pack_forget()
            self._start_sections[self.start_section.get()].pack(fill=X)
            self.start_left_canvas.yview_moveto(0)

        for name in self._start_sections:
            Radiobutton(
                sidebar, text=name, value=name, variable=self.start_section, command=show_section,
                indicatoron=False, relief="flat", bd=0, padx=12, pady=8, anchor="w",
                bg=COLORS["panel"], fg=COLORS["text"], selectcolor=COLORS["panel_alt"],
                activebackground=COLORS["panel_alt"], activeforeground=COLORS["text"], cursor="hand2",
                font=(FONT_FAMILY, 10),
            ).pack(fill=X, pady=(0, 4))

        self.task_list = Listbox(self.start_tab, height=1, activestyle="none", font=(FONT_FAMILY, 10))
        self.task_list.bind("<<ListboxSelect>>", lambda _event: self._show_selected_task())

        left = self._start_sections["快捷任务"]
        Label(left, text="快捷任务", font=(FONT_FAMILY, 14, "bold"), bg=COLORS["panel"]).pack(anchor="w", pady=(2, 2))
        Label(
            left, text="点击任务直接运行；按住左侧三点拖动排序。",
            fg=COLORS["muted"], bg=COLORS["panel"],
        ).pack(anchor="w", pady=(0, 10))

        action_list = Frame(left, bg=COLORS["panel"])
        action_list.pack(fill=X)
        self._start_action_cards = {}
        self._quick_task_commands = {}
        self._start_action_order = self._load_start_action_order()
        from game_launch import CHANNELS
        try:
            cfg = json.loads(APP_SETTINGS_CONFIG.read_text(encoding="utf8")).get("game_launch", {})
        except (OSError, ValueError, AttributeError):
            cfg = {}
        self._launch_config = cfg if isinstance(cfg, dict) else {}
        self.launch_channel = StringVar(self.root, self._launch_config.get("channel", CHANNELS[0]))
        self.launch_auto = BooleanVar(self.root, self._launch_config.get("auto", True))
        self._make_start_action_card(action_list, "launch_game", "启动鸣潮", "自动识别启动器，进入大世界并检查月卡",
            self._launch_game, "launch_game", controls=(
                ("渠道", self.launch_channel, CHANNELS, self._save_launch),
                ("一键日常自动启动游戏", self.launch_auto, None, self._save_launch)))
        self._make_start_action_card(action_list, "weekly_rewards", "周常拿满奖励", "可从大世界或幻梦游园启动，自动检查周常进度",
                                     lambda: self._start_enabled_real(15), "weekly")
        self._make_start_action_card(
            action_list, "daily", "一键日常（2轮双倍）", "先选择无音区，再运行两轮挑战",
            self._start_daily_routine, "daily", with_zone=True,
        )
        absorb_control = ("不吸收声骸", self.skip_4c_absorb, None, self._save_4c_absorb_preference)
        revive_control = ("自动复苏", self.auto_4c_revive, None, self._save_4c_revive_preference)
        self._make_start_action_card(action_list, "combat_4c_custom", "副本／大世界刷4C声骸",
                                     "进入首领战斗后启动，运行前填写次数", self._start_custom_4c, "combat_4c",
                                     controls=(("场景", self.four_c_location, ("副本", "大世界"), lambda *_: None),
                                               absorb_control, revive_control))
        self._make_start_action_card(
            action_list, "boss_challenge", "战歌重奏自动刷取", "自动进本并使用4C战斗轴",
            self._start_boss_challenge, "boss_challenge", controls=(
                ("关卡", self.boss_challenge_target, tuple(BOSS_AVATARS), self._save_boss_challenge_settings),
                ("等级", self.boss_challenge_level, BossChallengeEntrance.LEVELS, self._save_boss_challenge_settings),
                ("次数", self.boss_challenge_count, None, self._save_boss_challenge_settings),
                absorb_control, revive_control,
            ),
        )
        self._make_start_action_card(action_list, "tower", "自动战斗", "可用于深塔挑战，大世界，海墟，聚落",
                                     self._start_tower_challenge, "tower")
        self._make_start_action_card(action_list, "forgery", "凝素领域挑战",
                                     "选择关卡和次数，使用分配的战斗轴", self._start_forgery, "forgery",
                                     controls=(("关卡", self.forgery_target, FORGERY_ZONES, lambda *_: None),
                                               ("次数", self.forgery_count, None, lambda *_: None)))
        self._make_start_action_card(
            action_list, "second_solaris", "第二索拉：未名之梦",
            "从学院活动页或已有存档继续，推进学年并领取常驻和限时奖励", self._start_second_solaris, "",
            warning_text="由于流程过长，很多情况只能半自动（请见谅!!）",
        )
        # 呜呜企划-整备活动已结束，入口暂关闭停用。
        self._make_start_action_card(
            action_list, "dice_duel", "方块对决·命运博弈", "按当前进度自适应寻敌、隧铠飞行、换装与骰子对局",
            self._start_dice_duel, "dice_duel",
            controls=(("隧铠", self.dice_duel_gadget_key, ("T", "E", "G", "Z", "X", "禁用"), self._save_dice_duel_gadget_key),),
        )
        self._repack_start_action_cards()
        Label(left, text="提示：将鼠标放在无音区或键位上滚动滚轮，可快速切换选项。",
              fg=COLORS["muted"], bg=COLORS["panel"],
              wraplength=430, justify=LEFT).pack(anchor="w", pady=(1, 4))
        self._rounded_button(left, "停止当前任务", self._stop).pack(fill=X, pady=(3, 11))
        Label(left, text='快捷键：运行时快速停止，空闲时重新运行上次任务。',
              fg=COLORS['muted'], bg=COLORS['panel'], wraplength=500).pack(anchor='w', pady=(0, 8))

        left = self._start_sections["主题/桌宠"]
        Label(left, text="主题/桌宠", font=(FONT_FAMILY, 13, "bold"), bg=COLORS["panel"]).pack(anchor="w", pady=(2, 0))
        pet_shell, pet_box = self._rounded_panel(left, padding=12)
        pet_shell.pack(fill=X, pady=(8, 4))
        pet_box.configure(padx=14)
        self._rounded_button(pet_box, "显示 / 隐藏", self._toggle_desktop_pet, width=110).pack(side=RIGHT)
        Label(pet_box, text=self.pet_name, font=(FONT_FAMILY, 11, "bold"),
              bg=COLORS["panel_alt"]).pack(side=LEFT)
        Label(
            left,
            text=f"提示：右键{self.pet_name}可直接执行一键操作",
            fg=COLORS["muted"],
            bg=COLORS["panel"],
            wraplength=250,
            justify=LEFT,
        ).pack(anchor="w", pady=(0, 10))

        self._build_theme_pet_settings(left)

        left = self._start_sections["任务设置"]
        Label(left, text="任务设置", font=(FONT_FAMILY, 13, "bold"), bg=COLORS["panel"]).pack(anchor="w", pady=(2, 0))
        settings_shell, quick_settings = self._rounded_panel(left, padding=12)
        settings_shell.pack(fill=X, pady=(8, 10))
        quick_settings.configure(padx=14)
        key_row = Frame(quick_settings, bg=COLORS["panel_alt"])
        key_row.pack(fill=X, pady=(0, 8))
        key_row.columnconfigure(0, weight=1)
        key_row.columnconfigure(1, weight=1)
        skill_field = Frame(key_row, bg=COLORS["panel_alt"])
        skill_field.grid(row=0, column=0, sticky="ew", padx=(0, 8))
        ultimate_field = Frame(key_row, bg=COLORS["panel_alt"])
        ultimate_field.grid(row=0, column=1, sticky="ew", padx=(8, 0))
        Label(skill_field, text="技能键位", bg=COLORS["panel_alt"], anchor="w").pack(fill=X)
        combat_key_picker = self._rounded_picker(
            skill_field, self.combat_skill_key,
            ("E", "Q", "R", "T", "鼠标侧键1", "鼠标侧键2"),
            self._autosave_combat_settings, editable=True)
        combat_key_picker.pack(fill=X, pady=(3, 0))
        Label(ultimate_field, text="大招键位", bg=COLORS["panel_alt"], anchor="w").pack(fill=X)
        ultimate_key_picker = self._rounded_picker(
            ultimate_field, self.combat_ultimate_key,
            ("R", "E", "Q", "T", "鼠标侧键1", "鼠标侧键2"),
            self._autosave_combat_settings, editable=True)
        ultimate_key_picker.pack(fill=X, pady=(3, 0))
        Label(quick_settings, text="角色位和战斗动作请在“战斗排轴”页设置。",
              fg=COLORS["muted"], bg=COLORS["panel_alt"], wraplength=420,
              justify=LEFT).pack(anchor="w", pady=(1, 5))
        Checkbutton(
            quick_settings, text="任务正常完成后自动关机", variable=self.auto_shutdown_enabled,
            command=self._apply_auto_shutdown_setting, bg=COLORS["panel_alt"],
            activebackground=COLORS["panel_alt"],
        ).pack(anchor="w", pady=(0, 5))
        Label(
            quick_settings,
            text="更改后自动保存；手动停止、执行失败和预演不会关机。",
            fg=COLORS["muted"], bg=COLORS["panel_alt"],
            wraplength=420, justify=LEFT,
        ).pack(anchor="w")
        Checkbutton(
            quick_settings, text="任务完成自动关闭鸣潮", variable=self.auto_close_game_enabled,
            command=self._apply_auto_close_game_setting, bg=COLORS["panel_alt"],
            activebackground=COLORS["panel_alt"], fg=COLORS["text"],
        ).pack(anchor="w", pady=(8, 3))
        Label(
            quick_settings,
            text="更改后自动保存；仅关闭鸣潮客户端，手动停止、执行失败和预演不会关闭。",
            fg=COLORS["muted"], bg=COLORS["panel_alt"],
            wraplength=420, justify=LEFT,
        ).pack(anchor="w")
        Checkbutton(
            quick_settings, text="跳过剧情", variable=self.story_skip_enabled,
            command=self._toggle_story_skip, bg=COLORS["panel_alt"],
            activebackground=COLORS["panel_alt"], fg=COLORS["text"],
        ).pack(anchor="w", pady=(8, 3))
        Label(
            quick_settings, text="开启后切回游戏，自动点击剧情跳过图标和确认按钮。请单独运行。",
            fg=COLORS["muted"], bg=COLORS["panel_alt"], wraplength=420, justify=LEFT,
        ).pack(anchor="w")

        self.start_left_canvas.bind("<MouseWheel>", lambda event: self._scroll_start_left(event), add="+")
        self._bind_start_left_mousewheel(content)
        show_section()

        right.columnconfigure(0, weight=1)
        right.rowconfigure(1, weight=1)
        preview_shell, preview_card = self._rounded_panel(right)
        preview_shell.grid(row=0, column=0, sticky="ew", pady=(0, 12))
        Label(preview_card, text="实时截图", font=(FONT_FAMILY, 12, "bold"),
              bg=COLORS["panel_alt"]).pack(anchor="w", pady=(0, 9))
        self.preview_canvas = Canvas(preview_card, width=300, height=169,
                                     bg=COLORS["panel"], highlightthickness=0)
        self.preview_canvas.pack(anchor="center")
        self.preview_canvas.bind("<Configure>", self._resize_preview_canvas)
        preview_card.bind("<Configure>", self._resize_preview_canvas)

        log_shell, log_card = self._rounded_panel(right)
        log_shell.grid(row=1, column=0, sticky="nsew")
        Label(log_card, text="运行状态", font=(FONT_FAMILY, 12, "bold"),
              bg=COLORS["panel_alt"]).pack(anchor="w", pady=(0, 9))
        Label(log_card, textvariable=self.status, fg=COLORS["primary"],
              bg=COLORS["panel_alt"], anchor="w").pack(fill=X, pady=(0, 8))
        self.detail = Text(log_card, height=8, wrap="word", font=(FONT_FAMILY, 10), relief="flat", bd=0, padx=6, pady=4)
        self.detail.pack(fill=BOTH, expand=True)
        self.detail.bind("<MouseWheel>", self._scroll_detail_log, add="+")
        self.detail.bind("<Button-4>", lambda _event: self._scroll_detail_log_units(-3), add="+")
        self.detail.bind("<Button-5>", lambda _event: self._scroll_detail_log_units(3), add="+")

    def _run_notice_button(self, parent: Frame, notice_key: str) -> Canvas:
        q_font = cached_font(parent, FONT_FAMILY, 10, "bold")
        size = max(30, int(q_font.metrics("linespace")) + 12)
        button = Canvas(
            parent,
            width=size,
            height=size,
            bg=COLORS["panel_alt"],
            highlightthickness=0,
            cursor="hand2",
            takefocus=True,
        )
        button._keep_canvas_style = True

        def draw(hovered: bool = False) -> None:
            button.delete("all")
            color = COLORS["primary"] if hovered else COLORS["muted"]
            button.create_oval(4, 4, size - 4, size - 4, outline=color, width=2)
            button.create_text(size / 2, size / 2, text="?", fill=color, font=(FONT_FAMILY, 10, "bold"))

        draw()
        button.bind("<Enter>", lambda _event: draw(True))
        button.bind("<Leave>", lambda _event: draw(False))
        button.bind("<Button-1>", lambda _event: self._show_run_notice(notice_key))
        button.bind("<Return>", lambda _event: self._show_run_notice(notice_key))
        button.bind("<space>", lambda _event: self._show_run_notice(notice_key))
        return button

    def _show_run_notice(self, notice_key: str) -> None:
        if notice_key == "launch_game":
            messagebox.showinfo("启动鸣潮", "自动识别优先官服，其次 WeGame。可在设置中选择路径。请手动完成登录验证。进入游戏后检查月卡，不自动购买。", parent=self.root)
            return
        if notice_key == 'forgery':
            messagebox.showinfo('凝素领域挑战',
                '可从任意界面启动（大世界、索拉指南、关卡详情页、编队界面、已进入凝素领域、战斗中、领奖或结算界面都会自动接续）。\n\n'
                '已按顺序收录全部 25 个凝素领域（新联邦→梦州→拉海洛→黎那汐塔→瑝珑）。选择关卡并填写次数，在战斗排轴中为「凝素领域」选择预设。每轮领取一次奖励，需要补充体力时停止。',
                parent=self.root)
            return
        if notice_key == 'wuwu_post':
            messagebox.showinfo('呜呜企划-整备',
                                '在鸣潮的推荐活动中打开「呜呜企划·整备」转盘页。'
                                '启动后逐枚核销已有邮币，余额为 0 时停止。',
                                parent=self.root)
            return
        if notice_key == 'dice_duel':
            messagebox.showinfo(
                '方块对决·命运博弈',
                '使用说明：\n\n'
                '1. 可在卡片上设置「隧铠键位」（其他玩家默认 T，你的改键可选 E；选「禁用」则关闭自动飞行）。\n'
                '2. 启动后 WWBS 会按当前进度自动接管：支持寻敌传送后启动隧铠按标志飞往目标 NPC、自动选「挑战」、按 ESC 跳过对话、战前自动换装高阶方块、以最优期望值策略完成投掷/选骰/重投/连击/结算并领奖。\n'
                '3. 若遇到复杂室内地形或障碍未能自动飞抵，会弹窗提醒手动走近 NPC 后再次启动。',
                parent=self.root,
            )
            return
        if notice_key == 'boss_challenge':
            messagebox.showinfo('战歌重奏自动刷取',
                '从可打开索拉指南的大世界开始。\n\n'
                '选择关卡、80／90级及次数后，点击卡片标题运行。勾选「不吸收声骸」可直接进入下一步。\n\n'
                '每一步确认成功才继续，无法确认会停止并说明原因。此入口支持定序诸理之律、失坠困智之庭和虚妄诞生之神。',
                parent=self.root)
            return
        notice = RUN_NOTICES.get(notice_key)
        if notice is None:
            return
        title, image_path = notice
        if not image_path.exists():
            messagebox.showerror("示例图缺失", f"没有找到运行提示图片：\n{image_path}", parent=self.root)
            return

        window = Toplevel(self.root)
        window.title(title)
        window.transient(self.root)
        window.resizable(False, False)
        if APP_ICON.exists():
            try:
                window.iconbitmap(str(APP_ICON))
            except Exception:
                pass

        screen_width = window.winfo_screenwidth()
        screen_height = window.winfo_screenheight()
        image_width = min(960, max(640, screen_width - 160))
        image_height = round(image_width * 9 / 16)
        maximum_height = max(360, screen_height - 260)
        if image_height > maximum_height:
            image_height = maximum_height
            image_width = round(image_height * 16 / 9)

        container = Frame(window, padx=22, pady=18, bg=COLORS["panel"])
        container.pack(fill=BOTH, expand=True)
        Label(
            container,
            text="请先将游戏调整至对应画面，再开始运行",
            font=(FONT_FAMILY, 15, "bold"),
            fg=COLORS["text"],
            bg=COLORS["panel"],
        ).pack(anchor="w", pady=(0, 12))
        with Image.open(image_path) as source:
            preview = source.convert("RGB").resize(
                (image_width, image_height),
                Image.Resampling.LANCZOS,
            )
        photo = ImageTk.PhotoImage(preview, master=window)
        Label(
            container,
            image=photo,
            bg=COLORS["preview"],
            bd=1,
            relief="solid",
        ).pack()
        window._notice_photo = photo
        self._ui_button(container, text="知道了", command=window.destroy).pack(anchor="e", pady=(12, 0))
        window.bind("<Escape>", lambda _event: window.destroy())
        window.update_idletasks()
        x = max(0, (screen_width - window.winfo_width()) // 2)
        y = max(0, (screen_height - window.winfo_height()) // 2)
        window.geometry(f"{x:+d}{y:+d}")
        window.grab_set()

    def _scroll_detail_log(self, event) -> str:
        self.detail.yview_scroll(int(-1 * (event.delta / 120)), "units")
        return "break"

    def _scroll_detail_log_units(self, units: int) -> str:
        self.detail.yview_scroll(units, "units")
        return "break"

    def _rotation_current_preset(self) -> dict:
        return next(preset for preset in self.rotation_store["presets"]
                    if preset["id"] == self._rotation_editing_id)

    def _rotation_refresh_binding_status(self) -> None:
        status = getattr(self, "_rotation_binding_status", None)
        if status is None:
            return
        assigned = [title for mode, title in COMBAT_MODES.items()
                    if self.rotation_store["modes"][mode] == self._rotation_editing_id]
        if assigned:
            status.set("当前编辑的预设用于 " + "、".join(assigned))
        else:
            status.set("当前编辑的预设尚未分配给任务，可在下方选择。")

    def _rotation_edit_status(self, message: str) -> str:
        worker = getattr(self, 'worker', None)
        if worker is not None and worker.is_alive():
            message += " 当前任务使用启动时的轴，此修改在下次启动生效。"
        return message

    def _rotation_preset_names(self) -> list[str]:
        return [preset["name"] for preset in self.rotation_store["presets"]]

    def _rotation_schedule_time(self, slot: int) -> None:
        if self._rotation_refreshing_times:
            return
        previous = self._rotation_time_jobs.pop(slot, None)
        if previous:
            self.root.after_cancel(previous)
        preset_id = self._rotation_editing_id
        self._rotation_time_jobs[slot] = self.root.after(
            500, lambda: self._rotation_commit_time(slot, preset_id))

    def _rotation_commit_time(self, slot: int, preset_id: str | None = None) -> bool:
        if getattr(self, '_settings_import_committed', False):
            return False
        if preset_id and preset_id != self._rotation_editing_id:
            return False
        pending = self._rotation_time_jobs.pop(slot, None)
        if pending:
            self.root.after_cancel(pending)
        if self._rotation_refreshing_times:
            return False
        text = self._rotation_time_fields[slot].get().strip()
        try:
            # Empty strings and a lone decimal point are valid editing drafts.
            proposal = json.loads(json.dumps(self.rotation_store, ensure_ascii=False))
            preset = next(p for p in proposal["presets"] if p["id"] == self._rotation_editing_id)
            preset["slot_times"][str(slot)] = float(text)
            checked = validate_store(proposal)
            save_store(COMBAT_PRESETS_CONFIG, checked)
        except (ValueError, OSError) as exc:
            message = "请输入 0.2～120 秒，正在输入的内容已保留。" if isinstance(exc, ValueError) else str(exc)
            self.rotation_status.set(f"{SLOT_NAMES[slot]}驻场时间未保存：{message}")
            return False
        self.rotation_store = checked
        self.rotation_status.set(self._rotation_edit_status(f"{SLOT_NAMES[slot]}驻场 {float(text):g} 秒，已自动保存。"))
        return True

    def _rotation_cancel_time_jobs(self, event) -> None:
        if event.widget is not self.rotation_tab:
            return
        for job in self._rotation_time_jobs.values():
            self.root.after_cancel(job)
        self._rotation_time_jobs.clear()

    def _rotation_save(self) -> bool:
        if getattr(self, '_settings_import_committed', False):
            return False
        try:
            proposal = json.loads(json.dumps(self.rotation_store, ensure_ascii=False))
            preset = next(item for item in proposal["presets"]
                          if item["id"] == self._rotation_editing_id)
            preset["slot_times"] = {str(slot): float(variable.get())
                                    for slot, variable in self._rotation_time_fields.items()}
            checked = validate_store(proposal)
            save_store(COMBAT_PRESETS_CONFIG, checked)
        except (ValueError, OSError, StopIteration) as exc:
            messagebox.showerror("战斗排轴未保存", str(exc), parent=self.root)
            return False
        self.rotation_store = checked
        self.rotation_status.set(self._rotation_edit_status("已保存；各模式使用下方分配的预设。"))
        return True

    def _rotation_switch(self) -> None:
        selected = self.rotation_choice.get()
        current = self._rotation_current_preset()
        if selected == current["name"]:
            return
        if not self._rotation_save():
            self.rotation_choice.set(current["name"])
            return
        preset = next((p for p in self.rotation_store["presets"] if p["name"] == selected), None)
        if preset is None:
            return
        self.rotation_store["active"] = preset["id"]
        save_store(COMBAT_PRESETS_CONFIG, self.rotation_store)
        self._rotation_editing_id = preset["id"]
        self._rotation_rebuild_cards()

    def _rotation_seed_window(self, title: str, prompt: str, *, cards: bool = False):
        self._close_rounded_picker()
        dialog = Toplevel(self.root)
        dialog._centered_by_app = True
        dialog.withdraw()
        dialog.title(title)
        dialog.transient(self.root)
        dialog.configure(bg=COLORS["app_bg"])
        shell, body = self._rounded_panel(dialog, padding=18, color=COLORS["panel"],
                                          outer_color=COLORS["app_bg"])
        shell.pack(fill=BOTH, expand=True, padx=14, pady=14)
        hint = Label(body, text=prompt, bg=COLORS["panel"], fg=COLORS["muted"],
                     wraplength=650, justify=LEFT, anchor="w")
        body.columnconfigure(0, weight=1)
        body.rowconfigure(1, weight=1)
        hint.grid(row=0, column=0, sticky="ew", pady=(0, 10))
        hint.bind("<Configure>", lambda e: hint.configure(wraplength=max(160, e.width-4)))
        text_shell, text_body = self._rounded_panel(body, padding=10)
        text_shell.grid(row=1, column=0, sticky="nsew")
        if cards:
            text, card_canvas = self._create_scrollable_tab(text_body, padding=0, modern=False)
            text.configure(bg=COLORS['panel_alt'])
            card_canvas.configure(bg=COLORS['panel_alt'])
            text._seed_canvas = card_canvas
            focus_target = card_canvas
        else:
            scrollbar = self._thin_scrollbar(text_body, orient="vertical")
            text = Text(text_body, height=4, width=52, wrap="char", font=(MONO_FONT, 10),
                        bg=COLORS["panel_alt"], fg=COLORS["text"], insertbackground=COLORS["text"],
                        relief="flat", bd=0, highlightthickness=0, yscrollcommand=scrollbar.set)
            scrollbar.configure(command=text.yview)
            scrollbar.pack(side=RIGHT, fill="y")
            text.pack(side=LEFT, fill=BOTH, expand=True, padx=4, pady=4)
            def select_all(_event):
                text.tag_add("sel", "1.0", "end-1c")
                return "break"
            text.bind("<Control-a>", select_all)
            focus_target = text
        def close(_event=None):
            self._close_rounded_picker()
            dialog.destroy()
        dialog.bind("<Escape>", close)
        dialog.protocol("WM_DELETE_WINDOW", close)
        dialog.minsize(520, 440)
        controls = Frame(body, bg=COLORS["panel"])
        controls.grid(row=2, column=0, sticky="ew")
        def show_centered():
            if not dialog.winfo_exists():
                return
            left, top, right, bottom = self._update_work_area()
            decoration = max(32, self.root.winfo_rooty()-self.root.winfo_y())
            width = min(760, max(520, self.root.winfo_width()-40), right-left-32)
            height = min(520, bottom-top-decoration-32)
            dialog.minsize(min(520, width), min(440, height))
            # geometry() positions the decorated window; use the owner's frame
            # origin rather than its client origin to avoid a title-bar offset.
            x = self.root.winfo_x() + (self.root.winfo_width()-width)//2
            y = self.root.winfo_y() + (self.root.winfo_height()-height)//2
            x = max(left+16, min(x, right-width-16))
            y = max(top+16, min(y, bottom-height-decoration-16))
            dialog.geometry(f"{width}x{height}{x:+d}{y:+d}")
            dialog.deiconify()
            dialog.lift()
            focus_target.focus_set()
        dialog.after_idle(show_centered)
        return dialog, controls, text

    def _rotation_export_seed(self):
        if not self._rotation_save():
            return None
        preset = json.loads(json.dumps(self._rotation_current_preset()))
        seed = export_seed(preset)
        shared = decode_seed(seed)
        dialog, body, text = self._rotation_seed_window(
            "生成战斗轴种子",
            "种子名默认取当前预设名，最多10字。种子库用该名称展示，下载后也用该名称保存。种子保留角色顺序、驻场时间及模块参数。",
        )
        text.insert("1.0", seed)
        text.configure(state="disabled")
        name = StringVar(value=shared['seed_name'])
        row = Frame(body, bg=COLORS['panel'])
        row.pack(fill=X, pady=(10, 0))
        Label(row, text='种子名（最多10字）', bg=COLORS['panel']).pack(side=LEFT)
        name_entry = self._rounded_entry(row, textvariable=name, width=14)
        name_entry.pack(side=LEFT, fill=X, expand=True, padx=8)
        name_entry.configure(validate='key', validatecommand=(dialog.register(lambda value: len(value) <= 10), '%P'))
        author = StringVar()
        author_row = Frame(body, bg=COLORS['panel'])
        author_row.pack(fill=X, pady=(6, 0))
        Label(author_row, text='作者名称（选填）', bg=COLORS['panel']).pack(side=LEFT)
        author_entry = self._rounded_entry(author_row, textvariable=author, width=14)
        author_entry.pack(side=LEFT, fill=X, expand=True, padx=8)
        author_entry.configure(validate='key', validatecommand=(
            dialog.register(lambda value: len(value) <= MAX_AUTHOR_LENGTH), '%P'))
        desc_header = Frame(body, bg=COLORS['panel'])
        desc_header.pack(fill=X, pady=(6, 0))
        Label(desc_header, text=f'简介（选填，最多{MAX_DESCRIPTION_LENGTH}字）', bg=COLORS['panel']).pack(side=LEFT)
        desc_count = StringVar(value=f'0/{MAX_DESCRIPTION_LENGTH}')
        Label(desc_header, textvariable=desc_count, bg=COLORS['panel'], fg=COLORS['muted']).pack(side=RIGHT)
        desc_text = Text(
            body, height=3, wrap='word', font=(FONT_FAMILY, 9),
            bg=COLORS['panel_alt'], fg=COLORS['text'], insertbackground=COLORS['text'],
            relief='flat', bd=0, highlightthickness=1,
            highlightbackground=COLORS['line'], highlightcolor=COLORS['primary'], padx=8, pady=5,
        )
        desc_text.pack(fill=X, pady=(4, 0))
        def _update_desc_count(_event=None):
            raw = desc_text.get('1.0', 'end-1c')
            length = len(raw.replace('\r\n', '\n').replace('\r', '\n').strip())
            desc_count.set(f'{length}/{MAX_DESCRIPTION_LENGTH}')
        desc_text.bind('<KeyRelease>', _update_desc_count)
        preview = Frame(body, bg=COLORS["panel"])
        preview.pack(fill=X)
        def refresh_preview(*_args):
            for child in preview.winfo_children():
                child.destroy()
            if rotation_characters(name.get()):
                self._rotation_portrait_row(preview, name.get(), COLORS["panel"], size=30).pack(
                    anchor="w", pady=(6, 0))
        name.trace_add("write", refresh_preview)
        refresh_preview()
        state = {'seed': seed, 'name': shared['seed_name']}
        status = StringVar(value=f"种子标识：{shared['share_id']}")
        status_label = Label(body, textvariable=status, bg=COLORS["panel"], fg=COLORS["muted"],
                             wraplength=650, justify=LEFT, anchor="w")
        status_label.pack(fill=X, pady=10)
        status_label.bind("<Configure>", lambda e: status_label.configure(wraplength=max(160, e.width-4)))
        footer = Frame(body, bg=COLORS["panel"])
        footer.pack(fill=X)
        def generate():
            try:
                generated = export_seed(preset, seed_name=name.get())
            except ValueError as exc:
                status.set(str(exc))
                return None
            state.update(seed=generated, name=name.get().strip())
            text.configure(state='normal')
            text.delete('1.0', END)
            text.insert('1.0', generated)
            text.configure(state='disabled')
            status.set(f'已生成【{state["name"]}】，共{len(generated)}个字符。')
            return generated
        def current():
            return generate() if name.get().strip() != state['name'] else state['seed']
        def copy():
            seed = current()
            if seed is None:
                return
            try:
                self.root.clipboard_clear()
                self.root.clipboard_append(seed)
            except TclError:
                status.set("复制失败，请在种子框中选中文字后手动复制。")
                return
            status.set("已复制完整种子，可以发送给对方。")
        def upload():
            seed = current()
            if seed is None:
                return
            try:
                signature = normalize_author(author.get())
                desc = normalize_description(desc_text.get('1.0', 'end-1c'))
            except ValueError as exc:
                status.set(str(exc))
                return
            public_author = f'\n公开署名为「{signature}」。' if signature else ''
            public_desc = f'\n包含作者简介（{len(desc)} 字）。' if desc else ''
            if not messagebox.askyesno(
                '上传种子', f'上传【{state["name"]}】后，其他人可以按名称搜索和下载。{public_author}{public_desc}\n是否上传？',
                parent=dialog, default='no',
            ):
                return

            def uploaded(result):
                if result.get('duplicate'):
                    existing = result['item'].get('author')
                    hint = f'，已有作者为「{existing}」' if existing else '，原条目未署名'
                    status.set(f'同名同轴已存在{hint}。')
                else:
                    status.set('上传成功，其他人可以搜索此名称。')

            if desc:
                work = lambda: upload_seed(seed, author=signature, description=desc)
            else:
                work = lambda: upload_seed(seed, author=signature)
            self._seed_library_job(dialog, status, work, uploaded)
        self._ui_button(footer, text="关闭", command=dialog.destroy).pack(side=RIGHT)
        self._ui_button(footer, text="复制种子", command=copy, style="Primary.TButton").pack(side=RIGHT, padx=8)
        self._ui_button(footer, text='生成种子', command=generate).pack(side=RIGHT, padx=8)
        self._ui_button(footer, text='上传种子', command=upload).pack(side=RIGHT, padx=8)
        self._wrap_button_row(footer)
        return dialog

    def _seed_library_job(self, dialog, status, work, complete):
        if getattr(dialog, '_seed_job_running', False):
            return
        dialog._seed_job_running = True
        status.set('正在连接在线种子库…')
        def finish(result=None, error=''):
            if not dialog.winfo_exists():
                return
            dialog._seed_job_running = False
            if error:
                status.set(error)
            else:
                complete(result)
        def run():
            try:
                results.put((work(), ''))
            except Exception as exc:
                results.put((None, str(exc)))
        results = queue.Queue()
        def poll():
            if not dialog.winfo_exists():
                return
            try:
                result, error = results.get_nowait()
            except queue.Empty:
                self.root.after(50, poll)
                return
            finish(result, error)
        threading.Thread(target=run, daemon=True, name='wwbs-seed-library').start()
        self.root.after(50, poll)

    def _rotation_online_seed_library(self):
        dialog, body, cards = self._rotation_seed_window(
            '在线种子库', '最新公开种子按上传时间排列，支持按名称、作者或点击角色头像筛选。点击下载导入预设，也可点赞支持作者。', cards=True)
        name = StringVar(value='')
        author_query = StringVar(value='')
        status = StringVar(value='正在加载最新上传的种子…')
        Label(cards, textvariable=status, bg=COLORS['panel_alt'], fg=COLORS['muted'],
              wraplength=380, pady=30).pack(fill=X)

        likes_path = USER_SETTINGS_DIR / 'seed-likes.json'
        client_id, liked_ids = load_seed_likes(likes_path)
        all_items: list[dict] = []
        last_truncated = False
        selected_chars: list[str] = []

        row = Frame(body, bg=COLORS['panel'])
        row.pack(fill=X, pady=(10, 0))
        Label(row, text='种子名称', bg=COLORS['panel']).pack(side=LEFT)
        entry = self._rounded_entry(row, textvariable=name, width=14)
        entry.pack(side=LEFT, fill=X, expand=True, padx=(6, 10))
        entry.configure(validate='key', validatecommand=(dialog.register(lambda value: len(value) <= 10), '%P'))
        Label(row, text='作者', bg=COLORS['panel']).pack(side=LEFT)
        author_entry = self._rounded_entry(row, textvariable=author_query, width=12)
        author_entry.pack(side=LEFT, fill=X, expand=True, padx=(6, 8))
        author_entry.configure(
            validate='key',
            validatecommand=(dialog.register(lambda value: len(value) <= MAX_AUTHOR_LENGTH), '%P'),
        )

        char_bar = Frame(body, bg=COLORS['panel'])
        char_bar.pack(fill=X, pady=(8, 0))
        Label(char_bar, text='角色筛选', bg=COLORS['panel'], fg=COLORS['muted']).pack(side=LEFT, padx=(0, 6))
        char_chips = Frame(char_bar, bg=COLORS['panel'])
        char_chips.pack(side=LEFT, fill=X, expand=True)

        def _toggle_char(char_name: str):
            if char_name in selected_chars:
                selected_chars.remove(char_name)
            else:
                if len(selected_chars) >= 3:
                    selected_chars.pop(0)
                selected_chars.append(char_name)
            render_cards()

        def _clear_chars():
            if selected_chars:
                selected_chars.clear()
                render_cards()

        def render_char_bar():
            for child in char_chips.winfo_children():
                child.destroy()
            seen_chars: list[str] = []
            for item in all_items:
                for ch in rotation_characters(item['name']):
                    if ch not in seen_chars:
                        seen_chars.append(ch)
            for ch in selected_chars:
                if ch not in seen_chars:
                    seen_chars.insert(0, ch)
            if not seen_chars:
                Label(char_chips, text='加载后可点击角色头像筛选', bg=COLORS['panel'],
                      fg=COLORS['muted'], font=(FONT_FAMILY, 9)).pack(side=LEFT)
                return
            if selected_chars:
                self._ui_button(char_chips, text='全部', width=5, command=_clear_chars).pack(side=LEFT, padx=(0, 6))
            for ch in seen_chars[:16]:
                photo = self._rotation_portrait_photo(ch, 26)
                active = ch in selected_chars
                if photo is not None:
                    chip = Label(
                        char_chips,
                        image=photo,
                        bg=COLORS['primary'] if active else COLORS['panel'],
                        bd=2 if active else 1,
                        relief='solid' if active else 'flat',
                        cursor='hand2',
                    )
                    chip.bind('<Button-1>', lambda _e, cname=ch: _toggle_char(cname))
                    chip.pack(side=LEFT, padx=(0, 4))

        def _card_details_text(item: dict) -> str:
            try:
                uploaded = datetime.fromisoformat(item.get('created', '').replace('Z', '+00:00'))
                uploaded = uploaded.astimezone().strftime('%Y-%m-%d %H:%M')
            except (ValueError, TypeError, AttributeError):
                uploaded = '时间未知'
            author = item.get('author')
            signature = f'作者：{author}  ·  ' if isinstance(author, str) and author else ''
            downloads = max(0, int(item.get('downloads') or 0))
            return f'{signature}{item.get("modules", "?")} 个模块  ·  下载 {downloads}  ·  上传于 {uploaded}'

        def _like_button_text(item: dict) -> str:
            likes = max(0, int(item.get('likes') or 0))
            heart = '♥' if item['id'] in liked_ids else '♡'
            return f'{heart} {likes}'

        def show_description(item: dict):
            prev = getattr(dialog, '_desc_popup', None)
            if prev is not None:
                try:
                    if prev.winfo_exists():
                        prev.destroy()
                except TclError:
                    pass
            popup = Toplevel(dialog)
            dialog._desc_popup = popup
            popup.title(f"{item['name']} · 简介")
            popup.transient(dialog)
            popup.resizable(False, False)
            if APP_ICON.exists():
                try:
                    popup.iconbitmap(str(APP_ICON))
                except Exception:
                    pass
            box = Frame(popup, padx=22, pady=18, bg=COLORS['panel'])
            box.pack(fill=BOTH, expand=True)
            Label(box, text=item['name'], font=(FONT_FAMILY, 13, 'bold'),
                  bg=COLORS['panel'], fg=COLORS['text'], anchor='w').pack(fill=X)
            author_name = item.get('author')
            if isinstance(author_name, str) and author_name:
                Label(box, text=f'作者：{author_name}', font=(FONT_FAMILY, 9),
                      bg=COLORS['panel'], fg=COLORS['muted'], anchor='w').pack(fill=X, pady=(4, 0))
            desc_value = item.get('description')
            has_desc = isinstance(desc_value, str) and bool(desc_value.strip())
            body_text = desc_value.strip() if has_desc else '作者暂未填写简介。'
            viewer = Text(
                box, width=42, height=7, wrap='word', font=(FONT_FAMILY, 10),
                bg=COLORS['panel_alt'], fg=COLORS['text'] if has_desc else COLORS['muted'],
                relief='flat', bd=0, highlightthickness=1, highlightbackground=COLORS['line'],
                padx=10, pady=8,
            )
            viewer.insert('1.0', body_text)
            viewer.configure(state='disabled')
            viewer.pack(fill=BOTH, expand=True, pady=(12, 12))
            self._ui_button(box, text='关闭', width=10, command=popup.destroy).pack(anchor='e')
            popup.bind('<Escape>', lambda _event: popup.destroy())
            popup.update_idletasks()
            x = max(0, (popup.winfo_screenwidth() - popup.winfo_width()) // 2)
            y = max(0, (popup.winfo_screenheight() - popup.winfo_height()) // 2)
            popup.geometry(f'{x:+d}{y:+d}')

        def render_cards():
            render_char_bar()
            if selected_chars:
                filtered = [
                    it for it in all_items
                    if all(ch in rotation_characters(it['name']) for ch in selected_chars)
                ]
            else:
                filtered = list(all_items)
            for child in cards.winfo_children():
                child.destroy()
            for item in filtered:
                shell, content = self._rounded_panel(cards, padding=14, color=COLORS['panel'],
                                                      outer_color=COLORS['panel_alt'])
                shell.pack(fill=X, pady=(0, 10))
                content.columnconfigure(0, weight=1)
                info = Frame(content, bg=COLORS['panel'])
                info.grid(row=0, column=0, rowspan=2, sticky='nsew')
                title = Label(info, text=item['name'], font=(FONT_FAMILY, 12, 'bold'),
                              anchor='w', justify=LEFT, bg=COLORS['panel'], fg=COLORS['text'])
                title.pack(fill=X)
                title.bind('<Configure>', lambda event, label=title: label.configure(wraplength=max(80, event.width-4)))
                details = Label(info, text=_card_details_text(item),
                                bg=COLORS['panel'], fg=COLORS['muted'], anchor='w', justify=LEFT)
                details.pack(fill=X, pady=(6, 0))
                details.bind('<Configure>', lambda event, label=details: label.configure(wraplength=max(80, event.width-4)))
                item['_details_label'] = details
                chars = rotation_characters(item['name'])
                if chars:
                    portrait_row = self._rotation_portrait_row(content, item['name'], COLORS['panel'], size=34)
                    portrait_row.grid(row=0, column=1, rowspan=2, sticky='e', padx=(10, 0))
                    for ch_name, icon_widget in zip(chars, portrait_row.winfo_children()):
                        icon_widget.configure(cursor='hand2')
                        icon_widget.bind('<Button-1>', lambda _e, cname=ch_name: _toggle_char(cname))
                like_btn = self._ui_button(content, text=_like_button_text(item), width=7,
                                           command=lambda record=item: toggle_like(record))
                like_btn.grid(row=0, column=2, rowspan=2, sticky='e', padx=(8, 0))
                item['_like_btn'] = like_btn
                self._ui_button(content, text='下载并导入', width=13, style='Primary.TButton',
                                command=lambda record=item: download(record)).grid(row=0, column=3, sticky='e', padx=(8, 0))
                self._ui_button(content, text='简介', width=13,
                                command=lambda record=item: show_description(record)).grid(row=1, column=3, sticky='e', padx=(8, 0), pady=(6, 0))
                self._bind_mousewheel_tree(shell, cards._seed_canvas)
            cards._seed_canvas.yview_moveto(0)
            if filtered:
                filter_note = f'（已筛选：{" + ".join(selected_chars)}）' if selected_chars else ''
                status.set(f'最新上传 · {len(filtered)}个种子{filter_note}' + ('；可按名称或作者搜索更多。' if last_truncated else ''))
            else:
                if selected_chars:
                    status.set(f'当前列表中没有包含「{" + ".join(selected_chars)}」的种子。')
                elif name.get().strip() or author_query.get().strip():
                    status.set('没有找到符合条件的种子。')
                else:
                    status.set('暂时还没有公开种子，可稍后点击搜索刷新。')
                Label(cards, textvariable=status, bg=COLORS['panel_alt'], fg=COLORS['muted'],
                      wraplength=380, pady=30).pack(fill=X)

        def display(result):
            nonlocal all_items, last_truncated
            items, truncated = result
            all_items = [dict(it) for it in items]
            last_truncated = bool(truncated)
            render_cards()

        def search():
            query = name.get()
            author_text = author_query.get().strip()
            if author_text:
                work = lambda: search_seeds(query, author=author_text)
            else:
                work = lambda: search_seeds(query)
            self._seed_library_job(dialog, status, work, display)

        self._ui_button(row, text='搜索', command=search).pack(side=RIGHT)
        self._reserve_row_controls(row, entry)
        entry.bind('<Return>', lambda _event: search())
        author_entry.bind('<Return>', lambda _event: search())
        hint = Label(body, textvariable=status, bg=COLORS['panel'], fg=COLORS['muted'], justify=LEFT)
        hint.pack(fill=X, pady=10)
        hint.bind('<Configure>', lambda event: hint.configure(wraplength=max(160, event.width-4)))

        def toggle_like(item):
            if getattr(dialog, '_seed_job_running', False):
                return
            identity = item['id']
            currently_liked = identity in liked_ids

            def on_liked(res):
                item['likes'] = res['likes']
                item['downloads'] = res.get('downloads', item.get('downloads', 0))
                if res.get('liked'):
                    liked_ids.add(identity)
                else:
                    liked_ids.discard(identity)
                save_seed_likes(likes_path, client_id, liked_ids)
                btn = item.get('_like_btn')
                if btn is not None and btn.winfo_exists():
                    btn.configure(text=_like_button_text(item))
                lbl = item.get('_details_label')
                if lbl is not None and lbl.winfo_exists():
                    lbl.configure(text=_card_details_text(item))
                status.set('已点赞支持作者！' if res.get('liked') else '已取消点赞。')

            self._seed_library_job(
                dialog, status,
                lambda: like_seed(identity, client_id=client_id, unlike=currently_liked),
                on_liked,
            )

        def import_downloaded(seed, item=None):
            if not self._rotation_save():
                status.set('当前预设未保存，下载未导入。')
                return
            try:
                updated, identity = import_seed(self.rotation_store, seed, from_library=True)
                save_store(COMBAT_PRESETS_CONFIG, updated)
            except (ValueError, OSError) as exc:
                status.set(f'导入失败：{exc}')
                return
            self.rotation_store = updated
            self._rotation_editing_id = identity
            preset = self._rotation_current_preset()
            self.rotation_choice.set(preset['name'])
            self._rotation_refresh_picker()
            self._rotation_rebuild_cards()
            if item is not None:
                item['downloads'] = max(0, int(item.get('downloads') or 0)) + 1
                lbl = item.get('_details_label')
                if lbl is not None and lbl.winfo_exists():
                    lbl.configure(text=_card_details_text(item))
            status.set(f'已下载并新增：{preset["name"]}')

        def download(item):
            if getattr(dialog, '_seed_job_running', False):
                return
            identity = item['id']
            self._seed_library_job(
                dialog, status,
                lambda: download_seed(identity),
                lambda seed, rec=item: import_downloaded(seed, rec),
            )

        footer = Frame(body, bg=COLORS['panel'])
        footer.pack(fill=X)
        self._ui_button(footer, text='关闭', command=dialog.destroy).pack(side=RIGHT)
        self.root.after_idle(lambda: search() if dialog.winfo_exists() else None)
        return dialog

    def _rotation_import_seed(self):
        dialog, body, text = self._rotation_seed_window(
            "导入战斗轴种子",
            "粘贴种子即可直接导入，也可先预览。保留原轴名字并添加“（导入）”，重复导入加编号；键位沿用你的任务设置。",
        )
        status = StringVar(value="等待粘贴种子。")
        summary = Label(body, textvariable=status, bg=COLORS["panel"], fg=COLORS["muted"],
                        wraplength=650, justify=LEFT, anchor="w")
        summary.pack(fill=X, pady=10)
        summary.bind("<Configure>", lambda e: summary.configure(wraplength=max(160, e.width-4)))
        mode_row = Frame(body, bg=COLORS["panel"])
        mode_row.pack(fill=X, pady=(0, 10))
        Label(mode_row, text="导入后用于", bg=COLORS["panel"], fg=COLORS["text"]).pack(side=LEFT, padx=(0, 8))
        choices = {"仅新增预设": (), "4C 刷取": ("combat_4c",), "一键日常": ("daily",),
                   "4C 与日常": ("combat_4c", "daily"), "自动战斗": ("tower",),
                   "所有战斗模式": tuple(COMBAT_MODES)}
        mode = StringVar(value="仅新增预设")
        self._rounded_picker(mode_row, mode, list(choices), lambda: None).pack(fill=X, expand=True)
        footer = Frame(body, bg=COLORS["panel"])
        footer.pack(fill=X)

        def preview():
            try:
                seed = text.get("1.0", "end-1c")
                preset = decode_seed(seed)
            except ValueError as exc:
                status.set(str(exc))
                return
            order = " → ".join(SLOT_NAMES[n] for n in preset["slot_order"])
            columns = "；".join(f"{SLOT_NAMES[n]} {preset['slot_times'][str(n)]:g}秒 / "
                                f"{sum(m['slot'] == n for m in preset['modules'])}个模块" for n in preset["slot_order"])
            status.set(f"{preset['name']}\n角色顺序：{order}\n{columns}")
            accept.configure(state="normal")

        def apply():
            seed = text.get("1.0", "end-1c")
            try:
                decode_seed(seed)
            except ValueError as exc:
                status.set(f"导入失败：{exc}")
                return
            if not self._rotation_save():
                return
            try:
                checked, preset_id = import_seed(self.rotation_store, seed, modes=choices[mode.get()])
                save_store(COMBAT_PRESETS_CONFIG, checked)
            except (ValueError, OSError) as exc:
                status.set(f"导入失败：{exc}")
                return
            self._close_rounded_picker()
            self.rotation_store = checked
            self._rotation_editing_id = preset_id
            preset = self._rotation_current_preset()
            self.rotation_choice.set(preset["name"])
            self._rotation_refresh_picker()
            self._rotation_rebuild_cards()
            self.rotation_status.set(f"已导入：{preset['name']}。" +
                                     ("请在模式选择中指定使用此预设。" if not choices[mode.get()] else f"已用于{mode.get()}。"))
            dialog.destroy()

        accept = self._ui_button(footer, text="导入预设", command=apply, style="Primary.TButton")
        accept.configure(state="disabled")
        accept.pack(side=RIGHT)
        self._ui_button(footer, text="预览种子", command=preview).pack(side=RIGHT, padx=8)
        self._ui_button(footer, text="取消", command=dialog.destroy).pack(side=LEFT)
        def changed(_event):
            if not text.edit_modified():
                return
            text.edit_modified(False)
            accept.configure(state="normal" if text.get("1.0", "end-1c").strip() else "disabled")
            status.set("种子内容已更新，可直接导入，也可点击预览查看内容。")
        text.edit_modified(False)
        text.bind("<<Modified>>", changed)
        text.focus_set()
        return dialog

    def _rotation_new(self) -> None:
        if not self._rotation_save():
            return
        if len(self.rotation_store["presets"]) >= 30:
            messagebox.showinfo("预设数量已满", "最多可以保存 30 个战斗预设。", parent=self.root)
            return
        name = self._ask_text("新建战斗排轴", "输入新预设名称：", parent=self.root)
        if not name:
            return
        name = name.strip()
        if not name or len(name) > 40 or name in self._rotation_preset_names():
            messagebox.showerror("名称不可用", "请输入不超过40字的独立名称。", parent=self.root)
            return
        previous_store = json.loads(json.dumps(self.rotation_store, ensure_ascii=False))
        modules = json.loads(json.dumps(self._rotation_current_preset()["modules"]))
        for item in modules:
            item["id"] = secrets.token_hex(6)
        preset = {"id": secrets.token_hex(6), "name": name, "modules": modules,
                  "slot_order": list(self._rotation_current_preset()["slot_order"]),
                  "slot_times": dict(self._rotation_current_preset()["slot_times"])}
        self.rotation_store["presets"].append(preset)
        self.rotation_store["active"] = preset["id"]
        self._rotation_editing_id = preset["id"]
        if not self._rotation_save_new_structure():
            self.rotation_store = previous_store
            self._rotation_editing_id = previous_store["active"]
            return
        self.rotation_choice.set(name)
        self._rotation_refresh_picker()
        self._rotation_rebuild_cards()
        self._rotation_rebuild_cards()

    def _rotation_save_new_structure(self) -> bool:
        try:
            self.rotation_store = validate_store(self.rotation_store)
            save_store(COMBAT_PRESETS_CONFIG, self.rotation_store)
        except (ValueError, OSError) as exc:
            messagebox.showerror("保存失败", str(exc), parent=self.root)
            return False
        return True

    def _rotation_rename(self) -> None:
        if not self._rotation_save():
            return
        preset = self._rotation_current_preset()
        name = self._ask_text("重命名战斗排轴", "输入预设名称：",
                                      initialvalue=preset["name"], parent=self.root)
        if not name:
            return
        name = name.strip()
        if not name or len(name) > 40 or name in (p["name"] for p in self.rotation_store["presets"] if p is not preset):
            messagebox.showerror("名称不可用", "请输入不超过40字的独立名称。", parent=self.root)
            return
        preset["name"] = name
        self._rotation_save_new_structure()
        self.rotation_choice.set(name)
        self._rotation_refresh_picker()

    def _rotation_delete(self) -> None:
        if len(self.rotation_store["presets"]) <= 1:
            messagebox.showinfo("保留预设", "至少需要保留一个战斗预设。", parent=self.root)
            return
        removed_id = self._rotation_editing_id
        self.rotation_store["presets"] = [p for p in self.rotation_store["presets"]
                                          if p["id"] != removed_id]
        preset = self.rotation_store["presets"][0]
        self._rotation_editing_id = preset["id"]
        self.rotation_store["active"] = preset["id"]
        for mode, assigned in self.rotation_store["modes"].items():
            if assigned == removed_id:
                self.rotation_store["modes"][mode] = preset["id"]
        if self._rotation_save_new_structure():
            self.rotation_choice.set(preset["name"])
            self._rotation_refresh_picker()
            self._rotation_rebuild_cards()

    def _rotation_refresh_picker(self) -> None:
        # Rebuild the themed picker when the available preset names change.
        self.rotation_picker.destroy()
        self.rotation_picker = self._rounded_picker(self.rotation_picker_parent,
                                                   self.rotation_choice,
                                                   self._rotation_preset_names(),
                                                   self._rotation_switch)
        self.rotation_picker.pack(side=LEFT, fill=X, expand=True, padx=(0, 8))
        self._rotation_refresh_modes()

    def _rotation_refresh_modes(self) -> None:
        if not hasattr(self, "rotation_modes_parent"):
            return
        self._rotation_refresh_binding_status()
        for child in self.rotation_modes_parent.winfo_children():
            child.destroy()
        self.rotation_mode_choices = {}
        for column, (mode, title) in enumerate(COMBAT_MODES.items()):
            box = Frame(self.rotation_modes_parent, bg=COLORS["panel_alt"])
            box.grid(row=0, column=column, sticky="ew", padx=(0, 8) if column == 0 else (8, 0))
            self.rotation_modes_parent.columnconfigure(column, weight=1, uniform="rotation_modes")
            heading = Label(box, text=title + "使用的预设", bg=COLORS["panel_alt"],
                            fg=COLORS["text"], wraplength=240, justify=LEFT, anchor="w")
            heading.pack(fill=X, pady=(0, 4))
            heading.bind("<Configure>", lambda e, w=heading: w.configure(wraplength=max(80, e.width-4)))
            selected = next(p["name"] for p in self.rotation_store["presets"]
                            if p["id"] == self.rotation_store["modes"][mode])
            variable = StringVar(value=selected)
            self.rotation_mode_choices[mode] = variable
            self._rounded_picker(box, variable, self._rotation_preset_names(),
                                 lambda selected_mode=mode: self._rotation_assign_mode(selected_mode)).pack(fill=X)
            if rotation_characters(selected):
                self._rotation_portrait_row(box, selected, COLORS["panel_alt"]).pack(anchor="w", pady=(6, 0))

    def _rotation_assign_mode(self, mode: str) -> None:
        if not self._rotation_save():
            self._rotation_refresh_modes()
            return
        preset = next(p for p in self.rotation_store["presets"]
                      if p["name"] == self.rotation_mode_choices[mode].get())
        previous = self.rotation_store["modes"][mode]
        self.rotation_store["modes"][mode] = preset["id"]
        if not self._rotation_save_new_structure():
            self.rotation_store["modes"][mode] = previous
            self._rotation_refresh_modes()
            return
        self.rotation_status.set(f"{COMBAT_MODES[mode]}已选用：{preset['name']}。")
        self._rotation_refresh_modes()

    def _rotation_add(self, slot: int = 1) -> None:
        if not self._rotation_save():
            return
        kind = next((key for key, spec in ADDABLE_ROTATION_ACTIONS.items()
                     if spec[0] == self._rotation_add_choices[slot].get()), None)
        if kind is None:
            return
        modules = self._rotation_current_preset()["modules"]
        if len(modules) >= 100:
            messagebox.showinfo("模块数量已满", "每个预设最多添加 100 个模块。", parent=self.root)
            return
        if kind == "idle_attack" and any(m["kind"] == kind and m["slot"] == slot for m in modules):
            messagebox.showinfo("空闲普攻已存在", "每列只需一个空闲普攻模块。", parent=self.root)
            return
        modules.append(new_module(kind, slot))
        self._rotation_save_new_structure()
        self._rotation_rebuild_cards()

    def _rotation_remove(self, module_id: str) -> None:
        if not self._rotation_save():
            return
        preset = self._rotation_current_preset()
        if len(preset["modules"]) <= 1:
            messagebox.showinfo("保留模块", "一个预设至少需要一个模块。", parent=self.root)
            return
        preset["modules"] = [m for m in preset["modules"] if m["id"] != module_id]
        self._rotation_save_new_structure()
        self._rotation_rebuild_cards()

    def _rotation_edit(self, module_id: str) -> None:
        if not self._rotation_save():
            return
        preset = self._rotation_current_preset()
        preset_id = preset["id"]
        item = next(m for m in preset["modules"] if m["id"] == module_id)
        dialog = Toplevel(self.root)
        dialog.title("修改模块 · " + ACTION_SPECS[item["kind"]][0])
        dialog.transient(self.root)
        dialog.configure(bg=COLORS["panel"])
        body = Frame(dialog, bg=COLORS["panel"], padx=20, pady=16)
        body.pack(fill=BOTH, expand=True)
        value = StringVar(value=str(item["value"]))
        interval = StringVar(value=str(item["interval"]))
        slot = StringVar(value=SLOT_NAMES[item["slot"]])
        kind = item["kind"]
        caption = {"idle_attack": "每多少下普攻穿插一次重击", "attack_count": "普攻次数",
                   "jump_attack": "跳跃后普攻次数", "attack_seconds": "普攻秒数",
                   "heavy_count": "重击次数", "heavy_seconds": "左键长按秒数", "wait": "等待秒数", "approach": "向前移动秒数",
                   "skill_hold": "技能键长按秒数",
                   "skill_count": "技能施放次数", "ultimate_count": "大招施放次数",
                   "echo_count": "声骸施放次数"}.get(kind, "执行次数")
        Label(body, text=ACTION_SPECS[kind][1], fg=COLORS["muted"], bg=COLORS["panel"],
              wraplength=380, justify=LEFT).pack(anchor="w", pady=(0, 12))
        Label(body, text="角色位", bg=COLORS["panel"], fg=COLORS["text"]).pack(anchor="w")
        self._rounded_picker(body, slot, list(SLOT_NAMES.values()), lambda: None).pack(fill=X, pady=(4, 10))
        for title, variable in ([] if kind in {"skill", "ultimate", "echo", "execute", "dodge", *SWITCH_ACTIONS} else [(caption, value)]) + ([("循环间隔（秒）", interval)]
                                                    if kind in {"skill", "ultimate", "echo", "approach"} else []):
            Label(body, text=title, bg=COLORS["panel"], fg=COLORS["text"],
                  wraplength=380, justify=LEFT).pack(anchor="w")
            self._rounded_entry(body, textvariable=variable, font=(FONT_FAMILY, 11), bg=COLORS["panel_alt"],
                  fg=COLORS["text"], insertbackground=COLORS["text"], relief="flat",
                  highlightthickness=1, highlightbackground=COLORS["line_soft"]).pack(fill=X, ipady=7, pady=(4, 12))

        def apply():
            try:
                self._rotation_save_module_edit(
                    preset_id, module_id,
                    value=1 if kind in {"skill", "ultimate", "echo"} else float(value.get()),
                    interval=float(interval.get()),
                    slot=next(n for n, name in SLOT_NAMES.items() if name == slot.get()),
                )
            except (ValueError, OSError) as exc:
                messagebox.showerror("参数不可用", str(exc), parent=dialog)
                return
            dialog.destroy()
            self._rotation_rebuild_cards()
            self.rotation_status.set(self._rotation_edit_status(f"已保存「{preset['name']}」的模块。"))

        footer = Frame(body, bg=COLORS["panel"])
        footer.pack(fill=X)
        self._rounded_button(footer, "移除", lambda: (dialog.destroy(), self._rotation_remove(module_id)), width=80).pack(side=LEFT)
        self._rounded_button(footer, "保存", apply, width=80, primary=True).pack(side=RIGHT)
        self._rounded_button(footer, "取消", dialog.destroy, width=80).pack(side=RIGHT, padx=8)
        dialog.update_idletasks()
        width, height = max(440, dialog.winfo_reqwidth()), max(300, dialog.winfo_reqheight())
        dialog.minsize(width, height)
        dialog.geometry(f"{width}x{height}{self.root.winfo_rootx()+60:+d}{self.root.winfo_rooty()+60:+d}")
        dialog.bind("<Escape>", lambda _event: dialog.destroy())
        dialog.update_idletasks()
        dialog.grab_set()

    def _rotation_save_module_edit(self, preset_id: str, module_id: str, **changes) -> None:
        if getattr(self, '_settings_import_committed', False):
            raise ValueError("设置已导入，请重启后继续编辑。")
        proposal = copy.deepcopy(self.rotation_store)
        preset = next((p for p in proposal["presets"] if p["id"] == preset_id), None)
        if preset is None:
            raise ValueError("预设已被删除，请关闭后重新选择。")
        item = next((m for m in preset["modules"] if m["id"] == module_id), None)
        if item is None:
            raise ValueError("该模块已经被移除，请关闭后重新选择。")
        item.update(changes)
        if preset_id == self._rotation_editing_id:
            preset["slot_times"] = {str(slot): float(variable.get())
                                    for slot, variable in self._rotation_time_fields.items()}
        checked = validate_store(proposal)
        save_store(COMBAT_PRESETS_CONFIG, checked)
        self.rotation_store = checked

    def _rotation_rebuild_cards(self) -> None:
        self._rotation_refresh_binding_status()
        for column in self._rotation_columns.values():
            for child in column["list"].winfo_children():
                child.destroy()
        self._rotation_cards = {}
        preset = self._rotation_current_preset()
        self._rotation_repack_columns()
        if getattr(self, "_rotation_time_preset_id", None) != preset["id"]:
            self._rotation_refreshing_times = True
            try:
                for slot, variable in self._rotation_time_fields.items():
                    variable.set(str(preset.get("slot_times", {}).get(str(slot), 5)))
                self._rotation_time_preset_id = preset["id"]
            finally:
                self._rotation_refreshing_times = False
        for item in preset["modules"]:
            self._rotation_make_card(item)
        for column in self._rotation_columns.values():
            header = column.get("header")
            if header is not None:
                header._paint_preview(header, header.winfo_width())
        if getattr(self, "_rotation_overview", False):
            self._rotation_refresh_view_size()

    def _rotation_portrait_photo(self, name, size):
        if not hasattr(self, "_rotation_portrait_images"):
            self._rotation_portrait_images = {}
        key = name, size
        if key not in self._rotation_portrait_images:
            image = portrait(name, size)
            if image is not None:
                self._rotation_portrait_images[key] = ImageTk.PhotoImage(image, master=self.root)
        return self._rotation_portrait_images.get(key)

    def _rotation_portrait_row(self, parent, title, background, *, size=28):
        row = Frame(parent, bg=background)
        for name in rotation_characters(title):
            image = self._rotation_portrait_photo(name, size)
            if image is not None:
                Label(row, image=image, bg=background, bd=0, padx=0, pady=0).pack(side=LEFT, padx=(0, 4))
        return row

    def _set_rotation_overlay_enabled(self, enabled):
        self.rotation_overlay_enabled.set(enabled)
        try:
            self._save_ui_preferences(rotation_overlay_enabled=enabled)
        except OSError as exc:
            self._log(f"保存战斗悬浮窗设置失败：{exc}")
        self._refresh_rotation_overlay()
    def _refresh_rotation_overlay(self) -> None:
        if getattr(self, "_rotation_overlay_unavailable", False):
            return
        overlay = getattr(self, "_rotation_overlay", None)
        progress = getattr(self, "_rotation_progress", None)
        if progress is None or progress[0] is not self.stop_event or progress[0].is_set():
            if overlay is not None:
                overlay.close()
            return
        _event, hwnd, strip = progress
        if overlay is None:
            from rotation_overlay import RotationOverlay

            overlay = self._rotation_overlay = RotationOverlay(lambda: self.root.after_idle(
                lambda: self._set_rotation_overlay_enabled(not self.rotation_overlay_enabled.get())))
        try:
            overlay.update(hwnd, strip, enabled=self.rotation_overlay_enabled.get())
        except (OSError, ValueError) as exc:
            overlay.close()
            self._rotation_overlay_unavailable = True
            self._log(f"战斗模块悬浮窗不可用：{exc}")

    def _rotation_drop(self, module_id, slot, index):
        if not self._rotation_save():
            return
        modules = self._rotation_current_preset()["modules"]
        item = next(m for m in modules if m["id"] == module_id)
        if item["kind"] == "idle_attack" and any(m["id"] != module_id and m["slot"] == slot
                                                  and m["kind"] == "idle_attack" for m in modules):
            self.rotation_status.set("该列已有空闲普攻，拖动未保存。")
            return
        modules.remove(item)
        item["slot"] = slot
        targets = [m for m in modules if m["slot"] == slot]
        if index < len(targets):
            modules.insert(modules.index(targets[index]), item)
        else:
            modules.append(item)
        self._rotation_save_new_structure()
        self._rotation_rebuild_cards()

    def _rotation_make_card(self, item: dict) -> None:
        slot, module_id = item["slot"], item["id"]
        column = self._rotation_columns[slot]
        card = Canvas(column["list"], height=90, bg=COLORS["panel"], bd=0, highlightthickness=0)
        card._keep_canvas_style = True
        card._drag_ghost = None
        card.pack(fill=X, pady=(0, 8))
        self._rotation_cards[module_id] = card
        title_font = cached_font(self.root, FONT_FAMILY, 11, "bold")
        detail_font = cached_font(self.root, FONT_FAMILY, 9, "normal")
        title = ACTION_SPECS[item["kind"]][0]
        kind, value = item["kind"], item["value"]
        detail = {"idle_attack": f"空闲普攻；每 {value:g} 下重击一次", "attack_count": f"普攻 {value:g} 次",
                  "jump_attack": f"跳跃后普攻 {value:g} 次", "heavy_count": f"长按重击 {value:g} 次",
                  "heavy_seconds": f"持续按住左键 {value:g} 秒",
                  "skill_hold": f"持续按住技能键 {value:g} 秒",
                  "attack_seconds": f"普攻 {value:g} 秒", "wait": f"等待 {value:g} 秒",
                  "execute": "按顺序点击 F 一次",
                  "dodge": "按顺序点击右键一次",
                  "switch_1": "立即开始一号位排轴",
                  "switch_2": "立即开始2号位排轴",
                  "switch_3": "立即开始3号位排轴",
                  "skill_count": f"每次驻场施放技能 {value:g} 次，不循环",
                  "ultimate_count": f"每次驻场施放大招 {value:g} 次，不循环",
                  "echo_count": f"每次驻场施放声骸 {value:g} 次，不循环",
                  "approach": f"前进 {value:g} 秒"}.get(kind, f"每 {item['interval']:g} 秒循环触发")

        def paint(target, width, height, hover=False, placeholder=False):
            target.delete("all")
            self._paint_rounded_card(target, 1, 1, width-2, height-2, 14,
                                     COLORS["primary"] if hover else COLORS["line_soft"])
            self._paint_rounded_card(target, 2, 2, width-3, height-3, 13, COLORS["panel_alt"])
            if placeholder:
                target.create_text(width/2, height/2, text="拖动中", fill=COLORS["muted"])
                return
            scale = getattr(self, "_rotation_card_scale", 1.)
            if scale != 1.:
                from rotation_overlay import action_title

                small = scale < .7
                center = height//2 if small else round(25*scale)
                for y in (center-5, center, center+5):
                    target.create_oval(13, y, 16, y+3, fill=COLORS["muted"], outline="")
                target.create_text(27, center, text=action_title(item), anchor="w",
                                   width=max(65, width-92),
                                   font=(FONT_FAMILY, max(8, round(11*scale)), "bold"),
                                   fill=COLORS["text"], tags="title")
                if not small:
                    target.create_text(27, round(45*scale), text=detail, anchor="w",
                                       width=max(65, width-82), font=(FONT_FAMILY, max(8, round(9*scale))),
                                       fill=COLORS["muted"], tags="detail")
                target.create_text(width-14, center, text="›", font=(FONT_FAMILY, 14), fill=COLORS["text"])
                target.create_text(width-37, center, text="×", font=(FONT_FAMILY, 12),
                                   fill=COLORS["muted"], tags="remove")
                return
            for y in (25, 31, 37):
                target.create_oval(17, y, 20, y+3, fill=COLORS["muted"], outline="")
            target.create_text(36, 16, text=title, anchor="nw", width=max(60, width-102),
                               font=title_font, fill=COLORS["text"], tags="title")
            title_bottom = target.bbox("title")[3]
            target.create_text(36, title_bottom+4, text=detail, anchor="nw", width=max(60, width-82),
                               font=detail_font, fill=COLORS["muted"], tags="detail")
            target.create_text(width-17, 31, text="›", font=(FONT_FAMILY, 20), fill=COLORS["text"])
            target.create_text(width-46, 31, text="×", font=(FONT_FAMILY, 15),
                               fill=COLORS["muted"], tags="remove")

        def draw(hover=False):
            width = max(180, card.winfo_width())
            height = int(card.cget("height"))
            scale = getattr(self, "_rotation_card_scale", 1.)
            dragging = getattr(card, "_drag_started", False)
            key = (width, height, hover, scale, dragging,
                   COLORS["primary"], COLORS["panel_alt"], COLORS["line_soft"])
            if getattr(card, "_last_draw_key", None) == key:
                return
            spacing = 8 if scale == 1. else max(3, round(8*scale))
            if getattr(card, "_last_spacing", None) != spacing:
                card._last_spacing = spacing
                card.pack_configure(pady=(0, spacing))
            if scale != 1.:
                needed = max(25, round(84*scale)) if scale >= .7 else max(25, round(58*scale))
                if height != needed:
                    card.configure(height=needed)
                    height = needed
                paint(card, width, needed, hover, dragging)
                card._last_draw_key = (width, height, hover, scale, dragging,
                                       COLORS["primary"], COLORS["panel_alt"], COLORS["line_soft"])
                return
            paint(card, width, height, hover, dragging)
            if not dragging:
                needed = max(84, card.bbox("detail")[3]+16)
                if needed != height:
                    card.configure(height=needed)
                    height = needed
                    paint(card, width, needed, hover)
            card._last_draw_key = (width, height, hover, scale, dragging,
                                   COLORS["primary"], COLORS["panel_alt"], COLORS["line_soft"])

        def over_remove(event):
            if getattr(self, "_rotation_card_scale", 1.) != 1.:
                return card.winfo_width()-49 <= event.x < card.winfo_width()-25 and 0 <= event.y < card.winfo_height()
            return card.winfo_width()-60 <= event.x < card.winfo_width()-30 and 12 <= event.y <= 50

        def press(event):
            card._press_pending = True
            card._remove_armed = over_remove(event)
            card._edit_armed = (not card._remove_armed and 30 <= event.x < card.winfo_width()
                                and 0 <= event.y < card.winfo_height())
            card._drag_handle = event.x < 30
            card._drag_started = False
            card._drag_origin = (event.x_root, event.y_root)
            card._drag_offset = (event.x, event.y)
            card._drop_target = None

        def motion(event):
            if not getattr(card, "_press_pending", False):
                return
            distance = max(abs(event.x_root-card._drag_origin[0]), abs(event.y_root-card._drag_origin[1]))
            if distance >= 5:
                card._edit_armed = False
                card._remove_armed = False
            if not getattr(card, "_drag_handle", False):
                return
            if not card._drag_started and distance < 5:
                return
            if not card._drag_started:
                ghost = Toplevel(self.root)
                ghost.withdraw()
                ghost.overrideredirect(True)
                ghost.attributes("-topmost", True)
                ghost.attributes("-alpha", 0.93)
                try:
                    ghost.attributes("-disabled", True)
                except TclError:
                    pass
                width, height = card.winfo_width(), card.winfo_height()
                preview = Canvas(ghost, width=width, height=height, bg=COLORS["panel"], highlightthickness=0)
                preview.pack()
                paint(preview, width, height, True)
                card._drag_ghost = ghost
                card._drag_started = True
                card._drop_marker = Frame(self.rotation_tab, bg=COLORS["primary"], height=3)
                card._drag_bindings = [(seq, self.root.bind(seq, callback, add="+")) for seq, callback in
                                       (("<B1-Motion>", motion), ("<ButtonRelease-1>", release), ("<Escape>", release))]
                draw()
            ox, oy = card._drag_offset
            card._drag_ghost.geometry(f"{event.x_root-ox:+d}{event.y_root-oy:+d}")
            card._drag_ghost.deiconify()
            target_slot = min(self._rotation_columns, key=lambda n: abs(event.x_root -
                               (self._rotation_columns[n]["canvas"].winfo_rootx()+self._rotation_columns[n]["canvas"].winfo_width()/2)))
            target = self._rotation_columns[target_slot]
            canvas = target["canvas"]
            top = canvas.winfo_rooty()
            if event.y_root < top+25:
                canvas.yview_scroll(-1, "units")
            elif event.y_root > top+canvas.winfo_height()-25:
                canvas.yview_scroll(1, "units")
            candidates = [m for m in self._rotation_current_preset()["modules"]
                          if m["slot"] == target_slot and m["id"] != module_id]
            index = len(candidates)
            marker_y = top
            for i, other in enumerate(candidates):
                other_card = self._rotation_cards[other["id"]]
                marker_y = other_card.winfo_rooty()+other_card.winfo_height()+4
                if event.y_root < other_card.winfo_rooty()+other_card.winfo_height()/2:
                    index, marker_y = i, other_card.winfo_rooty()-4
                    break
            card._drop_target = (target_slot, index)
            marker_y = min(max(marker_y, top), top+canvas.winfo_height()-3)
            card._drop_marker.place(x=canvas.winfo_rootx()-self.rotation_tab.winfo_rootx(),
                                    y=marker_y-self.rotation_tab.winfo_rooty(), width=canvas.winfo_width())
            return "break"

        def release(event):
            dragged = getattr(card, "_drag_started", False)
            # Dropdowns close on mouse-down. Their trailing mouse-up can land
            # on a newly exposed card, which must not be treated as a click.
            edit_click = getattr(card, "_press_pending", False) and getattr(card, "_edit_armed", False)
            remove_click = getattr(card, "_press_pending", False) and getattr(card, "_remove_armed", False)
            card._press_pending = False
            card._edit_armed = False
            card._remove_armed = False
            target = getattr(card, "_drop_target", None)
            if card._drag_ghost:
                card._drag_ghost.destroy()
                card._drag_ghost = None
            if hasattr(card, "_drop_marker"):
                card._drop_marker.destroy()
            for seq, binding in getattr(card, "_drag_bindings", []):
                self.root.unbind(seq, binding)
            card._drag_bindings = []
            card._drag_started = False
            card._drag_handle = False
            draw()
            if dragged and target and getattr(event, "keysym", "") != "Escape":
                self._rotation_drop(module_id, *target)
            elif remove_click and not dragged and over_remove(event) and getattr(event, "keysym", "") != "Escape":
                self._rotation_remove(module_id)
            elif (edit_click and not dragged and getattr(event, "keysym", "") != "Escape"
                  and 30 <= event.x < card.winfo_width() and 0 <= event.y < card.winfo_height()):
                self._rotation_edit(module_id)
            return "break"

        card.bind("<Configure>", lambda _event: draw())
        card.bind("<Enter>", lambda _event: draw(True))
        card.bind("<Leave>", lambda _event: draw())
        card._paint_preview = paint
        card._refresh_rotation_size = draw
        card.bind("<Motion>", lambda event: card.configure(cursor="hand2" if event.x < 30 or over_remove(event) else "arrow"))
        card.bind("<ButtonPress-1>", press)
        card.bind("<B1-Motion>", motion)
        card.bind("<ButtonRelease-1>", release)
        card.bind("<MouseWheel>", lambda event: (column["canvas"].yview_scroll(-3 if event.delta > 0 else 3, "units"), "break")[-1])
        draw()

    def _rotation_repack_columns(self) -> None:
        order = self._rotation_current_preset().get("slot_order", [1, 2, 3])
        for index, slot in enumerate(order):
            self._rotation_columns[slot]["shell"].grid(
                row=0, column=index, sticky="nsew", padx=(0, 8) if index < 2 else 0)

    def _rotation_refresh_view_size(self, _event=None):
        if not getattr(self, "_rotation_overview", False) or not self.root.winfo_exists():
            self._rotation_refresh_pending = False
            return
        if _event is not None:
            if getattr(self, "_rotation_refresh_pending", False):
                return
            self._rotation_refresh_pending = True
            self.root.after_idle(self._rotation_refresh_view_size)
            return
        self._rotation_refresh_pending = False
        scale = self._rotation_view_zoom
        if scale is None:
            columns = self._rotation_columns
            lengths = {slot: 0 for slot in columns}
            for module in self._rotation_current_preset()["modules"]:
                lengths[module["slot"]] += 1
            heights = [column["canvas"].winfo_height()/max(1, lengths[slot])
                       for slot, column in columns.items()]
            available = min(heights)
            if available >= 94:
                scale = 1.
            elif available >= 68:
                scale = min(.99, (available-1)/92)
            else:
                scale = min(.69, max(.40, (available-5)/58))
        self._rotation_set_card_scale(round(scale, 2))
        self._rotation_zoom_label.set(f"{round(scale*100)}%")

    def _rotation_set_card_scale(self, scale):
        if getattr(self, "_rotation_card_scale", 1.) != scale:
            self._rotation_card_scale = scale
            for card in self._rotation_cards.values():
                card._refresh_rotation_size()

    def _rotation_zoom_overview(self, steps=0):
        if steps:
            scale = getattr(self, "_rotation_card_scale", 1.)
            self._rotation_view_zoom = min(1.25, max(.40, round(scale + steps*.1, 2)))
        else:
            self._rotation_view_zoom = None
        self._rotation_refresh_view_size()

    def _rotation_escape_overview(self, _event=None):
        if (getattr(self, "_active_rounded_picker", None) is not None
                or any(getattr(card, "_drag_started", False) for card in self._rotation_cards.values())
                or any(getattr(column["header"], "_drag_ghost", None) for column in self._rotation_columns.values())):
            return None
        self._rotation_toggle_overview()
        return "break"

    def _rotation_toggle_overview(self):
        self._close_rounded_picker()
        if getattr(self, "_rotation_overview", False):
            self._rotation_overview = False
            self.root.unbind("<Escape>", self._rotation_overview_escape)
            self._rotation_overview_controls.pack_forget()
            for widget, options, before in self._rotation_hidden_sections:
                widget.pack(**options, before=before)
            self._rotation_set_card_scale(1.)
            self._rotation_page_title.set("战斗排轴")
            self._rotation_overview_button.configure(text="查看完整流程")
            self.root.state(self._rotation_previous_window_state)
            for slot, offset in self._rotation_previous_scroll.items():
                self._rotation_columns[slot]["canvas"].yview_moveto(offset)
            return

        self._rotation_overview = True
        self._rotation_previous_window_state = self.root.state()
        self._rotation_previous_scroll = {slot: column["canvas"].yview()[0]
                                          for slot, column in self._rotation_columns.items()}
        self._rotation_hidden_sections = []
        sections = [(widget, getattr(self, "_rotation_page_shell", None))
                    for widget in getattr(self, "_rotation_window_chrome", ())]
        for widget, before in (*sections, *self._rotation_normal_sections):
            if widget.winfo_manager() == "pack":
                options = widget.pack_info()
                options.pop("in", None)
                self._rotation_hidden_sections.append((widget, options, before))
                widget.pack_forget()
        self._rotation_page_title.set("战斗排轴 · 完整流程")
        self._rotation_overview_button.configure(text="返回排轴")
        self._rotation_overview_controls.pack(side=RIGHT, padx=(0, 12))
        self._rotation_view_zoom = None
        self._rotation_overview_escape = self.root.bind("<Escape>", self._rotation_escape_overview, add="+")
        self.root.state("zoomed")
        self.rotation_scroll_canvas.yview_moveto(0)
        for column in self._rotation_columns.values():
            column["canvas"].yview_moveto(0)
        if not getattr(self, "_rotation_refresh_pending", False):
            self._rotation_refresh_pending = True
            self.root.after_idle(self._rotation_refresh_view_size)

    def _rotation_drop_column(self, slot: int, index: int) -> None:
        if not self._rotation_save():
            return
        preset = self._rotation_current_preset()
        previous = list(preset["slot_order"])
        order = [number for number in previous if number != slot]
        order.insert(max(0, min(2, index)), slot)
        preset["slot_order"] = order
        if not self._rotation_save_new_structure():
            self._rotation_current_preset()["slot_order"] = previous
            return
        self._rotation_repack_columns()
        self.rotation_status.set(self._rotation_edit_status("角色顺序已保存：" + " → ".join(SLOT_NAMES[n] for n in order) + "。"))

    def _rotation_column_ghost(self, slot: int):
        column = self._rotation_columns[slot]
        shell, header = column["shell"], column["header"]
        ghost = Toplevel(self.root)
        ghost.withdraw()
        ghost.overrideredirect(True)
        ghost.attributes("-topmost", True)
        try:
            ghost.attributes("-disabled", True)
        except TclError:
            pass
        width, height = shell.winfo_width(), shell.winfo_height()
        preview = Canvas(ghost, width=width, height=height, bg=COLORS["panel"], highlightthickness=0)
        preview.pack()
        self._paint_rounded_card(preview, 1, 1, width-2, height-2, 14, COLORS["primary"])
        self._paint_rounded_card(preview, 2, 2, width-3, height-3, 13, COLORS["panel"])
        x, y = shell.winfo_rootx(), shell.winfo_rooty()
        heading = Canvas(preview, bg=COLORS["panel"], highlightthickness=0, bd=0)
        heading.place(x=header.winfo_rootx()-x, y=header.winfo_rooty()-y,
                      width=header.winfo_width(), height=header.winfo_height())
        header._paint_preview(heading, header.winfo_width())
        entry = self._rotation_time_entries[slot]
        left, top = entry.winfo_rootx()-x, entry.winfo_rooty()-y
        right, bottom = left+entry.winfo_width(), top+entry.winfo_height()
        self._paint_rounded_card(preview, left, top, right, bottom, 7, COLORS["line"])
        self._paint_rounded_card(preview, left+1, top+1, right-1, bottom-1, 6, COLORS["panel_alt"])
        preview.create_text(10, (top+bottom)//2, text="驻场秒数", anchor="w", fill=COLORS["muted"])
        preview.create_text(left+10, (top+bottom)//2, text=self._rotation_time_fields[slot].get(),
                            anchor="w", fill=COLORS["text"])
        addition = column["addition"]
        left, top = addition.winfo_rootx()-x, addition.winfo_rooty()-y
        right, bottom = left+addition.winfo_width(), top+addition.winfo_height()
        split = right-45
        self._paint_rounded_card(preview, left, top, split, bottom, 7, COLORS["line"])
        self._paint_rounded_card(preview, left+1, top+1, split-1, bottom-1, 6, COLORS["panel_alt"])
        self._paint_rounded_card(preview, split+6, top, right, bottom, 8, COLORS["primary"])
        preview.create_text(left+10, (top+bottom)//2, text=self._rotation_add_choices[slot].get(),
                            anchor="w", fill=COLORS["text"], width=max(40, split-left-34))
        preview.create_text(split-13, (top+bottom)//2, text="⌄", fill=COLORS["muted"])
        preview.create_text((split+6+right)//2, (top+bottom)//2, text="＋", fill=COLORS["text"])
        canvas = column["canvas"]
        listing = Canvas(preview, bg=COLORS["panel"], highlightthickness=0, bd=0)
        listing.place(x=canvas.winfo_rootx()-x, y=canvas.winfo_rooty()-y,
                      width=canvas.winfo_width(), height=canvas.winfo_height())
        for item in self._rotation_current_preset()["modules"]:
            if item["slot"] != slot:
                continue
            card = self._rotation_cards[item["id"]]
            top = card.winfo_rooty()-canvas.winfo_rooty()
            if top < canvas.winfo_height() and top+card.winfo_height() > 0:
                child = Canvas(listing, bg=COLORS["panel"], highlightthickness=0, bd=0)
                child.place(x=0, y=top, width=card.winfo_width(), height=card.winfo_height())
                card._paint_preview(child, card.winfo_width(), card.winfo_height())
        return ghost

    def _rotation_column_placeholder(self, shell):
        placeholder = Canvas(shell, bg=COLORS["panel"], highlightthickness=0, bd=0)
        placeholder._keep_canvas_style = True

        def draw(event):
            width, height = event.width, event.height
            placeholder.delete("all")
            self._paint_rounded_card(placeholder, 1, 1, width-1, height-1, 14, COLORS["line_soft"])
            self._paint_rounded_card(placeholder, 2, 2, width-2, height-2, 13, COLORS["panel_alt"])
            placeholder.create_text(width//2, height//2, text="松开即可放到此处",
                                    font=(FONT_FAMILY, 10), fill=COLORS["muted"])

        placeholder.bind("<Configure>", draw)
        placeholder.place(relwidth=1, relheight=1)
        return placeholder

    def _rotation_make_column_header(self, parent, slot: int):
        title_font = tkfont.Font(root=self.root, family=FONT_FAMILY, size=12, weight="bold")
        header_height = max(36, title_font.metrics("linespace")+14)
        header = Canvas(parent, height=header_height,
                        bg=COLORS["panel"], highlightthickness=0, bd=0)
        header._keep_canvas_style = True
        header._drag_ghost = None
        header.pack(fill=X)

        def paint(target, width):
            target.delete("all")
            center = header_height/2
            for offset in (-6, 0, 6):
                target.create_oval(10, center+offset-1, 13, center+offset+2,
                                   fill=COLORS["muted"], outline="")
            target.create_text(27, center, text=SLOT_NAMES[slot], anchor="w",
                               font=title_font, fill=COLORS["text"])
            names = rotation_characters(self._rotation_current_preset()["name"])
            if slot <= len(names) and width >= 100:
                image = self._rotation_portrait_photo(names[slot - 1], 30)
                if image is not None:
                    target.create_image(width-8, center, anchor="e", image=image)

        def press(event):
            header._armed = event.x < 25
            header._origin = (event.x_root, event.y_root)
            shell = self._rotation_columns[slot]["shell"]
            header._offset = (event.x_root-shell.winfo_rootx(), event.y_root-shell.winfo_rooty())
            header._target = None

        def motion(event):
            if not getattr(header, "_armed", False):
                return
            distance = max(abs(event.x_root-header._origin[0]), abs(event.y_root-header._origin[1]))
            if header._drag_ghost is None and distance < 5:
                return
            if header._drag_ghost is None:
                self._close_rounded_picker()
                header._drag_ghost = self._rotation_column_ghost(slot)
                header._placeholder = self._rotation_column_placeholder(self._rotation_columns[slot]["shell"])
                header._marker = Frame(self._rotation_columns_parent, bg=COLORS["primary"], width=3)
                header._bindings = [(seq, self.root.bind(seq, callback, add="+")) for seq, callback in
                                    (("<B1-Motion>", motion), ("<ButtonRelease-1>", release), ("<Escape>", release))]
            ox, oy = header._offset
            header._drag_ghost.geometry(f"{event.x_root-ox:+d}{event.y_root-oy:+d}")
            header._drag_ghost.deiconify()
            nearest = min(self._rotation_columns, key=lambda n: abs(event.x_root -
                          (self._rotation_columns[n]["shell"].winfo_rootx() +
                           self._rotation_columns[n]["shell"].winfo_width()/2)))
            order = self._rotation_current_preset()["slot_order"]
            header._target = order.index(nearest)
            target = self._rotation_columns[nearest]["shell"]
            edge = target.winfo_x() + (target.winfo_width()-3 if header._target > order.index(slot) else 0)
            header._marker.place(x=edge, y=0, height=target.winfo_height())
            return "break"

        def release(event, cancel=False):
            dragged, target = header._drag_ghost is not None, getattr(header, "_target", None)
            header._armed = False
            if header._drag_ghost is not None:
                header._drag_ghost.destroy()
                header._drag_ghost = None
            for name in ("_placeholder", "_marker"):
                widget = getattr(header, name, None)
                if widget is not None:
                    widget.destroy()
                    setattr(header, name, None)
            for seq, binding in getattr(header, "_bindings", []):
                self.root.unbind(seq, binding)
            header._bindings = []
            if dragged and target is not None and not cancel and getattr(event, "keysym", "") != "Escape":
                self._rotation_drop_column(slot, target)
            return "break"

        header._paint_preview = paint
        header.bind("<Configure>", lambda e: paint(header, e.width))
        header.bind("<Motion>", lambda e: header.configure(cursor="hand2" if e.x < 25 else "arrow"))
        header.bind("<ButtonPress-1>", press)
        header.bind("<B1-Motion>", motion)
        header.bind("<ButtonRelease-1>", release)
        header.bind("<Destroy>", lambda e: release(e, cancel=True))
        return header

    def _build_rotation_tab(self) -> None:
        self._rotation_page_title = StringVar(value="战斗排轴")
        title_row = Frame(self.rotation_tab, bg=COLORS["panel"])
        title_row.pack(fill=X)
        Label(title_row, textvariable=self._rotation_page_title, font=(FONT_FAMILY, 15, "bold"),
              bg=COLORS["panel"], fg=COLORS["text"]).pack(side=LEFT)
        self.rotation_overlay_enabled = BooleanVar(
            value=self._read_ui_preferences().get("rotation_overlay_enabled") is not False)
        Checkbutton(title_row, text="游戏内排轴悬浮窗", variable=self.rotation_overlay_enabled,
                    command=lambda: self._set_rotation_overlay_enabled(self.rotation_overlay_enabled.get()),
                    bg=COLORS["panel"], fg=COLORS["text"], activebackground=COLORS["panel"],
                    activeforeground=COLORS["text"], selectcolor=COLORS["panel_alt"]).pack(side=RIGHT)
        help_text = Label(self.rotation_tab, text="从左到右执行角色轴，最先行动的角色放最左边。空列跳过；技能、大招、声骸可按次数施放，F键处决按顺序点击一次。",
                          bg=COLORS["panel"], fg=COLORS["muted"], wraplength=700, justify=LEFT, anchor="w")
        help_text.pack(anchor="w", fill=X, pady=(4, 10))
        help_text.bind("<Configure>", lambda e: help_text.configure(wraplength=max(180, e.width-4)))
        self._rotation_editing_id = self.rotation_store["active"]
        self.rotation_choice.set(self._rotation_current_preset()["name"])
        self.rotation_status = StringVar(value="拖动角色标题前的三点调整整列顺序；模块三点排序，×快速删除，›修改参数。滚轮浏览，驻场时间自动保存。")
        toolbar = Frame(self.rotation_tab, bg=COLORS["panel"])
        toolbar.pack(fill=X, pady=(0, 8))
        self.rotation_picker_parent = Frame(toolbar, bg=COLORS["panel"])
        self.rotation_picker_parent.pack(side=LEFT, fill=X, expand=True)
        self.rotation_picker = self._rounded_picker(self.rotation_picker_parent, self.rotation_choice,
                                                   self._rotation_preset_names(), self._rotation_switch)
        self.rotation_picker.pack(side=LEFT, fill=X, expand=True, padx=(0, 8))
        for name, callback in (("新建", self._rotation_new), ("重命名", self._rotation_rename),
                               ("删除", self._rotation_delete), ("保存", self._rotation_save)):
            self._rounded_button(toolbar, name, callback, width=68, primary=name == "保存").pack(side=LEFT, padx=(0, 6))
        self._ui_button(toolbar, text="生成种子", command=self._rotation_export_seed).pack(side=LEFT)
        self._ui_button(toolbar, text="导入种子", command=self._rotation_import_seed).pack(side=LEFT)
        self._ui_button(toolbar, text="在线种子库", width=14, command=self._rotation_online_seed_library).pack(side=LEFT)
        self._reserve_row_controls(toolbar, self.rotation_picker_parent)
        modes_shell, modes_body = self._rounded_panel(self.rotation_tab, padding=10)
        modes_shell.pack(fill=X, pady=(0, 8))
        self._rotation_binding_status = StringVar()
        Label(modes_body, textvariable=self._rotation_binding_status, bg=COLORS["panel_alt"],
              fg=COLORS["text"], anchor="w").pack(fill=X, pady=(0, 6))
        self.rotation_modes_parent = Frame(modes_body, bg=COLORS["panel_alt"])
        self.rotation_modes_parent.pack(fill=X)
        self._rotation_refresh_modes()
        overview_row = Frame(self.rotation_tab, bg=COLORS["panel"])
        overview_row.pack(fill=X, pady=(0, 8))
        self._rotation_overview_button = self._ui_button(
            overview_row, text="查看完整流程", command=self._rotation_toggle_overview)
        self._rotation_overview_button.pack(side=RIGHT)
        self._rotation_zoom_label = StringVar(value="100%")
        zoom = self._rotation_overview_controls = Frame(overview_row, bg=COLORS["panel"])
        for title, steps in (("适应窗口", 0), ("－", -1)):
            self._ui_button(zoom, text=title, command=lambda offset=steps: self._rotation_zoom_overview(offset)).pack(
                side=LEFT, padx=(0, 4))
        Label(zoom, textvariable=self._rotation_zoom_label, bg=COLORS["panel"],
              fg=COLORS["text"], width=5).pack(side=LEFT)
        self._ui_button(zoom, text="＋", command=lambda: self._rotation_zoom_overview(1)).pack(side=LEFT)
        self._rotation_normal_sections = ((help_text, toolbar), (modes_shell, overview_row))
        status = Label(overview_row, textvariable=self.rotation_status, bg=COLORS["panel"], fg=COLORS["muted"],
                       justify=LEFT, wraplength=700, anchor="w")
        status.pack(side=LEFT, fill=X, expand=True, padx=(0, 8))
        status.bind("<Configure>", lambda e: status.configure(wraplength=max(180, e.width-4)))
        columns = Frame(self.rotation_tab, bg=COLORS["panel"])
        self._rotation_columns_parent = columns
        columns.pack(fill=BOTH, expand=True)
        columns.rowconfigure(0, weight=1)
        self._rotation_columns = {}
        self._rotation_time_fields = {}
        self._rotation_time_entries = {}
        self._rotation_time_jobs = {}
        self._rotation_refreshing_times = False
        self._rotation_time_preset_id = None
        self.rotation_tab.bind("<Destroy>", self._rotation_cancel_time_jobs, add="+")
        self._rotation_add_choices = {}
        for slot, title in SLOT_NAMES.items():
            shell, outer = self._rounded_panel(columns, padding=6, color=COLORS["panel"])
            shell.grid(row=0, column=slot-1, sticky="nsew", padx=(0, 8) if slot < 3 else 0)
            columns.columnconfigure(slot-1, weight=1, uniform="rotation_column")
            header = self._rotation_make_column_header(outer, slot)
            timing = Frame(outer, bg=COLORS["panel"])
            timing.pack(fill=X, pady=(5, 8))
            Label(timing, text="驻场秒数", bg=COLORS["panel"], fg=COLORS["muted"]).pack(side=LEFT, padx=(0, 6))
            variable = StringVar(value="5")
            self._rotation_time_fields[slot] = variable
            entry = self._rounded_entry(timing, textvariable=variable, width=5, font=(FONT_FAMILY, 10), relief="flat",
                          bg=COLORS["panel_alt"], fg=COLORS["text"], insertbackground=COLORS["text"],
                          highlightthickness=1, highlightbackground=COLORS["line_soft"])
            entry.pack(side=LEFT, fill=X, expand=True, ipady=5)
            self._rotation_time_entries[slot] = entry
            def focus_time(event):
                self._close_rounded_picker()
                # Closing a native popup can leave Windows with no active window.
                # This is a direct click on the field, so restore its keyboard focus.
                event.widget.focus_force()

            def select_time(event):
                event.widget.selection_range(0, END)
                event.widget.icursor(END)
                return "break"

            entry.bind("<Button-1>", focus_time)
            entry.bind("<Control-a>", select_time)
            variable.trace_add("write", lambda *_args, n=slot: self._rotation_schedule_time(n))
            entry.bind("<Return>", lambda _e, n=slot: self._rotation_commit_time(n))
            entry.bind("<FocusOut>", lambda _e, n=slot: self._rotation_commit_time(n))
            addition = Frame(outer, bg=COLORS["panel"])
            addition.pack(fill=X, pady=(0, 8))
            choice = StringVar(value=ACTION_SPECS["attack_count"][0])
            self._rotation_add_choices[slot] = choice
            self._rounded_button(addition, "＋", lambda n=slot: self._rotation_add(n), width=38, primary=True).pack(side=RIGHT, padx=(6, 0))
            self._rounded_picker(addition, choice, [spec[0] for spec in ADDABLE_ROTATION_ACTIONS.values()],
                                 lambda: None).pack(fill=X, expand=True)
            list_shell = Frame(outer, bg=COLORS["panel"])
            list_shell.pack(fill=BOTH, expand=True)
            content, canvas = self._create_scrollable_tab(list_shell, padding=0, modern=True)
            self._rotation_columns[slot] = {"shell": shell, "header": header, "addition": addition,
                                            "list": content, "canvas": canvas, "scrollbar": canvas._scrollbar}
            canvas.bind("<Configure>", self._rotation_refresh_view_size, add="+")
            self._bind_mousewheel_tree(list_shell, canvas)
        columns.rowconfigure(0, weight=1)
        self._rotation_rebuild_cards()
        if hasattr(self, 'rotation_scroll_canvas'):
            self._bind_mousewheel_tree(self.rotation_tab, self.rotation_scroll_canvas)

    def _build_probability_tab(self) -> None:
        Label(self.probability_tab, text="抽取概率计算", font=(FONT_FAMILY, 15, "bold"),
              bg=COLORS["panel"], fg=COLORS["text"]).pack(anchor="w")
        intro = Label(self.probability_tab,
                      text="填写资源、水位和目标；星声与抽数自动换算。角色池计入 50% 与大保底，武器池 5 星视为 UP。",
                      fg=COLORS["muted"], bg=COLORS["panel"], justify=LEFT)
        intro.pack(anchor="w", fill=X, pady=(4, 10))
        intro.bind("<Configure>", lambda event: intro.configure(wraplength=max(180, event.width - 8)))

        def section(title: str):
            shell, body = self._rounded_panel(self.probability_tab, padding=16)
            shell.pack(fill=X, pady=(0, 10))
            Label(body, text=title, font=(FONT_FAMILY, 12, "bold"),
                  bg=COLORS["panel_alt"], fg=COLORS["text"]).pack(anchor="w", pady=(0, 9))
            fields = Frame(body, bg=COLORS["panel_alt"])
            fields.pack(fill=X)
            fields.columnconfigure(0, weight=1)
            fields.columnconfigure(1, weight=1)
            return body, fields

        def field(parent, title: str, variable: StringVar, hint: str, row: int, column: int):
            box = Frame(parent, bg=COLORS["panel_alt"])
            box.grid(row=row, column=column, sticky="nsew", padx=(0, 16), pady=(0, 10))
            Label(box, text=title, bg=COLORS["panel_alt"], fg=COLORS["text"],
                  font=(FONT_FAMILY, 10, "bold")).pack(anchor="w")
            self._rounded_entry(box, textvariable=variable, font=(FONT_FAMILY, 11),
                  bg=COLORS["panel"], fg=COLORS["text"], relief="flat", bd=1).pack(fill=X, pady=(5, 3))
            hint_label = Label(box, text=hint, bg=COLORS["panel_alt"], fg=COLORS["muted"],
                               justify=LEFT)
            hint_label.pack(anchor="w", fill=X)
            box.bind("<Configure>", lambda event, label=hint_label:
                     label.configure(wraplength=max(100, event.width - 8)))

        _body, fields = section("抽取资源")
        field(fields, "星声数量", self.prob_astrite, "按 160 星声折算为 1 抽", 0, 0)
        field(fields, "抽数", self.prob_pulls, "可直接填写；与星声数量自动同步", 0, 1)

        character_body, fields = section("角色池")
        field(fields, "角色水位", self.prob_character_pity, "距离上次 5 星已抽的次数，0–79", 0, 0)
        field(fields, "目标角色数", self.prob_character_target, "希望获得的 UP 角色数", 0, 1)
        Checkbutton(character_body, text="现在拥有角色大保底", variable=self.prob_character_guaranteed,
                    bg=COLORS["panel_alt"], fg=COLORS["text"], selectcolor=COLORS["panel"],
                    activebackground=COLORS["panel_alt"]).pack(anchor="w")

        _body, fields = section("武器池")
        field(fields, "武器水位", self.prob_weapon_pity, "距离上次 5 星已抽的次数，0–79", 0, 0)
        field(fields, "目标武器数", self.prob_weapon_target, "希望获得的 UP 武器数", 0, 1)

        self._rounded_button(self.probability_tab, "计算概率", self._calculate_probability,
                             primary=True).pack(anchor="w", pady=(2, 12))
        result_shell, result = self._rounded_panel(self.probability_tab, padding=18)
        result_shell.pack(fill=X, pady=(0, 12))
        Label(result, text="计算结果", font=(FONT_FAMILY, 12, "bold"),
              bg=COLORS["panel_alt"], fg=COLORS["text"]).pack(anchor="w")
        result_label = Label(result, textvariable=self.prob_result, justify=LEFT, anchor="w",
                             bg=COLORS["panel_alt"], fg=COLORS["text"])
        result_label.pack(anchor="w", fill=X, pady=(8, 0))
        result.bind("<Configure>", lambda event:
                    result_label.configure(wraplength=max(180, event.width - 10)))
        note = Label(self.probability_tab,
                     text="同时设置角色与武器目标时，先计算角色目标，再用剩余抽数计算武器目标。",
                     fg=COLORS["muted"], bg=COLORS["panel"], justify=LEFT)
        note.pack(anchor="w", fill=X)
        note.bind("<Configure>", lambda event: note.configure(wraplength=max(180, event.width - 8)))

    def _build_theme_pet_settings(self, parent) -> None:
        theme_box = self._card_body(parent)
        theme_box.pack(fill=X, pady=(0, 14))
        Label(theme_box, text="程序主题", font=(FONT_FAMILY, 11, "bold"), bg=COLORS["panel_alt"]).pack(anchor="w")
        theme_status_label = Label(theme_box, textvariable=self.theme_status, fg=COLORS["muted"], bg=COLORS["panel_alt"], justify=LEFT, anchor="w")
        theme_status_label.pack(fill=X, anchor="w", pady=(3, 10))
        theme_status_label.bind("<Configure>", lambda e: theme_status_label.configure(wraplength=max(140, e.width - 8)))
        theme_actions = Frame(theme_box, bg=COLORS["panel_alt"])
        theme_actions.pack(fill=X)
        self._ui_button(theme_actions, text="使用原版简约主题", command=lambda: self._select_theme("simple")).pack(side=LEFT)
        self._ui_button(theme_actions, text="使用达妮娅主题", command=lambda: self._select_theme("daniya")).pack(side=LEFT, padx=(10, 0))
        self._ui_button(theme_actions, text="使用爱弥斯主题", command=lambda: self._select_theme("aemeath")).pack(side=LEFT, padx=(10, 0))
        self._ui_button(theme_actions, text="使用景燃主题", command=lambda: self._select_theme("jingran")).pack(side=LEFT, padx=(10, 0))
        self._ui_button(theme_actions, text="使用卡提希娅主题", command=lambda: self._select_theme("cartethyia")).pack(side=LEFT, padx=(10, 0))
        self._ui_button(theme_actions, text="使用守岸人主题", command=lambda: self._select_theme("xiuan")).pack(side=LEFT, padx=(10, 0))
        self._ui_button(theme_actions, text="使用西格莉卡主题", command=lambda: self._select_theme("orange")).pack(side=LEFT, padx=(10,0))
        self._wrap_button_row(theme_actions)
        theme_hint = Label(
            theme_box,
            text="选择角色主题时会切换到同名桌宠；之后仍可单独改选桌宠。切换主题后会自动重启程序。",
            fg=COLORS["muted"],
            bg=COLORS["panel_alt"],
            justify=LEFT,
        )
        theme_hint.pack(anchor="w", fill=X, pady=(10, 0))
        theme_hint.bind("<Configure>", lambda event: theme_hint.configure(wraplength=max(160, event.width - 8)))

        pet_select_box = self._card_body(parent)
        pet_select_box.pack(fill=X, pady=(0, 14))
        Label(pet_select_box, text="桌宠角色", font=(FONT_FAMILY, 11, "bold"), bg=COLORS["panel_alt"]).pack(anchor="w")
        pet_status_label = Label(pet_select_box, textvariable=self.pet_status, fg=COLORS["muted"], bg=COLORS["panel_alt"], justify=LEFT, anchor="w")
        pet_status_label.pack(fill=X, anchor="w", pady=(3, 10))
        pet_status_label.bind("<Configure>", lambda e: pet_status_label.configure(wraplength=max(140, e.width - 8)))
        pet_actions = Frame(pet_select_box, bg=COLORS["panel_alt"])
        pet_actions.pack(fill=X)
        self._ui_button(pet_actions, text="使用达妮娅", command=lambda: self._select_pet("daniya")).pack(side=LEFT)
        self._ui_button(pet_actions, text="使用爱弥斯", command=lambda: self._select_pet("aemeath")).pack(side=LEFT, padx=(10, 0))
        self._ui_button(pet_actions, text="使用景燃", command=lambda: self._select_pet("jingran")).pack(side=LEFT, padx=(10, 0))
        self._ui_button(pet_actions, text="使用卡提希娅", command=lambda: self._select_pet("cartethyia")).pack(side=LEFT, padx=(10, 0))
        self._ui_button(pet_actions, text="使用守岸人", command=lambda: self._select_pet("xiuan")).pack(side=LEFT, padx=(10, 0))
        self._ui_button(pet_actions, text="使用西格莉卡", command=lambda: self._select_pet("orange")).pack(side=LEFT, padx=(10, 0))
        self._wrap_button_row(pet_actions)
        pet_hint = Label(
            pet_select_box,
            text="选择桌宠不会改变程序主题；西格莉卡会自动漫游，也可右键选择「滚一圈」。",
            fg=COLORS["muted"],
            bg=COLORS["panel_alt"],
            justify=LEFT,
        )
        pet_hint.pack(anchor="w", fill=X, pady=(10, 0))
        pet_hint.bind("<Configure>", lambda event: pet_hint.configure(wraplength=max(160, event.width - 8)))
        pet_size_row = Frame(pet_select_box, bg=COLORS["panel_alt"])
        pet_size_row.pack(fill=X, pady=(12, 0))
        Label(pet_size_row, text="桌宠大小", width=9, anchor="w", bg=COLORS["panel_alt"]).pack(side=LEFT)
        pet_size_picker = self._rounded_picker(pet_size_row, self.pet_size,
                                               ("70%", "85%", "100%", "115%", "130%", "150%"), self._apply_pet_size)
        pet_size_picker.configure(width=120)
        pet_size_picker.pack(side=LEFT, padx=(0, 10))
        Label(
            pet_select_box,
            text="选择后立即生效，下次启动会保持当前大小", wraplength=225, justify=LEFT,
            fg=COLORS["muted"],
            bg=COLORS["panel_alt"],
        ).pack(anchor="w", pady=(4, 0))
        pet_behavior_row = Frame(pet_select_box, bg=COLORS["panel_alt"])
        pet_behavior_row.pack(fill=X, pady=(10, 0))
        behavior_state = "normal" if self.pet_supports_look_controls else "disabled"
        Checkbutton(
            pet_behavior_row,
            text="盯鼠标",
            variable=self.pet_look_enabled,
            command=self._apply_pet_look_setting,
            state=behavior_state,
            bg=COLORS["panel_alt"],
        ).pack(anchor="w")
        Checkbutton(
            pet_behavior_row,
            text="定时跳跃（每45至90秒尝试一次）", wraplength=190, justify=LEFT,
            variable=self.pet_auto_jump_enabled,
            command=self._apply_pet_auto_jump_setting,
            state=behavior_state,
            bg=COLORS["panel_alt"],
        ).pack(anchor="w", pady=(4, 0))
        Label(
            pet_select_box,
            text="仅景燃与卡提希娅可用，设置自动保存", wraplength=225, justify=LEFT,
            fg=COLORS["muted"],
            bg=COLORS["panel_alt"],
        ).pack(anchor="w", pady=(4, 0))

    def _build_settings_tab(self) -> None:
        Label(self.settings_tab, text="高级设置", font=("Microsoft YaHei UI", 13, "bold")).pack(anchor="w")
        self._build_task_hotkey_settings()

        local_box = self._card_body(self.settings_tab)
        local_box.pack(fill=X, pady=(0, 14))
        Label(local_box, text="本地设置", font=(FONT_FAMILY, 11, "bold"),
              bg=COLORS['panel_alt']).pack(anchor='w')
        hint = Label(local_box, text="检测其他本地版本，确认后继承键位、主题、桌宠和战斗预设；执行后无法撤回。",
                     bg=COLORS['panel_alt'], fg=COLORS['muted'], justify=LEFT, anchor='w')
        hint.pack(fill=X, pady=(6, 10))
        hint.bind('<Configure>', lambda event: hint.configure(wraplength=max(180, event.width-4)))
        self._ui_button(local_box, text="检测本地设置", width=16,
                        command=self._detect_local_settings).pack(anchor='w')
        self._ui_button(local_box, text='选择旧版本文件夹', command=self._choose_local_settings).pack(anchor='w', pady=6)
        self._ui_button(local_box, text="管理 Windows 子会话", command=self._desktop_safety).pack(anchor="w", pady=(0,6))
        self.local_settings_status = StringVar(value='点击检测后会显示进度；确认前不会修改设置。')
        scan_status = Label(local_box, textvariable=self.local_settings_status, fg=COLORS['muted'],
                            bg=COLORS['panel_alt'], justify=LEFT, anchor='w')
        scan_status.pack(fill=X, pady=(8, 0))
        scan_status.bind('<Configure>', lambda event: scan_status.configure(wraplength=max(180, event.width-4)))

        daily_box = self._card_body(self.settings_tab)
        daily_box.pack(fill=X, pady=(0, 14))
        Label(daily_box, text='日常光球搜索', font=(FONT_FAMILY, 11, 'bold'), bg=COLORS['panel_alt']).pack(anchor='w')
        Label(daily_box, text='光球置信度（越高越严格）', bg=COLORS['panel_alt']).pack(anchor='w', pady=6)
        picker = ttk.Combobox(daily_box, textvariable=self.daily_orb_confidence,
                              values=tuple(f'{v}%' for v in range(45, 100, 5)), state='readonly', width=12)
        picker.pack(anchor='w')
        picker.bind('<<ComboboxSelected>>', self._save_daily_zone)
        Label(daily_box, text=f'最多搜索{REWARD_SEARCH_SECONDS}秒。按奖励标志箭头调整转向步长，连续确认标志无箭头后才寻找光球。',
              bg=COLORS['panel_alt'], fg=COLORS['muted'], wraplength=600, justify=LEFT).pack(anchor='w', pady=6)
        weekly_box = self._card_body(self.settings_tab)
        weekly_box.pack(fill=X, pady=(0, 14))
        Checkbutton(weekly_box, text='周常测试模式', variable=self.weekly_test_mode,
                    command=self._save_weekly_test_mode, bg=COLORS['panel_alt'],
                    activebackground=COLORS['panel_alt'], fg=COLORS['text']).pack(anchor='w')
        Label(weekly_box, text='下次启动幻梦游园时生效。忽略本周游历值上限与轮数限制，直到手动停止或流程报错。',
              bg=COLORS['panel_alt'], fg=COLORS['muted'], wraplength=600, justify=LEFT).pack(anchor='w', pady=6)
        self._build_rain_settings()
        agent_box = self._card_body(self.settings_tab)
        agent_box.pack(fill=X, pady=(0, 14))
        Label(
            agent_box,
            text="桌宠 Agent（本地模型 / API）",
            font=(FONT_FAMILY, 11, "bold"),
            bg=COLORS["panel_alt"],
        ).pack(anchor="w")
        Checkbutton(
            agent_box,
            text="启用桌宠 Agent",
            variable=self.cartethyia_agent_enabled,
            command=lambda: self._save_cartethyia_agent_settings(announce=False),
            bg=COLORS["panel_alt"],
            activebackground=COLORS["panel_alt"],
        ).pack(anchor="w", pady=(8, 4))
        Label(agent_box, text="启用 Agent 后停止随机自言自语，只回复聊天和任务消息；关闭后恢复主动发言。聊天记录保存在本机。",
              bg=COLORS["panel_alt"], fg=COLORS["muted"], wraplength=700, justify="left").pack(anchor="w")
        provider_row = Frame(agent_box, bg=COLORS["panel_alt"])
        provider_row.pack(fill=X, pady=3)
        Label(provider_row, text="接入方式", width=12, anchor="w", bg=COLORS["panel_alt"]).pack(side=LEFT)
        provider_picker = self._rounded_picker(provider_row, self.agent_provider,
            ("Ollama 本地", "DeepSeek API", "OpenAI 兼容 API", "SillyTavern 酒馆"), self._change_agent_provider)
        provider_picker.pack(side=LEFT, fill=X, expand=True)
        endpoint_row = Frame(agent_box, bg=COLORS["panel_alt"])
        endpoint_row.pack(fill=X, pady=3)
        Label(endpoint_row, text="服务地址", width=12, anchor="w", bg=COLORS["panel_alt"]).pack(side=LEFT)
        self._rounded_entry(endpoint_row, textvariable=self.cartethyia_agent_endpoint, width=42).pack(side=LEFT, fill=X, expand=True)
        Label(agent_box, text="API 填服务商 Base URL（通常以 /v1 结尾）", fg=COLORS["muted"], bg=COLORS["panel_alt"]).pack(anchor="w")
        key_row = Frame(agent_box, bg=COLORS["panel_alt"])
        key_row.pack(fill=X, pady=3)
        Label(key_row, text="API Key", width=12, anchor="w", bg=COLORS["panel_alt"]).pack(side=LEFT)
        self._rounded_entry(key_row, textvariable=self.agent_api_key, show="*", width=42).pack(side=LEFT, fill=X, expand=True)
        Label(agent_box, text="可留空。保存设置后由 Windows 加密保存，清空并保存可删除。", fg=COLORS["muted"], bg=COLORS["panel_alt"]).pack(anchor="w")
        bridge_row = Frame(agent_box, bg=COLORS["panel_alt"])
        bridge_row.pack(fill=X, pady=3)
        Label(bridge_row, text="酒馆桥接密钥", width=12, anchor="w", bg=COLORS["panel_alt"]).pack(side=LEFT)
        self._rounded_entry(bridge_row, textvariable=self.agent_bridge_token, width=42, state="readonly").pack(side=LEFT, fill=X, expand=True)
        Label(agent_box, text=f"复制到酒馆 wwbs 扩展；本机端口 {SILLYTAVERN_BRIDGE_PORT}", fg=COLORS["muted"], bg=COLORS["panel_alt"]).pack(anchor="w")
        model_row = Frame(agent_box, bg=COLORS["panel_alt"])
        model_row.pack(fill=X, pady=3)
        Label(model_row, text="模型名称", width=12, anchor="w", bg=COLORS["panel_alt"]).pack(side=LEFT)
        self.agent_model_picker = self._rounded_picker(model_row, self.cartethyia_agent_model, [], lambda: None, editable=True)
        self.agent_model_picker.pack(side=LEFT, fill=X, expand=True, padx=(0, 10))
        self._ui_button(model_row, text="获取服务模型", command=self._fetch_agent_models).pack(side=LEFT)
        self._reserve_row_controls(model_row, self.agent_model_picker)
        discovery_row = Frame(agent_box, bg=COLORS["panel_alt"])
        discovery_row.pack(fill=X, pady=3)
        Label(discovery_row, text="本机模型", width=12, anchor="w", bg=COLORS["panel_alt"]).pack(side=LEFT)
        self.agent_discovery_picker = self._rounded_picker(discovery_row, self.agent_discovered_choice, [], self._use_discovered_model)
        self.agent_discovery_picker.pack(side=LEFT, fill=X, expand=True, padx=(0, 10))
        self._ui_button(discovery_row, text="重新检测", command=self._scan_local_models).pack(side=LEFT)
        self._reserve_row_controls(discovery_row, self.agent_discovery_picker)
        self.agent_discovery_status = StringVar(value="等待检测本机模型")
        Label(agent_box, textvariable=self.agent_discovery_status, bg=COLORS["panel_alt"], fg=COLORS["muted"], wraplength=900).pack(anchor="w")
        agent_actions = Frame(agent_box, bg=COLORS["panel_alt"])
        agent_actions.pack(fill=X, pady=(9, 3))
        self._ui_button(agent_actions, text="保存 Agent 设置", command=self._save_cartethyia_agent_settings).pack(side=LEFT)
        self._ui_button(agent_actions, text="测试连接", command=self._test_cartethyia_agent).pack(side=LEFT, padx=(10, 0))
        self._wrap_button_row(agent_actions)
        Label(
            agent_box,
            textvariable=self.cartethyia_agent_status,
            fg=COLORS["muted"],
            bg=COLORS["panel_alt"],
        ).pack(anchor="w", pady=(7, 0))
        Label(
            agent_box,
            text="四位共享连接设置。酒馆模式使用当前打开的角色卡、世界书和会话上下文；请先在酒馆选中与桌宠相同的角色。远程 API 可能收费。",
            fg=COLORS["muted"],
            bg=COLORS["panel_alt"],
            wraplength=980,
            justify=LEFT,
        ).pack(anchor="w", pady=(5, 0))

        display_box = self._card_body(self.settings_tab)
        display_box.pack(fill=X, pady=(0, 14))
        Label(display_box, text="识别环境检查", font=(FONT_FAMILY, 11, "bold"),
              bg=COLORS["panel_alt"]).pack(anchor="w")
        Label(display_box, text="诊断会报告游戏所在屏幕的系统 HDR 状态。游戏内及第三方滤镜需在各自设置中查看。",
              wraplength=720, justify=LEFT, fg=COLORS["muted"],
              bg=COLORS["panel_alt"]).pack(anchor="w", fill=X, pady=(6, 10))
        self._ui_button(display_box, text="检查 HDR 与识别环境", command=self._diagnose_runtime).pack(anchor="w")

        self._build_update_token_settings()
        self._update_mode_label()
        self._bind_mousewheel_tree(self.settings_tab, self.settings_scroll_canvas)

    @staticmethod
    def _github_update_status_text(saved: StoredUpdateToken) -> str:
        token = saved.token
        if not token:
            return "未设置 Token：当前使用匿名额度（每个出口 IP 每小时 60 次）。"
        masked = mask_update_token(token)
        if not saved.verified:
            return f"已保存 Token（{masked}）：点击「保存并验证」可刷新可用时长。"
        expiry = token_expiry_text(saved.expires_at, saved.expiration_declared)
        if saved.expires_at is not None and saved.expires_at <= datetime.now(timezone.utc):
            return f"已保存 Token（{masked}）：{expiry}。请重新填写并验证有效 Token。"
        return f"已保存 Token（{masked}）：{expiry}。"

    def _build_update_token_settings(self) -> None:
        card = self._card_body(self.settings_tab)
        card.pack(fill=X, pady=(0, 14))
        box = Frame(card, bg=COLORS["panel_alt"])

        def toggle():
            if box.winfo_manager():
                box.pack_forget()
                button.configure(text="▶ 高级更新设置（可选）")
            else:
                box.pack(fill=X, pady=(6, 0))
                button.configure(text="▼ 高级更新设置（可选）")

        button = self._ui_button(card, text="▶ 高级更新设置（可选）", command=toggle)
        button.pack(anchor="w")
        hint = Label(
            box,
            text="仅在检查更新遇到 GitHub API 限流时使用，普通用户无需填写。\n"
                 "填写并验证自己的 GitHub Token 后使用账户配额（通常每小时 5000 次），"
                 "更新检查与下载仍由 GitHub 提供。\n"
                 "建议使用只读 Token，无需授予其他权限。",
            bg=COLORS["panel_alt"], fg=COLORS["muted"], justify=LEFT, anchor="w",
        )
        hint.pack(fill=X, pady=(6, 8))
        hint.bind("<Configure>", lambda event: hint.configure(wraplength=max(180, event.width-4)))
        row = Frame(box, bg=COLORS["panel_alt"])
        row.pack(fill=X, pady=3)
        Label(row, text="GitHub Token", width=12, anchor="w", bg=COLORS["panel_alt"]).pack(side=LEFT)
        self._rounded_entry(row, textvariable=self.github_update_token, show="*", width=42).pack(
            side=LEFT, fill=X, expand=True)
        actions = Frame(box, bg=COLORS["panel_alt"])
        actions.pack(fill=X, pady=(8, 3))
        self._update_token_save_button = self._ui_button(
            actions, text="保存并验证", style="Primary.TButton", width=10,
            command=self._save_github_update_token)
        self._update_token_save_button.pack(side=LEFT)
        self._ui_button(actions, text="清除 Token", width=9,
                        command=self._clear_github_update_token).pack(side=LEFT, padx=(8, 0))
        self._wrap_button_row(actions)
        status_label = Label(box, textvariable=self.github_update_status, bg=COLORS["panel_alt"],
                             fg=COLORS["muted"], justify=LEFT, anchor="w")
        status_label.pack(fill=X, pady=(6, 0))
        status_label.bind("<Configure>", lambda event: status_label.configure(wraplength=max(180, event.width-4)))

    def _set_update_token_saving(self, saving: bool) -> None:
        self._update_token_checking = saving
        button = getattr(self, "_update_token_save_button", None)
        if button is not None:
            try:
                button.configure(state="disabled" if saving else "normal")
            except (TclError, RuntimeError):
                pass

    def _save_github_update_token(self) -> bool:
        try:
            token = normalize_update_token(self.github_update_token.get())
        except ValueError as exc:
            self.github_update_status.set(f"格式错误：{exc} 原有 Token 未改动。")
            self.status.set("GitHub Token 格式无效，未保存")
            return False
        if not token:
            return self._clear_github_update_token()
        if getattr(self, "_update_token_checking", False):
            return False
        self._update_token_check_id = getattr(self, "_update_token_check_id", 0) + 1
        check_id = self._update_token_check_id
        self._set_update_token_saving(True)
        self.github_update_status.set("正在验证 Token 是否可用…")
        self.status.set("正在验证 GitHub Token…")

        def work() -> None:
            try:
                result = check_update_token(token)
            except Exception as exc:
                result = TokenCheckResult(False, error=f"验证失败：{exc}，未保存。")
            try:
                self.root.after(0, lambda: self._finish_update_token_check(check_id, token, result))
            except (RuntimeError, TclError):
                pass

        threading.Thread(target=work, name="wwbs-update-token-check", daemon=True).start()
        return True

    def _finish_update_token_check(self, check_id: int, token: str, result: TokenCheckResult) -> None:
        if check_id != getattr(self, "_update_token_check_id", 0):
            return
        self._set_update_token_saving(False)
        try:
            current = normalize_update_token(self.github_update_token.get())
        except ValueError:
            current = None
        if current != token:
            self.github_update_status.set("Token 输入已更改，本次验证结果未保存；请重新点击「保存并验证」。")
            self.status.set("GitHub Token 未保存")
            return
        if not result.valid:
            message = result.error or "Token 验证失败，未保存。"
            if load_update_token(UPDATE_AUTH_CONFIG):
                message += " 原有 Token 仍保留。"
            self.github_update_status.set(message)
            self.status.set("GitHub Token 验证失败，未保存")
            return
        try:
            save_update_token(UPDATE_AUTH_CONFIG, token, expires_at=result.expires_at,
                              expiration_declared=result.expiration_declared, verified=True)
        except (OSError, ValueError) as exc:
            self.github_update_status.set(f"Token 已验证可用，但无法加密保存：{exc}")
            messagebox.showerror("保存失败", f"GitHub Token 已验证可用，但无法加密保存：\n{exc}", parent=self.root)
            self.status.set("GitHub Token 未保存")
            return
        self.github_update_token.set(token)
        expiry = token_expiry_text(result.expires_at, result.expiration_declared)
        quota = ""
        if result.limit:
            quota = f" 当前 API 配额 {result.limit} 次/小时，剩余 {result.remaining or 0} 次。"
        self.github_update_status.set(f"Token 可用（{mask_update_token(token)}）：{expiry}。{quota}")
        self.status.set("GitHub Token 验证成功，已加密保存")

    def _clear_github_update_token(self) -> bool:
        self._update_token_check_id = getattr(self, "_update_token_check_id", 0) + 1
        self._set_update_token_saving(False)
        try:
            save_update_token(UPDATE_AUTH_CONFIG, "")
        except (OSError, ValueError) as exc:
            self.github_update_status.set(f"清除失败：{exc}")
            messagebox.showerror("清除失败", f"无法清除 GitHub Token：\n{exc}", parent=self.root)
            return False
        self.github_update_token.set("")
        self.github_update_status.set(self._github_update_status_text(StoredUpdateToken()))
        self.status.set("已清除 GitHub Token，恢复匿名更新额度")
        return True

    def _build_rain_settings(self):
        box = self._card_body(self.settings_tab)
        box.pack(fill=X, pady=(0,14))
        Label(box, text='Boss战自动播放雨爱', font=(FONT_FAMILY,11,'bold'), bg=COLORS['panel_alt']).pack(anchor='w')
        modes = Frame(box, bg=COLORS['panel_alt'])
        modes.pack(fill=X, pady=(10,8))
        self._rain_mode_buttons = {}
        for mode in RAIN_MODES:
            button = self._ui_button(modes, text=mode, width=11,
                                     command=lambda choice=mode: self._set_rain_mode(choice))
            button.pack(side=LEFT, padx=(0,6))
            self._rain_mode_buttons[mode] = button
        self._wrap_button_row(modes)
        appearance = Frame(box, bg=COLORS['panel_alt'])
        appearance.pack(fill=X, pady=4)
        Label(appearance, text='雨量', bg=COLORS['panel_alt']).pack(side=LEFT)
        level_picker = self._rounded_picker(appearance, self.rain_level, tuple(RAIN_LEVELS), self._apply_rain_settings)
        level_picker.configure(width=150)
        level_picker.pack(side=LEFT, padx=(6,18))
        Label(appearance, text='清晰度', bg=COLORS['panel_alt']).pack(side=LEFT)
        strength_picker = self._rounded_picker(appearance, self.rain_strength, tuple(RAIN_STRENGTHS), self._apply_rain_settings)
        strength_picker.configure(width=150)
        strength_picker.pack(side=LEFT, padx=6)
        audio = Frame(box, bg=COLORS['panel_alt'])
        audio.pack(fill=X, pady=6)
        Label(audio, text='音量', bg=COLORS['panel_alt']).pack(side=LEFT, padx=(0,6))
        volume_picker = self._rounded_picker(audio, self.rain_volume, ('10%','30%','50%','80%','100%'), self._apply_rain_settings)
        volume_picker.configure(width=150)
        volume_picker.pack(side=LEFT)
        Label(box, text='固定曲目：《雨爱》（循环播放）', bg=COLORS['panel_alt'], fg=COLORS['muted'],
              anchor='w', justify=LEFT, wraplength=650).pack(fill=X, pady=(2,5))
        Label(box, textvariable=self.rain_status, bg=COLORS['panel_alt'], fg=COLORS['primary'],
              anchor='w', justify=LEFT, wraplength=650).pack(fill=X, pady=4)
        Label(box, text='每次启动默认关闭；雨量、清晰度和音量会记住。持续模式不因任务暂停；首次以居中双层血条确认Boss；确认后主血条还在就保持雨幕，连续消失8秒才停止。下雨时循环播放《雨爱》，关闭雨幕同时停止音乐。',
              bg=COLORS['panel_alt'], fg=COLORS['muted'], anchor='w', justify=LEFT,
              wraplength=650).pack(fill=X, pady=(4,0))
        self._refresh_rain_buttons()

    def _refresh_rain_buttons(self):
        for mode, button in getattr(self, '_rain_mode_buttons', {}).items():
            button.primary = mode == self.rain_mode.get()
            button.draw()

    def _set_rain_mode(self, mode):
        self.rain_mode.set(mode)
        self._apply_rain_settings()

    def _apply_rain_settings(self):
        data = normalize_rain_settings({'mode': self.rain_mode.get(), 'level': self.rain_level.get(),
                 'strength': self.rain_strength.get(),
                 'volume': int(self.rain_volume.get().rstrip('%'))})
        try:
            temporary = RAIN_CONFIG.with_suffix('.tmp')
            temporary.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding='utf-8')
            temporary.replace(RAIN_CONFIG)
        except OSError as exc:
            self.rain_status.set(f'雨幕设置未保存：{exc}')
            return
        self._refresh_rain_buttons()
        if data['mode'] != 'Boss战自动':
            if self._boss_rain_watcher is not None:
                self._boss_rain_watcher.close()
                self._boss_rain_watcher = None
            self._boss_rain_active = False
        elif self._boss_rain_watcher is None:
            self._boss_rain_active = False
            self._boss_rain_watcher = BossRainWatcher(self.root, self.window_title.get(), self._on_boss_rain)
        self._sync_rain(data)

    def _on_boss_rain(self, active):
        if active != self._boss_rain_active:
            self._boss_rain_active = active
            self._sync_rain()

    def _sync_rain(self, data=None):
        data = data or {'mode': self.rain_mode.get(), 'level': self.rain_level.get(),
            'strength': self.rain_strength.get(),
            'volume': int(self.rain_volume.get().rstrip('%'))}
        active = data['mode'] == '持续下雨' or (data['mode'] == 'Boss战自动' and self._boss_rain_active)
        if not active:
            if self.rain_overlay is not None:
                self.rain_overlay.close()
                self.rain_overlay = None
            self.rain_music.stop()
            self.rain_status.set('Boss战自动：等待游戏顶部长血条' if data['mode'] == 'Boss战自动' else '雨幕已关闭')
            return
        try:
            if self.rain_overlay is None:
                self.rain_overlay = DesktopRain(self.root, data['level'], data['strength'], self._rain_render_error)
            else:
                self.rain_overlay.configure(data['level'], data['strength'])
        except Exception as exc:
            self._rain_render_error(str(exc))
            return
        try:
            self.rain_music.start(RAIN_MUSIC_ASSET, data['volume'])
            self._rain_music_error = ''
        except Exception as exc:
            self._rain_music_error = str(exc)
        text = ('Boss血条已识别，雨幕正在下雨' if data['mode'] == 'Boss战自动' else '持续下雨中')
        if self._rain_music_error:
            text += '；雨爱未播放：'+self._rain_music_error
        elif self.rain_music.playing:
            text += '；雨爱正在循环播放'
        self.rain_status.set(text)

    def _rain_render_error(self, error):
        if self._boss_rain_watcher is not None:
            self._boss_rain_watcher.close()
            self._boss_rain_watcher = None
        if self.rain_overlay is not None:
            self.rain_overlay.close()
            self.rain_overlay = None
        self.rain_music.stop()
        self.rain_mode.set('关闭')
        self._refresh_rain_buttons()
        self.rain_status.set('雨幕未开启：'+error)

    def _save_connection_settings(self, *_arguments) -> None:
        data = {'target_mode': 'client', 'window_title': '自动', 'expected_resolution': '1920x1080',
                'adb_path': self.adb_path.get(), 'device_id': self.device_id.get()}
        try:
            temporary = CONNECTION_CONFIG.with_suffix('.tmp')
            temporary.write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding='utf-8')
            temporary.replace(CONNECTION_CONFIG)
        except OSError:
            self.status.set('连接设置未保存，请检查目录写入权限')
        if getattr(self, '_boss_rain_watcher', None) is not None:
            self._boss_rain_watcher.title = '自动'

    def _select_theme(self, theme_id: str) -> None:
        if theme_id in THEME_DEFINITIONS and not self._theme_pack_valid(theme_id):
            definition = THEME_DEFINITIONS[theme_id]
            source = filedialog.askopenfilename(
                title=f"选择{definition['name']}包",
                filetypes=[("wwbs 主题包", "*.wwbstheme"), ("所有文件", "*.*")],
                parent=self.root,
            )
            if not source:
                return
            source_path = Path(source)
            if not self._theme_pack_valid(theme_id, source_path):
                messagebox.showerror("主题包不可用", f"这个文件不是有效的{definition['name']}包。", parent=self.root)
                return
            target_path = Path(definition["pack"])
            target_path.parent.mkdir(parents=True, exist_ok=True)
            if source_path.resolve() != target_path.resolve():
                shutil.copy2(source_path, target_path)

        bound_pet_id = theme_id if theme_id in PET_DEFINITIONS else self.pet_id
        if theme_id == self.theme_id and bound_pet_id == self.pet_id:
            messagebox.showinfo("主题", "已经在使用这个主题了。", parent=self.root)
            return
        theme_settings = {}
        try:
            existing = json.loads(THEME_CONFIG.read_text(encoding="utf-8"))
            if isinstance(existing, dict):
                theme_settings.update(existing)
        except (OSError, ValueError, json.JSONDecodeError):
            pass
        theme_settings.update({"theme": theme_id, "explicit": True, "source": "theme-picker"})
        if getattr(self, "appearance_mode", None) in ("light", "dark"):
            theme_settings["appearance_mode"] = self.appearance_mode
        THEME_CONFIG.write_text(
            json.dumps(theme_settings, ensure_ascii=False), encoding="utf-8")
        if theme_id in PET_DEFINITIONS:
            PET_CONFIG.write_text(json.dumps({"pet": bound_pet_id}, ensure_ascii=False), encoding="utf-8")
        display_name = THEME_DEFINITIONS.get(theme_id, {}).get("name", "原版简约主题")
        binding_text = f"，并绑定{PET_DEFINITIONS[bound_pet_id]['name']}桌宠" if theme_id in PET_DEFINITIONS else ""
        if messagebox.askyesno("切换主题", f"已选择{display_name}{binding_text}。现在重启程序查看效果吗？", parent=self.root):
            self._restart_app()

    def _select_pet(self, pet_id: str) -> None:
        definition = PET_DEFINITIONS.get(pet_id)
        if definition is None or not Path(definition["frames"]).exists():
            messagebox.showerror("桌宠不可用", "桌宠动画资源不完整。", parent=self.root)
            return
        if pet_id == self.pet_id:
            messagebox.showinfo("桌宠", "已经在使用这款桌宠了。", parent=self.root)
            return
        PET_CONFIG.write_text(json.dumps({"pet": pet_id}, ensure_ascii=False), encoding="utf-8")
        if messagebox.askyesno("切换桌宠", f"已选择{definition['name']}桌宠，程序主题保持不变。现在重启程序查看效果吗？", parent=self.root):
            self._restart_app()

    def _restart_app(self) -> None:
        if getattr(sys, "frozen", False):
            command = [sys.executable]
        else:
            command = [sys.executable, str(Path(__file__).resolve())]
        subprocess.Popen(command, cwd=str(USER_SETTINGS_DIR),
                         env=dict(os.environ, PYINSTALLER_RESET_ENVIRONMENT='1'))
        self._close_app()

    @staticmethod
    def _elevated_launch_command(resume_launch=False) -> tuple[str, str]:
        if getattr(sys, "frozen", False):
            executable = sys.executable
            arguments = list(sys.argv[1:])
        else:
            executable = sys.executable
            arguments = [str(Path(__file__).resolve()), *sys.argv[1:]]
        if resume_launch:
            # A click on the launcher must survive elevation, even if the
            # current instance was originally started for a different task.
            arguments = ([] if getattr(sys, "frozen", False) else [str(Path(__file__).resolve())])
            arguments.extend(["--run", "launch_game"])
        if "--admin-restarted" not in arguments:
            arguments.append("--admin-restarted")
        return executable, subprocess.list2cmdline(arguments)

    def _request_admin_restart(self, log_message: str, *, resume_launch=False) -> bool:
        if is_running_as_admin() or self._admin_restart_requested:
            return False
        self._admin_restart_requested = True
        executable, parameters = self._elevated_launch_command(True) if resume_launch else self._elevated_launch_command()
        self._log(log_message)
        try:
            result = ctypes.windll.shell32.ShellExecuteW(
                None,
                "runas",
                executable,
                parameters or None,
                str(APP_DIR),
                1,
            )
        except Exception as exc:
            self._admin_restart_requested = False
            self._log(f"无法请求管理员权限：{exc}")
            return False
        if int(result) > 32:
            self.stop_event.set()
            self.root.after(120, self._close_app)
            return True
        self._admin_restart_requested = False
        self._log(f"管理员重启未获批准或启动失败（返回值 {int(result)}）。")
        return False

    def _restart_as_admin_after_error(self, error_text: str) -> bool:
        return self._request_admin_restart(
            "检测到任务执行失败且程序未使用管理员权限，正在请求管理员权限并自动重启。"
        )

    def _ensure_admin_for_real_run(self) -> bool:
        if self.dry_run.get() or is_running_as_admin():
            return True
        restarted = self._request_admin_restart(
            "真实任务开始前检测到程序未使用管理员权限，正在请求管理员权限并自动重启。"
        )
        if not restarted:
            messagebox.showerror(
                "需要管理员权限",
                "真实任务需要以管理员身份运行。请允许 Windows 权限请求后重试。",
                parent=self.root,
            )
        return False

    def _handle_task_failure(self, error_text: str) -> None:
        if self._restart_as_admin_after_error(error_text):
            return
        if is_running_as_admin() or not self._admin_restart_requested:
            self._show_task_error_feedback(error_text)

    def _build_log_tab(self) -> None:
        Label(self.log_tab, text="运行日志", font=("Microsoft YaHei UI", 13, "bold")).pack(anchor="w")
        log_shell, log_body = self._rounded_panel(self.log_tab, color=COLORS['panel'])
        log_shell.pack(fill=BOTH, expand=True, pady=8)
        log_scrollbar = self._thin_scrollbar(log_body, orient="vertical")
        self.log_text = Text(
            log_body,
            wrap="word",
            font=(MONO_FONT, 10),
            relief="solid",
            bd=1,
            yscrollcommand=log_scrollbar.set,
        )
        log_scrollbar.configure(command=self.log_text.yview)
        self.log_text.pack(side=LEFT, fill=BOTH, expand=True)
        log_scrollbar.pack(side=RIGHT, fill="y")
        actions = Frame(self.log_tab, bg=COLORS["panel"])
        actions.pack(fill=X)
        self._ui_button(actions, text="打开日志文件夹", command=self._open_log_directory).pack(side=LEFT)
        self._ui_button(actions, text="清空显示", command=lambda: self.log_text.delete("1.0", END)).pack(side=RIGHT)

    def _open_log_directory(self) -> None:
        try:
            self._log_directory.mkdir(parents=True, exist_ok=True)
            os.startfile(self._log_directory)
        except OSError as exc:
            messagebox.showerror("无法打开日志文件夹", str(exc), parent=self.root)

    def _show_startup_notice_once(self) -> None:
        if getattr(self, '_startup_notice_handled', False):
            return
        self._startup_notice_handled = True
        try:
            record = json.loads(UPDATE_NOTICE_CONFIG.read_text(encoding='utf-8'))
            seen = record.get('seen_versions', []) if isinstance(record, dict) else []
            if not isinstance(seen, list):
                seen = []
        except (OSError, ValueError):
            seen = []
        if APP_VERSION in seen:
            return
        seen = [version for version in seen if isinstance(version, str)]
        seen.append(APP_VERSION)
        try:
            UPDATE_NOTICE_CONFIG.write_text(json.dumps({'seen_versions': seen}, ensure_ascii=False), encoding='utf-8')
        except OSError as exc:
            self._log(f'无法保存首次公告状态：{exc}')
        worker = getattr(self, 'worker', None)
        if (worker is not None and worker.is_alive()) or getattr(self, '_preflight_running', False):
            self._log('任务已启动，跳过自动公告；可通过“更新公告”手动查看。')
            return
        self._show_update_notice()

    def _show_update_notice(self) -> None:
        messagebox.showinfo(
            f"wwbs {APP_VERSION} 更新公告",
            UPDATE_HISTORY[0][1],
            parent=self.root,
        )

    def _start_desktop_pet(self) -> None:
        if self.desktop_pet is not None:
            return
        persona = _active_persona(self)
        try:
            self.desktop_pet = DesktopPet(
                self.root,
                Path(self.pet_definition["frames"]),
                scale=(
                    float(self.pet_definition.get("scale", 1.15))
                    * self._normalize_pet_size_percent(self.pet_size.get())
                    / 100.0
                ),
                commands={
                    "diagnose": self._diagnose_runtime,
                    "chat": self._open_cartethyia_chat,
                    "chat_history": self._show_pet_chat_history,
                    "run_rewards": lambda: self._start_enabled_real(15, require_confirmation=False),
                    "run_daily": lambda: self._start_daily_routine(require_confirmation=False),
                    "run_4c_custom": self._start_custom_4c,
                    "stop_task": self._stop,
                    **({"interact": persona.observe} if persona else {}),
                    **{
                        f"pet_size_{percent}": lambda value=percent: self._set_pet_size_percent(value)
                        for percent in (70, 85, 100, 115, 130, 150)
                    },
                },
                pet_name=self.pet_name,
                app_version=APP_VERSION,
                app_icon=APP_ICON,
                idle_line_factory=persona.idle if persona else self.pet_definition["idle_line"],
                allow_generated_speech=(
                    lambda: not self._agent_chat_busy and not getattr(self, "_pet_chat_dialog_open", False)
                    and self.desktop_pet is not None and not self.desktop_pet.working
                    and (self.pet_id != "orange" or persona.can_interrupt())
                ) if persona else (lambda: not self.cartethyia_agent_enabled.get()),
                bubble_palette=self.pet_definition["bubble_palette"],
                look_spritesheet=self.pet_definition.get("look_spritesheet"),
                alpha_cutoff=self.pet_definition.get("alpha_cutoff"),
                look_enabled=(
                    bool(self.pet_look_enabled.get())
                    if self.pet_supports_look_controls
                    else False
                ),
                auto_jump_enabled=(
                    bool(self.pet_auto_jump_enabled.get())
                    if self.pet_supports_look_controls
                    else None
                ),
                forward_jump_enabled=self.pet_supports_look_controls,
                visible=self.pet_visible,
                on_visibility_changed=self._save_pet_visibility,
                on_look_enabled_changed=self._save_pet_look_from_menu,
                on_auto_jump_enabled_changed=self._save_pet_auto_jump_from_menu,
                speak_on_interact=self.pet_id in {"jingran", "xiuan", "orange"},
                chatter_delay_range=(90000, 160000) if persona else ((12000, 24000) if self.pet_id == "jingran" else None),
            )
            self._log(f"{self.pet_name}已启动：拖动移动，双击互动，右键执行功能或运行诊断。")
            welcome_factory = self.pet_definition.get("welcome_dialogue")
            if persona is not None and self.pet_visible:
                self.root.after(420, self._show_persona_welcome)
            elif persona is None and callable(welcome_factory) and not self.cartethyia_agent_enabled.get():
                welcome = welcome_factory()
                self.root.after(
                    420,
                    lambda: self._pet_feedback(
                        str(getattr(welcome, "action", "waving")),
                        str(getattr(welcome, "text", welcome)),
                        4800,
                    ),
                )
        except Exception as exc:
            self._log(f"{self.pet_name}启动失败：{exc}")

    def _show_persona_welcome(self) -> None:
        if self.desktop_pet is None or not self.desktop_pet.visible or self.desktop_pet.working:
            return
        welcome = _active_persona(self).welcome()
        self._pet_feedback(welcome.action, welcome.text, 5400)

    def _toggle_desktop_pet(self) -> None:
        if self.desktop_pet is None:
            self._save_pet_visibility(True)
            self._start_desktop_pet()
        elif self.desktop_pet.window.winfo_exists():
            self.desktop_pet.toggle_visible()

    def _play_pet(self, state: str) -> None:
        if self.desktop_pet is None:
            self._start_desktop_pet()
        if self.desktop_pet is not None:
            self.desktop_pet.play(state)

    def _set_pet_working(self, working: bool) -> None:
        if self.desktop_pet is not None:
            self.desktop_pet.set_working(working)

    def _pet_feedback(self, state: str, message: str, duration: int = 3200) -> None:
        if self.desktop_pet is None:
            self._start_desktop_pet()
        if self.desktop_pet is not None:
            self.desktop_pet.play(state)
            self.desktop_pet.say(message, duration)

    def _event_line(self, event: str, **values: str) -> str:
        return self.pet_definition["event_line"](event, **values)

    def _show_task_error_feedback(self, error_text: str) -> None:
        detail = self._friendly_runtime_error(error_text)
        self._pet_feedback("failed", self._event_line("diagnose_error", detail=detail), 5200)
        if self._task_with_action(getattr(self, "_last_started_tasks", ()), "second_solaris"):
            self._log(f"第二索拉任务停止，正在检查活动画面：{detail}")
        elif self._task_with_action(getattr(self, "_last_started_tasks", ()), "daily_routine"):
            self._log(f"一键日常已停止，正在检查当前游戏画面：{detail}")
        else:
            self._log(f"自动周本启动条件未满足，已快速报告并进入后台诊断：{detail}")
        self._diagnose_runtime(announce=False)

    @staticmethod
    def _friendly_runtime_error(error_text: str) -> str:
        if any(text in error_text for text in ("未找到模板", "识别超时", "无法确认", "周常模板流程无法继续")):
            return f"当前画面没有匹配到任务需要的按钮或界面。{error_text} 可查看诊断截图，确认游戏停留在哪个页面。"
        if "模板不存在" in error_text or "模板组不存在" in error_text:
            return f"任务需要的模板文件不完整。{error_text}"
        if "等比例缩放" in error_text:
            return f"游戏窗口比例不符合模板基准。{error_text}"
        return error_text

    def _diagnose_runtime(self, announce: bool = True) -> None:
        if announce:
            self._pet_feedback("review", self._event_line("diagnose_start"), 3000)
        mode = "client"
        window_title = "自动"
        expected_resolution = "1920x1080"
        adb_path = self.adb_path.get()
        device_id = self.device_id.get()
        config_path = Path(self.config_path.get())
        task_count = len(self.tasks)
        enabled_tasks = [task for task in self.tasks if task.enabled]
        due_tasks = [task for task in enabled_tasks if self._is_due(task)]
        worker_running = bool(self.worker and self.worker.is_alive())
        last_started_tasks = list(getattr(self, "_last_started_tasks", []))
        last_started_at = float(getattr(self, "_last_task_started_at", 0.0))
        use_recent_task = bool(last_started_tasks) and (
            worker_running or time.monotonic() - last_started_at <= 300.0
        )
        diagnostic_tasks = last_started_tasks if use_recent_task else due_tasks
        combat_task = self._task_with_action(diagnostic_tasks, "combat_4c")
        navigation_task = None if combat_task is not None else self._task_with_action(
            diagnostic_tasks,
            "move_to_visual_target",
        )
        diagnostic_task = combat_task or navigation_task or (diagnostic_tasks[0] if diagnostic_tasks else None)
        template_dir = self._template_group_dir(
            self._task_template_group(diagnostic_task) if diagnostic_task is not None else DEFAULT_GROUP_KEY
        )

        def work() -> None:
            findings: list[tuple[str, str]] = []

            if diagnostic_task is not None:
                findings.append(("ok", f"本次诊断对象：{diagnostic_task.name}。"))

            try:
                is_admin = bool(ctypes.windll.shell32.IsUserAnAdmin())
            except Exception:
                is_admin = False
            if is_admin:
                findings.append(("ok", "程序已使用管理员权限运行。"))
            else:
                findings.append(("warning", "程序没有以管理员身份运行，鼠标点击可能会被游戏拦截。"))

            if config_path.exists():
                try:
                    configured_tasks = ConfigStore(config_path).load()
                    findings.append(("ok", f"任务配置可读取，共 {len(configured_tasks)} 个任务。"))
                except Exception as exc:
                    findings.append(("error", f"任务配置读取失败：{exc}"))
            else:
                findings.append(("error", f"任务配置不存在：{config_path}"))

            template_count = len(list(template_dir.glob("*.png"))) if template_dir.exists() else 0
            if template_count:
                findings.append(("ok", f"当前模板组有 {template_count} 张模板。"))
            else:
                findings.append(("error", f"当前模板组没有可用 PNG 模板：{template_dir}"))

            if task_count:
                findings.append(("ok", f"程序内已加载 {task_count} 个任务。"))
            else:
                findings.append(("error", "程序内没有加载任何任务。"))
            if task_count and not enabled_tasks:
                findings.append(("error", "当前没有启用的自动周本任务。请先在任务列表中启用至少一项。"))
            elif enabled_tasks and not due_tasks:
                findings.append(
                    (
                        "error",
                        "今天没有符合执行日条件的启用任务。请检查任务的执行日设置。",
                    )
                )
            elif due_tasks:
                findings.append(("ok", f"今天有 {len(due_tasks)} 个启用任务符合执行条件。"))
            if worker_running:
                findings.append(("warning", "当前已有任务线程正在运行，不需要重复启动。"))

            try:
                if mode == "adb":
                    output = AdbClient(adb_path, device_id).devices()
                    connected = [line for line in output.splitlines()[1:] if line.strip().endswith("device")]
                    if connected:
                        findings.append(("ok", f"ADB 已连接 {len(connected)} 台设备。"))
                    else:
                        findings.append(("error", "ADB 没有发现可用设备。"))
                else:
                    resolution_text = expected_resolution.strip().lower().replace("×", "x")
                    if resolution_text:
                        width_text, height_text = resolution_text.split("x", 1)
                        base_size = (int(width_text), int(height_text))
                    else:
                        base_size = None
                    controller = ClientWindowController(window_title, base_size)
                    connection_message = controller.connect()
                    findings.append(("ok", connection_message + "。"))
                    resolution_notice = getattr(controller, 'resolution_notice', '')
                    if isinstance(resolution_notice, str) and resolution_notice:
                        findings.append(('warning', resolution_notice))
                        self._warn_nonstandard_resolution(controller)
                    findings.extend(display_findings(read_game_display(controller.hwnd)))
                    preview = APP_DIR / "_diagnostic_preview.png"
                    recent_runtime_preview = APP_DIR / "_runtime_screenshot.png"
                    can_reuse_runtime_preview = (
                        recent_runtime_preview.exists()
                        and time.time() - recent_runtime_preview.stat().st_mtime <= 12.0
                    )
                    if can_reuse_runtime_preview:
                        shutil.copy2(recent_runtime_preview, preview)
                        with Image.open(preview) as captured:
                            capture_size = captured.size
                        capture_method = "复用刚才的任务截图"
                    else:
                        capture_method = controller.screencap(preview)
                        capture_size = controller.last_capture_size or controller.client_size()
                    findings.append(("ok", f"游戏截图成功：{capture_size[0]}x{capture_size[1]}，方式 {capture_method}。"))
                    # Keep the captured image visible even if a later template check fails.
                    self.root.after(0, lambda path=preview: self._show_preview(path, "诊断截图"))
                    if combat_task is not None:
                        required_templates = (
                            "absorb_prompt_dark.png",
                            "absorb_prompt.png",
                            "restart_challenge.png",
                        )
                        missing = [name for name in required_templates if not (template_dir / name).exists()]
                        if missing:
                            findings.append(("error", f"4C刷取模板不完整：{', '.join(missing)}。"))
                        health_ratio = TaskRunner._boss_health_ratio(preview)
                        name_ratio = TaskRunner._boss_name_ratio(preview)
                        bar_track_score = TaskRunner._boss_bar_track_score(preview)
                        if bar_track_score >= 0.18:
                            findings.append(
                                (
                                    "ok",
                                    f"已识别到4C首领血条轨道：名字 {name_ratio:.3f}，"
                                    f"轨道 {bar_track_score:.3f}，血量色彩 {health_ratio:.3f}。",
                                )
                            )
                        else:
                            findings.append(
                                ("warning", "当前截图未识别到首领血条轨道，可能处于大招或镜头动画；单张截图不能判断战斗结束。")
                            )
                    elif self._task_with_action(diagnostic_tasks, "forgery_challenge") is not None:
                        from tasks.guide_challenges import forgery_category
                        category = (forgery_category(preview)
                                    if TaskRunner._guide_material_page_present(preview) else None)
                        if category is not None:
                            status = '已选中，正在等待关卡列表。' if category[1] else '已定位，等待点击。'
                            findings.append(('ok', f'素材获取页面中的凝素领域{status}'))
                        else:
                            findings.append(('info', '当前画面未显示素材获取页面的凝素领域入口。'))
                    elif self._task_with_action(diagnostic_tasks, "second_solaris") is not None:
                        from tasks.second_solaris import diagnose_activity
                        findings.append(diagnose_activity(preview))
                    elif self._task_with_action(diagnostic_tasks, "daily_routine") is not None:
                        required = [
                            "activity_full.png", "battle_timer_clock.png", "reward_prompt.png",
                            "guide_battle_tab.png", "guide_tacet_section.png", "guide_material_title.png",
                        ]
                        missing = [name for name in required if not (TEMPLATES_DIR / "daily" / name).exists()]
                        if not (TEMPLATES_DIR / DIAGNOSTIC_START_TEMPLATE).exists():
                            missing.append("../" + DIAGNOSTIC_START_TEMPLATE)
                        if missing:
                            findings.append(("error", f"日常与衔接周常模板不完整：{', '.join(missing)}。"))
                        else:
                            findings.append(("ok", "日常与衔接周常模板齐全；日常从大世界开始，运行中无需匹配周常起始界面。"))
                        from tasks.weekly_rewards import WeeklyRewardsVision
                        weekly_status = WeeklyRewardsVision(TEMPLATES_DIR/'weekly').guide_status(preview)
                        if weekly_status == 'completed':
                            findings.append(('ok', '任务完成：周常已完成'))
                        elif weekly_status == 'pending':
                            findings.append(('info', '周常尚未完成，一键日常将继续执行周常。'))
                        elif TaskRunner._daily_activity_page_present(preview):
                            from tasks.daily_activity import activity_counter_full
                            if activity_counter_full(preview,TEMPLATES_DIR/'daily'/'activity_full.png'):
                                findings.append(('ok', '当前活跃度已达到100，一键日常将检查周常进度。'))
                            else:
                                findings.append(('info','当前活跃度数字尚未确认；正常日常流程的奖励领取不会被数字识别结果阻止。'))
                    elif navigation_task is not None:
                        navigation_step = next(
                            step for step in navigation_task.steps if step.action == "move_to_visual_target"
                        )
                        required_templates = [
                            name
                            for task_step in navigation_task.steps
                            for name in ([task_step.template] if task_step.template else []) + task_step.templates
                        ]
                        missing = [name for name in required_templates if not (template_dir / name).exists()]
                        if missing:
                            findings.append(("error", f"群声共振模拟域模板不完整：{', '.join(missing)}。"))
                        else:
                            matcher = TemplateMatcher(template_dir)
                            try:
                                prompt = matcher.find_fast(
                                    preview,
                                    navigation_step.template,
                                    threshold=max(0.70, navigation_step.threshold),
                                    scale=controller.scale,
                                )
                                findings.append(("ok", f"已经出现守岸人交互提示，相似度 {prompt.score:.3f}。"))
                            except Exception:
                                candidates = [
                                    matcher.find(preview, name, -1.0, [controller.scale])
                                    for name in navigation_step.templates
                                ]
                                best = max(candidates, key=lambda item: item.score)
                                if best.score >= navigation_step.threshold:
                                    findings.append(("ok", f"已定位到蓝色守岸人，相似度 {best.score:.3f}，可以开始靠近。"))
                                else:
                                    findings.append(("error", "当前画面没有定位到蓝色守岸人，请让角色和守岸人同时出现在画面中。"))
                    else:
                        from tasks.weekly_150 import TEMPLATES_DIR as weekly_templates
                        from tasks.weekly_matcher_150 import TemplateMatcher as Weekly150Matcher
                        from tasks.weekly_runtime_150 import weekly_neighbor_names
                        anchor = getattr(self, '_last_weekly_template', None) or 'menu2.png'
                        names = weekly_neighbor_names(anchor)
                        findings.append(('info', f'按最后执行位置{anchor}复核前后各2个模板：'+', '.join(names)))
                        matched = []
                        matcher = Weekly150Matcher(weekly_templates)
                        for name in names:
                            try:
                                match = matcher.find(preview, name, .82, [controller.scale])
                                matched.append(f'{name}（{match.score:.3f}）')
                            except RuntimeError:
                                pass
                        if matched:
                            findings.append(('ok', '当前画面识别到：'+', '.join(matched)+'；按当前状态复核接续，不再仅检查menu1。'))
                        else:
                            findings.append(('warning', '当前及前后相邻模板均未确认，保留截图供检查。'))
            except Exception as exc:
                error_text = str(exc)
                if "等比例缩放" in error_text:
                    findings.append(("error", f"游戏窗口比例不对：{error_text}"))
                elif mode == "adb":
                    findings.append(("error", f"ADB 检查失败：{error_text}"))
                else:
                    findings.append(("error", f"游戏窗口检查失败：{error_text}"))

            if not any(FILTER_GUIDANCE in message for _, message in findings):
                findings.append(("info", FILTER_GUIDANCE))
            self._log(f"=== {self.pet_name}运行诊断（{APP_VERSION}） ===")
            icons = {"ok": "[正常]", "warning": "[注意]", "error": "[问题]", "info": "[提示]"}
            for level, message in findings:
                self._log(f"{icons[level]} {message}")
            self._log("=== 诊断结束 ===")

            errors = [message for level, message in findings if level == "error"]
            warnings = [message for level, message in findings if level == "warning"]
            if errors:
                primary = errors[0]
                self.root.after(
                    0,
                    lambda text=primary: self._pet_feedback(
                        "failed",
                        self._event_line("diagnose_error", detail=text),
                        6200,
                    ),
                )
            elif warnings:
                primary = warnings[0]
                self.root.after(
                    0,
                    lambda text=primary: self._pet_feedback(
                        "waiting",
                        self._event_line("diagnose_warning", detail=text),
                        6200,
                    ),
                )
            else:
                self.root.after(
                    0,
                    lambda: self._pet_feedback(
                        "waving",
                        self._event_line("diagnose_ok"),
                        4600,
                    ),
                )

        threading.Thread(target=work, daemon=True).start()

    def _close_app(self) -> None:
        if getattr(self, '_hotkey_shutdown', None) is not None:
            self._hotkey_shutdown.set()
        self._request_stop_now()
        overlay = getattr(self, "_rotation_overlay", None)
        if overlay is not None:
            overlay.close()
        if getattr(self, '_boss_rain_watcher', None) is not None:
            self._boss_rain_watcher.close()
        if getattr(self, 'rain_overlay', None) is not None:
            self.rain_overlay.close()
        if getattr(self, 'rain_music', None) is not None:
            self.rain_music.stop()
        if getattr(self, '_settings_scan_cancel', None) is not None:
            self._settings_scan_cancel.set()
        if getattr(self, '_update_cancelled', None) is not None:
            self._update_cancelled.set()
        self.stop_event.set()
        self.sillytavern_bridge.stop()
        if self.pet_id == "aemeath":
            record_aemeath_departure()
        if _active_persona(self) is not None:
            _active_persona(self).depart()
        if self._hotkey_poll_job is not None:
            try:
                self.root.after_cancel(self._hotkey_poll_job)
            except Exception:
                pass
            self._hotkey_poll_job = None
        if self._hotkey_thread_id is not None:
            try:
                ctypes.windll.user32.PostThreadMessageW(self._hotkey_thread_id, WM_QUIT, 0, 0)
            except Exception:
                pass
        if self.desktop_pet is not None:
            self.desktop_pet.close()
        self.root.destroy()

    def _request_stop_now(self):
        """Thread-safe: never wait for Tk, screenshots, a hold, or a worker join."""
        self._manual_stop_requested = True
        self.stop_event.set()
        runner = getattr(self, '_active_runner', None)
        if runner is not None:
            runner._combat_input_cancel.set()
            idle = getattr(runner, '_rotation_idle_worker', None)
            if idle is not None:
                idle.pause_event.set()
        controller = getattr(self, '_active_controller', None)
        if controller is not None and callable(getattr(controller, 'emergency_stop', None)):
            try:
                controller.emergency_stop()
            except (OSError, RuntimeError):
                pass

    def _publish_hotkey_press(self):
        worker = getattr(self, 'worker', None)
        if worker is not None and worker.is_alive():
            self._request_stop_now()
            self._hotkey_stop_only.set()
        self._hotkey_triggered.set()

    def _load_task_hotkeys(self):
        try:
            settings = json.loads(APP_SETTINGS_CONFIG.read_text(encoding="utf-8"))
            labels = tuple(settings.get("task_hotkeys", HOTKEY_DEFAULTS))
            bindings = tuple(parse_task_hotkey(label) for label in labels)
            if len(bindings) != 3 or len(set(bindings)) != 3:
                raise ValueError
            self._task_hotkey_target = settings.get("task_hotkey_target", "daily")
        except (OSError, ValueError, AttributeError, TypeError):
            labels = HOTKEY_DEFAULTS
            bindings = tuple(map(parse_task_hotkey, labels))
            self._task_hotkey_target = "daily"
        self._task_hotkey_labels = labels
        self._task_hotkey_bindings = bindings
        self._task_hotkey_events = queue.SimpleQueue()

    def _build_task_hotkey_settings(self):
        if not hasattr(self, "_task_hotkey_labels"):
            self._load_task_hotkeys()
        box = self._card_body(self.settings_tab)
        box.pack(fill=X, pady=(0, 14))
        Label(box, text="全局快捷键", bg=COLORS["panel_alt"], font=(FONT_FAMILY, 11, "bold")).pack(anchor="w")
        self._task_hotkey_fields = []
        for label, value in zip(("停止／重跑上次任务", "运行指定快捷任务", "开启／停止自动战斗"), self._task_hotkey_labels):
            row = Frame(box, bg=COLORS["panel_alt"])
            row.pack(fill=X, pady=(6, 0))
            Label(row, text=label, width=17, anchor="w", bg=COLORS["panel_alt"]).pack(side=LEFT)
            field = StringVar(master=self.root, value=value)
            self._task_hotkey_fields.append(field)
            entry = Entry(row, textvariable=field, width=24, state="readonly", cursor="hand2",
                          readonlybackground=COLORS["panel"], fg=COLORS["text"])
            entry.pack(side=LEFT)
            index = len(self._task_hotkey_fields) - 1
            entry.bind("<Button-1>", lambda e, i=index: self._record_hotkey(e.widget, i))
            entry.bind("<KeyPress>", self._capture_hotkey)
            entry.bind("<KeyRelease>", self._release_hotkey)
            for event in ("<FocusOut>", "<Unmap>", "<Destroy>"):
                entry.bind(event, lambda e: self._cancel_hotkey(e.widget))
        Label(box, text="点击后按下快捷键，松开自动保存，Esc 取消。", fg=COLORS["muted"],
              bg=COLORS["panel_alt"]).pack(anchor="w", pady=(5, 0))
        tasks = getattr(self, "_quick_task_commands", {})
        self._task_hotkey_choices = {title: key for key, (title, _) in tasks.items()}
        if self._task_hotkey_target not in tasks:
            self._task_hotkey_target = "daily"
        current = tasks.get(self._task_hotkey_target, ("", None))[0]
        self._task_hotkey_selection = ttk.Combobox(box, state="readonly", values=tuple(self._task_hotkey_choices))
        self._task_hotkey_selection.set(current)
        self._task_hotkey_selection.pack(anchor="w", pady=6)
        self._task_hotkey_selection.bind("<<ComboboxSelected>>", lambda e: self._save_task_hotkeys())
        self._task_hotkey_selection.bind("<ButtonPress-1>", lambda e: self._cancel_hotkey(), add="+")

    def _record_hotkey(self, widget, index):
        self._cancel_hotkey()
        widget.focus_set()
        self._recording_hotkey = (widget, index)
        self._recorded_key = None
        self._task_hotkey_fields[index].set("请按下快捷键…")
        return "break"

    def _cancel_hotkey(self, widget=None):
        recording = getattr(self, "_recording_hotkey", None)
        if recording and (widget is None or widget == recording[0]):
            index = recording[1]
            self._recording_hotkey = None
            self._task_hotkey_fields[index].set(self._task_hotkey_labels[index])

    def _capture_hotkey(self, event):
        recording = getattr(self, "_recording_hotkey", None)
        if not recording or event.widget != recording[0]:
            return
        if event.keycode == 0x1B:
            self._cancel_hotkey()
            return "break"
        if self._recorded_key is not None:
            return "break"
        down = ctypes.windll.user32.GetKeyState
        parts = [name.title() for name, (_, vk) in HOTKEY_MODIFIERS.items()
                 if down(vk) & 0x8000 or (vk == 0x5B and down(0x5C) & 0x8000)]
        key = next((name for name, vk in HOTKEY_KEYS.items() if vk == event.keycode), None)
        if key:
            parts.append(key)
            self._recorded_key = event.keycode
        self._task_hotkey_fields[recording[1]].set(" + ".join(parts) or "请按字母、数字或功能键")
        return "break"

    def _release_hotkey(self, event):
        recording = getattr(self, "_recording_hotkey", None)
        if not recording or event.widget != recording[0]:
            return
        if self._recorded_key == event.keycode:
            index = recording[1]
            try:
                self._save_task_hotkeys(index)
            finally:
                self._cancel_hotkey(event.widget)
        elif self._recorded_key is None:
            self._task_hotkey_fields[recording[1]].set("请按下快捷键…")
        return "break"

    def _save_task_hotkeys(self, changed=None):
        labels = tuple(field.get().strip() for field in self._task_hotkey_fields)
        try:
            bindings = tuple(map(parse_task_hotkey, labels))
            if len(set(bindings)) != len(bindings):
                raise ValueError("三个快捷键不能使用同一组合。")
            if changed is not None and bindings[changed] != self._task_hotkey_bindings[changed]:
                user32 = ctypes.windll.user32
                if not user32.RegisterHotKey(None, STOP_HOTKEY_ID + 4, *bindings[changed]):
                    raise ValueError(f"{labels[changed]} 已被占用或被系统保留，请换一个快捷键。")
                user32.UnregisterHotKey(None, STOP_HOTKEY_ID + 4)
            target = self._task_hotkey_choices.get(self._task_hotkey_selection.get())
            if target is None:
                raise ValueError("请在下拉框中选择要运行的快捷任务。")
            try:
                settings = json.loads(APP_SETTINGS_CONFIG.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                settings = {}
            if not isinstance(settings, dict):
                settings = {}
            settings.update(task_hotkeys=labels, task_hotkey_target=target)
            APP_SETTINGS_CONFIG.write_text(json.dumps(settings, ensure_ascii=False, indent=2), encoding="utf-8")
        except (OSError, ValueError) as error:
            messagebox.showerror("全局快捷键", str(error), parent=self.root)
            return
        self._task_hotkey_target = target
        self._task_hotkey_labels = labels
        self._task_hotkey_bindings = bindings
        self._log("已保存全局快捷键。")

    def _start_stop_hotkey(self) -> None:
        self._hotkey_listener_active = True

        def listen():
            user32 = ctypes.windll.user32
            self._hotkey_thread_id = int(ctypes.windll.kernel32.GetCurrentThreadId())
            bindings = ()
            registered = set()
            was_down = False
            message = wintypes.MSG()
            try:
                while not self._hotkey_shutdown.is_set():
                    desired = () if getattr(self, "_recording_hotkey", None) else self._task_hotkey_bindings
                    if bindings != desired:
                        for index in registered:
                            user32.UnregisterHotKey(None, STOP_HOTKEY_ID + index)
                        while user32.PeekMessageW(ctypes.byref(message), None, WM_HOTKEY, WM_HOTKEY, 1):
                            pass
                        bindings = desired
                        registered = {
                            index for index, (mods, key) in enumerate(bindings)
                            if user32.RegisterHotKey(None, STOP_HOTKEY_ID + index, mods | MOD_NOREPEAT, key)
                        }
                        self._hotkey_registered = 0 in registered
                        if len(registered) != len(bindings):
                            self._task_hotkey_events.put(("conflict", tuple(sorted(set(range(3)) - registered))))
                        self._hotkey_ready.set()
                        was_down = self._stop_hotkey_is_down()
                    while user32.PeekMessageW(ctypes.byref(message), None, 0, 0, 1):
                        if message.message == WM_QUIT:
                            return
                        index = message.wParam - STOP_HOTKEY_ID
                        if message.message == WM_HOTKEY and index in registered and not getattr(self, "_recording_hotkey", None):
                            if index == 0:
                                self._publish_hotkey_press()
                            else:
                                self._task_hotkey_events.put(("task", index))
                    if 0 not in registered:
                        down = self._stop_hotkey_is_down()
                        if down and not was_down:
                            self._publish_hotkey_press()
                        was_down = down
                    self._hotkey_shutdown.wait(.015)
            finally:
                self._hotkey_listener_active = False
                for index in registered:
                    user32.UnregisterHotKey(None, STOP_HOTKEY_ID + index)

        threading.Thread(target=listen, name='wwbs-task-hotkey', daemon=True).start()
        self._hotkey_poll_job = self.root.after(25, self._poll_stop_hotkey)

    def _run_task_hotkey(self, index):
        if self.worker is not None and self.worker.is_alive():
            tasks = getattr(self, "_last_started_tasks", ())
            if (index == 2 and len(tasks) == 1 and self._task_with_action(tasks, "tower_challenge")
                    and not self.stop_event.is_set()):
                self._stop()
            return
        modal = getattr(self, "_settings_import_window", None)
        if getattr(self, "_update_installing", False) or (modal is not None and modal.winfo_exists()):
            return
        key = "tower" if index == 2 else self._task_hotkey_target
        task = self._quick_task_commands.get(key)
        if task:
            task[1]()

    def _poll_stop_hotkey(self) -> None:
        self._hotkey_poll_job = None
        if self._hotkey_ready.is_set() and not self._hotkey_status_reported:
            self._hotkey_status_reported = True
            if self._hotkey_registered:
                self._log(f"全局快捷键已启用：{self._task_hotkey_labels[0]}（运行时停止，空闲时重跑上次任务）")
            else:
                self._log("停止快捷键注册失败，已启用按键检测。")
        registered_trigger = self._hotkey_triggered.is_set()
        if registered_trigger:
            self._hotkey_triggered.clear()
        key_down = self._stop_hotkey_is_down()
        async_trigger = key_down and not self._hotkey_was_down and not getattr(self, '_hotkey_listener_active', False)
        self._hotkey_was_down = key_down
        if (registered_trigger or async_trigger) and not getattr(self, "_recording_hotkey", None):
            self._stop_from_hotkey()
        events = getattr(self, "_task_hotkey_events", None)
        if events is not None:
            while not events.empty():
                action, value = events.get_nowait()
                if action == "task":
                    if not getattr(self, "_recording_hotkey", None):
                        self._run_task_hotkey(value)
                else:
                    labels = "、".join(self._task_hotkey_labels[index] for index in value)
                    self._log(f"以下快捷键注册失败，可能已被其他应用占用：{labels}")
        if self.root.winfo_exists():
            self._hotkey_poll_job = self.root.after(25, self._poll_stop_hotkey)

    def _stop_from_hotkey(self) -> None:
        now = time.monotonic()
        stop_only = getattr(self, '_hotkey_stop_only', None)
        forced_stop = stop_only is not None and stop_only.is_set()
        if forced_stop:
            stop_only.clear()
        worker = getattr(self, 'worker', None)
        running = worker is not None and worker.is_alive()
        if now-getattr(self, '_last_hotkey_stop_at', 0.) < .5:
            if forced_stop or running:
                self._request_stop_now()
            return
        self._last_hotkey_stop_at = now
        if forced_stop or running:
            self._stop()
            return
        modal = getattr(self, '_settings_import_window', None)
        if (modal is not None and modal.winfo_exists()) or getattr(self, '_update_installing', False):
            self._log('请先完成或取消设置导入／更新，再用快捷键重跑任务。')
            return
        tasks = copy.deepcopy(getattr(self, '_last_started_tasks', []))
        if not tasks:
            self._log('当前没有上次任务；先在快捷任务中运行一次，之后可用快捷键重跑。')
            return
        options = getattr(self, '_last_job_options', {})
        self.max_cycles = options.get('max_cycles')
        if 'dry_run' in options:
            self.dry_run.set(options['dry_run'])
        if options.get('daily_zone') and hasattr(self, 'daily_zone'):
            self.daily_zone.set(options['daily_zone'])
        if 'boss_challenge' in options:
            self._boss_challenge_run = copy.deepcopy(options['boss_challenge'])
        self._log('快捷键重新运行上次任务：'+'、'.join(task.name for task in tasks))
        self._start_worker(tasks)

    def _stop_hotkey_is_down(self) -> bool:
        if getattr(self, "_recording_hotkey", None):
            return False
        try:
            get_key = ctypes.windll.user32.GetAsyncKeyState
            mask, key = self._task_hotkey_bindings[0]
            modifiers = sum(bit for bit, vk in HOTKEY_MODIFIERS.values()
                            if get_key(vk) & 0x8000 or (vk == 0x5B and get_key(0x5C) & 0x8000))
            return modifiers == mask and bool(get_key(key) & 0x8000)
        except (AttributeError, OSError):
            return False

    def _close_nonblocking_notice(self) -> None:
        window = getattr(self, "_active_notice_window", None)
        self._active_notice_window = None
        if window is not None:
            try:
                if window.winfo_exists():
                    window.destroy()
            except TclError:
                pass

    def _show_nonblocking_notice(self, title: str, message: str) -> None:
        """Show a completion notice without blocking Tk's event loop or hotkeys."""
        self._close_nonblocking_notice()
        window = Toplevel(self.root)
        self._active_notice_window = window
        window.title(title)
        window.resizable(False, False)
        window.transient(self.root)
        if APP_ICON.exists():
            try:
                window.iconbitmap(str(APP_ICON))
            except Exception:
                pass
        try:
            window.attributes("-topmost", True)
        except TclError:
            pass
        container = Frame(window, padx=24, pady=18, bg=COLORS["panel"])
        container.pack(fill=BOTH, expand=True)
        Label(
            container,
            text=message,
            font=(FONT_FAMILY, 11),
            fg=COLORS["text"],
            bg=COLORS["panel"],
            wraplength=380,
            justify=LEFT,
        ).pack(anchor="w", pady=(0, 14))
        self._ui_button(container, text="确定", command=self._close_nonblocking_notice, width=10).pack(anchor="e")
        window.bind("<Escape>", lambda _event: self._close_nonblocking_notice())
        window.bind("<Return>", lambda _event: self._close_nonblocking_notice())
        window.protocol("WM_DELETE_WINDOW", self._close_nonblocking_notice)
        window.update_idletasks()
        x = max(0, (window.winfo_screenwidth() - window.winfo_width()) // 2)
        y = max(0, (window.winfo_screenheight() - window.winfo_height()) // 2)
        window.geometry(f"{x:+d}{y:+d}")

    def _show_about(self) -> None:
        window = Toplevel(self.root)
        window.title("关于 wwbs")
        window.minsize(500, 300)
        window.resizable(False, False)
        window.transient(self.root)
        window.grab_set()
        if APP_ICON.exists():
            window.iconbitmap(str(APP_ICON))

        container = Frame(window, padx=28, pady=24, bg=COLORS["panel"])
        container.pack(fill=BOTH, expand=True)
        Label(
            container,
            text="wwbs",
            font=(FONT_FAMILY, 22, "bold"),
            fg=COLORS["text"],
            bg=COLORS["panel"],
        ).pack(anchor="w")
        Label(
            container,
            text=f"版本号：{APP_VERSION}",
            font=(FONT_FAMILY, 11),
            fg=COLORS["muted"],
            bg=COLORS["panel"],
        ).pack(anchor="w", pady=(4, 20))

        self._ui_button(
            container,
            text="打开 B 站视频",
            command=lambda: self._open_external_link(ABOUT_BILIBILI_URL),
        ).pack(fill=X, pady=(0, 10))
        self._ui_button(
            container,
            text="打开 GitHub",
            command=lambda: self._open_external_link(ABOUT_GITHUB_URL),
        ).pack(fill=X)
        guide = Frame(container, bg=COLORS["panel_alt"], padx=14, pady=12)
        guide.pack(fill=X, pady=(16,0))
        Label(guide, text="使用教程与 bug 反馈", font=(FONT_FAMILY,12,"bold"),
              bg=COLORS["panel_alt"], fg=COLORS["text"]).pack(anchor="w",pady=(0,6))
        for label,url in (
            ("【腾讯文档】说明指南", "https://docs.qq.com/doc/DR0pzUmVkQmpRTGJY"),
            ("【腾讯文档】常见问题与解答，up有空会经常看的", "https://docs.qq.com/sheet/DR0ROZFRrQXB2cVNp?tab=BB08J2"),
        ):
            self._ui_button(guide, text=label, command=lambda link=url:self._open_external_link(link)).pack(fill=X,pady=3)
        Label(guide,text="手机端使用腾讯文档，红圈可查看目录\n电脑端直接翻目录即可\n有问题即时联系 @ZSAP",
              justify=LEFT,bg=COLORS["panel_alt"],fg=COLORS["text"],font=(FONT_FAMILY,10)).pack(anchor="w",pady=(7,0))
        self._ui_button(container, text="关闭", command=window.destroy).pack(anchor="e", pady=(20, 0))

    def _open_external_link(self, url: str) -> None:
        try:
            if not webbrowser.open(url, new=2):
                raise RuntimeError("系统没有返回可用的浏览器。")
        except Exception as exc:
            messagebox.showerror("无法打开链接", f"请检查默认浏览器设置。\n\n{exc}", parent=self.root)

    def _show_update_history(self) -> None:
        window = Toplevel(self.root, bg=COLORS["app_bg"])
        window.title("wwbs 更新公告")
        window.geometry("720x560")
        window.minsize(560, 400)
        window.transient(self.root)

        container = Frame(window, padx=16, pady=16, bg=COLORS["app_bg"])
        container.pack(fill=BOTH, expand=True)
        Label(container, text="更新公告记录", font=(FONT_FAMILY, 14, "bold"),
              bg=COLORS["app_bg"], fg=COLORS["text"]).pack(anchor="w", pady=(0, 10))

        text_shell, text_frame = self._rounded_panel(container, color=COLORS['panel'])
        text_shell.pack(fill=BOTH, expand=True)
        scrollbar = self._thin_scrollbar(text_frame, orient="vertical")
        history_text = Text(text_frame, wrap="word", font=(FONT_FAMILY, 10),
                            bg=COLORS["panel"], fg=COLORS["text"],
                            yscrollcommand=scrollbar.set)
        scrollbar.config(command=history_text.yview)
        scrollbar.pack(side=RIGHT, fill="y")
        history_text.pack(side=LEFT, fill=BOTH, expand=True)
        for version, notice in UPDATE_HISTORY:
            history_text.insert(END, f"{version}\n{notice}\n\n")
        history_text.configure(state="disabled")
        self._ui_button(container, text="关闭", command=window.destroy).pack(anchor="e", pady=(10, 0))

    @staticmethod
    def _version_tuple(value: str) -> tuple[int, ...]:
        match = re.search(r"(\d+)\.(\d+)(?:\.(\d+))?", value or "")
        if not match:
            return (0, 0, 0, 0, 0)
        version = tuple(int(number or 0) for number in match.groups())
        prerelease = re.search(r"(alpha|beta|rc)[ .-]*(\d*)", value, re.I)
        stage = {"alpha": 0, "beta": 1, "rc": 2}[prerelease[1].lower()] if prerelease else 3
        return (*version, stage, int(prerelease[2] or 0) if prerelease else 0)

    def _open_desktop_clone(self):
        child = ctypes.c_ulong(0)
        if ctypes.windll.wtsapi32.WTSGetChildSessionId(ctypes.byref(child)) and child.value not in (0, 0xffffffff):
            current = ctypes.c_ulong()
            ctypes.windll.kernel32.ProcessIdToSessionId(os.getpid(), ctypes.byref(current))
            if current.value == child.value:
                messagebox.showinfo("桌面分身", "当前已在分身内，可以直接运行任务。", parent=self.root)
                return
        helper = APP_DIR / ("WWBSDesktop.exe" if getattr(sys, "frozen", False) else "build/WWBSDesktop.exe")
        try:
            palette = [COLORS[key] for key in ("app_bg", "panel", "panel_alt", "line", "text", "muted", "primary")]
            subprocess.Popen([str(helper), *palette], cwd=str(helper.parent))
        except OSError as exc:
            messagebox.showerror("桌面分身", f"分身启动失败，请检查安装包是否完整。\n{exc}", parent=self.root)

    def _desktop_safety(self):
        from child_session_safety import check_state, disable
        title = "Windows 子会话管理"
        try:
            api = ctypes.WinDLL("wtsapi32.dll", use_last_error=True)
            if not check_state(api):
                messagebox.showinfo(title, "Windows 子会话已关闭。", parent=self.root)
                return
            if not messagebox.askyesno(title,
                    "Windows 子会话仍处于启用状态。\n\n"
                    "关闭此系统功能也会影响 BetterGI 等其他分身工具。此操作不会重置 PIN，"
                    "也无法保证修复已有的 Windows Hello 故障。\n\n是否关闭 Windows 子会话？",
                    default="no", parent=self.root):
                return
            if not is_running_as_admin():
                messagebox.showinfo(title, "请以管理员身份打开 WWBS 后再操作。本次未更改设置。", parent=self.root)
                return
            disable(api)
            messagebox.showinfo(title, "已确认 Windows 子会话处于关闭状态。", parent=self.root)
        except (OSError, RuntimeError) as exc:
            messagebox.showwarning(title, str(exc), parent=self.root)

    def _offer_startup_update(self, tag, release, asset):
        if not self._release_is_newer(tag, release) or getattr(self, "_update_installing", False):
            return
        if getattr(self, "_manual_update_requested", False):
            return
        worker = getattr(self, "worker", None)
        if (worker and worker.is_alive()) or getattr(self, "_preflight_running", False) or self.root.grab_current():
            self.root.after(3000, lambda: self._offer_startup_update(tag, release, asset))
            return
        self._show_available_update(tag, release, asset)

    def _check_for_updates(self, automatic=False) -> None:
        if automatic:
            if (getattr(self, "_manual_update_requested", False) or getattr(self, "_update_installing", False)
                    or (getattr(self, "update_worker", None) and self.update_worker.is_alive())):
                return
        if getattr(self, "_update_installing", False):
            messagebox.showinfo("更新中", "正在下载并准备安装更新，请稍候。", parent=self.root)
            return
        if getattr(self, "update_worker", None) and self.update_worker.is_alive():
            messagebox.showinfo("检查更新", "正在检查更新，请稍候。", parent=self.root)
            return
        if not automatic:
            self._manual_update_requested = True
            self.status.set("正在检查远程更新...")

        def work() -> None:
            token = load_update_token(UPDATE_AUTH_CONFIG)

            def invalid_token():
                nonlocal token
                token = ""
                def notify():
                    message = "GitHub Token 已失效，已切换为匿名检查。请在设置中更新或清除 Token。"
                    self._log(message)
                    if hasattr(self, "github_update_status"):
                        self.github_update_status.set(message)
                self.root.after(0, notify)

            try:
                release_list = UPDATE_API_URL.replace('/latest', '?per_page=10')
                urls = (release_list, UPDATE_API_URL) if self._version_tuple(APP_VERSION)[3] < 3 else (UPDATE_API_URL, release_list)
                for index, url in enumerate(urls):
                    try:
                        headers = update_request_headers(url, token, {
                            "User-Agent": f"wwbs/{APP_VERSION}", 'Cache-Control': 'no-cache'})
                        request = urllib.request.Request(url, headers=headers)
                        with open_update_request(github_open, request, timeout=8, on_invalid=invalid_token) as response:
                            raw = response.read(2*1024*1024+1)
                        if len(raw) > 2*1024*1024:
                            raise ValueError('版本信息过大')
                        releases = json.loads(raw.decode('utf-8'))
                        tag, release, asset = self._select_update_release(
                            [releases] if isinstance(releases, dict) else releases)
                        asset = dict(asset, _wwbs_verified_at=time.monotonic())
                        break
                    except urllib.error.HTTPError as exc:
                        # Auth failures and rate limits will fail again on the
                        # alternate endpoint; do not spend another request.
                        if exc.code in (401, 403, 429) or index == len(urls) - 1:
                            raise
                    except (OSError, ValueError, RuntimeError):
                        if index == len(urls) - 1:
                            raise
                if automatic:
                    self.root.after(0, lambda: self._offer_startup_update(tag, release, asset))
                else:
                    self.root.after(0, lambda: self._show_available_update(tag, release, asset))
            except Exception as exc:
                if automatic:
                    return
                error_text = update_error_text(exc, token_configured=bool(token))
                self.root.after(0, lambda: self._show_update_error(error_text))

        self.update_worker = threading.Thread(target=work, daemon=True)
        self.update_worker.start()

    @staticmethod
    def _release_build(release: dict) -> int:
        match = re.search(r'<!--\s*WWBS_BUILD:\s*(\d{1,6})\s*-->', str(release.get('body', '')))
        if not match:
            match = re.search(r'-build(\d{1,6})$', str(release.get('tag_name', '')), re.I)
        return int(match[1]) if match else 1

    @classmethod
    def _update_version(cls, tag: str, release: dict) -> tuple[int, ...] | None:
        version = cls._version_tuple(tag)
        if version == (0, 0, 0, 0, 0) or release.get("draft"):
            return None
        if "<!-- WWBS_LEGACY_UPDATE -->" in str(release.get("body", "")):
            return None
        if release.get("prerelease") or version[3] < 3:
            if cls._version_tuple(APP_VERSION)[3] == 3 or version[3] == 3:
                return None
        return version

    @classmethod
    def _release_is_newer(cls, tag: str, release: dict) -> bool:
        remote = cls._update_version(tag, release)
        current = cls._version_tuple(APP_VERSION)
        return remote is not None and (
            remote > current or (remote == current and cls._release_build(release) > APP_BUILD)
        )

    @classmethod
    def _select_update_release(cls, releases: list) -> tuple[str, dict, dict]:
        if not isinstance(releases, list):
            raise RuntimeError("无法读取版本列表，请稍后重新检查。")
        candidates = []
        for release in releases:
            if not isinstance(release, dict):
                continue
            tag = str(release.get("tag_name", "")).strip()
            version = cls._update_version(tag, release)
            if version is None:
                continue
            asset = next((item for item in release.get("assets", [])
                          if item.get("name") == UPDATE_ASSET_NAME
                          and item.get("state", "uploaded") == "uploaded"), None)
            if not asset and any(
                    re.fullmatch(r"WWBS-v?\d+\.\d+\.\d+[a-z0-9._-]*\.zip", str(item.get("name", "")), re.I)
                    and item.get("state", "uploaded") == "uploaded" for item in release.get("assets", [])):
                asset = {"manual_only": True}
            if asset:
                candidates.append((version, cls._release_build(release), tag, release, asset))
        if not candidates:
            raise RuntimeError("没有找到包含完整安装包的可用版本。")
        _, _, tag, release, asset = max(candidates, key=lambda item: item[:2])
        return tag, release, asset

    def _update_work_area(self) -> tuple[int, int, int, int]:
        """Use the owner's monitor and exclude its taskbar."""
        try:
            class MonitorInfo(ctypes.Structure):
                _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT),
                            ("rcWork", wintypes.RECT), ("dwFlags", wintypes.DWORD)]
            user32 = ctypes.windll.user32
            monitor_from_window = user32.MonitorFromWindow
            monitor_from_window.restype = wintypes.HANDLE
            monitor_from_window.argtypes = [wintypes.HWND, wintypes.DWORD]
            monitor = monitor_from_window(self.root.winfo_id(), 2)
            info = MonitorInfo()
            info.cbSize = ctypes.sizeof(info)
            if user32.GetMonitorInfoW(ctypes.c_void_p(monitor), ctypes.byref(info)):
                work = info.rcWork
                return work.left, work.top, work.right, work.bottom
        except (AttributeError, OSError, TypeError):
            pass
        left, top = self.root.winfo_vrootx(), self.root.winfo_vrooty()
        return (left, top, left+self.root.winfo_vrootwidth(),
                top+self.root.winfo_vrootheight()-40)

    def _configure_main_window_size(self) -> None:
        left, top, right, bottom = self._update_work_area()
        work_w = max(1, right - left)
        work_h = max(1, bottom - top)
        decoration = max(32, self.root.winfo_rooty() - self.root.winfo_y()) + 8
        # Scale proportionally to the monitor's real DPI work area so high-DPI screens
        # (e.g. 2880x1800 @ 175%) don't squeeze the header, task cards, and status log.
        desired_width = max(1360, int(work_w * 0.72))
        width = min(max(1, work_w - 60), min(1920, desired_width))
        base_height = 1320 if getattr(self, 'theme_id', 'simple') == 'simple' else 1410
        desired_height = max(base_height, int(work_h * 0.86))
        height = min(max(1, work_h - decoration - 40), min(1560, desired_height))
        x = left + (work_w - width) // 2
        y = top + (work_h - height - decoration) // 2
        self.root.geometry(f"{width}x{height}{x:+d}{y:+d}")
        self.root.minsize(min(1080, width), min(720, height))
        self.root.resizable(True, True)

    def _startup_detect_local_settings(self) -> None:
        if not getattr(self.root, '_main_frame_ready', False):
            self.root.after(250, self._startup_detect_local_settings)
            return
        if discovery_needed(USER_SETTINGS_DIR, APP_VERSION):
            self._detect_local_settings(automatic=True)

        if getattr(self, "_first_style", False):
            self.root.after(350, self._offer_first_style)

    def _offer_first_style(self):
        if (not self._first_style or self._settings_import_receipt or
                getattr(self, "_settings_import_committed", False) or
                (USER_SETTINGS_DIR/"local-settings-import.json").exists() or PET_CONFIG.exists()):
            return
        pending = getattr(self, "_settings_import_window", None)
        if (getattr(self, "_settings_scan_running", False) or self.root.grab_current()
                or (pending and pending.winfo_exists()) or (self.worker and self.worker.is_alive())):
            self.root.after(500, self._offer_first_style)
            return
        self._first_style = False
        window = TkToplevel(self.root)
        window.withdraw()
        window.title("欢迎使用 WWBS")
        window.transient(self.root)
        window.configure(bg=COLORS["panel"])
        panel = Frame(window, bg=COLORS["panel"], padx=22, pady=18)
        panel.pack(fill=BOTH, expand=True)
        def caption(text, big=False):
            Label(panel, text=text, bg=COLORS["panel"], fg=COLORS["text"] if big else COLORS["muted"],
                  font=(FONT_FAMILY, 12 if big else 10, "bold" if big else "normal")).pack(anchor="w", pady=(6,5))
        theme = StringVar(window, self.theme_id)
        pet = StringVar(window, self.pet_id)
        size = StringVar(window, self.pet_size.get())
        def choices(variable, items, columns, portraits=False):
            row = Frame(panel, bg=COLORS["panel"])
            row.pack(fill=X, pady=(0,6))
            for index,(key,title) in enumerate(items):
                col = index % columns
                row.columnconfigure(col,weight=1,uniform="option")
                Radiobutton(row,text=title,variable=variable,value=key,indicatoron=False,
                    image=self._chat_avatar(56,key) if portraits else "",compound=TOP,
                    bg=COLORS["panel_alt"],fg=COLORS["text"],selectcolor=COLORS["primary"],
                    activebackground=COLORS["line"],activeforeground=COLORS["text"],
                    relief="flat",offrelief="flat",padx=9,pady=7,bd=1,cursor="hand2"
                ).grid(row=index//columns,column=col,sticky="nsew",padx=3,pady=3)
        caption("选一个喜欢的主题",True)
        choices(theme,[("simple","原版简约")]+[(k,v["name"]) for k,v in THEME_DEFINITIONS.items()
                                               if self._theme_pack_valid(k)],3)
        caption("选一位桌宠陪你",True)
        choices(pet,[(k,v["name"]) for k,v in PET_DEFINITIONS.items()],6,True)
        caption("桌宠大小")
        choices(size,[(v,v) for v in ("70%","85%","100%","115%","130%","150%")],6)
        caption("主题和桌宠可以自由搭配，之后随时可以在设置里修改。")
        buttons = Frame(panel,bg=COLORS["panel"])
        buttons.pack(fill=X,pady=(12,0))
        def finish(apply=False):
            restart = apply and (theme.get()!=self.theme_id or pet.get()!=self.pet_id)
            try:
                if apply:
                    THEME_CONFIG.write_text(json.dumps(dict(theme=theme.get(),explicit=True,source="theme-picker",
                                                             appearance_mode=self.appearance_mode)),encoding="utf8")
                    PET_CONFIG.write_text(json.dumps({"pet":pet.get()}),encoding="utf8")
                    self._set_pet_size_percent(int(size.get()[:-1]))
                (USER_SETTINGS_DIR/"style-guide.done").touch()
            except OSError as exc:
                messagebox.showerror("保存设置失败",str(exc),parent=window)
                return
            window.destroy()
            if restart:
                self._restart_app()
        self._ui_button(buttons,text="应用选择（更换角色或主题会重启）",command=lambda:finish(True),style="Primary.TButton").pack(side=RIGHT)
        self._ui_button(buttons,text="先用默认设置",command=finish).pack(side=RIGHT,padx=8)
        window.protocol("WM_DELETE_WINDOW",finish)
        window.update_idletasks()
        window.geometry(f"+{max(0,(window.winfo_screenwidth()-window.winfo_reqwidth())//2)}+{max(0,(window.winfo_screenheight()-window.winfo_reqheight())//2)}")
        window.deiconify()
        window.grab_set()

    def _choose_local_settings(self):
        folder = filedialog.askdirectory(title='选择用过的旧版本文件夹（包含 wwbs.exe）', parent=self.root)
        if not folder:
            return
        folder = Path(folder)
        if folder.name == '_internal':
            folder = folder.parent
        previous = getattr(self, '_settings_import_window', None)
        if previous is not None and previous.winfo_exists():
            previous.destroy()
        self._detect_local_settings(search_roots=[folder])

    def _choose_detected_settings(self):
        sources = [source for source in getattr(self, '_settings_scan_sources', [])
                   if not excluded_settings_source(source.root, USER_SETTINGS_DIR)]
        if not sources:
            self._choose_local_settings()
            return
        existing = getattr(self, '_settings_source_window', None)
        if existing is not None and existing.winfo_exists():
            existing.lift()
            existing.grab_set()
            return
        previous = getattr(self, '_settings_import_window', None)
        if previous is not None and previous.winfo_exists():
            previous.grab_release()
            previous.withdraw()
        dialog, controls, text = self._rotation_seed_window('选择继承来源', '选择确实使用过的旧目录；随后仍需核对并确认继承。')
        self._settings_source_window = dialog
        text.pack_forget()
        detail = StringVar(dialog)
        Label(text.master, textvariable=detail, wraplength=630, justify=LEFT,
              bg=COLORS['panel_alt'], fg=COLORS['muted']).pack(side='bottom', fill=X, pady=(6, 0))
        listing = Listbox(text.master, height=12, exportselection=False)
        listing.pack(fill=BOTH, expand=True)
        for sibling in text.master.winfo_children():
            if sibling is not text and sibling is not listing and callable(getattr(sibling, 'set', None)):
                sibling.configure(command=listing.yview)
                listing.configure(yscrollcommand=sibling.set)
        for source in sources:
            try:
                keyfile = source.files.get('combat-settings.json')
                keys = json.loads(keyfile.read_text(encoding='utf-8')) if keyfile else {}
                summary = f"技能 {keys.get('skill_key', '未保存')} / 大招 {keys.get('ultimate_key', '未保存')}"
            except (OSError, ValueError):
                summary = '键位文件无法读取'
            listing.insert(END, f'{source.version} | {summary} | {source.root}')
        listing.selection_set(0)
        def selected_detail(_event=None):
            selected = listing.curselection()
            detail.set(str(sources[selected[0]].root) if selected else '')
        listing.bind('<<ListboxSelect>>', selected_detail)
        selected_detail()
        def close(_event=None, *, restore=True):
            if dialog.winfo_exists():
                dialog.grab_release()
                dialog.destroy()
            self._settings_source_window = None
            if restore and previous is not None and previous.winfo_exists():
                previous.deiconify()
                previous.lift()
                previous.grab_set()
                previous.focus_force()
            return 'break'
        def choose(_event=None):
            selected = listing.curselection()
            if not selected:
                return
            folder = sources[selected[0]].root
            close(restore=False)
            if previous is not None and previous.winfo_exists():
                previous.destroy()
            self._settings_import_window = None
            self._detect_local_settings(search_roots=[folder])
        self._ui_button(controls, text='使用所选来源', command=choose).pack(side=RIGHT)
        self._ui_button(controls, text='关闭', command=close).pack(side=RIGHT, padx=8)
        dialog.protocol('WM_DELETE_WINDOW', close)
        dialog.bind('<Escape>', close)
        listing.bind('<Return>', choose)
        listing.bind('<Double-Button-1>', choose)
        def activate():
            if dialog.winfo_exists():
                dialog.grab_set()
                listing.focus_set()
        dialog.after_idle(activate)

    def _detect_local_settings(self, automatic=False, search_roots=None) -> None:
        previous = getattr(self, '_settings_import_window', None)
        if previous is not None and previous.winfo_exists():
            previous.deiconify()
            previous.lift()
            previous.focus_force()
            return
        if getattr(self, '_settings_scan_running', False):
            if not automatic:
                self._settings_scan_automatic = False
                self._show_settings_scan_progress()
            return
        if getattr(self, '_update_installing', False) or (self.worker and self.worker.is_alive()):
            if not automatic:
                messagebox.showinfo('本地设置', '请先停止任务或等待更新完成，再检测设置。', parent=self.root)
            return
        self._settings_scan_running = True
        self._settings_scan_automatic = automatic
        cancelled = self._settings_scan_cancel = threading.Event()
        results = self._settings_scan_results = queue.Queue()
        self._settings_scan_started = time.monotonic()
        self._set_settings_scan_status('正在检测其他本地版本的设置…')
        if not automatic:
            self._show_settings_scan_progress()
        def work():
            try:
                source = discover_latest(USER_SETTINGS_DIR, APP_VERSION, (search_roots if search_roots is not None else default_search_roots(USER_SETTINGS_DIR)),
                                         cancelled=cancelled.is_set,
                                         progress=lambda checked, found: results.put(('progress', (checked, found))),
                                         sources=lambda items: results.put(('sources', items)))
                plan = prepare_import(source, USER_SETTINGS_DIR) if source else None
                results.put(('done', plan))
            except Exception as exc:
                results.put(('error', str(exc)))
        # Only the UI thread calls Tk. A worker can finish during startup before
        # mainloop begins; its result remains queued instead of losing the scan.
        self.root.after(80, lambda: self._poll_settings_scan(results, cancelled))
        self._settings_scan_thread = threading.Thread(target=work, daemon=True, name='wwbs-local-settings')
        self._settings_scan_thread.start()

    def _set_settings_scan_status(self, text):
        self.status.set(text)
        if hasattr(self, 'local_settings_status'):
            self.local_settings_status.set(text)

    def _show_settings_scan_progress(self):
        previous = getattr(self, '_settings_progress_window', None)
        if previous is not None and previous.winfo_exists():
            previous.deiconify()
            previous.lift()
            return
        dialog = Toplevel(self.root)
        self._settings_progress_window = dialog
        dialog.title('检测本地设置')
        dialog.configure(bg=COLORS['app_bg'])
        dialog.geometry('480x210')
        dialog.resizable(False, False)
        shell, body = self._rounded_panel(dialog, padding=18, outer_color=COLORS['app_bg'])
        shell.pack(fill=BOTH, expand=True, padx=14, pady=14)
        Label(body, text='正在查找用过的旧版本', font=(FONT_FAMILY, 12, 'bold'),
              bg=COLORS['panel_alt'], fg=COLORS['text']).pack(anchor='w')
        Label(body, textvariable=self.local_settings_status, wraplength=390, justify=LEFT,
              bg=COLORS['panel_alt'], fg=COLORS['muted']).pack(fill=X, pady=12)
        self._ui_button(body, text='取消检测', command=self._cancel_settings_scan).pack(anchor='e')
        dialog.protocol('WM_DELETE_WINDOW', self._cancel_settings_scan)
        dialog.bind('<Escape>', lambda _event: self._cancel_settings_scan())

    def _close_settings_progress(self):
        previous = getattr(self, '_settings_progress_window', None)
        if previous is not None and previous.winfo_exists():
            previous.destroy()
        self._settings_progress_window = None

    def _cancel_settings_scan(self):
        self._settings_scan_cancel.set()
        self._settings_scan_running = False
        self._close_settings_progress()
        self._set_settings_scan_status('已取消检测，当前设置未修改；可以重新检测。')

    def _poll_settings_scan(self, results, cancelled):
        if results is not getattr(self, '_settings_scan_results', None) or cancelled.is_set():
            return
        while not results.empty():
            kind, value = results.get_nowait()
            if kind == 'sources':
                self._settings_scan_sources = value
                continue
            if kind == 'progress':
                self._set_settings_scan_status(f'已检查 {value[0]} 个文件夹，找到 {value[1]} 个可继承版本…')
                continue
            self._settings_scan_running = False
            self._close_settings_progress()
            try:
                if kind == 'done':
                    self._offer_local_settings(value, self._settings_scan_automatic)
                else:
                    self._local_settings_error(value)
            except Exception as exc:
                self._local_settings_error(str(exc))
            return
        if time.monotonic()-self._settings_scan_started > 35:
            cancelled.set()
            self._settings_scan_running = False
            self._close_settings_progress()
            self._local_settings_error('检测超时，已停止；请将用过的旧版本放在当前目录旁后重试。')
            return
        self.root.after(80, lambda: self._poll_settings_scan(results, cancelled))

    def _local_settings_error(self, error):
        self._settings_scan_running = False
        self._set_settings_scan_status('检测失败，当前设置未修改；可以重新检测。')
        messagebox.showerror('本地设置检测失败', error, parent=self.root)

    def _report_settings_import(self):
        receipt = self._settings_import_receipt
        if not receipt:
            return
        if receipt.get('failed'):
            error = '重启后以下设置未通过核对：'+ '、'.join(receipt['failed'])
            self._log(error)
            messagebox.showerror('本地设置继承未完成', error, parent=self.root)
        else:
            self._log(f"已继承并核对 {receipt['version']} 的 {len(receipt['hashes'])} 项设置。来源：{receipt['source']}")
            if 'combat-settings.json' in receipt['hashes']:
                self._log(f'继承后的实际键位：技能 {self.combat_skill_key.get()}；大招 {self.combat_ultimate_key.get()}。')

    def _offer_local_settings(self, plan, automatic):
        self._settings_scan_running = False
        if automatic:
            save_discovery_state(USER_SETTINGS_DIR, APP_VERSION)
        if plan is None:
            self._set_settings_scan_status('没有找到其他版本的用户设置；请检查旧版本目录位置。')
            if not automatic:
                messagebox.showinfo('本地设置', '没有找到其他版本的用户设置。未使用过的安装包仅含默认任务配置，会被跳过。请将用过的旧版本完整目录放在当前目录旁、下载、桌面或文档目录中。', parent=self.root)
            return
        if excluded_settings_source(plan.source.root, USER_SETTINGS_DIR):
            self._set_settings_scan_status('已排除当前程序及测试／打包目录，请选择用过的其他安装目录。')
            if not automatic:
                messagebox.showinfo('来源不可用', '不能从当前运行目录或测试／打包目录继承设置。请重新检测或选择用过的其他安装目录。', parent=self.root)
            return
        if self.worker and self.worker.is_alive():
            self.status.set('检测已完成；请停止任务后重新检测')
            return
        items = describe_import(plan)
        if plan.skipped_theme:
            items += '\n原主题配置无效，已跳过，保留当前主题。'
        changes = changed_settings(plan)
        missing = [label for name, label in (('theme-settings.json', '主题'), ('combat-settings.json', '键位'), ('combat-presets.json', '轴与预设')) if name not in plan.payloads]
        items += f'\n\n实际将改变 {len(changes)} 项设置。'
        if changes:
            items += '\n'+describe_import(replace(plan, payloads={name: plan.payloads[name] for name in changes}))
        if missing:
            items += '\n来源缺少：'+'、'.join(missing)+'，这些设置会保留当前值。'
        if not changes:
            items += '\n来源设置与当前相同，无需重启；可以选择其他旧版本文件夹。'
        self._set_settings_scan_status(f'找到 {plan.source.version}，请核对并确认继承。')
        dialog, controls, text = self._rotation_seed_window(
            '继承本地设置', '确认后覆盖当前对应设置并重启程序。执行后无法撤回。')
        self._settings_import_window = dialog
        text.insert('1.0', f'来源版本：{plan.source.version}\n来源目录：{plan.source.root}\n\n将继承：\n{items}')
        text.configure(state='disabled')
        Label(controls, text='执行后无法撤回', fg='#c63b44', bg=COLORS['panel'],
              font=(FONT_FAMILY,11,'bold')).pack(fill=X, pady=(10,0))
        def cancel():
            self.status.set('已取消，当前设置未修改')
            dialog.destroy()
        def apply():
            if getattr(self, '_update_installing', False) or (self.worker and self.worker.is_alive()):
                messagebox.showinfo('本地设置', '请先停止任务或等待更新完成。', parent=dialog)
                return
            if not changes:
                messagebox.showinfo('无需继承', '来源设置与当前相同，未修改设置，也无需重启。请核对来源目录，或选择其他旧版本文件夹。', parent=dialog)
                return
            try:
                self._settings_import_committed = True
                apply_import(plan, USER_SETTINGS_DIR)
                if 'combat-settings.json' in plan.payloads:
                    keys = json.loads(plan.payloads['combat-settings.json'])
                    self.combat_skill_key.set(self._combat_binding_display(keys.get('skill_key', 'E')))
                    self.combat_ultimate_key.set(self._combat_binding_display(keys.get('ultimate_key', 'R')))
                save_import_receipt(plan, USER_SETTINGS_DIR)
                save_discovery_state(USER_SETTINGS_DIR, APP_VERSION, str(plan.source.root))
            except (OSError, ValueError) as exc:
                self._settings_import_committed = False
                messagebox.showerror('继承失败', str(exc), parent=dialog)
                return
            self._log(f'已继承 {plan.source.version} 的本地设置，正在重启。')
            dialog.destroy()
            self._restart_app()
        self._ui_button(controls, text='选择其他来源', command=self._choose_detected_settings).pack(side=LEFT, pady=10)
        self._ui_button(controls, text='选择其他文件夹', command=self._choose_local_settings).pack(side=LEFT, pady=10)
        cancel_button = self._ui_button(controls, text='取消', command=cancel)
        cancel_button.pack(side=RIGHT, pady=10)
        self._ui_button(controls, text='确认继承并重启', width=18, style='Primary.TButton',
                        command=apply).pack(side=RIGHT, padx=8, pady=10)
        dialog.after_idle(dialog.grab_set)
        dialog.after_idle(cancel_button.focus_set)

    def _show_available_update(self, tag: str, release: dict, asset: dict) -> None:
        self.status.set("远程更新检查完成")
        if not self._release_is_newer(tag, release):
            messagebox.showinfo("检查更新", f"暂未发现比 wwbs {APP_VERSION} 更新的可用版本。", parent=self.root)
            return
        previous = getattr(self, "_update_offer_window", None)
        if previous is not None and previous.winfo_exists():
            previous.destroy()
        self._close_rounded_picker()
        window = Toplevel(self.root)
        window._centered_by_app = True
        window.withdraw()
        window.title("发现新版本")
        window.transient(self.root)
        window.configure(bg=COLORS["app_bg"])
        window.resizable(True, True)
        if APP_ICON.exists():
            window.iconbitmap(str(APP_ICON))
        self._update_offer_window = window

        def close(_event=None):
            if window.winfo_exists():
                window.destroy()
            if getattr(self, "_update_offer_window", None) is window:
                self._update_offer_window = None
            return "break"

        window.protocol("WM_DELETE_WINDOW", close)
        window.bind("<Escape>", close)
        body = Frame(window, bg=COLORS["app_bg"], padx=16, pady=14)
        body.pack(fill=BOTH, expand=True)
        body.columnconfigure(0, weight=1)
        body.rowconfigure(1, weight=1)
        stage = "测试版" if release.get("prerelease") or self._version_tuple(tag)[3] < 3 else "正式版"
        heading = Label(body, text=f"发现新版本：{tag} · {stage}", anchor="w",
                        font=(FONT_FAMILY, 14, "bold"), fg=COLORS["text"],
                        bg=COLORS["app_bg"], justify=LEFT)
        heading.grid(row=0, column=0, sticky="ew", pady=(0, 10))
        heading.bind("<Configure>", lambda event: heading.configure(wraplength=max(100, event.width-4)))
        shell, content = self._rounded_panel(body, color=COLORS["panel"],
                                             outer_color=COLORS["app_bg"])
        shell.grid(row=1, column=0, sticky="nsew")
        scrollbar = self._thin_scrollbar(content, orient="vertical")
        notes_text = Text(content, width=1, height=1, wrap="word", font=(FONT_FAMILY, 10),
                          bg=COLORS["panel"], fg=COLORS["text"], relief="flat", bd=0,
                          highlightthickness=0, padx=6, pady=6, yscrollcommand=scrollbar.set)
        scrollbar.configure(command=notes_text.yview)
        scrollbar.pack(side=RIGHT, fill="y")
        notes_text.pack(side=LEFT, fill=BOTH, expand=True)
        notes = re.sub(r'<!--\s*WWBS_BUILD:\s*\d{1,6}\s*-->', '', str(release.get("body", ""))).strip() or "该版本没有填写更新说明。"
        notes_text.insert("1.0", notes)
        notes_text.configure(state="disabled")
        footer = Frame(body, bg=COLORS["app_bg"])
        footer.grid(row=2, column=0, sticky="ew", pady=(12, 0))
        def manual_download():
            if messagebox.askyesno("手动更新", f"请前往 GitHub 或 QQ 群网盘免费下载 {tag} 的 ZIP 包。\n"
                                   f"解压到新文件夹后运行 wwbs.exe。\n\n{FREE_NOTICE}\n\n现在打开 GitHub 发布页吗？",
                                   parent=window):
                self._open_external_link(f"{ABOUT_GITHUB_URL}/releases/tag/{quote(tag, safe='')}")

        manual_only = asset.get("manual_only", False)
        hint = "本版本仅支持手动更新" if manual_only else "也可手动更新"
        heading.configure(text=f"发现新版本：{tag} · {stage}\n{hint}，请前往 GitHub 或 QQ 群网盘免费下载。")
        if not manual_only:
            self._ui_button(footer, text="直接更新", width=10, style="Primary.TButton",
                            command=lambda: self._begin_update_install(tag, asset, close)).pack(side=RIGHT)
        self._ui_button(footer, text="手动更新", width=10, command=manual_download).pack(side=RIGHT, padx=6)
        self._ui_button(footer, text="关闭", width=6, command=close).pack(side=RIGHT)
        window._update_notes_text = notes_text
        window._update_footer = footer
        self.root.update_idletasks()
        left, top, right, bottom = self._update_work_area()
        decoration = max(32, self.root.winfo_rooty()-self.root.winfo_y())
        available_width, available_height = max(240, right-left-32), max(220, bottom-top-decoration-32)
        width, height = min(760, available_width), min(560, available_height)
        window.minsize(min(480, available_width), min(300, available_height))
        x = max(left+16, min(self.root.winfo_x()+(self.root.winfo_width()-width)//2, right-width-16))
        y = max(top+16, min(self.root.winfo_y()+(self.root.winfo_height()-height)//2, bottom-height-decoration-16))
        window.geometry(f"{width}x{height}{x:+d}{y:+d}")
        window.deiconify()
        window.lift()
        notes_text.focus_set()

    def _begin_update_install(self, tag: str, asset: dict, close) -> None:
        if getattr(self, "_update_installing", False):
            return
        if not getattr(sys, "frozen", False):
            messagebox.showinfo("开发模式", "源码运行模式可以检查更新，但请使用打包版 wwbs.exe 执行自动替换。", parent=self.root)
            return
        if self.worker and self.worker.is_alive():
            messagebox.showinfo("任务运行中", "请先结束当前任务，再安装更新。", parent=self.root)
            return
        close()
        self._update_installing = True
        self._update_cancelled = threading.Event()
        self._update_handoff_lock = threading.Lock()
        self._update_launching = False
        self._update_events = queue.Queue()
        self._show_update_progress(tag)
        self.status.set(f"正在下载 {tag}...")
        threading.Thread(target=self._download_and_install_update, args=(tag, asset), daemon=True).start()

    def _show_update_progress(self, tag):
        window = Toplevel(self.root)
        window.title('正在更新 WWBS')
        window.configure(bg=COLORS['panel'])
        window.geometry('520x260')
        window.minsize(380,240)
        self._update_progress_window = window
        body=Frame(window,bg=COLORS['panel'],padx=20,pady=18)
        body.pack(fill=BOTH,expand=True)
        Label(body,text=f'更新到 {tag}',font=(FONT_FAMILY,12,'bold'),
              bg=COLORS['panel'],fg=COLORS['text']).pack(anchor='w')
        self._update_phase=StringVar(value='正在准备下载…')
        self._update_detail=StringVar(value='连接下载服务器')
        self._update_speed=StringVar(value='')
        Label(body,textvariable=self._update_phase,bg=COLORS['panel'],fg=COLORS['text']).pack(anchor='w',pady=(12,8))
        self._update_progress_bar=ttk.Progressbar(body,maximum=100,mode='indeterminate')
        self._update_progress_bar.pack(fill=X)
        self._update_progress_bar.start(15)
        Label(body,textvariable=self._update_detail,bg=COLORS['panel'],fg=COLORS['muted']).pack(anchor='w',pady=(6,10))
        Label(body,textvariable=self._update_speed,bg=COLORS['panel'],fg=COLORS['muted']).pack(anchor='w')
        self._update_cancel_button=self._ui_button(body,text='取消更新',command=self._cancel_update_download)
        self._update_cancel_button.pack(side=RIGHT)
        window.protocol('WM_DELETE_WINDOW',self._cancel_update_download)
        window.bind('<Escape>',lambda _event:self._cancel_update_download())
        self._update_progress_job=self.root.after(80,self._poll_update_progress)

    def _cancel_update_download(self):
        with self._update_handoff_lock:
            if self._update_launching:
                return
            self._update_cancelled.set()
        self._update_phase.set('正在取消更新…')
        self._update_detail.set('保留原程序、设置和下载断点，下次可以续传')
        self._update_cancel_button.configure(state='disabled')

    def _close_update_progress(self):
        job=getattr(self,'_update_progress_job',None)
        if job is not None:
            self.root.after_cancel(job)
            self._update_progress_job=None
        window=getattr(self,'_update_progress_window',None)
        if window is not None and window.winfo_exists():
            self._update_progress_bar.stop()
            window.destroy()
        self._update_progress_window=None

    def _poll_update_progress(self):
        self._update_progress_job=None
        while True:
            try:
                event=self._update_events.get_nowait()
            except queue.Empty:
                break
            kind=event[0]
            if kind=='download':
                received,total=event[1:]
                self._update_phase.set('正在下载安装包')
                if total:
                    percent=min(100,received*100/total)
                    self._update_progress_bar.stop()
                    self._update_progress_bar.configure(mode='determinate',value=percent)
                    detail=f'{percent:.1f}% · {received/1048576:.1f} / {total/1048576:.1f} MB'
                else:
                    self._update_progress_bar.stop()
                    self._update_progress_bar.configure(mode='indeterminate')
                    self._update_progress_bar.start(15)
                    detail=f'已下载 {received/1048576:.1f} MB'
                self._update_detail.set(detail)
                self.status.set('正在更新：'+detail)
            elif kind=='phase':
                self._update_speed.set('')
                self._update_progress_bar.stop()
                self._update_progress_bar.configure(mode='indeterminate')
                self._update_progress_bar.start(15)
                self._update_phase.set(event[1])
                self._update_detail.set('请稍候…')
                self.status.set(event[1])
            elif kind=='speed':
                speed, remaining = event[1:]
                value = (f'{speed/1048576:.2f} MB/s' if speed >= 1048576 else f'{speed/1024:.1f} KB/s')
                eta = f' · 预计剩余 {max(1,round(remaining))} 秒' if remaining is not None else ''
                self._update_speed.set('下载速度 '+value+eta if speed > 0 else '等待服务器传送数据…')
            elif kind in ('error','cancelled','handoff'):
                self._close_update_progress()
                if kind=='handoff':
                    self._close_app()
                else:
                    self._update_installing=False
                    if kind=='error':
                        self._show_update_error(event[1])
                    else:
                        self.status.set('更新已取消，原程序继续运行')
                return
        self._update_progress_job=self.root.after(80,self._poll_update_progress)

    def _show_update_error(self, error_text: str) -> None:
        self._close_update_progress()
        self._update_installing = False
        self.status.set("更新未完成，原程序继续运行")
        messagebox.showerror("更新未完成", error_text, parent=self.root)

    def _download_and_install_update(self, tag: str, asset: dict) -> None:
        phase = '准备更新'
        try:
            target_dir = Path(sys.executable).resolve().parent
            work_dir = create_update_work(target_dir)
            zip_path = work_dir / UPDATE_ASSET_NAME
            token = load_update_token(UPDATE_AUTH_CONFIG)
            if not 0 <= time.monotonic()-asset.get('_wwbs_verified_at', float('-inf')) <= 120:
                phase = '刷新安装包信息'
                self._update_events.put(('phase',phase))
                try:
                    asset=refresh_release_asset(asset,tag,cancelled=self._update_cancelled.is_set,token=token)
                except RuntimeError:
                    self._update_events.put(('phase','尝试已有官方链接'))
            phase = '下载安装包'
            last_progress = [0.]
            speed_sample = [time.monotonic(), None]
            def progress(received, total):
                now = time.monotonic()
                if now-last_progress[0] < .15 and received != total:
                    return
                last_progress[0] = now
                self._update_events.put(('download',received,total))
                if speed_sample[1] is None or received < speed_sample[1]:
                    speed_sample[:] = [now, received]
                elif now-speed_sample[0] >= .5:
                    speed = (received-speed_sample[1])/(now-speed_sample[0])
                    remaining = (total-received)/speed if total and speed > 0 else None
                    self._update_events.put(('speed', speed, remaining))
                    speed_sample[:] = [now, received]
            asset=download_asset(asset, zip_path, version=APP_VERSION, progress=progress,
                           cancelled=self._update_cancelled.is_set,
                           cache_dir=target_dir/'.wwbs-update-cache',
                           status=lambda text:self._update_events.put(('phase',text)),
                           refresh=lambda:refresh_release_asset(asset,tag,cancelled=self._update_cancelled.is_set,token=token),
                           token=token) or asset

            phase = '校验安装包'
            if self._update_cancelled.is_set():
                self._update_events.put(('cancelled',))
                return
            self._update_events.put(('phase',phase))
            staged = prepare_update(zip_path, work_dir / "extract", asset.get("size", 0), asset.get("digest") or "")
            phase = '保存当前设置'
            self._update_events.put(('phase',phase))
            snapshot_settings(target_dir, work_dir/'settings')
            if self._update_cancelled.is_set():
                self._update_events.put(('cancelled',))
                return
            phase = '启动更新程序'
            self._update_events.put(('phase',phase))
            script_path = work_dir / "update.ps1"
            script = install_script(staged, target_dir, work_dir, os.getpid())
            script_path.write_bytes(b"\xef\xbb\xbf" + script.encode("utf-8"))
            with self._update_handoff_lock:
                if self._update_cancelled.is_set():
                    self._update_events.put(('cancelled',))
                    return
                self._update_launching = True
                subprocess.Popen(
                    ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script_path)],
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )
            self._update_events.put(('handoff',))
        except Exception as exc:
            error_text = str(exc)
            self._update_events.put(('cancelled',) if self._update_cancelled.is_set()
                else ('error',f"{phase}失败：{error_text}\n原程序未替换。"))

    def _calculate_probability(self) -> None:
        try:
            astrite = self._read_non_negative_int(self.prob_astrite.get(), "星声数量")
            pulls = self._read_non_negative_int(self.prob_pulls.get(), "抽数")
            if pulls > 1000:
                raise ValueError("抽数不能超过 1000 抽。")
            character_pity = self._read_non_negative_int(self.prob_character_pity.get(), "角色水位")
            weapon_pity = self._read_non_negative_int(self.prob_weapon_pity.get(), "武器水位")
            character_target = self._read_non_negative_int(self.prob_character_target.get(), "想要获得角色数")
            weapon_target = self._read_non_negative_int(self.prob_weapon_target.get(), "想要获得武器数")
            if character_pity > 79 or weapon_pity > 79:
                raise ValueError("水位不能超过 79，因为第 80 抽必出 5 星。")
            if character_target == 0 and weapon_target == 0:
                raise ValueError("角色和武器目标不能同时为 0。")
            guaranteed = self.prob_character_guaranteed.get()
            self.prob_result.set("正在计算概率，界面仍可操作；复杂目标可能需要一些时间。")

            def work() -> None:
                try:
                    leftover = astrite % 160
                    probability = self._target_probability(
                        pulls,
                        character_pity,
                        weapon_pity,
                        character_target,
                        weapon_target,
                        guaranteed,
                    )
                    probability_text = self._format_probability(probability)
                    result = (
                        f"可用抽数：{pulls} 抽，剩余星声：{leftover}\n"
                        f"角色水位：{character_pity}，武器水位：{weapon_pity}\n"
                        f"角色大保底：{'是' if guaranteed else '否'}\n"
                        f"达成目标概率：{probability_text}\n"
                        f"目标：{character_target} 个 UP 角色，{weapon_target} 把 UP 武器"
                    )
                    guarantee_text = "有大保底" if guaranteed else "无大保底"
                    self._log(f"概率计算：{pulls} 抽，角色水位 {character_pity}，{guarantee_text}，武器水位 {weapon_pity}，目标 {character_target} 角色 + {weapon_target} 武器，结果 {probability_text}。")
                    self.root.after(0, lambda: self.prob_result.set(result))
                except Exception as exc:
                    error_text = str(exc)
                    self.root.after(0, lambda: self.prob_result.set(f"无法计算：{error_text}"))

            threading.Thread(target=work, daemon=True).start()
        except Exception as exc:
            self.prob_result.set(f"无法计算：{exc}")

    def _sync_pulls_from_astrite(self, *_args) -> None:
        if self._syncing_probability_inputs:
            return
        value = self.prob_astrite.get().strip()
        if not value.isdigit():
            return
        self._syncing_probability_inputs = True
        try:
            self.prob_pulls.set(str(int(value) // 160))
        finally:
            self._syncing_probability_inputs = False

    def _sync_astrite_from_pulls(self, *_args) -> None:
        if self._syncing_probability_inputs:
            return
        value = self.prob_pulls.get().strip()
        if not value.isdigit():
            return
        self._syncing_probability_inputs = True
        try:
            self.prob_astrite.set(str(int(value) * 160))
        finally:
            self._syncing_probability_inputs = False

    def _format_probability(self, probability: float) -> str:
        if probability <= 0:
            return "0%"
        percent = probability * 100
        if percent >= 0.01:
            return f"{percent:.2f}%"
        if percent >= 0.000001:
            return f"{percent:.6f}%（约 {self._format_one_in(probability)}）"
        return f"{percent:.2e}%（约 {self._format_one_in(probability)}）"

    def _format_one_in(self, probability: float) -> str:
        if probability <= 0:
            return "不可达"
        one_in = round(1 / probability)
        return f"{one_in:,} 次里成功 1 次"

    def _read_non_negative_int(self, value: str, label: str) -> int:
        text = value.strip()
        if not re.fullmatch(r"\d+", text):
            raise ValueError(f"{label}必须是 0 或正整数。")
        return int(text)

    def _target_probability(self, pulls: int, character_pity: int, weapon_pity: int, character_target: int, weapon_target: int, character_guaranteed: bool) -> float:
        if character_target == 0:
            return self._weapon_goal_probability(pulls, weapon_pity, weapon_target)
        if weapon_target == 0:
            return self._character_goal_cumulative(pulls, character_pity, character_target, character_guaranteed)[pulls]

        first_reach = self._character_goal_first_reach(pulls, character_pity, character_target, character_guaranteed)
        total = 0.0
        weapon_cache: dict[int, float] = {}
        for used_pulls, chance in enumerate(first_reach):
            if chance <= 0:
                continue
            remaining = pulls - used_pulls
            if remaining not in weapon_cache:
                weapon_cache[remaining] = self._weapon_goal_probability(remaining, weapon_pity, weapon_target)
            total += chance * weapon_cache[remaining]
        return total

    def _five_star_rate(self, pity: int) -> float:
        return 1.0 if pity >= 79 else 0.008

    def _character_goal_first_reach(self, pulls: int, pity: int, target: int, guaranteed: bool) -> list[float]:
        cumulative = self._character_goal_cumulative(pulls, pity, target, guaranteed)
        first = [0.0] * (pulls + 1)
        previous = 0.0
        for index, value in enumerate(cumulative):
            first[index] = max(0.0, value - previous)
            previous = value
        return first

    def _character_goal_cumulative(self, pulls: int, pity: int, target: int, guaranteed: bool = False) -> list[float]:
        if target <= 0:
            return [1.0] * (pulls + 1)
        states: dict[tuple[int, int, bool], float] = {(0, pity, guaranteed): 1.0}
        cumulative = [0.0] * (pulls + 1)
        cumulative[0] = 1.0 if target <= 0 else 0.0
        for pull_index in range(1, pulls + 1):
            next_states: dict[tuple[int, int, bool], float] = {}
            for (owned, current_pity, guaranteed), chance in states.items():
                if owned >= target:
                    next_states[(owned, current_pity, guaranteed)] = next_states.get((owned, current_pity, guaranteed), 0.0) + chance
                    continue
                five_rate = self._five_star_rate(current_pity)
                miss_rate = 1.0 - five_rate
                if miss_rate > 0:
                    miss_state = (owned, min(current_pity + 1, 79), guaranteed)
                    next_states[miss_state] = next_states.get(miss_state, 0.0) + chance * miss_rate
                if guaranteed:
                    up_state = (min(owned + 1, target), 0, False)
                    next_states[up_state] = next_states.get(up_state, 0.0) + chance * five_rate
                else:
                    up_state = (min(owned + 1, target), 0, False)
                    off_state = (owned, 0, True)
                    next_states[up_state] = next_states.get(up_state, 0.0) + chance * five_rate * 0.5
                    next_states[off_state] = next_states.get(off_state, 0.0) + chance * five_rate * 0.5
            states = next_states
            cumulative[pull_index] = sum(chance for (owned, _pity, _guaranteed), chance in states.items() if owned >= target)
        return cumulative

    def _weapon_goal_probability(self, pulls: int, pity: int, target: int) -> float:
        if target <= 0:
            return 1.0
        states: dict[tuple[int, int], float] = {(0, pity): 1.0}
        for _ in range(pulls):
            next_states: dict[tuple[int, int], float] = {}
            for (owned, current_pity), chance in states.items():
                if owned >= target:
                    next_states[(owned, current_pity)] = next_states.get((owned, current_pity), 0.0) + chance
                    continue
                five_rate = self._five_star_rate(current_pity)
                miss_rate = 1.0 - five_rate
                if miss_rate > 0:
                    miss_state = (owned, min(current_pity + 1, 79))
                    next_states[miss_state] = next_states.get(miss_state, 0.0) + chance * miss_rate
                up_state = (min(owned + 1, target), 0)
                next_states[up_state] = next_states.get(up_state, 0.0) + chance * five_rate
            states = next_states
        return sum(chance for (owned, _pity), chance in states.items() if owned >= target)

    def _choose_config(self) -> None:
        selected = filedialog.askopenfilename(
            title="选择周历配置",
            filetypes=[("JSON", "*.json"), ("所有文件", "*.*")],
            initialdir=str(APP_DIR),
        )
        if selected:
            self.config_path.set(selected)

    def _load_config(self, silent: bool) -> None:
        try:
            store = ConfigStore(Path(self.config_path.get()))
            self.tasks = store.load()
            self._refresh_task_list()
            self._log(f"已加载配置: {store.path}")
        except Exception as exc:
            if not silent:
                messagebox.showerror("加载失败", str(exc))
            self._log(f"加载配置失败: {exc}")

    def _refresh_task_list(self) -> None:
        self.task_list.delete(0, END)
        for task in self.tasks:
            mark = "已启用" if task.enabled else "已停用"
            self.task_list.insert(END, f"{mark}  |  {self._weekday_label(task.weekday)}  |  {task.name}")
        if self.tasks:
            if not self.task_list.curselection():
                self.task_list.selection_set(0)

    def _show_selected_task(self) -> None:
        task = self._selected_task()
        if task:
            self._show_task(task)

    def _show_task(self, task: WeeklyTask) -> None:
        self.detail.delete("1.0", END)
        self.detail.insert(END, f"{task.name}\n\n")
        self.detail.insert(END, f"状态：{'会执行' if task.enabled else '不会执行'}\n")
        self.detail.insert(END, f"执行日：{self._weekday_label(task.weekday)}\n")
        self.detail.insert(END, f"模板组：{self._template_group_name(task.template_group)}\n")
        self.detail.insert(END, f"说明：{task.description or '暂无说明'}\n\n")
        self.detail.insert(END, "执行步骤：\n")
        for index, step in enumerate(task.steps, start=1):
            self.detail.insert(END, f"{index}. {self._describe_step(step)}\n")

    def _selected_task(self) -> WeeklyTask | None:
        selection = self.task_list.curselection()
        if not selection:
            return None
        return self.tasks[selection[0]]

    def _run_selected(self) -> None:
        task = self._selected_task()
        if not task:
            messagebox.showinfo("提示", "请先选择一个任务。")
            return
        self._start_worker([task])

    def _run_enabled(self) -> None:
        enabled_tasks = [task for task in self.tasks if task.enabled]
        tasks = [task for task in enabled_tasks if self._is_due(task)]
        if not tasks:
            reason = "当前没有启用任务。" if not enabled_tasks else "今天没有符合执行日条件的启用任务。"
            self._log(f"{reason}已直接进入运行诊断。")
            self._diagnose_runtime()
            return
        self._start_worker(tasks)

    def _preview_enabled(self) -> None:
        self.max_cycles = None
        self.dry_run.set(True)
        self._run_enabled()

    def _preview_selected(self) -> None:
        self.max_cycles = None
        self.dry_run.set(True)
        self._run_selected()

    def _start_enabled_real(self, max_cycles: int | None = None, require_confirmation: bool = False) -> None:
        if require_confirmation:
            target = "PC 客户端窗口" if self.target_mode.get() == "client" else "模拟器 / ADB"
            if not messagebox.askyesno("确认开始", f"程序将操作 {target}。请确认游戏已打开并停在正确界面。"):
                return
        else:
            self._log("任务直接启动，不显示开始确认。")
        self.max_cycles = max_cycles
        self.dry_run.set(False)
        if not self._ensure_admin_for_real_run():
            return
        from tasks.weekly_150 import original_task
        self._start_worker([original_task()])

    def _start_named_task_real(
        self,
        task_name: str,
        cycles: int | None = None,
        require_confirmation: bool = False,
        *,
        overworld: bool = False,
    ) -> None:
        task = next((item for item in self.tasks if item.name == task_name), None)
        if task is None:
            messagebox.showerror("任务不可用", f"没有找到任务：{task_name}", parent=self.root)
            return
        if task_name == "4C刷取":
            # The dedicated launcher always uses the packaged 4C resources. It must
            # not depend on, or alter, the template group selected in the UI.
            task = replace(task, template_group="4c", enabled=True)
            if overworld:
                task = replace(task, steps=[replace(step, text="overworld") if step.action == "combat_4c" else step
                                            for step in task.steps])
        if self.target_mode.get() != "client":
            messagebox.showerror("模式不支持", "4C刷取目前只支持 PC 客户端窗口。", parent=self.root)
            return
        if require_confirmation and not messagebox.askyesno(
            "确认开始",
            f"将开始4C刷取（{cycles or 1}次）并操作游戏键盘与鼠标。请确认已经进入首领战斗。",
            parent=self.root,
        ):
            return
        self.max_cycles = cycles
        self.dry_run.set(False)
        if not self._ensure_admin_for_real_run():
            return
        self._start_worker([task])

    @staticmethod
    def _load_boss_challenge_settings():
        try:
            saved = json.loads(APP_SETTINGS_CONFIG.read_text(encoding="utf-8"))
            values = saved.get("boss_challenge", {}) if isinstance(saved,dict) else {}
        except (OSError,ValueError):
            values = {}
        if not isinstance(values,dict):
            values = {}
        options = BossChallengeEntrance(values.get("target"),values.get("level"))
        count = values.get("count",30)
        return {"target":options.target,"level":options.level,
                "count":count if type(count) is int and 1 <= count <= 9999 else 30}

    def _save_boss_challenge_settings(self, _event=None):
        try:
            count = int(self.boss_challenge_count.get().strip())
            target,level = self.boss_challenge_target.get(),self.boss_challenge_level.get()
            if target not in BOSS_AVATARS or level not in BossChallengeEntrance.LEVELS or not 1 <= count <= 9999:
                raise ValueError()
        except ValueError:
            self.status.set("战歌重奏：请选择关卡、等级，并填写1到9999次。")
            return False
        try:
            try:
                saved = json.loads(APP_SETTINGS_CONFIG.read_text(encoding="utf-8"))
            except (OSError,ValueError):
                saved = {}
            if not isinstance(saved,dict):
                saved = {}
            saved["boss_challenge"] = {"target":target,"level":level,"count":count}
            APP_SETTINGS_CONFIG.write_text(json.dumps(saved,ensure_ascii=False,indent=2),encoding="utf-8")
        except OSError as exc:
            self.status.set(f"战歌重奏设置保存失败：{exc}")
            return False
        self.status.set("战歌重奏关卡、等级和次数已保存。")
        return True

    def _start_boss_challenge(self):
        if not self._save_boss_challenge_settings():
            return
        if self.target_mode.get() != "client":
            messagebox.showerror("模式不支持", "战歌重奏自动刷取只支持PC客户端窗口。", parent=self.root)
            return
        base = next((task for task in self.tasks if task.name == "4C刷取"),None)
        if base is None:
            messagebox.showerror("任务不可用", "没有找到4C战斗配置。", parent=self.root)
            return
        self._boss_challenge_run = {"target":self.boss_challenge_target.get(),
                                    "level":self.boss_challenge_level.get()}
        task = replace(base,name="战歌重奏自动刷取",template_group="4c",enabled=True)
        self.max_cycles = int(self.boss_challenge_count.get())
        self.dry_run.set(False)
        if self._ensure_admin_for_real_run():
            self._start_worker([task])

    def _start_tower_challenge(self) -> None:
        if self.target_mode.get() != "client":
            messagebox.showerror("模式不支持", "自动战斗目前只支持 PC 客户端窗口。", parent=self.root)
            return
        task = WeeklyTask(name="自动战斗", enabled=True, weekday="any", template_group="tower",
                          description="从塔内光球前或已有怪物的画面开始，按分配的排轴战斗至挑战成功，保持结算界面。",
                          steps=[Step(action="tower_challenge", label="识别光球或怪物并挑战", timeout=1200)])
        self.max_cycles = None
        self.dry_run.set(False)
        if self._ensure_admin_for_real_run():
            self._start_worker([task])

    def _start_second_solaris(self) -> None:
        if self.target_mode.get() != "client":
            messagebox.showerror("模式不支持", "第二索拉需要 PC 客户端。", parent=self.root)
            return
        task = WeeklyTask(name="第二索拉：未名之梦",
                          steps=[Step(action="second_solaris", label="推进学院日程并领取活动奖励")])
        self.max_cycles = None
        self.dry_run.set(False)
        if self._ensure_admin_for_real_run():
            self._start_worker([task])

    def _start_wuwu_post(self) -> None:
        messagebox.showinfo("活动已结束", "「呜呜企划-整备」活动已结束，该功能入口已停用。", parent=self.root)

    def _start_dice_duel(self) -> None:
        if self.target_mode.get() != "client":
            messagebox.showerror("模式不支持", "方块对决·命运博弈需要 PC 客户端。", parent=self.root)
            return
        gadget_key = (self.dice_duel_gadget_key.get() or "T").strip()
        if not getattr(self, "_dice_duel_notice_shown", False):
            flight_tip = (
                f"当前已开启「隧铠」自动寻路飞行（键位：{gadget_key}，可在卡片下拉框改为 T/E 或禁用）。"
                if gadget_key != "禁用"
                else "当前已禁用隧铠自动飞行，传送后需手动走到 NPC 面前。"
            )
            proceed = messagebox.askokcancel(
                "方块对决·命运博弈",
                f"{flight_tip}\n\n"
                "启动后 WWBS 会根据当前进度自动寻敌、跳过对话、自动换装高阶方块并最优策略打完对局。\n\n"
                "点击「确定」立即开始。",
                parent=self.root,
            )
            if not proceed:
                return
            self._dice_duel_notice_shown = True
        task = WeeklyTask(name="方块对决·命运博弈",
                          steps=[Step(action="dice_duel", label="自适应推进方块对决·命运博弈", text=gadget_key)])
        self.max_cycles = None
        self.dry_run.set(False)
        if self._ensure_admin_for_real_run():
            self._start_worker([task])

    def _start_forgery(self) -> None:
        target = self.forgery_target.get().strip()
        try:
            count = int(self.forgery_count.get())
            if target not in FORGERY_ZONES or not 1 <= count <= 9999:
                raise ValueError
        except ValueError:
            messagebox.showerror("凝素领域", "请选择关卡，并填写 1 至 9999 的次数。", parent=self.root)
            return
        if self.target_mode.get() != "client":
            messagebox.showerror("模式不支持", "凝素领域需要 PC 客户端。", parent=self.root)
            return
        task = WeeklyTask(name="凝素领域挑战", template_group="daily",
                          steps=[Step(action="forgery_challenge", label="进入并刷取所选凝素领域",
                                      timeout=360, text=target)])
        self.max_cycles = count
        self.dry_run.set(False)
        if self._ensure_admin_for_real_run():
            self._start_worker([task])

    def _toggle_story_skip(self) -> None:
        if not self.story_skip_enabled.get():
            if getattr(self, '_story_skip_job', None) is self.stop_event:
                self._stop()
            return
        if self.target_mode.get() != "client" or (self.worker and self.worker.is_alive()):
            self.story_skip_enabled.set(False)
            messagebox.showinfo("剧情跳过", "请在 PC 客户端模式且其他快捷任务已停止时开启。", parent=self.root)
            return
        previous = self.stop_event
        self.max_cycles = None
        self.dry_run.set(False)
        self._start_worker([WeeklyTask(name="剧情跳过对话", steps=[Step(action="story_skip")])])
        if self.stop_event is previous:
            self.story_skip_enabled.set(False)
        else:
            self._story_skip_job = self.stop_event

    def _save_launch(self, _event=None):
        self._launch_config.update(channel=self.launch_channel.get(), auto=self.launch_auto.get())
        self._save_app_flag("game_launch", self._launch_config)

    def _launch_game(self):
        if self.target_mode.get() != "client":
            messagebox.showinfo("启动鸣潮", "请切换至 PC 客户端模式。", parent=self.root)
            return
        self.dry_run.set(False)
        if not is_running_as_admin():
            if not self._request_admin_restart("请求管理员权限，重启后继续启动鸣潮。", resume_launch=True):
                self._log("未取得管理员权限，启动已取消。")
            return
        self._start_worker([WeeklyTask(name="启动鸣潮", steps=[Step(action="launch_game")])])

    def _start_daily_routine(self, require_confirmation: bool = False) -> None:
        selected = self.daily_zone.get()
        if selected not in DAILY_ZONE_TEMPLATES:
            messagebox.showerror("请选择无音区", "请先滑动选择要挑战的无音区。", parent=self.root)
            return
        if self.target_mode.get() != "client":
            messagebox.showerror("模式不支持", "一键日常目前只支持 PC 客户端窗口。", parent=self.root)
            return
        if require_confirmation:
            if not messagebox.askyesno(
                "确认开始一键日常",
                f"将挑战“{selected}”两轮并领取日常奖励。\n\n"
                "体力不足时只会使用结晶单质或结晶溶剂；两者都没有就停止，绝不会使用星声。\n"
                "请确认角色当前位于可按 Esc 打开终端的大世界。",
                parent=self.root,
            ):
                return
        else:
            self._log(f"一键日常直接启动，目标为“{selected}”。")
        self._save_daily_zone()
        task = WeeklyTask(
            name="一键日常",
            enabled=True,
            weekday="any",
            description=(
                f"自动挑战 {selected} 两轮并领取活跃度与先约电台奖励；"
                "周度游历未完成时自动进入幻梦游园并执行15轮周常。"
            ),
            template_group="daily",
            steps=[
                Step(
                    action="daily_routine",
                    label=f"一键日常：{selected}",
                    timeout=600.0,
                )
            ],
        )
        self.max_cycles = 2
        self.dry_run.set(False)
        if not self._ensure_admin_for_real_run():
            return
        self._start_worker([task])

    def _preflight_enabled_run(self) -> None:
        """Catch common start-condition failures before the task's 8-second template timeout."""
        if self._preflight_running:
            self._pet_feedback("waiting", self._event_line("diagnose_start"), 2600)
            return
        if self.target_mode.get() != "client":
            self._run_enabled()
            return

        enabled_tasks = [task for task in self.tasks if task.enabled and self._is_due(task)]
        if not enabled_tasks:
            self._run_enabled()
            return
        if all(
            any(step.action == "move_to_visual_target" for step in getattr(task, "steps", []))
            for task in enabled_tasks
        ):
            self._log("群声共振模拟域使用场景识别，将在任务运行时直接检查目标与交互提示。")
            self._run_enabled()
            return

        if all(getattr(task, 'template_group', '') == 'default' and getattr(task, 'name', '') == DEFAULT_GROUP_NAME
               for task in enabled_tasks):
            self._log('周常将在运行时判断当前页面并接续，不要求开始游戏界面。')
            self._run_enabled()
            return

        self._preflight_running = True
        self._pet_feedback("review", self._event_line("check_start"), 2600)
        window_title = self.window_title.get()
        base_size = self._parse_resolution()
        template_dir = self._template_group_dir(self._task_template_group(enabled_tasks[0]))

        def finish_success(elapsed: float) -> None:
            self._preflight_running = False
            self._log(f"快速启动检查通过，用时 {elapsed:.2f} 秒。")
            self._run_enabled()

        def finish_failure(error_text: str, elapsed: float) -> None:
            self._preflight_running = False
            self._log(f"快速启动检查失败，用时 {elapsed:.2f} 秒。")
            self._handle_task_failure(error_text)

        def work() -> None:
            started = time.perf_counter()
            try:
                controller = ClientWindowController(window_title, base_size)
                controller.connect()
                self._warn_nonstandard_resolution(controller)
                preview = APP_DIR / "_runtime_screenshot.png"
                controller.screencap(preview)
                TemplateMatcher(template_dir).find_fast(
                    preview,
                    DIAGNOSTIC_START_TEMPLATE,
                    threshold=0.82,
                    scale=controller.scale,
                )
            except Exception as exc:
                elapsed = time.perf_counter() - started
                self._preserve_failure_preview(locals().get('controller'))
                self.root.after(0, lambda text=str(exc), seconds=elapsed: finish_failure(text, seconds))
                return
            elapsed = time.perf_counter() - started
            self.root.after(0, lambda seconds=elapsed: finish_success(seconds))

        threading.Thread(target=work, daemon=True).start()

    def _toggle_selected_enabled(self) -> None:
        task = self._selected_task()
        if not task:
            messagebox.showinfo("提示", "请先选择一个任务。")
            return
        task.enabled = not task.enabled
        ConfigStore(Path(self.config_path.get())).save(self.tasks)
        self._refresh_task_list()
        self._show_task(task)
        self._log(f"{task.name} 已{'启用' if task.enabled else '停用'}。")

    def _delete_selected_task(self) -> None:
        selection = self.task_list.curselection()
        if not selection:
            messagebox.showinfo("提示", "请先选择一个任务。")
            return
        index = selection[0]
        task = self.tasks[index]
        if not messagebox.askyesno("删除任务", f"确定删除任务“{task.name}”吗？"):
            return
        del self.tasks[index]
        ConfigStore(Path(self.config_path.get())).save(self.tasks)
        self._refresh_task_list()
        self.detail.delete("1.0", END)
        if self.tasks:
            next_index = min(index, len(self.tasks) - 1)
            self.task_list.selection_set(next_index)
            self._show_task(self.tasks[next_index])
        self._log(f"已删除任务：{task.name}")

    def _start_worker(self, tasks: list[WeeklyTask]) -> None:
        settings_dialog = getattr(self, '_settings_import_window', None)
        if settings_dialog is not None and settings_dialog.winfo_exists():
            messagebox.showinfo('本地设置', '请先确认或取消本地设置导入，再启动任务。', parent=settings_dialog)
            return
        if getattr(self, "_update_installing", False):
            messagebox.showinfo("正在更新", "更新准备期间不能启动自动任务。", parent=self.root)
            return
        if self.worker and self.worker.is_alive():
            messagebox.showinfo("提示", "任务正在运行中。")
            return
        if not self._ensure_admin_for_real_run():
            return
        if hasattr(self, "rotation_store") and not self._rotation_save():
            return
        if hasattr(self, "rotation_store"):
            self._rotation_run_store = validate_store(self.rotation_store)
            kinds = {"tower_challenge": "tower", "daily_routine": "daily", "combat_4c": "combat_4c",
                     "forgery_challenge": "forgery"}
            modes = {kinds[step.action] for task in tasks for step in task.steps if step.action in kinds}
            for mode in modes:
                selected = next(p for p in self._rotation_run_store['presets']
                                if p['id'] == self._rotation_run_store['modes'][mode])
                order = [n for n in selected['slot_order'] if any(m['slot'] == n for m in selected['modules'])]
                route = ' → '.join(f"{SLOT_NAMES[n]} {selected['slot_times'][str(n)]:g}秒" for n in order)
                self._log(f"本次{COMBAT_MODES[mode]}战斗轴：{selected['name']}，运行顺序：{route}（启动时快照）。")
                if selected["id"] != self._rotation_editing_id:
                    editing = self._rotation_current_preset()["name"]
                    self._log(f"当前编辑「{editing}」，{COMBAT_MODES[mode]}仍分配给「{selected['name']}」。"
                              "可在战斗排轴页修改任务分配。")
        tasks = [replace(task, template_group=self._task_template_group(task)) for task in tasks]
        self._last_started_tasks = copy.deepcopy(tasks)
        self._last_job_options = {'max_cycles': self.max_cycles,
            'dry_run': self.dry_run.get(),
            'daily_zone': self.daily_zone.get() if hasattr(self, 'daily_zone') else '',
            'skip_4c_absorb': self.skip_4c_absorb.get() if hasattr(self, 'skip_4c_absorb') else False,
            'absorb_4c_every': max(1, int(getattr(self, '_four_c_absorb_every_run', 1) or 1)),
            'auto_4c_revive': self.auto_4c_revive.get() if hasattr(self, 'auto_4c_revive') else False,
            'boss_challenge': copy.deepcopy(getattr(self, '_boss_challenge_run', {}))}
        self._last_task_started_at = time.monotonic()
        self._manual_stop_requested = False
        self._close_nonblocking_notice()
        if len(tasks) == 1:
            task = tasks[0]
            self.template_status.set(
                f"当前任务 {task.name}"
            )
        self.stop_event = threading.Event()
        self._pet_feedback("running", self._event_line("task_start"))
        self._set_pet_working(True)
        self.worker = threading.Thread(target=self._run_tasks, args=(tasks,), daemon=True)
        self.worker.start()

    def _run_tasks(self, tasks: list[WeeklyTask]) -> None:
        job_event = self.stop_event
        finish_feedback = None
        self._log(f"WWBS {APP_VERSION} 开始执行；周常使用1.5.0原版流程。")
        target = "PC 客户端窗口" if self.target_mode.get() == "client" else "模拟器 / ADB"
        self._log("预演模式：会识别模板，但不会点击。" if self.dry_run.get() else f"真实执行模式：将操作 {target}。")
        try:
            controller = self._make_controller()
            self._active_controller = controller
            if callable(getattr(type(controller), 'set_cancel_event', None)):
                controller.set_cancel_event(self.stop_event)
            action = tasks[0].steps[0].action if tasks and tasks[0].steps else ""
            if (action in ("launch_game", "daily_routine", "weekly_entry_check") and not self.dry_run.get()
                    and self.target_mode.get() == "client" and isinstance(controller, ClientWindowController)):
                from game_launch import prepare
                prepare(controller, dict(getattr(self, "_launch_config", {})), job_event, self._log, action == "launch_game")
                if job_event.is_set() or action == "launch_game":
                    return
            if hasattr(controller, "connect"):
                self._log(controller.connect())
                self._warn_nonstandard_resolution(controller)
            for level, message in display_findings(read_game_display(getattr(controller, 'hwnd', None))):
                if level in {'warning', 'error'}:
                    self._log(f"识别环境提醒：{message}")
            rotation_snapshot = getattr(self, "_rotation_run_store", self.rotation_store)
            presets_by_id = {preset["id"]: preset for preset in rotation_snapshot["presets"]}
            from rotation_overlay import rotation_strip
            strips = {mode: rotation_strip(presets_by_id[preset_id])
                      for mode, preset_id in rotation_snapshot["modes"].items()}
            last_strip = None

            def report_rotation(mode, module_id, *, resting=False):
                nonlocal last_strip
                hwnd = getattr(controller, "hwnd", None)
                if module_id is None:
                    last_strip = None
                    self._rotation_progress = None
                elif hwnd and not job_event.is_set():
                    last_strip = strips[mode][module_id].following(last_strip, resting=resting)
                    self._rotation_progress = job_event, hwnd, last_strip

            runner = TaskRunner(
                controller,
                self._log,
                self.dry_run.get(),
                self.stop_event,
                self.max_cycles,
                self.combat_skill_key.get(),
                self.combat_ultimate_key.get(),
                self.daily_zone.get(),
                False,
                notice=lambda message: self.root.after(
                    0,
                    lambda text=message: self._show_nonblocking_notice("提示", text),
                ),
                warning=lambda message: self.root.after(
                    0, lambda text=message: self._pet_feedback('waiting', text, 12000),
                ),
                daily_orb_confidence=orb_confidence(self.daily_orb_confidence.get()),
                weekly_test_mode=self.weekly_test_mode.get(),
                skip_4c_absorb=getattr(self, '_last_job_options', {}).get('skip_4c_absorb', False),
                absorb_4c_every=getattr(self, '_last_job_options', {}).get('absorb_4c_every', 1),
                auto_4c_revive=getattr(self, '_last_job_options', {}).get('auto_4c_revive', False),
                boss_challenge=(BossChallengeEntrance(**self._boss_challenge_run)
                                if any(task.name == "战歌重奏自动刷取" for task in tasks) else None),
                rotation_presets={mode: active_modules(rotation_snapshot, mode) for mode in COMBAT_MODES},
                rotation_times={mode: next(p["slot_times"] for p in rotation_snapshot["presets"]
                                           if p["id"] == rotation_snapshot["modes"][mode])
                                for mode in COMBAT_MODES},
                rotation_orders={mode: next(p["slot_order"] for p in rotation_snapshot["presets"]
                                            if p["id"] == rotation_snapshot["modes"][mode])
                                 for mode in COMBAT_MODES},
                rotation_feedback=report_rotation,
            )
            self._active_runner = runner
            if action == 'weekly_entry_check':
                from tasks.daily_verified import VerifiedDailyNavigation
                if not VerifiedDailyNavigation(runner).try_weekly_entry(None, check_only=True):
                    self._log('未确认大世界或索拉指南，入口检查停止，未开始游园。')
                return
            runner.weekly_resume_template = getattr(self, '_last_weekly_template', None)
            for task in tasks:
                if self.stop_event.is_set():
                    break
                runner.run_task(task)
                if runner.weekly_rewards_pending:
                    break
            self._log("执行结束。")
            if runner.weekly_rewards_pending:
                finish_feedback = lambda: self._pet_feedback("review", "周常已达上限，宝箱请再检查一下；本次不会自动关机。", 6500)
            elif self._manual_stop_requested:
                self._log("任务由用户手动停止，不会触发自动关机。")
            else:
                finish_feedback = self._handle_successful_task_completion
        except TaskNeedsReview as exc:
            text = str(exc)
            self._log('任务未完成，已停止输入：'+text)
            weekly = getattr(getattr(self, '_active_runner', None), '_weekly_runtime', None)
            if weekly is not None and not self._manual_stop_requested:
                self._last_weekly_template = getattr(weekly, '_failed_template', None)
                self._preserve_failure_preview(locals().get('controller'))
            is_dice_duel = any(
                any(step.action == "dice_duel" for step in task.steps)
                for task in getattr(self, "_last_started_tasks", [])
            )
            if is_dice_duel and not self._manual_stop_requested:
                finish_feedback = lambda message=text: (
                    self._pet_feedback('review', message, 12000),
                    messagebox.showinfo("方块对决·命运博弈", message, parent=self.root),
                )
            else:
                finish_feedback = lambda message=text: self._pet_feedback('review', message, 12000)
        except Exception as exc:
            if self._manual_stop_requested and self.stop_event.is_set():
                self._log('任务已手动停止，后台操作已退出。')
            else:
                error_text = str(exc)
                self._log(f"执行失败: {error_text}")
                active = getattr(self, '_active_runner', None)
                weekly = getattr(active, '_weekly_runtime', None)
                self._last_weekly_template = getattr(weekly, '_failed_template', None)
                self._preserve_failure_preview(locals().get('controller'))
                finish_feedback = lambda text=error_text: self._handle_task_failure(text)
        finally:
            job_event.set()
            self._rotation_progress = None
            self._active_runner = None
            self._active_controller = None
            self.max_cycles = None

            def finish_ui():
                if self.stop_event is not job_event:
                    return
                self._refresh_rotation_overlay()
                self._set_pet_working(False)
                if any(step.action == "story_skip" for task in tasks for step in task.steps):
                    self.story_skip_enabled.set(False)
                if finish_feedback is not None:
                    finish_feedback()

            self.root.after(0, finish_ui)

    @staticmethod
    def _find_wuthering_waves_windows() -> list[int]:
        """Return visible game client HWNDs (UnrealWindow only; excludes launchers)."""
        from windows_client import user32
        matches: list[int] = []

        @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
        def visit(hwnd, _lparam):
            if not user32.IsWindowVisible(hwnd):
                return True
            title = ClientWindowController._window_title(hwnd).strip().lower()
            kind = ClientWindowController._window_class_name_for(hwnd)
            if kind == "UnrealWindow" and title in ("鸣潮", "鳴潮", "wuthering waves"):
                matches.append(int(hwnd))
            return True

        user32.EnumWindows(visit, 0)
        return matches

    @staticmethod
    def _close_wuthering_waves_windows(hwnds: list[int], *, wait_seconds: float = 5.0) -> list[int]:
        """Send WM_CLOSE gracefully to each game window; force-terminate only verified game executables if hung."""
        from windows_client import user32
        wm_close = 0x0010
        pid_by_hwnd: dict[int, int] = {}
        for hwnd in hwnds:
            pid = wintypes.DWORD()
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            if pid.value:
                pid_by_hwnd[hwnd] = int(pid.value)
            user32.PostMessageW(hwnd, wm_close, 0, 0)
        deadline = time.monotonic() + max(0.0, wait_seconds)
        remaining = [hwnd for hwnd in hwnds if user32.IsWindow(hwnd)]
        while remaining and time.monotonic() < deadline:
            time.sleep(0.25)
            remaining = [hwnd for hwnd in remaining if user32.IsWindow(hwnd)]
        forced_pids: list[int] = []
        if not remaining:
            return forced_pids
        kernel = ctypes.WinDLL("kernel32")
        kernel.OpenProcess.restype = wintypes.HANDLE
        allowed = {"client-win64-shipping.exe", "wuthering waves.exe"}
        for hwnd in remaining:
            pid = pid_by_hwnd.get(hwnd)
            if not pid or pid in forced_pids:
                continue
            handle = kernel.OpenProcess(0x1001, False, pid)
            if not handle:
                continue
            try:
                buf = ctypes.create_unicode_buffer(1024)
                size = wintypes.DWORD(len(buf))
                if kernel.QueryFullProcessImageNameW(wintypes.HANDLE(handle), 0, buf, ctypes.byref(size)):
                    if Path(buf.value).name.lower() in allowed:
                        kernel.TerminateProcess(wintypes.HANDLE(handle), 0)
                        forced_pids.append(pid)
            finally:
                kernel.CloseHandle(wintypes.HANDLE(handle))
        return forced_pids

    def _schedule_close_game(self) -> None:
        hwnds = self._find_wuthering_waves_windows()
        if not hwnds:
            self._log("任务正常完成，未检测到运行中的鸣潮窗口，无需关闭。")
            return
        self._log("任务正常完成，正在关闭鸣潮客户端。")
        self._pet_feedback("review", "任务已经完成，正在关闭鸣潮客户端。", 6000)

        def worker():
            try:
                forced = self._close_wuthering_waves_windows(hwnds)
                if forced:
                    self._log(f"鸣潮客户端未在 5 秒内退出，已结束进程（PID: {', '.join(map(str, forced))}）。")
                else:
                    self._log("鸣潮客户端已关闭。")
            except OSError as exc:
                self._log(f"自动关闭鸣潮失败: {exc}")

        threading.Thread(target=worker, daemon=True).start()

    def _handle_successful_task_completion(self) -> None:
        self._pet_feedback("review", self._event_line("task_complete"))
        last_tasks = getattr(self, "_last_started_tasks", [])
        close_var = getattr(self, "auto_close_game_enabled", None)
        skip_close = any(
            any(step.action in {"story_skip", "launch_game"} for step in task.steps)
            for task in last_tasks
        )
        if (
            close_var is not None
            and close_var.get()
            and not self.dry_run.get()
            and not self._manual_stop_requested
            and not skip_close
        ):
            self._schedule_close_game()
        if any(any(step.action in {"tower_challenge", "forgery_challenge", "story_skip",
                                   "second_solaris", "wuwu_post", "dice_duel"} for step in task.steps)
               for task in last_tasks):
            self._log("本次任务已停止输入，保持当前／结算界面，不再操作，也不自动关机。")
            return
        if (
            not self.auto_shutdown_enabled.get()
            or self.dry_run.get()
            or self._manual_stop_requested
        ):
            return
        self._log("任务正常完成，已请求 Windows 在30秒后自动关机。")
        self._pet_feedback("review", "任务已经完成。电脑将在30秒后自动关机。", 9000)
        try:
            subprocess.Popen(
                [
                    "shutdown.exe",
                    "/s",
                    "/t",
                    "30",
                    "/c",
                    "wwbs 自动任务已完成，电脑将在30秒后关机。",
                ],
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        except OSError as exc:
            self._log(f"自动关机请求失败: {exc}")
            self._pet_feedback("failed", f"任务已经完成，但自动关机请求失败：{exc}", 7200)

    def _is_due(self, task: WeeklyTask) -> bool:
        if task.weekday == "any":
            return True
        today = datetime.now(LOCAL_TZ).strftime("%a").lower()
        aliases = {
            "mon": "mon",
            "tue": "tue",
            "wed": "wed",
            "thu": "thu",
            "fri": "fri",
            "sat": "sat",
            "sun": "sun",
            "周一": "mon",
            "周二": "tue",
            "周三": "wed",
            "周四": "thu",
            "周五": "fri",
            "周六": "sat",
            "周日": "sun",
            "周天": "sun",
        }
        return aliases.get(task.weekday.lower(), task.weekday.lower()) == today

    @staticmethod
    def _task_with_action(tasks: list[WeeklyTask], action: str) -> WeeklyTask | None:
        return next(
            (task for task in tasks if any(step.action == action for step in task.steps)),
            None,
        )

    def _make_controller(self):
        return ClientWindowController("自动", (1920, 1080))

    def _warn_nonstandard_resolution(self, controller):
        message = getattr(controller, 'resolution_notice', '')
        if not isinstance(message, str) or not message:
            return
        self._log('分辨率提醒：'+message)
        self.root.after(0, lambda text=message: self._pet_feedback('waiting', text, 12000))

    def _preserve_failure_preview(self, controller=None):
        path = getattr(controller, 'last_capture_path', None)
        source = Path(path) if isinstance(path, (str, Path)) else APP_DIR/'_runtime_screenshot.png'
        try:
            if not source.exists() or time.time()-source.stat().st_mtime > 120:
                return
            with Image.open(source) as image:
                image.verify()
            target = APP_DIR/'_failure_preview.png'
            shutil.copy2(source, target)
            self.root.after(0, lambda: self._show_preview(target, '报错时的游戏画面'))
        except (OSError, ValueError) as error:
            self._log(f'报错截图无法保存：{error}')

    def _parse_resolution(self) -> tuple[int, int]:
        return (1920, 1080)

    def _check_target(self) -> None:
        self._pet_feedback("review", self._event_line("check_start"), 2600)

        def work() -> None:
            try:
                if self.target_mode.get() == "adb":
                    output = AdbClient(self.adb_path.get(), self.device_id.get()).devices()
                    connected = [line for line in output.splitlines()[1:] if line.strip().endswith("device")]
                    self.device_status.set(f"已连接 {len(connected)} 台设备" if connected else "未发现可用设备")
                    self._log("ADB 设备列表:\n" + output)
                    if not connected:
                        raise RuntimeError("未发现可用设备")
                    preview = APP_DIR / "_target_preview.png"
                    AdbClient(self.adb_path.get(), self.device_id.get()).screencap(preview)
                    self.root.after(0, lambda: self._show_preview(preview, "模拟器画面"))
                else:
                    controller = ClientWindowController(self.window_title.get(), self._parse_resolution())
                    message = controller.connect()
                    self._warn_nonstandard_resolution(controller)
                    preview = APP_DIR / "_target_preview.png"
                    capture_method = controller.screencap(preview)
                    self.device_status.set("已找到 PC 窗口")
                    self._log(message)
                    self._log(f"PC 截图方式: {capture_method}")
                    self.root.after(0, lambda: self._show_preview(preview, "PC 客户端画面"))
                self.root.after(0, lambda: self._pet_feedback("waving", self._event_line("check_success")))
            except Exception as exc:
                self.device_status.set("检测失败")
                self._log(f"检测失败: {exc}")
                self.root.after(0, lambda: self._pet_feedback("failed", self._event_line("check_failure"), 4600))

        threading.Thread(target=work, daemon=True).start()

    def _screenshot(self) -> None:
        def work() -> None:
            try:
                target = APP_DIR / f"screenshot_{datetime.now().strftime('%Y%m%d_%H%M%S')}.png"
                controller = self._make_controller()
                if hasattr(controller, "connect"):
                    self._log(controller.connect())
                capture_method = controller.screencap(target)
                if capture_method:
                    self._log(f"PC 截图方式: {capture_method}")
                self._log(f"截图已保存: {target}")
            except Exception as exc:
                self._log(f"截图失败: {exc}")

        threading.Thread(target=work, daemon=True).start()

    def _stop(self) -> None:
        self._request_stop_now()
        self._refresh_rotation_overlay()
        self._pet_feedback("waiting", self._event_line("stop_requested"))
        self._log("已停止输入并释放按键，正在结束后台任务。")

    def _open_config_dir(self) -> None:
        messagebox.showinfo("程序目录", f"程序文件都在这里：\n{APP_DIR}")

    @staticmethod
    def _task_template_group(task: WeeklyTask) -> str:
        built_in = {'幻梦游园': DEFAULT_GROUP_KEY, '群声共振模拟域': '群声共振模拟域'}
        if task.name in built_in:
            return built_in[task.name]
        by_action = {'combat_4c': '4c', 'daily_routine': 'daily', 'forgery_challenge': 'daily',
                     'tower_challenge': 'tower', 'story_skip': DEFAULT_GROUP_KEY}
        return next((by_action[step.action] for step in task.steps if step.action in by_action),
                    App._template_group_key(task.template_group))

    @staticmethod
    def _template_group_key(group: str) -> str:
        return DEFAULT_GROUP_KEY if group == DEFAULT_GROUP_NAME else "tower" if group == "深塔挑战" else group

    @staticmethod
    def _template_group_name(group: str) -> str:
        return DEFAULT_GROUP_NAME if group == DEFAULT_GROUP_KEY else "深塔挑战" if group == "tower" else group

    @classmethod
    def _template_group_dir(cls, group: str) -> Path:
        group_key = cls._template_group_key(group)
        return TEMPLATES_DIR if group_key == DEFAULT_GROUP_KEY else TEMPLATES_DIR / group_key

    def _update_mode_label(self) -> None:
        if self.target_mode.get() != "client":
            self.device_status.set("ADB 设备未检测")
        self.root.bind("<Destroy>", self._stop_pc_window_poll, add="+")
        self._poll_pc_window()

    def _stop_pc_window_poll(self, event) -> None:
        if event.widget is self.root and self._pc_window_poll_job is not None:
            self.root.after_cancel(self._pc_window_poll_job)
            self._pc_window_poll_job = None

    def _poll_pc_window(self) -> None:
        if self.target_mode.get() == "client":
            try:
                ClientWindowController(self.window_title.get()).connect()
            except RuntimeError:
                status = "未找到 PC 窗口"
            else:
                status = "已找到 PC 窗口"
            if self.device_status.get() != status:
                self.device_status.set(status)
        self._pc_window_poll_job = self.root.after(2500, self._poll_pc_window)

    def _show_preview(self, image_path: Path, title: str) -> None:
        if not hasattr(self, "preview_canvas") or not image_path.exists():
            return
        self.preview_source = image_path
        self.preview_title = title
        if getattr(self, '_selected_top_tab', 0) != 0:
            self._preview_deferred = True
            return
        self._preview_deferred = False
        canvas_width, canvas_height = self._preview_canvas_size()
        render_key = (str(image_path), image_path.stat().st_mtime_ns, canvas_width, canvas_height, title)
        if getattr(self, '_preview_render_key', None) == render_key:
            return
        with Image.open(image_path) as source:
            image = source.convert("RGB")
        current_width = self.preview_canvas.winfo_width()
        current_height = self.preview_canvas.winfo_height()
        if abs(current_width - canvas_width) > 2 or abs(current_height - canvas_height) > 2:
            self.preview_canvas.configure(width=canvas_width, height=canvas_height)
        scale = min(canvas_width / image.width, canvas_height / image.height)
        preview_size = (max(1, int(image.width * scale)), max(1, int(image.height * scale)))
        preview = image.resize(preview_size, Image.Resampling.BILINEAR)
        self.preview_photo = ImageTk.PhotoImage(preview)
        self._preview_render_key = render_key
        self.preview_canvas.delete("all")
        x = (canvas_width - preview_size[0]) // 2
        y = (canvas_height - preview_size[1]) // 2
        self.preview_canvas.create_image(x, y, anchor="nw", image=self.preview_photo)
        self.preview_canvas.create_text(
            10,
            10,
            anchor="nw",
            text=title,
            fill="#ffffff",
            font=(FONT_FAMILY, 9, "bold"),
        )

    def _resize_preview_canvas(self, _event) -> None:
        if not hasattr(self, "preview_canvas"):
            return
        if getattr(self, '_selected_top_tab', 0) != 0:
            self._preview_deferred = True
            return
        self._preview_deferred = False
        width, height = self._preview_canvas_size()
        if abs(self.preview_canvas.winfo_width() - width) > 2 or abs(self.preview_canvas.winfo_height() - height) > 2:
            self.preview_canvas.configure(width=width, height=height)
        if self.preview_source and self.preview_source.exists():
            self._show_preview(self.preview_source, self.preview_title)
        else:
            self.preview_canvas.delete("all")
            self.preview_canvas.create_text(
                width // 2, height // 2,
                text="暂无截图\n运行任务后显示游戏画面",
                fill=COLORS["muted"], font=(FONT_FAMILY, 10), justify="center",
            )

    def _refresh_after_restore(self):
        self._preview_render_key = None
        if hasattr(self, 'preview_canvas'):
            self._resize_preview_canvas(None)
        for index in range(len(getattr(self, '_nav_buttons', ()))):
            self._draw_nav_button(index)

    def _preview_canvas_size(self) -> tuple[int, int]:
        parent_width = max(180, self.preview_canvas.master.winfo_width() - 28)
        available_height = min(PREVIEW_MAX_HEIGHT, max(PREVIEW_MIN_HEIGHT, int(self.root.winfo_height() * 0.29)))
        target_width = min(parent_width, int(available_height * PREVIEW_ASPECT))
        target_height = max(1, int(target_width / PREVIEW_ASPECT))
        return target_width, target_height

    def _describe_step(self, step: Step) -> str:
        label = f"{step.label}：" if step.label else ""
        if step.action == "wait":
            return f"{label}等待 {step.seconds} 秒"
        if step.action == "tap_image":
            return f"{label}寻找模板 {step.template}，找到后点击"
        if step.action == "tap_image_cycle":
            count = len(step.templates) if step.templates else len(
                [path for path in TEMPLATES_DIR.glob("menu*.png") if re.fullmatch(r"menu\d+\.png", path.name)]
            )
            loop_text = "循环执行，直到达到已选择的轮数或手动停止" if step.loop else "执行一轮"
            return f"{label}根据当前画面识别 {count} 个模板，支持重复选卡和中途接续，{loop_text}"
        if step.action == "move_to_visual_target":
            return f"{label}固定视角下用 W/A/S/D 靠近目标，出现 {step.template} 后按 F"
        if step.action == "combat_4c":
            return f"{label}持续战斗，击败后寻找并吸收金色目标，再点击重新挑战；支持10次或自定义次数循环"
        if step.action == "tower_challenge":
            return f"{label}靠近光球开始挑战；无光球且识别到敌方血条时直接按深塔排轴战斗，挑战成功后停止并保留结算页面"
        if step.action == "tap":
            return f"{label}点击固定位置 ({step.x}, {step.y})"
        if step.action == "swipe":
            return f"{label}从 ({step.x}, {step.y}) 滑到 ({step.x2}, {step.y2})"
        if step.action == "text":
            return f"{label}输入文字"
        return f"{label}{step.action}"

    def _weekday_label(self, weekday: str) -> str:
        labels = {
            "any": "每天",
            "mon": "周一",
            "tue": "周二",
            "wed": "周三",
            "thu": "周四",
            "fri": "周五",
            "sat": "周六",
            "sun": "周日",
        }
        return labels.get(weekday.lower(), weekday)

    def _log(self, message: str) -> None:
        with self._log_lock:
            stamp = datetime.now().strftime("%H:%M:%S")
            line = f"[{stamp}] {message}"
            self.log_queue.put(line)
            if self._session_log_path is not None:
                try:
                    # An older running instance must not recreate a pruned log.
                    with self._session_log_path.open("r+b") as output:
                        output.seek(0, os.SEEK_END)
                        output.write((line + "\n").encode("utf-8", errors="replace"))
                except OSError as exc:
                    self._session_log_path = None
                    self.log_queue.put(f"[{stamp}] 无法继续保存运行日志：{exc}")

    def _notify_mouse_move_failure(self) -> None:
        now = time.monotonic()
        if now - self._last_mouse_admin_warning_at < 12.0:
            return
        self._last_mouse_admin_warning_at = now
        self._pet_feedback("failed", self._event_line("mouse_move_failed"), 6800)

    def _drain_logs(self) -> None:
        self._refresh_rotation_overlay()
        lines = []
        # Bound each UI batch so a busy task cannot monopolize navigation input.
        for _ in range(60):
            try:
                line = self.log_queue.get_nowait()
            except queue.Empty:
                break
            if "鼠标没有移动成功" in line:
                self._notify_mouse_move_failure()
            lines.append(line)
        if lines:
            self.detail.insert(END, "\n" + "\n".join(lines))
            self.detail.see(END)
            if hasattr(self, "log_text"):
                self.log_text.insert(END, "\n".join(lines) + "\n")
                self.log_text.see(END)
            self.status.set(lines[-1])
        tracking = getattr(self, "worker", None) is not None and not self.stop_event.is_set()
        overlay = getattr(self, "_rotation_overlay", None)
        scrolling = tracking and overlay is not None and overlay.scrolling
        delay = 16 if scrolling or not self.log_queue.empty() else 32 if tracking else 120
        self.root.after(delay, self._drain_logs)


def ensure_default_config() -> None:
    TEMPLATES_DIR.mkdir(exist_ok=True)
    if DEFAULT_CONFIG.exists():
        return
    if BUNDLED_DEFAULT_CONFIG.exists() and BUNDLED_DEFAULT_CONFIG.resolve() != DEFAULT_CONFIG.resolve():
        shutil.copy2(BUNDLED_DEFAULT_CONFIG, DEFAULT_CONFIG)
        return
    sample = [
        WeeklyTask(
            name="图像识别点击示例",
            enabled=False,
            weekday="any",
            description="",
            steps=[
                Step(action="wait", label="等待画面稳定", seconds=1),
                Step(action="tap_image", label="识别并点击菜单按钮", template="menu.png", threshold=0.82, timeout=8, seconds=1),
            ],
        ),
        WeeklyTask(
            name="领取周常奖励示例",
            weekday="mon",
            description="示例坐标基于 1920x1080 横屏，需要按你的设备截图调整。",
            steps=[
                Step(action="wait", label="等待游戏主界面稳定", seconds=2),
                Step(action="tap", label="打开终端/菜单", x=1760, y=80, seconds=1),
                Step(action="tap", label="进入活动或任务入口", x=1480, y=460, seconds=1),
                Step(action="tap", label="领取可领取奖励", x=1650, y=920, seconds=1),
            ],
        ),
        WeeklyTask(
            name="周本路线占位",
            weekday="any",
            description="把这里替换为你的副本入口、传送和挑战确认步骤。",
            steps=[
                Step(action="wait", label="确认角色可操作", seconds=1.5),
                Step(action="tap", label="打开地图", x=120, y=80, seconds=1),
                Step(action="swipe", label="地图拖动示例", x=1000, y=540, x2=700, y2=540, duration_ms=400, seconds=1),
            ],
        ),
    ]
    ConfigStore(DEFAULT_CONFIG).save(sample)


def _parse_cli_args(argv):
    def seconds(value):
        number = float(value)
        if not math.isfinite(number) or number < 0:
            raise argparse.ArgumentTypeError('请输入非负秒数')
        return number

    parser = argparse.ArgumentParser(description='从命令行启动 WWBS 快捷任务。')
    parser.add_argument('--run', metavar='TASK')
    parser.add_argument('--run-wait', type=seconds, default=240, metavar='SECONDS')
    parser.add_argument('--run-delay', type=seconds, default=0, metavar='SECONDS')
    parser.add_argument('--admin-restarted', action='store_true', help=argparse.SUPPRESS)
    return parser.parse_args(argv)


def main() -> None:
    cli_request = _parse_cli_args(sys.argv[1:])
    if getattr(sys, 'frozen', False):
        bootstrap_own_settings(USER_SETTINGS_DIR, APP_DIR)
        sys.modules['aemeath_persona'].STATE_FILE = USER_SETTINGS_DIR/'aemeath-language-state.json'
    ensure_default_config()
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("ybpan34.wwbs.1.4.7")
    except Exception:
        pass
    root = Tk()
    root.withdraw()
    ui = App(root, cli_request=cli_request)
    show_ready_main_window(root, ui._on_main_window_ready, ui._refresh_after_restore)
    root.mainloop()


if __name__ == "__main__":
    main()

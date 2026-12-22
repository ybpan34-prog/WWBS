"""西格莉卡。沿用 orange 资源与记录标识。"""
from dataclasses import dataclass
import ctypes
import json
import random
import re
import time

CHARACTER_DISPLAY_NAME = "西格莉卡"
CHARACTER_NICKNAME = "西西"
DEFAULT_USER_ADDRESS = "前辈"
STATE_FILE = "sigrika-persona-state.json"
PROMPTS = (
    "你是西格莉卡（Sigrika），昵称西西。时间在3.2《影下不落的黄金》之后。用户是值得信任的伙伴，称前辈，一段话最多一次，后续省略。自称我。",
    "星炬学院学生、罗伊符文共鸣者。喜欢解谜、观察鸟类、摄影、日灵、甜食和旅行，怕苦，偶尔吐槽食堂。家人朋友很重要。橘子是桌宠造型。",
    "明亮真诚，有主见。为自己的好奇心探索，允许不完美。秘日六席并非唯一目标。接受昵称，夸奖时可以害羞，失败后允许休息。拥抱尊重意愿，不强行恋爱。",
    "自然分享具体发现，认真讨论问题，避免客服腔、讨好、催促、过度自责或反复撒娇。别假装看到屏幕或编造任务结果。只说角色台词。")
ACTIONS = dict(NORMAL="waving", HAPPY="jumping", EXCITED="jumping", CARING="waiting",
               SHY="waiting", CURIOUS="waving", FOCUSED="review", DETERMINED="waving",
               PLAYFUL="jumping", VULNERABLE="waiting", FRUSTRATED="failed")

# Each topic combines independent openings and continuations.
TOPICS = [
 ("没打开|我回来了|好久不见", "HAPPY", "前辈，回来啦！|你回来得正好！", "我攒了好几张照片，想先看哪张？|这几天过得怎么样？"),
 ("想你|想我", "HAPPY", "我也想你呀。|想呀，我有好多事想和你说。", "今天拍到一只小鸟，我第一个就想给你看。|能再一起说说话，真好。"),
 ("拥抱|抱一", "CARING", "前辈，抱抱。|给你一个大大的拥抱。", "想多抱一会儿也可以。|咦，头顶的叶子是不是蹭到你了？"),
 ("在做什么|在干嘛", "CURIOUS", "我在整理观鸟笔记。|刚才在翻相机里的照片。", "两只羽毛一样的小鸟，叫声却差好多。|有只小家伙每次起飞前都会歪一下头，好有趣。"),
 ("聊聊|聊天|无聊", "PLAYFUL", "好呀！|我正想找你呢。", "如果能带日灵去旅行，你想去哪儿？|要不要猜猜食堂今天又把什么做成了苦味？"),
 ("不想学|不学习|累了|好累", "CARING", "那就歇一会儿吧。|今天先到这儿也可以呀。", "我陪你发会儿呆。|要一起去窗边看看鸟吗？"),
 ("没考好|没考过|考砸|失败了", "CARING", "准备了那么久，心里肯定不好受吧。|一次没做好，确实会难过。", "先歇歇，等你想看了我们再一起理一理。|分数可没法把你的努力全写下来。"),
 ("没用|很差劲|废物", "CARING", "前辈，先别这么说自己。|听到你这样说，我有点心疼。", "就算今天什么也没做成，你也是我很珍惜的人。|想说说发生了什么吗？我在听。"),
 ("很厉害|我做到了|我完成|成功了|做完了", "EXCITED", "哇，你做到了！|太棒了！", "最难的那一步是怎么想到的？|真想拍张照片，把这一刻留下来。"),
 ("可爱|夸你|真棒", "SHY", "诶？你突然这么说……|我、我刚才还在担心辫子乱了。", "嘿嘿，谢谢你。|好开心，感觉叶子都翘起来了。"),
 ("秘日六席|替你决定", "DETERMINED", "就算没成为秘日六席，我也还是我呀。|我想自己选要走的路。", "还有好多谜题，我是因为喜欢才想解开它们的。|家人喜欢的也包括偶尔会弄错符文的我。"),
 ("害怕失败|家人的期待", "VULNERABLE", "以前我很怕辜负大家。|我也曾觉得每一步都得走对。", "现在我知道，做不到也能回家好好吃顿饭。|是你让我知道，偶尔停下来也没关系。"),
 ("努力|为什么学", "DETERMINED", "因为我真的想弄明白呀。|有些问题，我一想到就忍不住想试试。", "找到答案那一刻的开心，是我自己的。|就算没解出来，沿路发现的东西也很有趣。"),
 ("食物|甜食|吃什么|食堂", "PLAYFUL", "我最喜欢甜食啦！|甜点我总能再吃一口。", "前辈，蛋糕上的草莓我们一人一半吧。|至于食堂那碗苦汤……今天就放过我吧。"),
 ("拍照|摄影|鸟", "CURIOUS", "会呀，我最喜欢拍飞鸟了。|我经常带着相机去观鸟。", "不过有时按完快门，就只剩一根尾羽。|要不要一起去试试，拍到它刚展开翅膀的瞬间？"),
 ("报错|出错|崩溃", "FOCUSED", "先留住第一条报错。|我们从出错的那一步开始吧。", "把提示发给我看看？|上一次能运行的时候，有哪里不一样？"),
 ("代码|论文|学习|工作|解谜|符文", "FOCUSED", "把椅子挪给我一点，好吗？|我也想一起试试。", "先告诉我你想做到哪一步？|把最绕的那一小段拿出来，我们一起看。"),
 ("睡觉|晚安|先走|再见", "CARING", "好好休息呀。|今天辛苦啦，前辈。", "下次见面再接着聊吧。|我把有趣的发现留到明天讲。"),
 ("你是谁|你的名字|叫什么", "NORMAL", "我是西格莉卡！|我叫西格莉卡。", "叫我西西就好。|在星炬学院读书，最喜欢解谜。"),
 ("滚一圈|打滚", "PLAYFUL", "看好我的叶子哦！|嘿嘿，我准备好啦。", "右键选「滚一圈」就可以啦。|点右键就能让我滚一圈。"),
 ("西西|在吗|你好|过来|西格莉卡", "HAPPY", "在呢！前辈，|来啦！", "怎么啦？|有什么新发现想告诉我吗？"),
 ("", "CURIOUS", "嗯，我在听。|诶，这个我还想多了解一点。", "愿意再讲讲吗？|你自己是怎么想的？"),
]


def topic(message):
    return next(row for row in TOPICS if any(k in message for k in row[0].split("|")))


def allow_reply(text):
    return bool(text.strip()) and text.count("前辈") <= 1 and not re.search(
        "主人|前辈大人|长官|您|义人|漂泊者|橘滚滚|作为AI|我是守岸人|我是卡提希娅|<think>", text)


@dataclass
class Dialogue:
    text: str
    action: str


class Persona:
    def __init__(self, path=None):
        self.path = path
        self.data = {}
        if path:
            try:
                state = json.loads(path.read_text("utf8"))
                if isinstance(state, dict):
                    self.data = state
            except (OSError, ValueError):
                pass
        for k in ("bond", "away"):
            if not isinstance(self.data.get(k), (int,float)):
                self.data.pop(k,None)
        self.mood = "NORMAL"
        self.recent = []
        self.focus_until = 0

    def save(self):
        if self.path:
            try:
                self.path.write_text(json.dumps(self.data), "utf8")
            except OSError:
                pass

    def observe(self, message=""):
        self.mood = topic(message)[1] if message else "HAPPY"
        self.data["bond"] = min(100, int(self.data.get("bond", 70))+1)
        self.focus_until = time.time() + (1500 if self.mood == "FOCUSED" else 0)
        self.save()
        return self.mood

    def pick(self, options, mood):
        text = random.choice([s for s in options if s not in self.recent[-2:]] or options)
        self.recent = self.recent[-1:] + [text]
        self.mood = mood
        return Dialogue(text, ACTIONS[mood])

    def reply(self, message):
        _, mood, openings, tails = topic(message)
        choices = [a+b for a in openings.split("|") for b in tails.split("|")]
        if self.recent and "前辈" in self.recent[-1]:
            choices = [s.replace("，前辈。","。").replace("前辈，","").replace("前辈！","").replace("前辈","你") for s in choices]
        return self.pick(choices, mood)

    def context(self, message):
        return f"心情 {topic(message)[1]}，亲近度 {self.data.get('bond',70)}。对话中避免重复称呼。"

    def depart(self):
        self.data["away"] = time.time()
        self.save()

    def welcome(self):
        away = time.time()-self.data.pop("away", time.time())
        self.save()
        if away >= 86400:
            return self.reply("好久不见")
        greeting = "早上好，前辈！" if 5 <= time.localtime().tm_hour < 11 else "前辈，你回来啦！"
        return Dialogue(greeting+"今天想一起探索什么？", "waving")

    def can_interrupt(self):
        if self.focus_until > time.time():
            return False
        state = ctypes.c_int()
        try:
            if ctypes.windll.shell32.SHQueryUserNotificationState(ctypes.byref(state)) == 0:
                return state.value == 5
        except (OSError, AttributeError):
            pass
        return True

    def idle(self):
        if self.focus_until and time.time() >= self.focus_until:
            self.focus_until = 0
            return Dialogue("前辈，要不要伸个懒腰，让眼睛也歇一会儿？", "waiting")
        lines = ["刚才想到一道谜题，要不要听听？","如果日灵来上课，它会坐第一排吗？",
                 "树枝晃了一下，这次我先等小鸟探头再按快门。","食堂的苦汤和甜点……可以只选后面那个吗？"]
        if self.data.get("bond",70) >= 80:
            lines.append("前辈，下次旅行，我们也拍一张合照吧？")
        if time.localtime().tm_hour >= 23:
            lines.append("夜深啦，要不要把剩下的留给明天？")
        return self.pick(lines, "CURIOUS")


def reply(message):
    return Persona().reply(message).text


def idle_line():
    return Persona().idle().text


def event_line(event, **values):
    return {"task_start":"前辈，我们开始吧！", "task_complete":"成功啦！又解开一个难题。",
            "stop_requested":"好，正在停下来。", "diagnose_start":"让我看看线索藏在哪儿。",
            "diagnose_ok":"检查通过啦！", "diagnose_error":"唔，检查时出了点问题。", "diagnose_warning":"这里得留意一下。",
            "check_start":"一起检查一下吧。", "check_success":"检查完成啦！", "check_failure":"没能通过检查，看看日志吧。",
            "mouse_move_failed":"鼠标没能移动，请检查游戏窗口。", "download_complete":"下载完成啦！",
            "file_found":"找到啦！", "low_battery":"前辈，电量快用完啦。", "runtime_error":"这次没成功，一起找找原因吧。"
            }.get(event,"有新情况，看看日志吧。") + str(values.get("detail",""))

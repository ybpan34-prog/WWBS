import io
import json
import random
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import Mock, patch

from app import App
from local_agent import LocalAgentConfig, LocalCartethyiaAgent
from xiuan_persona import Emotion, Persona, allow_reply, event_line, topic_for


SCENARIOS = {
    "我回来了。": "return",
    "你想我了吗？": "did_miss",
    "我想你了。": "miss",
    "你爱我吗？": "love",
    "我喜欢你。": "like",
    "今天好累。": "tired",
    "我今天心情不好。": "upset",
    "我考试没考好。": "failure",
    "我要出去一趟。": "leave",
    "我准备睡觉了。": "sleep",
    "今天陪我聊聊天。": "chat",
    "你最近在做什么？": "doing",
    "给我弹首曲子。": "play_music",
    "你喜欢什么音乐？": "music",
    "你想和我一起去旅行吗？": "travel",
    "你还记得以前的事情吗？": "memory",
    "如果我以后不回来了呢？": "long_leave",
    "你只是一个程序吗？": "program",
    "你会不会觉得孤独？": "lonely",
    "我想一直陪着你。": "together",
}


class ShouanrenPersonaTests(unittest.TestCase):
    def test_all_requested_scenarios_use_the_real_offline_generator(self):
        persona = Persona(rng=random.Random(13))
        for message, topic in SCENARIOS.items():
            with self.subTest(message=message):
                self.assertEqual(topic_for(message), topic)
                replies = [persona.reply(message) for _ in range(3)]
                self.assertEqual(len({option.text for option in replies}), 3)
                self.assertTrue(all(allow_reply(option.text) for option in replies))
                self.assertTrue(all(option.action for option in replies))
        self.assertIn("爱", persona.reply("你爱我吗？").text)
        self.assertEqual(persona.reply("我不喜欢你").emotion, Emotion.SERIOUS)

    def test_proactive_timing_and_persona_state_survive_a_restart(self):
        start = datetime(2026, 12, 2, 10, 0)
        with tempfile.TemporaryDirectory() as tmp:
            file = Path(tmp) / "persona.json"
            persona = Persona(file, rng=random.Random(11))
            self.assertEqual(persona.welcome(start).emotion, Emotion.HAPPY)
            persona.observe("我想你了", start)
            persona.observe("我要学习", start)
            self.assertIn("学了", persona.idle(start + timedelta(minutes=46)).text)
            self.assertNotIn("学了", persona.idle(start + timedelta(minutes=47)).text)
            night = start.replace(hour=23)
            self.assertIn("很晚", persona.idle(night).text)
            again = Persona(file, rng=random.Random(11))
            self.assertEqual(again.affection, 81)
            self.assertNotIn("很晚", again.idle(night + timedelta(hours=2)).text)
            again.depart(night)
            returned = again.welcome(night + timedelta(days=3))
            self.assertTrue("好久" in returned.text or "终于" in returned.text)

    def test_offline_chat_uses_the_same_app_entry_point(self):
        ui = App.__new__(App)
        ui._shouanren = Persona(rng=random.Random(11))
        ui._agent_chat_busy = False
        ui.cartethyia_agent_enabled = Mock()
        ui.cartethyia_agent_enabled.get.return_value = False
        ui._show_pet_chat_composer = Mock()
        ui._record_pet_chat = Mock()
        ui._pet_feedback = Mock()
        ui.pet_name = "守岸人"
        ui._open_cartethyia_chat()
        ui._show_pet_chat_composer.assert_called_once()
        self.assertTrue(ui._send_pet_chat_message("我想你了"))
        self.assertEqual(ui._record_pet_chat.call_count, 2)
        self.assertEqual(ui._pet_feedback.call_args.args[0], "waiting")
        self.assertIn("想", ui._pet_feedback.call_args.args[1])

    def test_model_uses_the_persona_context_and_filters_wrong_tone(self):
        persona = Persona(rng=random.Random(4))
        config = LocalAgentConfig(enabled=True, model="mock")
        agent = LocalCartethyiaAgent(
            config, "已经拥有自己的感情和选择", character_name="守岸人",
            fallback_reply=lambda message: persona.reply(message).text,
            persona_context=persona.context, reply_filter=allow_reply,
        )
        remote = {"message": {"content": '{"reply":"主人，已收到指令。"}'}}
        with patch("local_agent.urllib.request.urlopen", return_value=io.BytesIO(json.dumps(remote).encode())) as endpoint:
            answer = agent.respond("你爱我吗？")
        request = endpoint.call_args.args[0]
        system = json.loads(request.data)["messages"][0]["content"]
        self.assertIn("自己的感情和选择", system)
        self.assertIn("直接回应想念或爱意", system)
        self.assertIn("爱", answer.text)
        self.assertTrue(allow_reply(answer.text))

    def test_existing_sillytavern_bridge_receives_character_context(self):
        persona = Persona(rng=random.Random(4))
        bridge = Mock()
        bridge.ask.return_value = "我刚写完两小节，想给你听。"
        agent = LocalCartethyiaAgent(
            LocalAgentConfig(enabled=True, provider="sillytavern"), "守岸人的完整设定",
            character_name="守岸人", bridge=bridge, persona_context=persona.context,
            reply_filter=allow_reply,
        )
        self.assertEqual(agent.respond("你最近在做什么？").text, bridge.ask.return_value)
        self.assertIn("守岸人的完整设定", bridge.ask.call_args.kwargs["persona"])
        self.assertIn("这一轮", event_line("diagnose_ok"))
        self.assertIn("超时", event_line("diagnose_error", detail="截图超时"))

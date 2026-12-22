import unittest
from unittest.mock import Mock
from pathlib import Path
from tempfile import TemporaryDirectory
import app
import orange_persona as s
from local_agent import LocalAgentConfig,LocalCartethyiaAgent

CASES = "西西！ 我回来了。 我想你了。 你想我了吗？ 抱一下。 你今天在做什么？ 陪我聊聊天。 我不想学习了。 我考试没考好。 我感觉自己很没用。 我今天做了一项很厉害的任务。 你真可爱。 你为什么这么努力？ 如果你不能成为秘日六席呢？ 你喜欢什么食物？ 你会拍照吗？ 陪我写代码。 程序又报错了。 我三天没打开你。 我要睡觉了。".split()


def chat():
    ui = app.App.__new__(app.App)
    ui._sigrika = s.Persona()
    ui.pet_name = "西格莉卡"
    ui.pet_id = "orange"
    ui._agent_chat_busy = False
    ui._record_pet_chat = ui._pet_feedback = Mock()
    ui.cartethyia_agent_enabled = Mock()
    ui.cartethyia_agent_enabled.get.return_value = False
    return ui


class SigrikaTests(unittest.TestCase):
    def test_chat(self):
        ui = chat()
        for message in CASES:
            answers = set()
            self.assertTrue(s.topic(message)[0])
            for _ in range(3):
                self.assertTrue(ui._send_pet_chat_message(message))
                answer = ui._pet_feedback.call_args.args[1]
                self.assertTrue(s.allow_reply(answer))
                answers.add(answer)
            self.assertGreaterEqual(len(answers),2)

    def test_return(self):
        with TemporaryDirectory() as d:
            path = Path(d)/s.STATE_FILE
            pet = s.Persona(path)
            pet.observe("写代码")
            self.assertFalse(pet.can_interrupt())
            pet.depart()
            other = s.Persona(path)
            self.assertEqual(other.data["bond"],71)
            self.assertTrue(other.welcome().text)
            self.assertTrue(other.idle().text)

    def test_external(self):
        bridge = Mock()
        bridge.ask.return_value = "我是卡提希娅"
        agent = LocalCartethyiaAgent(LocalAgentConfig(enabled=True,provider="sillytavern"),
            "\n".join(app.PET_AGENT_PROMPT_LAYERS["orange"]),character_name="西格莉卡",
            fallback_reply=s.reply,bridge=bridge,persona_context=s.Persona().context,reply_filter=s.allow_reply)
        self.assertNotIn("卡提希娅",agent.respond("西西！").text)
        self.assertIn("西格莉卡",bridge.ask.call_args.kwargs["persona"])

    def test_style(self):
        with TemporaryDirectory() as d:
            folder=Path(d)
            self.assertTrue(app.needs_style_guide(folder))
            for filename in ("local-settings-import.json","style-guide.done","pet-settings.json","theme-settings.json"):
                (folder/filename).touch()
                self.assertFalse(app.needs_style_guide(folder))
                (folder/filename).unlink()

    def test_failure(self):
        ui=chat()
        ui._pending_chat_pet=("orange","西格莉卡")
        ui._pending_persona_message="我没考好"
        ui._log=Mock()
        ui._finish_cartethyia_pet_chat(None,"timeout")
        self.assertEqual(ui._pet_feedback.call_args.args[0],"waiting")

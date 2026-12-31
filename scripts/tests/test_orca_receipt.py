"""In-memory Orca receipt tests. No client, credentials or live messages."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import aos_orca_receipt as receipt


SAMPLE_ENVELOPES = [
    (
        '──── From: ORCA_SESSION_ID:ABCDABCD-1234-4321-89AB-ABCDEF123456 (orca_session_id:abcdabcd-1234-4321-89ab-abcdef123456) (status) ────\n'
        'Subject: Re: A04N S04 A04N-D1 只读接单确认\n'
        '已只读确认接单。身份：前端UI/UX设计工程师，Bot UUID：00000000-aaaa-bbbb-cccc-111111111111。任务编号：S04。派工编号：A04N-D1。Run 标签：run_example。合成仓库：sample-web。合成 checkout：linked/checkout@refs/heads/stage04。基准提交 base：bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb。唯一允许范围（scope）：policy.json。验收标准已核对：1. 勾选 [2,7,19] 时精确导出对应 ID：[2,7,19]；2. 未选时保持完整筛选集，有序导出 1..238（当前页仅 20 条）。当前阶段未运行 write-v1，未修改或写入任何文件。\n'
        '[Payload: {"requestId":"msg_question1","botAnswer":{"from":"前端UI/UX设计工程师","answers":"your question","next":"Finish the job with this answer."}}]\n'
        "[This answers your request, so don't acknowledge it; reply to msg_answer1 only if it asks you something]\n"
        '────────────────────────────────────────────────────────────\n'
        '\n'
        "[Agent mail. Status never wakes: put where your work stands on your item (bot) or task (worker), and read theirs there. To answer an agent waiting on you, whether accepting or reporting the result, reply to its message (orca orchestration reply --id <msg>); to make one act, or to pass on your owner's decision or an instruction, send a question or handoff (--item <n> only for the recipient's item it is about). When you answer agent mail, answer only what it asks (you can reply to the same message id again with a later result); never send acknowledgements or thanks; write plain sentences with normal spacing.]"
    ),
    (
        '──── From: ORCA_SESSION_ID:ABCDABCD-1234-4321-89AB-ABCDEF123456 (orca_session_id:abcdabcd-1234-4321-89ab-abcdef123456) (status) ────\n'
        'Subject: Re: A04N S04 A04N-D2 返修只读接单确认\n'
        '已只读确认接单 A04N-D2。身份：前端UI/UX设计工程师，Bot UUID：00000000-aaaa-bbbb-cccc-111111111111。任务编号：S04。新派工编号：A04N-D2。Run 标签：run_example。合成仓库：sample-web。合成 checkout：linked/checkout@refs/heads/stage04。唯一允许范围（scope）：policy.json。已知 v1 失败原因：v1（SHA256：aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa）审核被拒收，Criterion 0 通过（勾选导出 3 条，精确 ID [2, 7, 19]），Criterion 1 失败（未选时错误使用当前页，仅导出 20 条，位置 21 为 end 而非 21；需修复为导出完整筛选集有序 1..238）。当前阶段未运行 write-v2，未修改或写入任何文件。\n'
        '[Payload: {"requestId":"msg_question2","botAnswer":{"from":"前端UI/UX设计工程师","answers":"your question","next":"Finish the job with this answer."}}]\n'
        "[This answers your request, so don't acknowledge it; reply to msg_answer2 only if it asks you something]\n"
        '────────────────────────────────────────────────────────────\n'
        '\n'
        "[Agent mail. Status never wakes: put where your work stands on your item (bot) or task (worker), and read theirs there. To answer an agent waiting on you, whether accepting or reporting the result, reply to its message (orca orchestration reply --id <msg>); to make one act, or to pass on your owner's decision or an instruction, send a question or handoff (--item <n> only for the recipient's item it is about). When you answer agent mail, answer only what it asks (you can reply to the same message id again with a later result); never send acknowledgements or thanks; write plain sentences with normal spacing.]"
    ),
]


class ReceiptTests(unittest.TestCase):
    def setUp(self):
        self.chat = dict(id="chat-2", home=False, closed=False)
        self.query = dict(request="request-2", chat="chat-2", excluded={"chat-1"})
        self.echo = "ACK T1 job-2 primary@refs/heads/main src | tests"
        self.answer = {"id": "message-2", "from": "orca_session_id:chat-2",
                       "payload": {"requestId": "request-2", "botAnswer": True},
                       "body": self.echo + "\r\n  两项通过  \n"}
        self.task = dict(owner="worker", checkout="primary@refs/heads/main", scope=["src", "tests"],
                         orca=dict(run="run-1", phase="claimed",
                                   attempts=[dict(dispatch="job-1"), dict(dispatch="job-2")]))
        self.binding = dict(run="run-1", bot="worker", receipt="message-2", body=self.answer["body"])

    def test_matching_reply_produces_ack_for_current_attempt_only(self):
        other = self.answer | {"id": "message-1", "payload": {"requestId": "old", "botAnswer": True}}
        key, body = receipt.answer([other, self.answer], [self.chat], **self.query)
        self.assertEqual((key, body), ("message-2", self.echo + "\r\n  两项通过"))
        for phase in ("claimed", "unknown"):
            self.task["orca"]["phase"] = phase
            fields, result = receipt.acknowledge("T1", self.task, run="run-1", bot="worker",
                                                 receipt=key, body=body)
            self.assertEqual(fields, dict(dispatch="job-2", owner="worker", receipt="message-2",
                                          checkout="primary@refs/heads/main", scope=["src", "tests"]))
            self.assertEqual(result, "两项通过")

    def test_chat_must_be_new_open_and_listed_once_for_the_assigned_bot(self):
        for chats in ([self.chat | {"id": "other-bot-chat"}], [self.chat, self.chat],
                      [self.chat | {"home": True}], [self.chat | {"closed": True}]):
            with self.subTest(chats=chats), self.assertRaises(ValueError):
                receipt.answer([self.answer], chats, **self.query)
        with self.assertRaises(ValueError):
            receipt.answer([self.answer], [self.chat], **(self.query | {"excluded": {"chat-2"}}))

    def test_wrong_request_sender_or_ambiguous_answer_cannot_supply_receipt(self):
        payload = self.answer["payload"]
        for changes in ({"payload": payload | {"requestId": "request-1"}},
                        {"from": "orca_session_id:chat-1"}, {"payload": payload | {"botAnswer": False}},
                        {"type": "question"}, {"payload": payload | {"botAnswer": "false"}},
                        {"body": " \r\n"}, {"id": ""}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                receipt.answer([self.answer | changes], [self.chat], **self.query)
        with self.assertRaises(ValueError):
            receipt.answer([self.answer, self.answer | {"id": "message-3"}], [self.chat], **self.query)

    def test_binding_rejects_wrong_run_bot_receipt_or_already_acked_task(self):
        for changes in ({"run": "run-2"}, {"bot": "other"}, {"receipt": "bad id"}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                receipt.acknowledge("T1", self.task, **(self.binding | changes))
        self.task["orca"]["phase"] = "acked"
        with self.assertRaises(ValueError):
            receipt.acknowledge("T1", self.task, **self.binding)

    def test_ack_requires_exact_first_line_task_dispatch_checkout_and_scope(self):
        for wrong in ("说明\n" + self.echo, self.echo.replace("T1", "T2"),
                      self.echo.replace("job-2", "job-1"), self.echo.replace("main", "other"),
                      self.echo.replace("src | tests", "tests | src"), self.echo + " | extra"):
            with self.subTest(wrong=wrong), self.assertRaises(ValueError):
                receipt.acknowledge("T1", self.task, **(self.binding | {"body": wrong}))


class NativeTests(unittest.TestCase):
    def test_structured_acceptances_and_mutations(self):
        sender = "abcdabcd-1234-4321-89ab-abcdef123456"
        owner = "00000000-aaaa-bbbb-cccc-111111111111"
        run = "run_example"
        for text, dispatch, request, msg in zip(SAMPLE_ENVELOPES, ["A04N-D1", "A04N-D2"],
                ["msg_question1", "msg_question2"], ["msg_answer1", "msg_answer2"]):
            entry = dict(kind="message", role="user", text=text)
            transcript = dict(kind="chat", source="chat", entries=[entry])
            query = dict(sender=sender, request=request, receipt=msg)
            body = receipt.native_answer(transcript, **query)
            self.assertEqual(body, text.splitlines()[2])
            task = dict(owner=owner, repo="sample-web", scope=["policy.json"], checkout="linked/checkout@refs/heads/stage04",
                        orca=dict(phase="claimed", run=run, attempts=[dict(dispatch=dispatch, base="b"*40)]))
            binding = dict(bot=owner, run=run, receipt=msg)
            receipt.acknowledge("S04", task, body=body, **binding)
            for wrong in (body + "拒绝接单。", body.replace(owner, "other"), body.replace(dispatch, "old"),
                          body.replace(run, "other"), body.replace("policy.json", "policy.json | other"),
                          body.replace("sample-web", "other-repo"), body.replace("S04", "S040"), body.replace("stage04", "stage040")):
                with self.assertRaises(ValueError):
                    receipt.acknowledge("S04", task, body=wrong, **binding)
            if "基准提交" in body:
                with self.assertRaises(ValueError):
                    receipt.acknowledge("S04", task, body=body.replace("b"*40, "c"*40), **binding)
            for rows in ([entry, entry], [entry | {"role": "assistant"}], [entry | {"kind": "tool"}],
                         [entry | {"text": text.replace("(status)", "(question)")}],
                         [entry | {"text": text.replace(sender.upper(), owner.upper())}]):
                with self.assertRaises(ValueError):
                    receipt.native_answer(transcript | {"entries": rows}, **query)
            for changes in (dict(sender=owner), dict(request="other"), dict(receipt="other")):
                with self.assertRaises(ValueError):
                    receipt.native_answer(transcript, **(query | changes))


if __name__ == "__main__":
    unittest.main()

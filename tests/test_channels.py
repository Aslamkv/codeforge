import io
import json
import re
import shlex
import socket
import stat
import sys
import time
import types
import urllib.parse
from pathlib import Path

import pytest

import tinkerkit.chat.channels as channels
import tinkerkit.chat.ledger as ledger
from tinkerkit.chat.channels import ChannelCommand, Channels, TelegramChannel, ask
from tinkerkit.chat.console import ChannelError
from tinkerkit.chat.ledger import Ledger
from tinkerkit.store import Store


class BotAPI:
    def __init__(self, **answers):
        self.answers = {
            name: list(value) if isinstance(value, list) else [value] for name, value in answers.items()
        }
        self.calls, self.headers_and_bodies = [], []
        self.family = socket.AF_INET

    def connection(self, wait):
        return Connection(self)


class Connection:
    def __init__(self, api):
        self.api, self.response, self.closed = api, None, False
        self.sock = types.SimpleNamespace(family=api.family)

    def request(self, method, path, data, headers):
        name = path.rsplit("/", 1)[1]
        self.api.headers_and_bodies.append((headers, data))
        self.api.calls.append((path, dict(urllib.parse.parse_qsl(data)) if isinstance(data, str) else {}))
        queue = self.api.answers.get(name, [{}])
        answer = queue.pop(0) if len(queue) > 1 else queue[0]
        if isinstance(answer, BaseException):
            raise answer
        status, body = (
            answer if isinstance(answer, tuple) else (200, json.dumps({"ok": True, "result": answer}))
        )
        self.response = io.BytesIO(body.encode())
        self.response.status = status

    def getresponse(self):
        return self.response

    def close(self):
        self.closed = True


def telegram(api, chats=("42",)):
    channel = TelegramChannel("bot", {"allowed": list(chats)}, {"token": "T0K"})
    channel.connection = api.connection
    return channel


def every_telegram_talks_to(monkeypatch, api):
    monkeypatch.setattr(TelegramChannel, "connection", lambda self, wait: api.connection(wait))


def keep_a_disabled_bot():
    Channels.keep("bot", {"kind": "telegram", "enabled": False, "allowed": ["42"]}, {"token": "t"})


class Sockets:
    def __init__(self, monkeypatch, connects=()):
        self.connects, self.tries, self.timeouts, self.closed = list(connects), [], [], 0
        monkeypatch.setattr(socket, "getaddrinfo", self.getaddrinfo)
        monkeypatch.setattr(socket, "create_connection", self.create_connection)

    def getaddrinfo(self, host, port, family=0, kind=0):
        return [
            (socket.AF_INET6, socket.SOCK_STREAM, 6, "", ("2001:db8::1", port, 0, 0)),
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("192.0.2.1", port)),
        ]

    def create_connection(self, address, timeout=None, source_address=None):
        self.tries.append((address, timeout))
        if self.connects and not self.connects.pop(0):
            raise TimeoutError("timed out")
        return self

    def settimeout(self, timeout):
        self.timeouts.append(timeout)

    def close(self):
        self.closed += 1

    def timeout(self):
        return self.timeouts[-1] if self.timeouts else self.tries[-1][1]


class Handshakes:
    def __init__(self, sockets, shakes=()):
        self.sockets, self.shakes, self.timeouts = sockets, list(shakes), []

    def wrap_socket(self, sock, server_hostname=None):
        self.timeouts.append(self.sockets.timeout())
        if self.shakes and not self.shakes.pop(0):
            raise TimeoutError("_ssl.c:1129: The handshake operation timed out")
        return sock


def connected(monkeypatch, wait, sockets, shakes=(), channel=None):
    channel = channel or TelegramChannel("bot", {"allowed": ["42"]}, {"token": "T0K"})
    connection = channel.connection(wait)
    handshakes = Handshakes(sockets, shakes)
    monkeypatch.setattr(connection, "context", handshakes)
    connection.connect()
    return connection, handshakes


@pytest.mark.spec("CHN-10")
def test_a_telegram_connection_whose_first_address_hangs_falls_to_the_next_within_connect_seconds(
    monkeypatch,
):
    sockets = Sockets(monkeypatch, connects=[False, True])
    connection, _ = connected(monkeypatch, 5, sockets)
    assert connection.sock is sockets
    assert sockets.tries == [
        (("2001:db8::1", 443), channels.CONNECT_SECONDS),
        (("192.0.2.1", 443), channels.CONNECT_SECONDS),
    ]
    assert channels.CONNECT_SECONDS == 1


@pytest.mark.spec("CHN-10")
def test_a_telegram_connection_whose_first_handshake_hangs_falls_to_the_next_address(monkeypatch):
    sockets = Sockets(monkeypatch)
    connection, handshakes = connected(monkeypatch, 30, sockets, shakes=[False, True])
    assert [address for address, _ in sockets.tries] == [("2001:db8::1", 443), ("192.0.2.1", 443)]
    assert handshakes.timeouts == [channels.CONNECT_SECONDS, channels.CONNECT_SECONDS]
    assert sockets.closed == 1 and connection.sock is sockets


@pytest.mark.spec("CHN-10")
def test_a_telegram_connection_answers_within_the_calls_own_wait(monkeypatch):
    sockets = Sockets(monkeypatch)
    connection, _ = connected(monkeypatch, 30, sockets)
    assert sockets.timeouts == [30] and connection.timeout == 30


@pytest.mark.spec("CHN-10")
def test_a_telegram_chat_answered_over_ipv4_connects_to_ipv4_first(monkeypatch):
    channel = telegram(BotAPI(getMe={"username": "b"}))
    channel.call("getMe")
    del channel.connection
    channel.open_connections.get_nowait()
    sockets = Sockets(monkeypatch)
    connected(monkeypatch, 5, sockets, channel=channel)
    assert [address for address, _ in sockets.tries] == [("192.0.2.1", 443)]


@pytest.mark.spec("CHN-10")
def test_a_telegram_connection_fails_when_no_address_connects(monkeypatch):
    Sockets(monkeypatch, connects=[False, False])
    with pytest.raises(TimeoutError):
        channels.connect_by_address((TelegramChannel.HOST, 443), None, 5)


@pytest.mark.spec("CHN-11")
def test_a_telegram_chat_answered_is_connected_by_the_family_of_its_address():
    api = BotAPI(getMe={"username": "b"})
    channel = telegram(api)
    assert channel.state == "connecting…"
    channel.call("getMe")
    assert channel.state == "connected (IPv4)"
    api.family = socket.AF_INET6
    channel.call("getMe")
    assert channel.state == "connected (IPv6)"


@pytest.mark.spec("CHN-11")
def test_a_telegram_chat_refused_is_still_connected():
    channel = telegram(BotAPI(getMe=(401, '{"ok": false, "description": "Unauthorized"}')))
    with pytest.raises(ChannelError):
        channel.call("getMe")
    assert channel.state == "connected (IPv4)"


@pytest.mark.spec("CHN-11")
def test_a_telegram_chat_the_network_fails_is_unreachable_with_the_reason():
    channel = telegram(BotAPI(getMe=[{"username": "b"}, OSError("reset"), OSError("no route")]))
    channel.call("getMe")
    with pytest.raises(OSError):
        channel.call("getMe")
    assert channel.state == "unreachable: no route"


@pytest.mark.spec("CNV-6")
def test_telegram_sends_the_banner_first_line_bold_last_line_italic():
    api = BotAPI(sendMessage={"message_id": 7})
    sent = telegram(api).send_banner("42", ["🔧 Tinker", "model qwen*3", "help lists commands"])
    assert sent == 7
    assert api.calls[-1][1]["text"] == "<b>🔧 Tinker</b>\nmodel qwen*3\n<i>help lists commands</i>"


@pytest.mark.spec("CHN-1")
def test_channels_settings_and_secrets(tinker_home, home_store):
    assert Channels.settings() == {}
    Channels.keep("bot", {"kind": "telegram", "enabled": True, "allowed": ["42"]}, {"token": "secret"})
    assert stat.S_IMODE((tinker_home / "tinker.db").stat().st_mode) == 0o600
    assert "secret" not in json.dumps(Channels.settings()) and Channels.secrets("bot") == {"token": "secret"}
    made = Channels.make("bot")
    assert (
        isinstance(made, TelegramChannel) and made.secrets == {"token": "secret"} and made.allowed == {"42"}
    )
    assert [channel.name for channel in Channels.enabled()] == ["bot"]
    with pytest.raises(SystemExit, match="no channel 'other'"):
        Channels.make("other")
    Channels.keep("odd", {"kind": "pigeon"})
    with pytest.raises(SystemExit, match="unknown kind 'pigeon'"):
        Channels.make("odd")
    (tinker_home / "tinker.db").write_bytes(b"not a database at all, just text " * 100)
    with pytest.raises(SystemExit, match="cannot be read"):
        Channels.settings()


@pytest.mark.spec("CHN-1")
def test_a_database_made_readable_to_others_is_made_private(tmp_path):
    path = tmp_path / "old.db"
    path.touch(mode=0o644)
    Store(path).put("channel_secrets", "bot", {"token": "secret"})
    assert stat.S_IMODE(path.stat().st_mode) == 0o600


@pytest.mark.spec("CHN-1")
def test_a_run_told_not_to_report_has_no_channels(monkeypatch):
    Channels.keep("bot", {"kind": "telegram", "enabled": True}, {})
    monkeypatch.setenv("TINKER_CHANNELS", "off")
    assert Channels.enabled() == []


@pytest.mark.spec("CHN-2")
def test_channel_command_list_enable_disable_remove(capsys):
    ChannelCommand.run([])
    assert "No channels yet" in capsys.readouterr().out
    keep_a_disabled_bot()
    ChannelCommand.run(["enable", "bot"])
    assert Channels.settings()["bot"]["enabled"] is True
    capsys.readouterr()
    ChannelCommand.run(["list"])
    listed = capsys.readouterr().out
    assert "bot" in listed and "telegram" in listed and "enabled" in listed and "chats: 42" in listed
    ChannelCommand.run(["disable", "bot"])
    assert Channels.settings()["bot"]["enabled"] is False
    with pytest.raises(SystemExit, match="no action 'fly'"):
        ChannelCommand.run(["fly"])
    with pytest.raises(SystemExit, match="no channel 'ghost'"):
        ChannelCommand.run(["enable", "ghost"])
    with pytest.raises(SystemExit, match="tinker channel enable NAME"):
        ChannelCommand.run(["enable"])
    ChannelCommand.run(["help"])
    assert "tinker channel start" in capsys.readouterr().out


class Goodbyes:
    def __init__(self, name):
        self.name, self.allowed, self.log = name, ["1"], []

    def show(self, chat, sent, text, **how):
        self.log.append(("show", chat, text))
        return [77]

    def lasting(self, chat, shown):
        pass

    def delete(self, chat, sent):
        self.log.append(("delete", chat, sent))

    clear = TelegramChannel.clear


@pytest.mark.spec("CNV-7", "CNV-9")
def test_the_goodbye_sender_clears_each_chat_posts_the_status_and_takes_the_question_out(
    monkeypatch, home_store, capsys
):
    made = {name: Goodbyes(name) for name in ("bot", "other")}
    monkeypatch.setattr(Channels, "make", lambda name: made[name])
    home_store.put("listening", "bot", {"1": 55})
    Ledger.kept("other", "1", 90)
    Ledger.lasting("other", "1", 91)
    goodbye = {
        "status": "💤 **Tinker** · not listening",
        "channels": ["bot", "other"],
        "question": {"channel": "bot", "chat": "1", "messages": [102, 103]},
    }
    ChannelCommand.run(["goodbye", json.dumps(goodbye)])
    said = ("show", "1", "💤 **Tinker** · not listening")
    assert set(made["bot"].log) == {("delete", "1", 55), said, ("delete", "1", 102), ("delete", "1", 103)}
    assert made["other"].log == [("delete", "1", 90), said]
    assert home_store.get("listening", "bot") == {"1": 77}
    assert capsys.readouterr().out == "" and "goodbye" not in ChannelCommand.USAGE


@pytest.mark.spec("CHN-2")
def test_removing_a_channel_asks_first():
    keep_a_disabled_bot()
    with pytest.raises(SystemExit, match="Nothing deleted: run tinker channel remove bot in a terminal"):
        ChannelCommand.run(["remove", "bot"])
    assert "bot" in Channels.settings()
    ChannelCommand.run(["remove", "bot", "--yes"])
    assert Channels.settings() == {} and Channels.secrets("bot") == {}


@pytest.mark.spec("CHN-2")
def test_channel_add_from_options(monkeypatch, capsys):
    api = BotAPI(getMe={"username": "my_bot"})
    every_telegram_talks_to(monkeypatch, api)
    ChannelCommand.run(["add", "--kind", "telegram", "--name", "home", "--token", "abc", "--chat", "42, 43"])
    assert Channels.settings()["home"] == {
        "kind": "telegram",
        "enabled": False,
        "allowed": ["42", "43"],
        "who": "@my_bot",
    }
    assert Channels.secrets("home") == {"token": "abc"}
    assert api.calls[0][0] == "/botabc/getMe" and "It starts disabled" in capsys.readouterr().out
    a_telegram_add = ["add", "--kind", "telegram", "--token", "abc", "--chat", "1"]
    for argv, why in (
        (a_telegram_add + ["--name", "home"], "exists"),
        (a_telegram_add + ["--name", "-bad"], "letters, digits"),
        (["add", "--kind", "pigeon"], "no channel kind"),
        (["add", "oops"], "unexpected 'oops'"),
    ):
        with pytest.raises(SystemExit, match=why):
            ChannelCommand.run(argv)


@pytest.mark.spec("CHN-2")
def test_channel_add_with_a_token_that_does_not_work(monkeypatch):
    api = BotAPI(getMe=(401, '{"ok": false, "description": "Unauthorized"}'))
    every_telegram_talks_to(monkeypatch, api)
    with pytest.raises(SystemExit, match="does not work with that: Telegram refused getMe: 401"):
        ChannelCommand.run(["add", "--kind", "telegram", "--name", "home", "--token", "bad", "--chat", "1"])
    assert Channels.settings() == {}


@pytest.mark.spec("CHN-5")
def test_call_posts_form_fields_and_gives_the_result():
    api = BotAPI(sendMessage={"message_id": 7})
    assert telegram(api).call("sendMessage", chat_id="42", text="hi", parse_mode=None) == {"message_id": 7}
    assert api.calls == [("/botT0K/sendMessage", {"chat_id": "42", "text": "hi"})]


@pytest.mark.spec("CHN-5")
def test_call_refused_and_dropped():
    with pytest.raises(ChannelError, match="Telegram refused getMe: 409"):
        telegram(BotAPI(getMe=(409, "Conflict"))).call("getMe")
    once = BotAPI(getMe=[OSError("reset"), {"username": "b"}])
    assert telegram(once).call("getMe") == {"username": "b"} and len(once.calls) == 2
    with pytest.raises(OSError, match="Telegram did not answer getMe"):
        telegram(BotAPI(getMe=[OSError("reset"), OSError("reset")])).call("getMe")


@pytest.mark.spec("CHN-5")
def test_call_waits_out_too_many_requests(monkeypatch):
    slept = []
    monkeypatch.setattr(channels.time, "sleep", slept.append)
    busy = (429, json.dumps({"ok": False, "error_code": 429, "parameters": {"retry_after": 5}}))
    assert telegram(BotAPI(getMe=[busy, {"username": "b"}])).call("getMe") == {"username": "b"}
    assert slept == [5]
    with pytest.raises(ChannelError, match="Telegram refused getMe: 429"):
        telegram(BotAPI(getMe=busy)).call("getMe")


@pytest.mark.spec("CHN-6")
def test_receive(monkeypatch):
    updates = [
        {
            "update_id": 10,
            "message": {"message_id": 5, "text": "hello", "chat": {"id": 42}, "from": {"username": "me"}},
        },
        {"update_id": 11, "message": {"message_id": 6, "chat": {"id": 42}, "photo": []}},
    ]
    api = BotAPI(getUpdates=[updates])
    channel = telegram(api)
    messages = channel.receive(1)
    assert [(message.chat, message.text, message.sender, message.id) for message in messages] == [
        ("42", "hello", "me", 5)
    ]
    assert channel.offset == 12 and channel.live_message_ids["42"] == [5, 6]
    monkeypatch.setattr(channels.time, "sleep", lambda seconds: None)
    assert telegram(BotAPI(getUpdates=[OSError("down"), OSError("down")])).receive(1) == []


def group_message(number, text=None, **fields):
    message = {"message_id": number, "chat": {"id": 42, "type": "supergroup"}, "from": {"username": "me"}}
    return {"update_id": number, "message": message | ({"text": text} if text else {}) | fields}


@pytest.mark.spec("CHN-12")
def test_a_group_chat_gives_only_the_messages_addressed_to_tinker():
    updates = [
        group_message(1, "hello all"),
        group_message(2, "t status"),
        group_message(3, "T  what is new"),
        group_message(4, "@tinkerbot list files"),
        group_message(5, "/status@tinkerbot"),
        group_message(6, "/status@otherbot"),
        group_message(7, "/status"),
        group_message(8, "yes", reply_to_message={"message_id": 1, "from": {"id": 99}}),
        group_message(9, "no", reply_to_message={"message_id": 2, "from": {"id": 7}}),
        group_message(10, "tea time"),
        group_message(11, "t"),
    ]
    api = BotAPI(getUpdates=[updates], getMe={"id": 99, "username": "tinkerbot"})
    channel = telegram(api)
    assert [message.text for message in channel.receive(1)] == [
        "status",
        "what is new",
        "list files",
        "/status",
        "yes",
    ]
    assert channel.offset == 12


@pytest.mark.spec("CHN-12")
def test_a_private_chat_gives_every_message():
    updates = [
        {"update_id": 1, "message": {"message_id": 1, "text": "hello", "chat": {"id": 42, "type": "private"}}}
    ]
    assert [message.text for message in telegram(BotAPI(getUpdates=[updates])).receive(1)] == ["hello"]


@pytest.mark.spec("CHN-12")
def test_a_file_sent_to_a_group_is_taken_only_with_an_addressed_caption(monkeypatch):
    monkeypatch.setattr(TelegramChannel, "downloaded", lambda self, file_id, name: f"/tmp/{name}")
    document = {"file_id": "F", "file_name": "notes.txt"}
    updates = [
        group_message(1, document=document),
        group_message(2, document=document, caption="look"),
        group_message(3, document=document, caption="t summarise it"),
    ]
    api = BotAPI(getUpdates=[updates], getMe={"id": 99, "username": "tinkerbot"})
    assert [message.text for message in telegram(api).receive(1)] == ["/read /tmp/notes.txt", "summarise it"]


def album_part(number, chat=None, **fields):
    photo = [{"file_id": f"S{number}", "file_size": 1}, {"file_id": f"F{number}", "file_size": 9}]
    message = {"message_id": number, "chat": chat or {"id": 42}, "media_group_id": "G", "photo": photo}
    return {"update_id": number, "message": message | fields}


def received_album(monkeypatch, polls, **answers):
    monkeypatch.setattr(
        TelegramChannel, "downloaded", lambda self, file_id, name: Path("/tmp/my album") / name
    )
    api = BotAPI(getUpdates=polls, **answers)
    channel = telegram(api)
    texts = [[message.text for message in channel.receive(5)] for _ in polls]
    waits = [call["timeout"] for path, call in api.calls if path.endswith("getUpdates")]
    return texts, waits, api


@pytest.mark.spec("CHN-9")
def test_an_album_over_two_polls_is_one_read_of_every_photo_then_its_caption(monkeypatch):
    polls = [[album_part(5)], [album_part(6, caption="compare them")], []]
    texts, waits, _ = received_album(monkeypatch, polls)
    paths = ["/tmp/my album/photo-5.jpg", "/tmp/my album/photo-6.jpg"]
    assert texts == [[], [], ["/read " + shlex.join(paths), "compare them"]]
    assert waits == ["5", str(channels.ALBUM_SECONDS), str(channels.ALBUM_SECONDS)]


@pytest.mark.spec("CHN-9")
def test_an_album_photo_that_cannot_be_taken_is_said_and_the_rest_read(monkeypatch):
    polls = [[album_part(5), album_part(6, photo=[{"file_id": "F6", "file_size": 30_000_000}])], []]
    texts, _, api = received_album(monkeypatch, polls, sendMessage={"message_id": 9})
    assert texts == [[], ["/read " + shlex.quote("/tmp/my album/photo-5.jpg")]]
    assert "photo-6.jpg is larger than a bot may download" in api.calls[-1][1]["text"]


@pytest.mark.spec("CHN-9")
def test_photos_sent_one_by_one_stay_separate_reads(monkeypatch):
    monkeypatch.setattr(TelegramChannel, "downloaded", lambda self, file_id, name: f"/tmp/{name}")
    photo = [{"file_id": "F", "file_size": 1}]
    updates = [
        {"update_id": number, "message": {"message_id": number, "chat": {"id": 42}, "photo": photo}}
        for number in (5, 6)
    ]
    assert [message.text for message in telegram(BotAPI(getUpdates=[updates])).receive(1)] == [
        "/read /tmp/photo.jpg",
        "/read /tmp/photo.jpg",
    ]


@pytest.mark.spec("CHN-12")
def test_an_album_sent_to_a_group_is_taken_only_with_an_addressed_caption(monkeypatch):
    group = {"id": 42, "type": "supergroup"}
    me = {"getMe": {"id": 99, "username": "tinkerbot"}}
    unaddressed = [[album_part(5, group), album_part(6, group, caption="look")], []]
    assert received_album(monkeypatch, unaddressed, **me)[0] == [[], []]
    addressed = [[album_part(5, group), album_part(6, group, caption="t which is older?")], []]
    paths = ["/tmp/my album/photo-5.jpg", "/tmp/my album/photo-6.jpg"]
    assert received_album(monkeypatch, addressed, **me)[0] == [
        [],
        ["/read " + shlex.join(paths), "which is older?"],
    ]


@pytest.mark.spec("CNV-24")
def test_a_fresh_answer_button_tap_arrives_as_fresh():
    tapped = {"id": "q1", "from": {"username": "me"}, "message": {"message_id": 7, "chat": {"id": 42}}}
    updates = [
        {"update_id": 10, "callback_query": dict(tapped, data="/fresh")},
        {"update_id": 11, "callback_query": dict(tapped, id="q2", data="other")},
    ]
    api = BotAPI(getUpdates=[updates])
    messages = telegram(api).receive(1)
    assert [(message.chat, message.text, message.sender) for message in messages] == [("42", "/fresh", "me")]
    answered = [
        fields["callback_query_id"] for path, fields in api.calls if path.endswith("answerCallbackQuery")
    ]
    assert answered == ["q1", "q2"]


@pytest.mark.spec("CHN-6")
def test_a_tap_takes_the_buttons_off_its_message():
    tapped = {"id": "q1", "message": {"message_id": 7, "chat": {"id": 42}}, "data": "/confirm"}
    api = BotAPI(getUpdates=[[{"update_id": 10, "callback_query": tapped}]])
    channel = telegram(api)
    channel.offer_fresh("42", 7)
    assert [message.text for message in channel.receive(1)] == ["/confirm"]
    path, fields = api.calls[-1]
    assert path.endswith("editMessageReplyMarkup") and (fields["chat_id"], fields["message_id"]) == (
        "42",
        "7",
    )
    assert "reply_markup" not in fields and channel.kept_buttons("42", 7) == {}
    api = BotAPI(
        getUpdates=[[{"update_id": 10, "callback_query": tapped}]], editMessageReplyMarkup=OSError("down")
    )
    assert [message.text for message in telegram(api).receive(1)] == ["/confirm"]


@pytest.mark.spec("CNV-24")
def test_offer_fresh_puts_a_button_on_the_reply():
    api = BotAPI()
    telegram(api).offer_fresh("42", 7)
    [(path, fields)] = api.calls
    assert (
        path.endswith("editMessageReplyMarkup") and fields["chat_id"] == "42" and fields["message_id"] == "7"
    )
    assert json.loads(fields["reply_markup"]) == {
        "inline_keyboard": [[{"text": "🔄 Fresh answer", "callback_data": "/fresh"}]]
    }
    telegram(BotAPI(editMessageReplyMarkup=OSError("down"))).offer_fresh("42", 7)


@pytest.mark.spec("CNV-24")
def test_an_edit_keeps_the_fresh_answer_button():
    api = BotAPI(
        editMessageText=[{}, {}, (400, "message to edit not found"), {}],
        sendMessage={"message_id": 9},
    )
    channel = telegram(api)
    channel.offer_fresh("42", 7)
    button = api.calls[-1][1]["reply_markup"]
    channel.edit("42", 7, "more")
    assert api.calls[-1][1]["reply_markup"] == button
    channel.edit("42", 8, "other")
    assert "reply_markup" not in api.calls[-1][1]
    assert channel.edit("42", 7, "gone") == 9
    assert api.calls[-1][0].endswith("sendMessage") and api.calls[-1][1]["reply_markup"] == button
    channel.edit("42", 9, "again")
    assert api.calls[-1][1]["reply_markup"] == button


@pytest.mark.spec("CNV-25")
def test_offer_leave_puts_a_leave_button_on_the_answer():
    api = BotAPI()
    telegram(api).offer_leave("42", 7, "📕 Leave #3")
    [(path, fields)] = api.calls
    assert (
        path.endswith("editMessageReplyMarkup") and fields["chat_id"] == "42" and fields["message_id"] == "7"
    )
    assert json.loads(fields["reply_markup"]) == {
        "inline_keyboard": [[{"text": "📕 Leave #3", "callback_data": "/leave"}]]
    }
    telegram(BotAPI(editMessageReplyMarkup=OSError("down"))).offer_leave("42", 7, "📕 Leave #3")


@pytest.mark.spec("CNV-25")
def test_offer_run_puts_run_then_leave_on_the_proposal():
    api = BotAPI()
    telegram(api).offer_run("42", 7, "🚪 Leave #3")
    [(path, fields)] = api.calls
    assert (
        path.endswith("editMessageReplyMarkup") and fields["chat_id"] == "42" and fields["message_id"] == "7"
    )
    assert json.loads(fields["reply_markup"]) == {
        "inline_keyboard": [
            [
                {"text": "✅ Run", "callback_data": "/confirm"},
                {"text": "🚪 Leave #3", "callback_data": "/leave"},
            ]
        ]
    }
    telegram(BotAPI(editMessageReplyMarkup=OSError("down"))).offer_run("42", 7, "🚪 Leave #3")


@pytest.mark.spec("RTE-6")
def test_offer_yes_no_puts_yes_then_no_on_the_proposal():
    api = BotAPI()
    telegram(api).offer_yes_no("42", 7)
    [(path, fields)] = api.calls
    assert (
        path.endswith("editMessageReplyMarkup") and fields["chat_id"] == "42" and fields["message_id"] == "7"
    )
    assert json.loads(fields["reply_markup"]) == {
        "inline_keyboard": [
            [
                {"text": "✅ Yes", "callback_data": "/confirm"},
                {"text": "❌ No", "callback_data": "/cancel"},
            ]
        ]
    }
    telegram(BotAPI(editMessageReplyMarkup=OSError("down"))).offer_yes_no("42", 7)


@pytest.mark.spec("INT-1")
def test_offer_answers_puts_skip_then_leave_on_the_question():
    api = BotAPI()
    telegram(api).offer_answers("42", 7)
    [(path, fields)] = api.calls
    assert (
        path.endswith("editMessageReplyMarkup") and fields["chat_id"] == "42" and fields["message_id"] == "7"
    )
    assert json.loads(fields["reply_markup"]) == {
        "inline_keyboard": [
            [{"text": "⏭ Skip", "callback_data": "/skip"}, {"text": "🚪 Leave", "callback_data": "/leave"}]
        ]
    }
    telegram(BotAPI(editMessageReplyMarkup=OSError("down"))).offer_answers("42", 7)


@pytest.mark.spec("CHN-6")
def test_skip_waiting_moves_past_old_messages():
    channel = telegram(BotAPI(getUpdates=[[{"update_id": 99}]]))
    channel.skip_waiting()
    assert channel.offset == 100


@pytest.mark.spec("CHN-6")
def test_offer_lists_the_commands_in_the_bots_menu():
    api = BotAPI(setMyCommands=True)
    telegram(api).offer([("model", "the model every build uses"), ("help", "x" * 300)])
    path, fields = api.calls[-1]
    menu = json.loads(fields["commands"])
    assert path.endswith("/setMyCommands") and [item["command"] for item in menu] == ["model", "help"]
    assert len(menu[1]["description"]) == 256
    telegram(BotAPI(setMyCommands=OSError("down"))).offer([("help", "this list")])


@pytest.mark.spec("CHN-7")
def test_send_and_edit_post_html_with_a_plain_fallback():
    api = BotAPI(
        sendMessage=[(400, "Bad Request: can't parse entities"), {"message_id": 8}],
        editMessageText=[(400, "message is not modified"), (400, "message to edit not found")],
    )
    channel = telegram(api)
    assert channel.send("42", "**hi** tinker resume abc") == 8
    html_call, plain_call = api.calls[0][1], api.calls[1][1]
    assert html_call["text"] == "<b>hi</b> /resume abc" and html_call["parse_mode"] == "HTML"
    assert plain_call["text"] == "hi /resume abc" and "parse_mode" not in plain_call
    api.answers["sendMessage"] = [{"message_id": 9}]
    unchanged_keeps_its_message, gone_is_sent_anew = 8, 9
    assert channel.edit("42", 8, "same") == unchanged_keeps_its_message
    assert channel.edit("42", 8, "new text") == gone_is_sent_anew
    assert [path.rsplit("/", 1)[1] for path, _ in api.calls[-2:]] == ["deleteMessage", "sendMessage"]
    assert channel.edit("42", None, "x") == 9


@pytest.mark.spec("CHN-7")
def test_latest_and_delete():
    api = BotAPI(sendMessage=[{"message_id": 1}, {"message_id": 2}, {"message_id": 3}])
    channel = telegram(api)
    for _ in range(3):
        channel.send("42", "m")
    assert channel.latest("42", 3) and not channel.latest("42", 2) and not channel.latest("42", None)
    channel.delete("42", 3)
    assert channel.latest("42", 2) and api.calls[-1][0].endswith("/deleteMessage")


@pytest.mark.spec("CHN-7")
def test_ask_for_opens_the_reply_box_with_a_hint():
    api = BotAPI(sendMessage={"message_id": 4})
    assert telegram(api).ask_for("42", "✍️ **fix**", "x" * 100) == 4
    reply = json.loads(api.calls[0][1]["reply_markup"])
    assert reply == {"force_reply": True, "input_field_placeholder": "x" * 64}


@pytest.mark.spec("CHN-7")
def test_choose_sends_a_button_for_each_name():
    api = BotAPI(sendMessage={"message_id": 5})
    assert telegram(api).choose("42", "🧠 **model**", ["qwen3", "llama3"]) == 5
    reply = json.loads(api.calls[0][1]["reply_markup"])
    assert reply == {
        "keyboard": [[{"text": "qwen3"}], [{"text": "llama3"}]],
        "one_time_keyboard": True,
        "resize_keyboard": True,
    }


@pytest.mark.spec("CHN-8")
def test_the_ledger_keeps_every_message_and_collects_them(monkeypatch):
    update = {"update_id": 1, "message": {"message_id": 4, "text": "task calc", "chat": {"id": 42}}}
    api = BotAPI(getUpdates=[[update]], sendMessage=[{"message_id": 1}, {"message_id": 2}, {"message_id": 3}])
    channel = telegram(api)
    channel.receive(1)
    shown = channel.show("42", None, "🔨 calc")
    assert shown == [1] and Ledger.thing(1)["asked"] == "task calc" and Ledger.thing(1)["text"] == "🔨 calc"
    assert channel.show("42", shown, "🔨 calc ✅") == [1] and Ledger.thing(1)["text"] == "🔨 calc ✅"
    assert sorted(message for _, message in Ledger.passing("bot")) == [1, 4]
    the_persons_message = 4
    channel.glance("42", the_persons_message, [channel.send("42", "jobs")])
    channel.glance("42", None, [channel.send("42", "help")])
    assert Ledger.glances("bot", "42") == [3]
    assert [fields["message_id"] for path, fields in api.calls if path.endswith("/deleteMessage")] == [
        "4",
        "2",
    ]
    now = time.time()
    monkeypatch.setattr(ledger.time, "time", lambda: now + 200)
    channel.collect()
    the_task_stays_a_day = [1]
    assert sorted(message for _, message in Ledger.passing("bot")) == the_task_stays_a_day
    api.answers["deleteMessage"] = [OSError("down")]
    monkeypatch.setattr(ledger.time, "time", lambda: now + 2 * 24 * 3600)
    channel.collect()
    taken_out_later = [("42", 1)]
    assert Ledger.due("bot") == taken_out_later
    api.answers["deleteMessage"] = [(400, "Bad Request: message can't be deleted")]
    channel.collect()
    the_history_stays = "🔨 calc ✅"
    assert channel.clear() == 0 and Ledger.thing(1)["text"] == the_history_stays


@pytest.mark.spec("CHN-3")
def test_ask_without_a_terminal(monkeypatch):
    monkeypatch.setattr(sys, "stdin", io.StringIO(""))
    assert ask("Channel name", "telegram") == "telegram"
    with pytest.raises(SystemExit, match="Bot token is needed"):
        ask("Bot token", secret=True)


@pytest.mark.spec("CHN-3")
def test_check_tries_a_dropped_network_again(monkeypatch, capsys):
    monkeypatch.setattr(channels.time, "sleep", lambda seconds: None)
    flaky = telegram(BotAPI(getMe=[OSError("x"), OSError("x"), {"username": "b"}]))
    assert ChannelCommand.check(flaky) == "@b" and "trying again (2/3)" in capsys.readouterr().out
    down = telegram(BotAPI(getMe=OSError("down")))
    with pytest.raises(SystemExit, match="cannot be reached .* tried 3 times"):
        ChannelCommand.check(down)
    with pytest.raises(SystemExit, match="does not work: Telegram refused getMe"):
        ChannelCommand.check(telegram(BotAPI(getMe=(401, "no"))))


@pytest.mark.spec("CHN-4")
def test_pair_serves_the_chat_its_sender_confirms(monkeypatch, capsys):
    updates = [
        {
            "update_id": 1,
            "message": {"message_id": 1, "text": "hi", "chat": {"id": 7}, "from": {"username": "eve"}},
        },
        {
            "update_id": 2,
            "message": {"message_id": 2, "text": "me!", "chat": {"id": 42}, "from": {"username": "owner"}},
        },
    ]
    api = BotAPI(getUpdates=[[], updates], sendMessage={"message_id": 3})
    answers = iter(["n", "y"])
    monkeypatch.setattr(channels, "ask", lambda question, default="", **kwargs: next(answers))
    assert ChannelCommand.pair(telegram(api, chats=()), "@my_bot") == ["42"]
    sent = [fields for path, fields in api.calls if path.endswith("/sendMessage")]
    assert sent and sent[0]["chat_id"] == "42" and "Paired with Tinker" in sent[0]["text"]


@pytest.mark.spec("CHN-4")
def test_start_needs_a_channel_and_checks_it(monkeypatch):
    with pytest.raises(SystemExit, match="no channel is enabled"):
        ChannelCommand.run(["start"])
    keep_a_disabled_bot()
    api = BotAPI(getMe=(401, "Unauthorized"))
    every_telegram_talks_to(monkeypatch, api)
    with pytest.raises(SystemExit, match="channel bot does not work"):
        ChannelCommand.run(["start", "bot"])


@pytest.mark.spec("CHN-7")
def test_send_file_uploads_a_document_with_its_caption(tmp_path):
    page = tmp_path / "knowledge.html"
    page.write_bytes(b"<!doctype html><p>graph</p>")
    api = BotAPI(sendDocument={"message_id": 12})
    channel = telegram(api)
    assert channel.send_file("42", page, "**Tinker's memory** " + "x" * 2000) == 12
    ((headers, body),) = api.headers_and_bodies
    boundary = headers["Content-Type"].split("boundary=")[1]
    assert (
        headers["Content-Type"].startswith("multipart/form-data")
        and api.calls[0][0] == "/botT0K/sendDocument"
    )
    parts = body.split(f"--{boundary}".encode())
    named = {
        re.search(rb'name="(\w+)"', part).group(1).decode(): part.split(b"\r\n\r\n", 1)[1][:-2]
        for part in parts[1:-1]
    }
    assert named["chat_id"] == b"42" and named["parse_mode"] == b"HTML"
    assert (
        named["caption"].startswith(b"<b>Tinker's memory</b> xx") and len(named["caption"].decode()) == 1024
    )
    assert named["document"] == b"<!doctype html><p>graph</p>" and b'filename="knowledge.html"' in body
    assert parts[-1] == b"--\r\n" and channel.live_message_ids["42"] == [12]
    failing = telegram(
        BotAPI(sendDocument=(400, "Bad Request: file too big"), sendMessage={"message_id": 13})
    )
    assert failing.send_file("42", page, "the caption") == 13


def uploaded_parts(api):
    ((headers, body),) = api.headers_and_bodies
    boundary = headers["Content-Type"].split("boundary=")[1]
    return {
        re.search(rb'name="(\w+)"', part).group(1).decode(): part.split(b"\r\n\r\n", 1)[1][:-2]
        for part in body.split(f"--{boundary}".encode())[1:-1]
    }


@pytest.mark.spec("CHN-7")
def test_send_photo_uploads_a_photo_with_its_caption(tmp_path):
    picture = tmp_path / "thumb.png"
    picture.write_bytes(b"\x89PNG\r\n\x1a\nrest")
    api = BotAPI(sendPhoto={"message_id": 14})
    channel = telegram(api)
    assert channel.send_photo("42", picture, "**thumb.png**") == 14
    named = uploaded_parts(api)
    assert api.calls[0][0] == "/botT0K/sendPhoto" and named["photo"] == b"\x89PNG\r\n\x1a\nrest"
    assert named["caption"] == b"<b>thumb.png</b>" and channel.live_message_ids["42"] == [14]


@pytest.mark.spec("CHN-7")
def test_a_refused_photo_is_sent_as_a_document(tmp_path):
    picture = tmp_path / "thumb.png"
    picture.write_bytes(b"\x89PNG\r\n\x1a\nrest")
    api = BotAPI(sendPhoto=(400, "Bad Request: IMAGE_PROCESS_FAILED"), sendDocument={"message_id": 15})
    assert telegram(api).send_photo("42", picture, "thumb.png") == 15
    assert [call[0] for call in api.calls] == ["/botT0K/sendPhoto", "/botT0K/sendDocument"]


def sent_file(chat=42, size=10, name="My Book.epub", caption=None, **sent):
    sent = sent or {"document": {"file_id": "F1", "file_name": name, "file_size": size}}
    sent |= {"caption": caption} if caption else {}
    return [
        [
            {
                "update_id": 1,
                "message": {"message_id": 5, "chat": {"id": chat}, "from": {"username": "me"}, **sent},
            }
        ]
    ]


def received_file(tinker_home, **sent):
    api = BotAPI(
        getUpdates=sent_file(**sent),
        getFile={"file_path": "documents/file_1"},
        **{"file_1": (200, "FILE BYTES")},
    )
    messages = telegram(api).receive(1)
    path = Path(messages[0].text.removeprefix("/read "))
    assert path.parent == tinker_home / "reading" and path.read_bytes() == b"FILE BYTES"
    assert api.calls[1] == ("/botT0K/getFile", {"file_id": "F2"})
    return path.name, [message.text for message in messages[1:]]


@pytest.mark.spec("CHN-9")
def test_a_photo_voice_or_audio_sent_is_read_and_its_caption_asked_after(tinker_home, home_store):
    photo = [{"file_id": "F1", "file_size": 10}, {"file_id": "F2", "file_size": 90}]
    assert received_file(tinker_home, photo=photo) == ("photo.jpg", [])
    assert received_file(tinker_home, photo=photo, caption="what is drawn?") == (
        "photo.jpg",
        ["what is drawn?"],
    )
    voice = {"file_id": "F2", "mime_type": "audio/ogg", "file_size": 10}
    assert received_file(tinker_home, voice=voice) == ("voice.ogg", [])
    audio = {"file_id": "F2", "mime_type": "audio/mpeg"}
    assert received_file(tinker_home, audio=audio) == ("audio.mp3", [])
    named = dict(audio, file_name="Talk.m4a")
    assert received_file(tinker_home, audio=named, caption="sum it up") == ("Talk.m4a", ["sum it up"])


@pytest.mark.spec("CHN-9")
def test_a_book_sent_in_a_chat_is_kept_and_read(tinker_home, home_store):
    api = BotAPI(
        getUpdates=sent_file(),
        getFile={"file_path": "documents/file_1.epub"},
        **{"file_1.epub": (200, "EPUB BYTES")},
    )
    messages = telegram(api).receive(1)
    path = tinker_home / "reading" / "My-Book.epub"
    assert [message.text for message in messages] == [f"/read {path}"] and path.read_bytes() == b"EPUB BYTES"
    assert api.calls[-1][0] == "/file/botT0K/documents/file_1.epub" and "T0K" not in messages[0].text


@pytest.mark.spec("CHN-9")
def test_a_book_that_cannot_be_taken_is_said_and_one_from_a_stranger_ignored(tinker_home, home_store):
    api = BotAPI(getUpdates=sent_file(size=30_000_000, caption="what?"), sendMessage={"message_id": 9})
    assert telegram(api).receive(1) == []
    assert "larger than a bot may download" in api.calls[-1][1]["text"]
    api = BotAPI(
        getUpdates=sent_file(),
        getFile={"file_path": "documents/file_1.epub"},
        sendMessage={"message_id": 9},
        **{"file_1.epub": (404, "gone")},
    )
    assert telegram(api).receive(1) == []
    assert "Could not take My Book.epub: Telegram answered 404" in api.calls[-1][1]["text"]
    api = BotAPI(getUpdates=sent_file(chat=7))
    assert telegram(api).receive(1) == [] and [path for path, _ in api.calls] == ["/botT0K/getUpdates"]
    assert not (tinker_home / "reading").exists()


@pytest.mark.spec("SET-11")
def test_a_next_page_button_sends_its_command_when_tapped():
    api = BotAPI()
    channel = telegram(api)
    channel.offer_next("42", 7, "read list 2")
    [(path, fields)] = api.calls
    assert path.endswith("editMessageReplyMarkup") and fields["message_id"] == "7"
    assert json.loads(fields["reply_markup"]) == {
        "inline_keyboard": [[{"text": "Next page ›", "callback_data": "/read list 2"}]]
    }
    channel.offer_next("42", 8, "x" * 64)
    assert len(api.calls) == 1
    tapped = {"id": "q1", "from": {"username": "me"}, "message": {"message_id": 7, "chat": {"id": 42}}}
    api = BotAPI(getUpdates=[[{"update_id": 10, "callback_query": dict(tapped, data="/read list 2")}]])
    assert [message.text for message in telegram(api).receive(1)] == ["/read list 2"]

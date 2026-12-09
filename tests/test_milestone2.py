"""Milestone 2 unit tests: CommandRouter, installed PC app discovery, browser, system, and safety."""

from __future__ import annotations

from pathlib import Path

from commands.applications import ApplicationCommandHandler, ApplicationEntry
from commands.browser import BrowserCommandHandler
from commands.messaging import MessagingCommandHandler
from commands.system import SystemCommandHandler
from core.command_router import CommandRouter
from core.safety import SafetyGuard


class _FakeVolumeController:
    def __init__(self, level: int = 50) -> None:
        self.level = level
        self.muted = False

    def get_level_percent(self) -> int:
        return self.level

    def set_level_percent(self, percent: int) -> int:
        self.level = max(0, min(100, percent))
        return self.level

    def change_by(self, delta: int) -> int:
        return self.set_level_percent(self.level + delta)

    def set_mute(self, mute: bool) -> None:
        self.muted = mute


def test_builtin_windows_apps_launch_via_router() -> None:
    launched: list[list[str]] = []
    started: list[str] = []
    opened_urls: list[str] = []

    app_handler = ApplicationCommandHandler(
        launcher=lambda cmd: launched.append(cmd),
        startfile_fn=lambda target: started.append(target),
        url_opener=lambda url: opened_urls.append(url),
        start_menu_dirs=[],
        include_registry_apps=False,
        include_uwp_apps=False,
    )
    router = CommandRouter(app_handler=app_handler)

    cases = [
        ("Hey Jarvis, open calculator", ["calc.exe"]),
        ("open paint", ["mspaint.exe"]),
        ("launch command prompt", ["cmd.exe"]),
        ("open windows terminal", ["wt.exe"]),
        ("open file explorer", ["explorer.exe"]),
        ("open task manager", ["taskmgr.exe"]),
    ]
    for phrase, expected_cmd in cases:
        launched.clear()
        res = router.route(phrase)
        assert res.handled is True, phrase
        assert res.success is True, phrase
        assert launched == [expected_cmd], phrase

    res_settings = router.route("open settings")
    assert res_settings.success is True
    assert started == ["ms-settings:"]


def test_start_menu_discovery_skips_uninstallers_and_launches_pc_apps(tmp_path: Path) -> None:
    programs_dir = tmp_path / "Programs"
    programs_dir.mkdir()
    chrome_lnk = programs_dir / "Google Chrome.lnk"
    chrome_lnk.write_bytes(b"")
    spotify_lnk = programs_dir / "Spotify.lnk"
    spotify_lnk.write_bytes(b"")
    uninstall_lnk = programs_dir / "Uninstall Google Chrome.lnk"
    uninstall_lnk.write_bytes(b"")

    started: list[str] = []
    handler = ApplicationCommandHandler(
        startfile_fn=lambda target: started.append(target),
        start_menu_dirs=[programs_dir],
        include_registry_apps=False,
        include_uwp_apps=False,
    )
    names = handler.list_available_app_names()
    assert "Google Chrome" in names
    assert "Spotify" in names
    assert "Uninstall Google Chrome" not in names

    res = handler.handle("Hey Jarvis, open chrome")
    assert res.handled is True
    assert res.success is True
    assert started == [str(chrome_lnk)]


def test_custom_app_mapping_from_settings() -> None:
    launched: list[list[str]] = []
    handler = ApplicationCommandHandler(
        custom_mappings={"my editor": r"C:\Tools\editor.exe"},
        launcher=lambda cmd: launched.append(cmd),
        start_menu_dirs=[],
        include_registry_apps=False,
        include_uwp_apps=False,
    )
    res = handler.handle("launch my editor")
    assert res.handled is True
    assert res.success is True
    assert launched == [[r"C:\Tools\editor.exe"]]


def test_browser_navigation_and_search_queries() -> None:
    opened: list[str] = []
    browser = BrowserCommandHandler(opener=lambda url: opened.append(url))

    assert browser.handle("open youtube").success is True
    assert opened[-1] == "https://www.youtube.com"

    assert browser.handle("So Jarvis, open youtube.").success is True
    assert opened[-1] == "https://www.youtube.com"

    assert browser.handle("open stack overflow").success is True
    assert opened[-1] == "https://stackoverflow.com"

    assert browser.handle("go to python.org").success is True
    assert opened[-1] == "https://python.org"

    assert browser.handle("search google for PySide6 signals").success is True
    assert opened[-1] == "https://www.google.com/search?q=PySide6+signals"

    assert browser.handle("search youtube for python fastapi").success is True
    assert opened[-1] == "https://www.youtube.com/results?search_query=python+fastapi"

    assert browser.handle("open youtube and search for prabhas").success is True
    assert opened[-1] == "https://www.youtube.com/results?search_query=prabhas"

    assert browser.handle("open youtube ans search bigboss telugu").success is True
    assert opened[-1] == "https://www.youtube.com/results?search_query=bigboss+telugu"

    # Misheard wake prefixes before YouTube open/search
    assert browser.handle("exam is open YouTube").success is True
    assert opened[-1] == "https://www.youtube.com"
    assert browser.handle("stop is open YouTube and search Prabhas").success is True
    assert opened[-1] == "https://www.youtube.com/results?search_query=Prabhas"
    assert browser.handle("hey Jarvis open the service open YouTube and search hits").success is True
    assert opened[-1] == "https://www.youtube.com/results?search_query=hits"
    assert browser.handle("his office open YouTube and search for kids").success is True
    assert opened[-1] == "https://www.youtube.com/results?search_query=kids"

    assert browser.handle("open google and search for FastAPI tutorial").success is True
    assert opened[-1] == "https://www.google.com/search?q=FastAPI+tutorial"

    blocked = browser.handle("open javascript:alert(1)")
    assert blocked.handled is True
    assert blocked.success is False


def test_system_utilities_and_volume_controls() -> None:
    safety = SafetyGuard()
    vol = _FakeVolumeController(level=40)
    locked = []
    sys_handler = SystemCommandHandler(
        safety_guard=safety,
        volume_controller=vol,  # type: ignore[arg-type]
        lock_fn=lambda: locked.append(True),
    )

    assert "current time" in sys_handler.handle("what time is it").response_text.lower()
    assert "today is" in sys_handler.handle("what is the date").response_text.lower()
    assert "cpu usage" in sys_handler.handle("check cpu usage").response_text.lower()
    assert "ram usage" in sys_handler.handle("check ram usage").response_text.lower()
    assert "drive" in sys_handler.handle("check disk space").response_text.lower()

    assert sys_handler.handle("volume up").success is True
    assert vol.level == 50
    assert sys_handler.handle("set volume to 75").success is True
    assert vol.level == 75
    assert sys_handler.handle("mute").success is True
    assert vol.muted is True

    assert sys_handler.handle("lock my pc").success is True
    assert locked == [True]


def test_safety_blocks_shell_injection_and_confirms_shutdown() -> None:
    power_cmds: list[list[str]] = []
    safety = SafetyGuard()
    sys_handler = SystemCommandHandler(
        safety_guard=safety,
        volume_controller=_FakeVolumeController(),  # type: ignore[arg-type]
        power_runner=lambda cmd: power_cmds.append(cmd),
    )
    router = CommandRouter(
        safety_guard=safety,
        system_handler=sys_handler,
        app_handler=ApplicationCommandHandler(
            start_menu_dirs=[], include_registry_apps=False, include_uwp_apps=False
        ),
    )

    # Injection blocked
    bad = router.route("open notepad && del /s /q C:\\*")
    assert bad.handled is True
    assert bad.success is False

    # Shutdown requests confirmation without running immediately
    ask = router.route("shut down my computer")
    assert ask.requires_confirmation is True
    assert power_cmds == []

    # Cancel aborts cleanly
    cancel = router.route("cancel")
    assert cancel.handled is True
    assert power_cmds == []

    # Second request + explicit yes (including phonetic 'yas') executes
    ask2 = router.route("restart computer")
    assert ask2.requires_confirmation is True
    confirm = router.route("yas")
    assert confirm.handled is True
    assert confirm.success is True
    assert power_cmds == [["shutdown", "/r", "/t", "5"]]


def test_uwp_appsfolder_whatsapp_and_phonetic_alias() -> None:
    launched: list[list[str]] = []
    fake_uwp = {
        "whatsapp": ApplicationEntry(
            display_name="WhatsApp",
            target=["explorer.exe", r"shell:AppsFolder\5319275A.WhatsAppDesktop_cv1g1gvanyjgm!App"],
            launch_kind="popen",
            aliases=("whatsapp",),
            phonetic_aliases=("what s up", "whats up", "whatsup"),
        )
    }
    handler = ApplicationCommandHandler(
        launcher=lambda cmd: launched.append(cmd),
        start_menu_dirs=[],
        include_registry_apps=False,
        include_uwp_apps=True,
        uwp_discoverer=lambda: fake_uwp,
    )

    for phrase in ("open whatsapp", "open what's up", "Hey Jarvis, launch WhatsApp"):
        launched.clear()
        res = handler.handle(phrase)
        assert res.handled is True, phrase
        assert res.success is True, phrase
        assert launched == [["explorer.exe", r"shell:AppsFolder\5319275A.WhatsAppDesktop_cv1g1gvanyjgm!App"]]

    # Conversational phrase without launch verb must NOT open WhatsApp
    assert handler.handle("what's up jarvis").handled is False


class _FakeWhatsAppGuiDriver:
    def __init__(self, focus_ok: bool = True, call_button_ok: bool = True) -> None:
        self.focus_ok = focus_ok
        self.call_button_ok = call_button_ok
        self.sent_calls: list[tuple[str, str]] = []
        self.dialed_calls: list[tuple[str, bool]] = []
        self.closed_count = 0

    def is_whatsapp_open(self) -> bool:
        return True

    def wait_for_whatsapp_window(self, timeout_seconds: float = 12.0, cold_launch: bool = False) -> bool:
        return self.focus_ok

    def send_message_steps(self, contact: str, message: str) -> bool:
        if not self.focus_ok:
            return False
        self.sent_calls.append((contact, message))
        return True

    def open_chat_and_call(self, contact: str, video: bool = False) -> tuple[bool, bool]:
        if not self.focus_ok:
            return False, False
        self.dialed_calls.append((contact, video))
        return True, self.call_button_ok

    def end_call(self) -> bool:
        self.ended_calls = getattr(self, "ended_calls", 0) + 1
        return self.call_button_ok

    def close_whatsapp(self) -> bool:
        self.closed_count += 1
        return True


def test_whatsapp_send_requires_confirmation_and_handles_compound_stt_slip() -> None:
    launched: list[list[str]] = []
    fake_uwp = {
        "whatsapp": ApplicationEntry(
            display_name="WhatsApp",
            target=["explorer.exe", r"shell:AppsFolder\5319275A.WhatsAppDesktop_cv1g1gvanyjgm!App"],
            launch_kind="popen",
            aliases=("whatsapp",),
            phonetic_aliases=("what s up", "whats up", "whatsup"),
        )
    }
    safety = SafetyGuard()
    app_handler = ApplicationCommandHandler(
        launcher=lambda cmd: launched.append(cmd),
        start_menu_dirs=[],
        include_registry_apps=False,
        include_uwp_apps=True,
        uwp_discoverer=lambda: fake_uwp,
    )
    gui = _FakeWhatsAppGuiDriver(focus_ok=True)
    msg_handler = MessagingCommandHandler(
        safety_guard=safety,
        app_handler=app_handler,
        gui_driver=gui,  # type: ignore[arg-type]
        auto_close_after_send=True,
        auto_close_delay_seconds=0.0,
    )
    router = CommandRouter(
        safety_guard=safety,
        app_handler=app_handler,
        messaging_handler=msg_handler,
    )

    for phrase in (
        "open whatsapp ans send hi to praveen",
        "open whatsapp send hi to praveen",
        "i told you to send hi to praveen in whatsapp",
    ):
        safety.clear_pending()
        launched.clear()
        gui.sent_calls.clear()
        ask = router.route(phrase)
        assert ask.handled is True, phrase
        assert ask.requires_confirmation is True, phrase
        assert "Praveen" in ask.response_text
        assert gui.sent_calls == []

        confirm = router.route("yes")
        assert confirm.handled is True
        assert confirm.success is True
        assert launched == [["explorer.exe", r"shell:AppsFolder\5319275A.WhatsAppDesktop_cv1g1gvanyjgm!App"]]
        assert gui.sent_calls == [("praveen", "hi")]
        assert gui.closed_count >= 1


def test_compound_command_routing_executes_both_actions() -> None:
    launched: list[list[str]] = []
    fake_uwp = {
        "whatsapp": ApplicationEntry(
            display_name="WhatsApp",
            target=["explorer.exe", r"shell:AppsFolder\5319275A.WhatsAppDesktop_cv1g1gvanyjgm!App"],
            launch_kind="popen",
            aliases=("whatsapp",),
        )
    }
    app_handler = ApplicationCommandHandler(
        launcher=lambda cmd: launched.append(cmd),
        start_menu_dirs=[],
        include_registry_apps=False,
        include_uwp_apps=True,
        uwp_discoverer=lambda: fake_uwp,
    )
    router = CommandRouter(app_handler=app_handler)

    res = router.route("open notepad and open calculator")
    assert res.handled is True
    assert res.success is True
    assert launched == [["notepad.exe"], ["calc.exe"]]


def test_standalone_send_message_prompts_whatsapp_confirmation() -> None:
    safety = SafetyGuard()
    app_handler = ApplicationCommandHandler(
        start_menu_dirs=[],
        include_registry_apps=False,
        include_uwp_apps=False,
    )
    gui = _FakeWhatsAppGuiDriver(focus_ok=True)
    msg_handler = MessagingCommandHandler(
        safety_guard=safety,
        app_handler=app_handler,
        gui_driver=gui,  # type: ignore[arg-type]
        auto_close_after_send=True,
        auto_close_delay_seconds=0.0,
    )
    router = CommandRouter(safety_guard=safety, app_handler=app_handler, messaging_handler=msg_handler)

    ask = router.route("send hi to praveen")
    assert ask.handled is True
    assert ask.requires_confirmation is True
    assert "Praveen" in ask.response_text
    assert "WhatsApp" in ask.response_text


def test_chrome_profile_login_by_email_and_spoken_email(tmp_path: Path) -> None:
    import json

    local_state = tmp_path / "Local State"
    local_state.write_text(
        json.dumps(
            {
                "profile": {
                    "info_cache": {
                        "Default": {"name": "Person 1", "gaia_name": "", "user_name": ""},
                        "Profile 1": {
                            "name": "Prakash reddy",
                            "gaia_name": "Prakash reddy",
                            "user_name": "prakash33841@gmail.com",
                        },
                        "Profile 45": {
                            "name": "Kalyan",
                            "gaia_name": "Kalyan Madarapu",
                            "user_name": "kalyan@example.com",
                        },
                        "Profile 49": {
                            "name": "saveetha.com",
                            "gaia_name": "Gnana Prakash Reddy R",
                            "user_name": "gnanaprakashreddyr1740.sse@saveetha.com",
                        },
                    }
                }
            }
        ),
        encoding="utf-8",
    )

    launched: list[list[str]] = []
    handler = ApplicationCommandHandler(
        launcher=lambda cmd: launched.append(cmd),
        start_menu_dirs=[],
        include_registry_apps=False,
        include_uwp_apps=False,
        chrome_local_state_path=local_state,
        chrome_exe_finder=lambda: r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    )

    for phrase in (
        "login with prakash33841@gmail.com",
        "login with praakash33841@gmail.com",
        "open chrome with prakash 33841 at gmail dot com",
        "open chrome and login with prakash33841@gmail.com",
        "open chrome with records 33841 at the rate of gmail.com",
        "open chrome, log in with recosh 3841 at the rate of gmail.com account.",
    ):
        launched.clear()
        res = handler.handle(phrase)
        assert res.handled is True, phrase
        assert res.success is True, phrase
        assert launched == [[r"C:\Program Files\Google\Chrome\Application\chrome.exe", "--profile-directory=Profile 1"]]

    # Combined Chrome profile login + web search
    launched.clear()
    res_search = handler.handle("open chrome and login with prakash33841@gmail.com and search for prabhas images")
    assert res_search.handled is True and res_search.success is True
    assert launched == [[
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        "--profile-directory=Profile 1",
        "https://www.google.com/search?q=prabhas+images",
    ]]

    # Partial Gaia name + select + search
    launched.clear()
    res_gnana = handler.handle("open chrome and login with gnana prakash and search for images")
    assert res_gnana.handled is True and res_gnana.success is True
    assert launched == [[
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        "--profile-directory=Profile 49",
        "https://www.google.com/search?q=images",
    ]]

    launched.clear()
    res_select = handler.handle("open chrome select gnanaprakashreddyr1740.sse@saveetha.com and search for prabhas")
    assert res_select.handled is True and res_select.success is True
    assert launched == [[
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        "--profile-directory=Profile 49",
        "https://www.google.com/search?q=prabhas",
    ]]

    # Account listing
    res_list = handler.handle("tell me what mail id accounts are present in chrome")
    assert res_list.handled is True and res_list.success is True
    assert "prakash33841@gmail.com" in res_list.response_text

    # Default Chrome profile automatically used for 'open chrome' and 'open chrome and search Instagram'
    default_handler = ApplicationCommandHandler(
        default_chrome_profile="prakash33841@gmail.com",
        launcher=lambda cmd: launched.append(cmd),
        start_menu_dirs=[],
        include_registry_apps=False,
        include_uwp_apps=False,
        chrome_local_state_path=local_state,
        chrome_exe_finder=lambda: r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    )
    launched.clear()
    res_def = default_handler.handle("hey Jarvis open Chrome and search Instagram")
    assert res_def.handled is True and res_def.success is True
    assert launched == [[
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        "--profile-directory=Profile 1",
        "https://www.google.com/search?q=Instagram",
    ]]

    # Chrome Incognito tab / mode (standalone, with profile, and with search)
    for phrase, expected_cmd in (
        (
            "open chrome and select incognito tab",
            [r"C:\Program Files\Google\Chrome\Application\chrome.exe", "--profile-directory=Profile 1", "--incognito"],
        ),
        (
            "hey Jarvis open Chrome on select Incognito tab",
            [r"C:\Program Files\Google\Chrome\Application\chrome.exe", "--profile-directory=Profile 1", "--incognito"],
        ),
        (
            "open incognito tab",
            [r"C:\Program Files\Google\Chrome\Application\chrome.exe", "--profile-directory=Profile 1", "--incognito"],
        ),
        (
            "open chrome in incognito and search for python",
            [
                r"C:\Program Files\Google\Chrome\Application\chrome.exe",
                "--profile-directory=Profile 1",
                "--incognito",
                "https://www.google.com/search?q=python",
            ],
        ),
    ):
        launched.clear()
        res_inc = default_handler.handle(phrase)
        assert res_inc.handled is True, phrase
        assert res_inc.success is True, phrase
        assert launched == [expected_cmd], phrase


def test_whisper_prompt_includes_custom_vocabulary() -> None:
    from voice.speech_recognition import build_whisper_prompt

    prompt = build_whisper_prompt(["Praveen", "Prabhas"])
    assert "Praveen" in prompt
    assert "Prabhas" in prompt


def test_telugu_and_tenglish_commands_route_correctly() -> None:
    launched: list[list[str]] = []
    opened_urls: list[str] = []
    vol = _FakeVolumeController(level=50)
    safety = SafetyGuard()

    fake_uwp = {
        "whatsapp": ApplicationEntry(
            display_name="WhatsApp",
            target=["explorer.exe", r"shell:AppsFolder\5319275A.WhatsAppDesktop_cv1g1gvanyjgm!App"],
            launch_kind="popen",
            aliases=("whatsapp",),
        )
    }
    app_handler = ApplicationCommandHandler(
        launcher=lambda cmd: launched.append(cmd),
        start_menu_dirs=[],
        include_registry_apps=False,
        include_uwp_apps=True,
        uwp_discoverer=lambda: fake_uwp,
    )
    browser = BrowserCommandHandler(opener=lambda url: opened_urls.append(url))
    sys_handler = SystemCommandHandler(safety_guard=safety, volume_controller=vol)  # type: ignore[arg-type]
    gui = _FakeWhatsAppGuiDriver(focus_ok=True)
    msg_handler = MessagingCommandHandler(
        safety_guard=safety,
        app_handler=app_handler,
        gui_driver=gui,  # type: ignore[arg-type]
        auto_close_after_send=True,
        auto_close_delay_seconds=0.0,
    )

    router = CommandRouter(
        safety_guard=safety,
        system_handler=sys_handler,
        browser_handler=browser,
        app_handler=app_handler,
        messaging_handler=msg_handler,
    )

    assert router.route("నోట్ ప్యాడ్ తెరువు").success is True
    assert launched[-1] == ["notepad.exe"]

    assert router.route("Hey Jarvis, whatsapp open chey").success is True
    assert router.route("Tejaavis, WhatsApp, OpenChile.").success is True

    assert router.route("యూట్యూబ్ ఓపెన్ చెయ్యి").success is True
    assert opened_urls[-1] == "https://www.youtube.com"

    assert router.route("youtube lo prabhas search cheyyi").success is True
    assert opened_urls[-1] == "https://www.youtube.com/results?search_query=prabhas"

    assert "current time" in router.route("time entha").response_text.lower()
    assert router.route("volume penchu").success is True
    assert vol.level == 60

    ask = router.route("praveen ki whatsapp lo hi pampu")
    assert ask.requires_confirmation is True
    confirm = router.route("avunu")
    assert confirm.success is True
    assert gui.sent_calls == [("praveen", "hi")]


def test_open_notepad_and_type_text() -> None:
    launched: list[list[str]] = []
    typed: list[tuple[str, bool]] = []
    closed: list[str] = []

    def _fake_typer(text: str, new_tab: bool = False) -> bool:
        typed.append((text, new_tab))
        return True

    handler = ApplicationCommandHandler(
        auto_close_notepad_after_type=True,
        auto_close_delay_seconds=0.0,
        launcher=lambda cmd: launched.append(cmd),
        start_menu_dirs=[],
        include_registry_apps=False,
        include_uwp_apps=False,
        notepad_typer=_fake_typer,
        window_closer=lambda title: closed.append(title) or True,
    )
    router = CommandRouter(app_handler=handler)

    for phrase, expected in (
        ("hey jarvis open notepad and type i am fine", ("i am fine", False)),
        ("open notepad and select new tab and write i am fine", ("i am fine", True)),
        ("open notepad and select new tab and type hi i am fine", ("hi i am fine", True)),
        ("open notepad type hello world", ("hello world", False)),
        ("write good morning in notepad", ("good morning", False)),
    ):
        launched.clear()
        typed.clear()
        closed.clear()
        res = router.route(phrase)
        assert res.handled is True, phrase
        assert res.success is True, phrase
        assert launched == [["notepad.exe"]]
        assert typed == [expected]
        assert closed == ["notepad"]

    # Explicit close commands
    closed.clear()
    assert router.route("close notepad").success is True
    assert router.route("close whatsapp").success is True
    assert closed == ["Notepad", "whatsapp"]


def test_whatsapp_send_to_multiple_recipients() -> None:
    launched: list[list[str]] = []
    fake_uwp = {
        "whatsapp": ApplicationEntry(
            display_name="WhatsApp",
            target=["explorer.exe", r"shell:AppsFolder\5319275A.WhatsAppDesktop_cv1g1gvanyjgm!App"],
            launch_kind="popen",
            aliases=("whatsapp",),
        )
    }
    safety = SafetyGuard()
    app_handler = ApplicationCommandHandler(
        launcher=lambda cmd: launched.append(cmd),
        start_menu_dirs=[],
        include_registry_apps=False,
        include_uwp_apps=True,
        uwp_discoverer=lambda: fake_uwp,
    )
    gui = _FakeWhatsAppGuiDriver(focus_ok=True)
    msg_handler = MessagingCommandHandler(
        safety_guard=safety,
        app_handler=app_handler,
        gui_driver=gui,  # type: ignore[arg-type]
        auto_close_after_send=True,
        auto_close_delay_seconds=0.0,
    )
    router = CommandRouter(safety_guard=safety, app_handler=app_handler, messaging_handler=msg_handler)

    ask = router.route("send hi message to madhav prakash and praveen")
    assert ask.handled is True
    assert ask.requires_confirmation is True
    assert "Madhav, Prakash, Praveen" in ask.response_text

    confirm = router.route("yes")
    assert confirm.handled is True and confirm.success is True
    assert gui.sent_calls == [("madhav", "hi"), ("prakash", "hi"), ("praveen", "hi")]
    assert gui.closed_count == 1

    # Surname preservation: "prakash reddy and praveen" stays 2 contacts
    safety.clear_pending()
    gui.sent_calls.clear()
    ask2 = router.route("send hello to prakash reddy and praveen on whatsapp")
    assert "Prakash Reddy, Praveen" in ask2.response_text
    assert router.route("yes").success is True
    assert gui.sent_calls == [("prakash reddy", "hello"), ("praveen", "hello")]


def test_close_last_opened_app_and_active_foreground_app() -> None:
    launched: list[list[str]] = []
    closed: list[str] = []
    active_closed = []

    app_handler = ApplicationCommandHandler(
        launcher=lambda cmd: launched.append(cmd),
        start_menu_dirs=[],
        include_registry_apps=False,
        include_uwp_apps=False,
        window_closer=lambda title: closed.append(title) or True,
        active_window_closer=lambda: active_closed.append("Spotify") or "Spotify",
    )
    browser = BrowserCommandHandler(opener=lambda _url: None)
    router = CommandRouter(browser_handler=browser, app_handler=app_handler)

    assert router.route("open calculator").success is True
    res_close = router.route("close the app")
    assert res_close.handled is True and res_close.success is True
    assert closed == ["Calculator"]

    # After browser open, 'close it' closes browser
    closed.clear()
    assert router.route("open youtube").success is True
    res_close_browser = router.route("close it")
    assert res_close_browser.success is True
    assert closed == ["Browser"]

    # When no last-opened app is tracked, falls back to active foreground app
    res_fg = router.route("close the app")
    assert res_fg.success is True
    assert "Spotify" in res_fg.response_text
    assert active_closed == ["Spotify"]


def test_whatsapp_voice_and_video_call() -> None:
    launched: list[list[str]] = []
    fake_uwp = {
        "whatsapp": ApplicationEntry(
            display_name="WhatsApp",
            target=["explorer.exe", r"shell:AppsFolder\5319275A.WhatsAppDesktop_cv1g1gvanyjgm!App"],
            launch_kind="popen",
            aliases=("whatsapp",),
        )
    }
    safety = SafetyGuard()
    app_handler = ApplicationCommandHandler(
        launcher=lambda cmd: launched.append(cmd),
        start_menu_dirs=[],
        include_registry_apps=False,
        include_uwp_apps=True,
        uwp_discoverer=lambda: fake_uwp,
    )
    gui = _FakeWhatsAppGuiDriver(focus_ok=True, call_button_ok=True)
    msg_handler = MessagingCommandHandler(
        safety_guard=safety,
        app_handler=app_handler,
        gui_driver=gui,  # type: ignore[arg-type]
        auto_close_after_send=True,
        auto_close_delay_seconds=0.0,
    )
    router = CommandRouter(safety_guard=safety, app_handler=app_handler, messaging_handler=msg_handler)

    for phrase, expected_call in (
        ("open whatsapp and call madhav", ("madhav", False)),
        ("video call praveen on whatsapp", ("praveen", True)),
        ("madhav ki whatsapp lo call cheyyi", ("madhav", False)),
    ):
        safety.clear_pending()
        gui.dialed_calls.clear()
        gui.closed_count = 0
        ask = router.route(phrase)
        assert ask.handled is True, phrase
        assert ask.requires_confirmation is True, phrase
        confirm = router.route("yes")
        assert confirm.handled is True and confirm.success is True, phrase
        assert gui.dialed_calls == [expected_call], phrase
        # Calls must NEVER auto-close WhatsApp
        assert gui.closed_count == 0

    # Ending / cutting the WhatsApp call immediately without extra confirmation
    for end_phrase in (
        "cut the whatsapp call",
        "end the call",
        "hang up",
        "hangup",
        "call cut cheyyi",
        "his always cut the call",
        "cut this call",
        "end the voice call",
        "hey Jarvis n call",
    ):
        res_end = router.route(end_phrase)
        assert res_end.handled is True, end_phrase
        assert res_end.success is True, end_phrase
    assert gui.ended_calls == 9


def test_close_whatsapp_variants_and_misheard_wake_words() -> None:
    uwp_entries = {
        "whatsapp": ApplicationEntry(
            display_name="WhatsApp",
            target=["explorer.exe", r"shell:AppsFolder\5319275A.WhatsAppDesktop_cv1g1gvanyjgm!App"],
            launch_kind="popen",
            aliases=("whatsapp",),
            phonetic_aliases=("what s up", "whats up", "whatsup", "whats app", "whatapp", "what app"),
        )
    }
    closed: list[str] = []
    app_handler = ApplicationCommandHandler(
        launcher=lambda cmd: None,
        startfile_fn=lambda target: None,
        start_menu_dirs=[],
        include_registry_apps=False,
        include_uwp_apps=True,
        uwp_discoverer=lambda: uwp_entries,
        window_closer=lambda title: closed.append(title) or True,
    )
    router = CommandRouter(safety_guard=SafetyGuard(), app_handler=app_handler)

    for phrase in (
        "hey Jarvis close the WhatsApp",
        "Hisar which close WhatsApp",
        "is always close WhatsApp",
        "is Jarvis close WhatsApp",
        "hey Jarvis close whatapp",
        "close the WhatsApp app",
        "whatsapp close cheyyi",
    ):
        closed.clear()
        res = router.route(phrase)
        assert res.handled is True, phrase
        assert res.success is True, phrase
        assert closed == ["WhatsApp"], phrase

    # Misheard wake word before browser close command too
    closed.clear()
    res_yt = router.route("is Jarvis close YouTube")
    assert res_yt.handled is True and res_yt.success is True
    assert closed == ["youtube"]


def test_no_auto_close_by_default_and_extended_power_commands() -> None:
    launched: list[list[str]] = []
    closed: list[str] = []
    power_cmds: list[list[str]] = []
    fake_uwp = {
        "whatsapp": ApplicationEntry(
            display_name="WhatsApp",
            target=["explorer.exe", r"shell:AppsFolder\5319275A.WhatsAppDesktop_cv1g1gvanyjgm!App"],
            launch_kind="popen",
            aliases=("whatsapp",),
        )
    }
    safety = SafetyGuard()
    gui = _FakeWhatsAppGuiDriver(focus_ok=True)
    app_handler = ApplicationCommandHandler(
        launcher=lambda cmd: launched.append(cmd),
        start_menu_dirs=[],
        include_registry_apps=False,
        include_uwp_apps=True,
        uwp_discoverer=lambda: fake_uwp,
        notepad_typer=lambda _txt, _tab=False: True,
        window_closer=lambda title: closed.append(title) or True,
    )
    msg_handler = MessagingCommandHandler(
        safety_guard=safety,
        app_handler=app_handler,
        gui_driver=gui,  # type: ignore[arg-type]
        auto_close_delay_seconds=0.0,
    )
    sys_handler = SystemCommandHandler(
        safety_guard=safety,
        volume_controller=_FakeVolumeController(),  # type: ignore[arg-type]
        power_runner=lambda cmd: power_cmds.append(cmd),
    )
    router = CommandRouter(
        safety_guard=safety,
        system_handler=sys_handler,
        app_handler=app_handler,
        messaging_handler=msg_handler,
    )

    # Default router must NOT auto-close WhatsApp or Notepad until user asks to close that app
    res_note = router.route("open notepad and type hello")
    assert res_note.handled is True and res_note.success is True
    assert closed == []

    assert router.route("send hi to madhav on whatsapp").requires_confirmation is True
    assert router.route("yes").success is True
    assert gui.closed_count == 0

    assert router.route("close whatsapp").success is True
    assert closed == ["WhatsApp"]

    # Shutdown & restart variants (including misheard wake words) confirm and run power commands
    for phrase, expected_flag in (
        ("restart my laptop", "/r"),
        ("his always restart the pc", "/r"),
        ("turn off my laptop", "/s"),
        ("is always shutdown my computer", "/s"),
    ):
        power_cmds.clear()
        ask = router.route(phrase)
        assert ask.handled is True and ask.requires_confirmation is True, phrase
        confirm = router.route("yes")
        assert confirm.handled is True and confirm.success is True, phrase
        assert power_cmds == [["shutdown", expected_flag, "/t", "5"]], phrase


def test_open_paint_and_draw_subjects() -> None:
    from utils.paint_artist import build_painting_strokes, normalize_paint_subject

    launched: list[list[str]] = []
    drawn: list[str] = []
    closed: list[str] = []

    handler = ApplicationCommandHandler(
        launcher=lambda cmd: launched.append(cmd),
        start_menu_dirs=[],
        include_registry_apps=False,
        include_uwp_apps=False,
        paint_drawer=lambda subject: drawn.append(subject) or True,
        window_closer=lambda title: closed.append(title) or True,
    )
    router = CommandRouter(app_handler=handler)

    for phrase, expected_motif in (
        ("hey jarvis open paint and draw a house", "house"),
        ("draw some painting in paint", "scenery"),
        ("hey Jarvis open print painting and draw something", "scenery"),
        ("hey Jarvis open pending and draw something", "scenery"),
        ("hey Jarvis open painting on draw something", "scenery"),
        ("service drop peacock in painting", "peacock"),
        ("draw a star", "star"),
        ("is always draw a smiley in ms paint", "smiley"),
    ):
        launched.clear()
        drawn.clear()
        res = router.route(phrase)
        assert res.handled is True and res.success is True, phrase
        assert launched == [["mspaint.exe"]], phrase
        assert len(drawn) == 1, phrase
        assert normalize_paint_subject(drawn[0]) == expected_motif, phrase
        assert closed == [], "Paint must stay open unless explicitly closed"

    # Closing Paint / painting (and STT variants 'binding' / 'pending') works after drawing
    assert router.route("close paint").success is True
    assert router.route("close painting").success is True
    assert router.route("hey Jarvis close binding").success is True
    assert router.route("is always close pending").success is True
    assert closed == ["Paint", "Paint", "Paint", "Paint"]

    from unittest.mock import patch
    from utils.gui_helpers import _uia_element_label

    class _FakeElem:
        CurrentName = "Don\u2019t save"
        CurrentAutomationId = ""

    assert _uia_element_label(_FakeElem()) == "don't save"

    no_stub_handler = ApplicationCommandHandler(
        launcher=lambda cmd: None,
        startfile_fn=lambda target: None,
        start_menu_dirs=[],
        include_registry_apps=False,
        include_uwp_apps=False,
    )
    with patch("commands.applications.close_application_windows", return_value=True) as mock_close:
        res_close = no_stub_handler.handle("close paint")
        assert res_close.success is True
        assert mock_close.call_args.kwargs["dismiss_unsaved_dialog"] is True
        assert "mspaint.exe" in mock_close.call_args.kwargs["exe_names"]

    # Non-Paint idiom should NOT launch Paint
    launched.clear()
    drawn.clear()
    res_idiom = router.route("draw a conclusion about python")
    assert res_idiom.handled is False
    assert launched == [] and drawn == []

    # Stroke generator keeps all coordinates cleanly inside the centered canvas bounds
    cx, cy, hw, hh = 700, 500, 220, 160
    for motif in ("house", "scenery", "star", "heart", "smiley", "tree", "sun", "flower", "car", "boat", "fish", "rocket", "circle", "square", "triangle", "diamond", "spiral"):
        strokes = build_painting_strokes(motif, cx, cy, hw, hh)
        assert len(strokes) >= 1, motif
        for stroke in strokes:
            for x, y in stroke:
                assert (cx - hw) <= x <= (cx + hw), (motif, x, y)
                assert (cy - hh) <= y <= (cy + hh), (motif, x, y)


def test_browser_and_youtube_scroll_commands() -> None:
    from commands.browser import BrowserCommandHandler

    scrolled: list[tuple[str, str | None]] = []
    browser = BrowserCommandHandler(
        opener=lambda _u: True,
        scroller=lambda direction, hint: scrolled.append((direction, hint)) or True,
    )
    router = CommandRouter(
        browser_handler=browser,
        app_handler=ApplicationCommandHandler(
            start_menu_dirs=[], include_registry_apps=False, include_uwp_apps=False
        ),
    )

    for phrase, expected in (
        ("scroll", ("down", None)),
        ("scroll down", ("down", None)),
        ("go down", ("down", None)),
        ("godown", ("down", None)),
        ("godowm", ("down", None)),
        ("is always go down", ("down", None)),
        ("go up", ("up", None)),
        ("goup", ("up", None)),
        ("scroll up in youtube", ("up", "youtube")),
        ("go down in chrome", ("down", "chrome")),
        ("scroll to top in chrome", ("top", "chrome")),
        ("go to bottom in youtube", ("bottom", "youtube")),
    ):
        scrolled.clear()
        res = router.route(phrase)
        assert res.handled is True and res.success is True, phrase
        assert scrolled == [expected], phrase

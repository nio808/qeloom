"""Exercise the actual Textual controls using its headless terminal."""

import time

from qeloom import campaign, flows, project
from qeloom.ui import Workbench


async def settle(app, pilot, check=lambda: True):
    for _ in range(150):
        await pilot.pause(0.05)
        if not app.working and check():
            return
    raise AssertionError(app.widget("status").content)


async def test_monochrome_navigation(sample):
    app = Workbench(project.project(sample))
    async with app.run_test(size=(90, 30)) as pilot:
        await settle(app, pilot, lambda: bool(app.files))
        assert app.theme == "qeloom-mono"
        for key, page in (
            ("f1", "workspace"),
            ("f2", "prepare"),
            ("f4", "visuals"),
            ("f5", "system"),
        ):
            await pilot.press(key)
            await settle(app, pilot)
            active = app.widget("nav-" + page)
            assert active.has_class("selected")
            assert active.styles.background.brightness > 0.8
            assert active.styles.color.brightness < 0.2
            for widget in app.screen.query("*"):
                for color in [widget.styles.background, widget.styles.color]:
                    if color.a:
                        assert color.r == color.g == color.b, (widget, color)


async def test_presets_and_review(sample):
    a = Workbench(project.project(sample))
    async with a.run_test(size=(90, 30)) as p:
        await settle(a, p, lambda: bool(a.files))
        await p.press("enter")
        assert a.page == "prepare"
        await p.click("#presets")
        await settle(a, p, lambda: len(a.screen_stack) > 1)
        await p.press("down", "enter")
        assert a.value("points") == "2x2x2,4x4x4,6x6x6,8x8x8"
        a.widget("points").value = "2,4,6"
        await p.click("#save-flow")
        await p.press("a", "b", "c", "enter")
        await settle(a, p)
        assert flows.library(sample)[-1].points == "2,4,6"
        await p.click("#review")
        await settle(a, p, lambda: len(a.screen_stack) > 1)
        await p.press("escape")
        assert not campaign.history()


async def test_detach_reopen_visuals(sample, monkeypatch):
    monkeypatch.setenv("STUB", "delay")
    a = Workbench(project.project(sample))
    async with a.run_test(size=(80, 24)) as p:
        await settle(a, p, lambda: bool(a.files))
        await p.press("enter")
        await p.click("#review")
        await settle(a, p, lambda: len(a.screen_stack) > 1)
        await p.click("#yes")
        await settle(a, p, lambda: bool(a.root))
        assert a.page == "runs"
    root = a.root
    # A final scheduled refresh must be harmless after detaching.
    a.tick()
    end = time.monotonic() + 25
    while campaign.snapshot(root)["state"] in campaign.ACTIVE:
        assert time.monotonic() < end
        time.sleep(0.1)
    b = Workbench(project.project(sample))
    async with b.run_test(size=(110, 36)) as p:
        await settle(b, p)
        await p.press("f3")
        await settle(b, p, lambda: bool(b.root))
        assert b.root == root
        await p.click("#plots")
        await settle(b, p, lambda: bool(b.options))
        await p.click("#generate")
        await settle(b, p, lambda: bool(b.graph))
        assert b.graph.is_file()

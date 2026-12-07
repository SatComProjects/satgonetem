"""Headless tests for the experiment console."""

import asyncio


def test_edit_validate_save_and_protect_draft(tmp_path):
    from textual.widgets import Input, Static, TextArea

    from satgonetem.tui.app import ExperimentApp

    path = tmp_path / "demo.yaml"

    async def exercise():
        app = ExperimentApp()
        async with app.run_test(size=(110, 30)) as pilot:
            command = app.query_one(Input)
            editor = app.query_one(TextArea)
            command.value = f"/new {path}"
            await pilot.press("enter")
            assert "LEO" in editor.text
            editor.load_text("name: [")
            command.focus()
            command.value = "/save"
            await pilot.press("enter")
            assert not path.exists()
            assert "Invalid YAML" in str(app.query_one("#message", Static).content)
            command.value = "/new another.yaml"
            await pilot.press("enter")
            assert editor.text == "name: ["
            editor.load_text(
                "name: demo\ntopology: test_topology.json\nduration_s: 2\n"
            )
            command.value = "/save"
            await pilot.press("enter")
            assert path.read_text() == editor.text
            assert "test_topology.json" in str(
                app.query_one("#summary", Static).content
            )

    asyncio.run(exercise())


def test_narrow_terminal_switches_between_panes():
    from textual.widgets import Static

    from satgonetem.tui.app import ExperimentApp

    async def exercise():
        app = ExperimentApp()
        async with app.run_test(size=(65, 24)) as pilot:
            assert app.query_one("#experiment").display
            assert not app.query_one("#health-pane").display
            await pilot.press("f6")
            assert not app.query_one("#experiment").display
            assert app.query_one("#health-pane").display
            assert "Choose /run" in str(app.query_one("#health", Static).content)
            await pilot.press("f6")
            assert app.query_one("#experiment").display

    asyncio.run(exercise())


def test_headless_console_runs_dry_and_opens_report(tmp_path):
    from textual.widgets import Input, Static

    from satgonetem.tui.app import ExperimentApp, TextScreen

    path = tmp_path / "scenario with spaces.yaml"
    path.write_text("name: demo\ntopology: test_topology.json\nduration_s: 1\n")
    output = tmp_path / "run with spaces"

    async def exercise():
        app = ExperimentApp(path)
        async with app.run_test(size=(110, 30)) as pilot:
            command = app.query_one(Input)
            command.value = f'/run dry "{output}"'
            await pilot.press("enter")
            deadline = asyncio.get_running_loop().time() + 20
            health = app.query_one("#health", Static)
            while (
                "Completed" not in str(health.content)
                and "Failed" not in str(health.content)
                and asyncio.get_running_loop().time() < deadline
            ):
                await asyncio.sleep(0.1)
            assert "Completed" in str(health.content), str(health.content)
            assert (output / "manifest.yaml").is_file()
            command.value = "/report"
            await pilot.press("enter")
            assert isinstance(app.screen, TextScreen)
            await pilot.press("escape")

    asyncio.run(exercise())

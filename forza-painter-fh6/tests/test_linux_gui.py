from types import SimpleNamespace

import linux_gui
from linux_gui import LinuxApp


def test_offline_app_never_starts_game_helpers(monkeypatch):
    messages = []
    fake = SimpleNamespace(log_line=messages.append)
    monkeypatch.setattr(linux_gui.subprocess, "Popen", lambda *a, **k: (_ for _ in ()).throw(AssertionError("must not launch")))
    assert LinuxApp.ensure_live_game_pid(fake) is None
    assert LinuxApp.run_subprocess(fake, ["game-helper"]) == 1
    assert len(messages) == 2


def test_linux_folder_opener_handles_spaces_without_a_shell(monkeypatch, tmp_path):
    calls = []
    folder = tmp_path / "my vinyl output"
    monkeypatch.setattr(linux_gui.subprocess, "Popen", lambda *a, **k: calls.append((a, k)))
    LinuxApp._open_folder(SimpleNamespace(log_line=lambda line: None), folder)
    assert folder.is_dir()
    args, kwargs = calls[0]
    assert args[0] == ["xdg-open", str(folder)]
    assert not kwargs.get("shell", False)


def test_missing_linux_folder_opener_is_reported(monkeypatch, tmp_path):
    messages = []
    def missing(*args, **kwargs):
        raise FileNotFoundError("xdg-open")
    monkeypatch.setattr(linux_gui.subprocess, "Popen", missing)
    LinuxApp._open_folder(SimpleNamespace(log_line=messages.append), tmp_path)
    assert "Unable to open folder" in messages[0]


def test_launcher_opens_json_in_import_and_images_in_generation(monkeypatch,tmp_path):
    import sys
    calls=[]
    class FakeApp:
        def __init__(self,images,**kwargs):calls.append(('images',images,kwargs))
        def add_text_import_paths(self,paths,**kwargs):calls.append(('json',paths,kwargs))
        def run(self):calls.append(('run',))
    monkeypatch.setattr(linux_gui,'LinuxApp',FakeApp)
    monkeypatch.setattr(sys,'argv',['linux_gui.py','--ui-scale','1.5',str(tmp_path/'sample.JSON'),str(tmp_path/'photo.png')])
    linux_gui.main()
    assert calls[0]==('images',[str(tmp_path/'photo.png')],{'ui_scale':1.5})
    assert calls[1]==('json',[tmp_path/'sample.JSON'],{'navigate':True})
    assert calls[2]==('run',)

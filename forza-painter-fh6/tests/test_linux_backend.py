import os
from pathlib import Path

import pytest
from generator_backend import GENERATOR_EXE, build_generator_env
from linux_offline import main


@pytest.mark.skipif(os.name == "nt", reason="Linux environment behavior")
def test_native_loader_environment_is_preserved(monkeypatch):
    monkeypatch.setenv("OCL_ICD_VENDORS", "/custom/vendors")
    monkeypatch.setenv("LD_LIBRARY_PATH", "/custom/libs")
    monkeypatch.setenv("VK_DRIVER_FILES", "/custom/vulkan.json")
    monkeypatch.setenv("PYTHONPATH", "/unrelated/python")
    env = build_generator_env()
    assert env["OCL_ICD_VENDORS"] == "/custom/vendors"
    assert env["LD_LIBRARY_PATH"] == "/custom/libs"
    assert env["VK_DRIVER_FILES"] == "/custom/vulkan.json"
    assert "PYTHONPATH" not in env
    assert GENERATOR_EXE.name == "forza-painter-geometrize-go"


def test_invalid_input_is_rejected_before_starting_generator(tmp_path):
    with pytest.raises(SystemExit) as error:
        main([str(tmp_path / "missing.png"), "--settings", str(tmp_path / "missing.ini"),
              "--output", str(tmp_path / "result")])
    assert error.value.code == 2
    assert not (tmp_path / "result.json").exists()


def test_offline_generation_rejects_oversized_preset(tmp_path, capsys):
    image = tmp_path / "input.png"
    image.touch()
    settings = tmp_path / "large.ini"
    settings.write_text("stopAt = 3001\n")
    with pytest.raises(SystemExit) as error:
        main([str(image), "--settings", str(settings), "--output", str(tmp_path / "result")])
    assert error.value.code == 2
    assert "1–3000" in capsys.readouterr().err

import os
import sys
from pathlib import Path
import pytest
from app import config, native_bins


def test_native_path_never_comes_from_chat_data_or_cwd(tmp_path, monkeypatch):
    data = tmp_path/'data'; work = data/'work'; work.mkdir(parents=True)
    monkeypatch.setattr(config, 'DATA_DIR', data); monkeypatch.setattr(config, 'WORK_DIR', work)
    name = 'oauth.exe' if os.name == 'nt' else 'oauth'
    fake = work/name; fake.touch(); fake.chmod(0o755); monkeypatch.chdir(work)
    for value in (name, str(fake)):
        monkeypatch.setenv('AGEN_OAUTH_BIN', value)
        with pytest.raises(ValueError): native_bins.executable('agenmini-oauth')
    monkeypatch.setenv('AGEN_OAUTH_BIN', sys.executable)
    assert Path(native_bins.executable('agenmini-oauth')) == Path(sys.executable).resolve()
    with pytest.raises(ValueError): native_bins.executable('../' + name)

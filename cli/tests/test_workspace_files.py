from pathlib import Path

import pytest

from cli.workspace_files import operate


def test_workspace_files_preserve_content_and_consent(tmp_path):
    source = tmp_path/'source.md'; source.write_text('hello','utf8')
    yes = lambda _: True
    operate(tmp_path,'mkdir','notes',None,yes)
    operate(tmp_path,'copy','source.md','notes/copy.md',yes)
    with pytest.raises(FileExistsError): operate(tmp_path,'copy','source.md','notes/copy.md',yes)
    operate(tmp_path,'move','notes/copy.md','renamed.md',yes)
    operate(tmp_path,'delete','renamed.md',None,lambda _:False)
    assert (tmp_path/'renamed.md').exists()
    backup = Path(operate(tmp_path,'delete','renamed.md',None,yes))
    assert not (tmp_path/'renamed.md').exists() and backup.read_text() == source.read_text()
    with pytest.raises(ValueError): operate(tmp_path,'move','source.md','../outside.md',yes)
    with pytest.raises(ValueError): operate(tmp_path,'mkdir','dir.',None,yes)
    def edit(_):
        source.write_text('outside edit'); return True
    with pytest.raises(ValueError,match='изменился'): operate(tmp_path,'delete','source.md',None,edit)

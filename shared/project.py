"""Protocol for a single project-agent turn, validated by both peers."""
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter


class Strict(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)


class WriteFile(Strict):
    tool: Literal['write_file']
    file: int = Field(ge=1, le=12)
    content: str = Field(max_length=12000)


class RunTests(Strict):
    tool: Literal['run_tests']


class InspectWorkspace(Strict):
    tool: Literal['inspect_workspace']
    shell: Literal['powershell', 'cmd']


class Finish(Strict):
    tool: Literal['finish']
    report: str = Field(min_length=1, max_length=2048)


Action = Annotated[WriteFile | RunTests | InspectWorkspace | Finish, Field(discriminator='tool')]
action_parser = TypeAdapter(Action)


def tool_schema(cls, name: str, description: str) -> dict:
    schema = cls.model_json_schema()
    del schema['properties']['tool']
    schema['required'].remove('tool')
    return {'type': 'function', 'function': {'name': name, 'description': description, 'parameters': schema}}


TOOLS = [tool_schema(WriteFile, 'write_file', 'Propose complete replacement for one numbered selected file.'),
         tool_schema(InspectWorkspace, 'inspect_workspace', 'Inspect names of selected files with a fixed Windows shell command.'),
         tool_schema(RunTests, 'run_tests', 'Run unittest on the staged Python project.'),
         tool_schema(Finish, 'finish', 'Report actual results and any unresolved issues.')]


class Source(Strict):
    name: str = Field(min_length=1, max_length=200)
    content: str = Field(max_length=12000)


class ProjectTurn(Strict):
    goal: str = Field(min_length=1, max_length=2048)
    files: list[Source] = Field(min_length=1, max_length=12)
    results: list[Annotated[str, Field(max_length=1500)]] = Field(max_length=12)

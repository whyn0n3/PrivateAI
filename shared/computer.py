from typing import Annotated, Literal

from pydantic import Field, TypeAdapter

from .project import Finish, Strict, tool_schema


class Fill(Strict):
    tool: Literal['fill']
    text: str = Field(min_length=1, max_length=256)


class Invoke(Strict):
    tool: Literal['invoke']


class Target(Strict):
    kind: Literal['Edit', 'Button']
    name: str = Field(max_length=80)


class ComputerTurn(Strict):
    goal: str = Field(min_length=1, max_length=256)
    target: Target
    verified: bool = False


Proposal = Annotated[Fill | Invoke | Finish, Field(discriminator='tool')]
parser = TypeAdapter(Proposal)
schemas = {'Edit': tool_schema(Fill, 'fill', 'Set a text value in the selected ordinary input.'),
           'Button': tool_schema(Invoke, 'invoke', 'Request activation of the selected button.')}
finish_schema = tool_schema(Finish, 'finish', 'Return a concise report based on the observation.')

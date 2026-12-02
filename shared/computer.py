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


class GrantedStep(Target):
    instruction: str = Field(min_length=1, max_length=256)


class DecideTurn(Strict):
    goal: str = Field(min_length=1, max_length=512)
    grants: list[GrantedStep] = Field(min_length=1, max_length=12)
    verified_order: list[Annotated[int, Field(ge=1, le=12)]] = Field(max_length=12)

    def remaining(self):
        if len(set(self.verified_order)) != len(self.verified_order) or any(i > len(self.grants) for i in self.verified_order):
            raise ValueError('Недопустимая история шагов')
        return [i for i in range(1,len(self.grants)+1) if i not in self.verified_order]


class Select(Strict):
    tool: Literal['select']
    grant: int = Field(ge=1,le=12)


Decision = Annotated[Select | Finish, Field(discriminator='tool')]
decision_parser = TypeAdapter(Decision)

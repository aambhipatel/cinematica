import sys
from abc import ABC, abstractmethod
from dataclasses import dataclass, field


@dataclass
class AgentResult:
    text: str
    data: dict = field(default_factory=dict)


class Agent(ABC):
    name: str
    description: str

    @abstractmethod
    def handle(self, message: str, session) -> AgentResult:
        """Use the supplied session as the only source of conversation state."""


def standalone(agent):
    from cineagent.memory.session import Session

    print(
        agent.handle(" ".join(sys.argv[1:]) or input("> "), Session("standalone")).text
    )

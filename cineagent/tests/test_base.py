from cineagent.agents.base import AgentResult


def test_results_are_isolated():
    a = AgentResult("a")
    a.data["key"] = 1
    assert not AgentResult("b").data

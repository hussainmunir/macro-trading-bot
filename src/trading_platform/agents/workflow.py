"""Specialist Research Agents: Regime Agent, Technical Analyst, Critic, Portfolio Synthesizer."""

from abc import ABC, abstractmethod

from trading_platform.agents.llm.client import BaseLLMClient
from trading_platform.common.models import (
    AgentAssessment,
    FeatureSnapshot,
    Instrument,
    TradeProposal,
)


class BaseAgent(ABC):
    """Base class for all research agents."""

    def __init__(self, agent_name: str, llm_client: BaseLLMClient, version: str = "1.0.0") -> None:
        self.agent_name = agent_name
        self.llm_client = llm_client
        self.version = version

    @abstractmethod
    async def analyze(self, snapshot: FeatureSnapshot, run_id: str) -> AgentAssessment: ...


class MarketRegimeAgent(BaseAgent):
    """Classifies current market regime (trending, ranging, volatile, illiquid)."""

    def __init__(self, llm_client: BaseLLMClient) -> None:
        super().__init__("market_regime_agent", llm_client)

    async def analyze(self, snapshot: FeatureSnapshot, run_id: str) -> AgentAssessment:
        prompt = (
            f"Analyze market regime for {snapshot.instrument_id} as of {snapshot.as_of}.\n"
            f"Features: {snapshot.values}"
        )
        sys_msg = "You are a quantitative market regime classifier. Output classification."
        response = await self.llm_client.generate_structured(prompt, sys_msg)

        return AgentAssessment(
            run_id=run_id,
            agent_name=self.agent_name,
            agent_version=self.version,
            model_id=response.model,
            structured_output=response.structured_data,
            uncertainty=1.0 - float(response.structured_data.get("confidence", 0.8)),
            latency_ms=response.latency_ms,
        )


class TechnicalAnalystAgent(BaseAgent):
    """Analyzes technical setups, momentum, support/resistance levels."""

    def __init__(self, llm_client: BaseLLMClient) -> None:
        super().__init__("technical_analyst_agent", llm_client)

    async def analyze(self, snapshot: FeatureSnapshot, run_id: str) -> AgentAssessment:
        prompt = f"Analyze technical indicators for {snapshot.instrument_id}: {snapshot.values}"
        sys_msg = "You are an expert technical analyst. Identify setups and risks."
        response = await self.llm_client.generate_structured(prompt, sys_msg)

        return AgentAssessment(
            run_id=run_id,
            agent_name=self.agent_name,
            agent_version=self.version,
            model_id=response.model,
            structured_output=response.structured_data,
            latency_ms=response.latency_ms,
        )


class IndependentCriticAgent(BaseAgent):
    """Adversarial reviewer searching for reasons NOT to trade."""

    def __init__(self, llm_client: BaseLLMClient) -> None:
        super().__init__("independent_critic_agent", llm_client)

    async def analyze(self, snapshot: FeatureSnapshot, run_id: str) -> AgentAssessment:
        prompt = f"General risk evaluation of market features: {snapshot.values}"
        sys_msg = "You are an independent risk critic."
        response = await self.llm_client.generate_structured(prompt, sys_msg)
        return AgentAssessment(
            run_id=run_id,
            agent_name=self.agent_name,
            agent_version=self.version,
            model_id=response.model,
            structured_output=response.structured_data,
            latency_ms=response.latency_ms,
        )

    async def evaluate_candidate(
        self,
        snapshot: FeatureSnapshot,
        candidate_proposal: TradeProposal,
        run_id: str,
    ) -> AgentAssessment:
        prompt = (
            f"Adversarially critique candidate trade:\n"
            f"Proposal: {candidate_proposal.model_dump()}\n"
            f"Features: {snapshot.values}\n"
            f"Identify false breakouts, adverse liquidity, or excessive risk."
        )
        sys_msg = "You are an independent risk critic. Your goal is to identify trade flaws."
        response = await self.llm_client.generate_structured(prompt, sys_msg)

        return AgentAssessment(
            run_id=run_id,
            agent_name=self.agent_name,
            agent_version=self.version,
            model_id=response.model,
            structured_output=response.structured_data,
            latency_ms=response.latency_ms,
        )


class MultiAgentResearchWorkflow:
    """Orchestrates multi-agent analysis and synthesizes structured proposals."""

    def __init__(self, llm_client: BaseLLMClient) -> None:
        self.regime_agent = MarketRegimeAgent(llm_client)
        self.technical_agent = TechnicalAnalystAgent(llm_client)
        self.critic_agent = IndependentCriticAgent(llm_client)

    async def run_workflow(
        self,
        snapshot: FeatureSnapshot,
        instrument: Instrument,
        candidate_proposal: TradeProposal | None,
        run_id: str,
    ) -> tuple[list[AgentAssessment], TradeProposal | None]:
        """Run specialist assessments and adversarial review."""
        assessments: list[AgentAssessment] = []

        # 1. Market Regime assessment
        regime_assessment = await self.regime_agent.analyze(snapshot, run_id)
        assessments.append(regime_assessment)

        # 2. Technical Analyst assessment
        tech_assessment = await self.technical_agent.analyze(snapshot, run_id)
        assessments.append(tech_assessment)

        # If no candidate proposal was produced by deterministic strategy, return assessments
        if candidate_proposal is None:
            return assessments, None

        # 3. Independent Critic adversarial review
        critic_assessment = await self.critic_agent.evaluate_candidate(
            snapshot, candidate_proposal, run_id
        )
        assessments.append(critic_assessment)

        critic_verdict = critic_assessment.structured_output.get("verdict", "support")
        if critic_verdict == "oppose":
            # Critic vetoes candidate proposal -> fail closed to NO_TRADE
            return assessments, None

        return assessments, candidate_proposal

"""Order execution manager with state transitions, idempotency, and reconciliation."""

import logging

from trading_platform.common.exceptions import ExecutionError, ReconciliationError
from trading_platform.common.models import (
    Instrument,
    Order,
    OrderIntent,
    OrderState,
    RiskDecision,
    RiskDecisionType,
    utc_now,
)
from trading_platform.execution.paper_adapter import BaseVenueAdapter

logger = logging.getLogger(__name__)


class OrderManager:
    """Manages order submission lifecycle, idempotency keys, and venue reconciliation."""

    def __init__(self, venue_adapter: BaseVenueAdapter) -> None:
        self.venue_adapter = venue_adapter
        self._managed_orders: dict[str, Order] = {}
        self._processed_idempotency_keys: set[str] = set()

    async def execute_intent(
        self,
        intent: OrderIntent,
        risk_decision: RiskDecision,
        instrument: Instrument,
    ) -> Order:
        """Submit an approved OrderIntent through the execution state machine."""
        # 1. Enforce risk gate prerequisite
        if risk_decision.decision != RiskDecisionType.APPROVED:
            raise ExecutionError(
                f"Cannot execute order without APPROVED risk decision: {risk_decision.decision}"
            )
        if risk_decision.risk_decision_id != intent.risk_decision_id:
            raise ExecutionError(
                f"Mismatch between intent risk_decision_id {intent.risk_decision_id} "
                f"and passed decision {risk_decision.risk_decision_id}"
            )

        # 2. Idempotency protection against duplicate submissions
        if intent.client_order_id in self._processed_idempotency_keys:
            logger.warning(
                "Duplicate client_order_id submission blocked: %s", intent.client_order_id
            )
            existing = self._managed_orders.get(intent.client_order_id)
            if existing is not None:
                return existing
            raise ExecutionError(
                f"Duplicate client_order_id with missing order: {intent.client_order_id}"
            )

        self._processed_idempotency_keys.add(intent.client_order_id)

        # 3. Create initial order state
        order = Order(
            client_order_id=intent.client_order_id,
            venue=intent.venue,
            instrument_id=intent.instrument_id,
            side=intent.side,
            order_type=intent.order_type,
            price=intent.price,
            quantity=intent.quantity,
            remaining_quantity=intent.quantity,
            state=OrderState.RISK_APPROVED,
            proposal_id=intent.proposal_id,
            risk_decision_id=intent.risk_decision_id,
            created_at=utc_now(),
            updated_at=utc_now(),
        )
        self._managed_orders[intent.client_order_id] = order

        # 4. Dispatch to venue adapter
        try:
            executed_order = await self.venue_adapter.submit_order(intent, instrument)
            self._managed_orders[intent.client_order_id] = executed_order
            return executed_order
        except Exception as e:
            order.state = OrderState.UNKNOWN
            order.error_message = f"Submission error, query required: {e}"
            order.updated_at = utc_now()
            # On exception/timeout, query the venue by client_order_id rather than resubmitting
            queried = await self.venue_adapter.query_order(intent.client_order_id)
            if queried is not None:
                self._managed_orders[intent.client_order_id] = queried
                return queried
            return order

    async def reconcile(
        self,
        instrument_id: str,
        expected_position_qty: float,
        expected_cash: float,
        tolerance: float = 1e-4,
    ) -> bool:
        """Reconcile internal portfolio state against venue reported balances.

        If a discrepancy is detected, raises ReconciliationError to freeze trading.
        """
        venue_position = await self.venue_adapter.get_position(instrument_id)
        venue_cash = await self.venue_adapter.get_balance("USDT")

        pos_diff = abs(venue_position - expected_position_qty)
        cash_diff = abs(venue_cash - expected_cash)

        if pos_diff > tolerance:
            raise ReconciliationError(
                f"Position mismatch for {instrument_id}: "
                f"expected {expected_position_qty}, venue reports {venue_position}"
            )

        if cash_diff > 1.0:  # $1 cash discrepancy threshold
            raise ReconciliationError(
                f"Cash mismatch: expected ${expected_cash:.2f}, venue reports ${venue_cash:.2f}"
            )

        return True

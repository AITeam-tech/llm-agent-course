import ordersFixture from '../../../fixtures/orders.json' with { type: 'json' };
import type {
  OrderRecord,
  OrderSummary,
  QueryOrderInput,
  QueryOrderResult,
  ServiceTicket,
  UnshippedEvaluation
} from './types.js';

const orders = ordersFixture as OrderRecord[];

function toSummary(order: OrderRecord): OrderSummary {
  return {
    orderId: order.orderId,
    productName: order.productName,
    orderedAt: order.orderedAt,
    status: order.status,
    statusText: order.statusText,
    shipMode: order.shipMode,
    expectedShipAt: order.expectedShipAt,
    logisticsCompany: order.logisticsCompany,
    trackingNo: order.trackingNo
  };
}

export function queryOrders(input: QueryOrderInput): QueryOrderResult {
  const matches = orders
    .filter((order) => order.customerId === input.customerId)
    .filter((order) => !input.orderId || order.orderId === input.orderId)
    .filter((order) => !input.productKeyword || order.productName.includes(input.productKeyword))
    .filter((order) => !input.orderedDate || order.orderedAt.startsWith(input.orderedDate))
    .sort((left, right) => right.orderedAt.localeCompare(left.orderedAt));

  return {
    orders: matches.slice(0, 5).map(toSummary),
    total: matches.length
  };
}

export function evaluateUnshippedOrder(customerId: string, orderId: string, now = '2026-08-26T10:00:00+08:00'): UnshippedEvaluation {
  const order = orders.find((item) => item.customerId === customerId && item.orderId === orderId);

  if (!order) {
    throw new Error('ORDER_NOT_FOUND_OR_FORBIDDEN');
  }

  if (order.status !== 'paid_waiting_shipment') {
    return {
      orderId: order.orderId,
      productName: order.productName,
      statusText: order.statusText,
      reason: '订单当前不是待发货状态，不需要走催发货流程。',
      expectedShipAt: order.expectedShipAt,
      isOverdue: false,
      canRefundBeforeShip: false,
      suggestedAction: 'explain_and_wait'
    };
  }

  const isOverdue = order.expectedShipAt ? Date.parse(now) > Date.parse(order.expectedShipAt) : false;

  return {
    orderId: order.orderId,
    productName: order.productName,
    statusText: order.statusText,
    reason: order.shipMode === 'presale' ? '这笔订单是预售商品，当前仍在调货。' : order.warehouseNote,
    expectedShipAt: order.expectedShipAt,
    isOverdue,
    canRefundBeforeShip: true,
    suggestedAction: isOverdue ? 'offer_ticket' : 'explain_and_wait'
  };
}

export function createServiceTicket(input: {
  customerId: string;
  orderId: string;
  type: ServiceTicket['type'];
  idempotencyKey: string;
}): ServiceTicket {
  const order = orders.find((item) => item.customerId === input.customerId && item.orderId === input.orderId);

  if (!order) {
    throw new Error('ORDER_NOT_FOUND_OR_FORBIDDEN');
  }

  return {
    ticketId: `T-${input.idempotencyKey.slice(-8).toUpperCase()}`,
    orderId: input.orderId,
    customerId: input.customerId,
    type: input.type,
    status: 'created',
    idempotencyKey: input.idempotencyKey
  };
}

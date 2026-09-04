export type OrderStatus = 'paid_waiting_shipment' | 'shipped' | 'cancelled';

export type OrderRecord = {
  orderId: string;
  customerId: string;
  productName: string;
  orderedAt: string;
  paidAt: string;
  status: OrderStatus;
  statusText: string;
  shipMode: 'normal' | 'presale';
  expectedShipAt: string | null;
  logisticsCompany: string | null;
  trackingNo: string | null;
  warehouseNote: string;
  riskTag: string;
  settlementPrice: number;
};

export type OrderSummary = {
  orderId: string;
  productName: string;
  orderedAt: string;
  status: OrderStatus;
  statusText: string;
  shipMode: 'normal' | 'presale';
  expectedShipAt: string | null;
  logisticsCompany: string | null;
  trackingNo: string | null;
};

export type QueryOrderInput = {
  customerId: string;
  orderId?: string;
  productKeyword?: string;
  orderedDate?: string;
};

export type QueryOrderResult = {
  orders: OrderSummary[];
  total: number;
};

export type UnshippedEvaluation = {
  orderId: string;
  productName: string;
  statusText: string;
  reason: string;
  expectedShipAt: string | null;
  isOverdue: boolean;
  canRefundBeforeShip: boolean;
  suggestedAction: 'explain_and_wait' | 'offer_ticket' | 'handoff';
};

export type ServiceTicket = {
  ticketId: string;
  orderId: string;
  customerId: string;
  type: 'expedite_shipment' | 'refund_consultation';
  status: 'created';
  idempotencyKey: string;
};

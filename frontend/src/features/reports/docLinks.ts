/** Where a movement of money opens (Day Book and Cash Book). */
export const DOC_LINK: Record<string, (id: number) => string> = {
  sale: (id) => `/sales/${id}`, dealer_transaction: (id) => `/dealers-transaction/${id}`,
  purchase: (id) => `/dealers-purchase/${id}/edit`, expense: () => "/expenses",
  order: (id) => `/products/orders/${id}`, order_cost: (id) => `/products/orders/${id}`, scheme: (id) => `/schemes/${id}`, gst: () => "/gst/returns?tab=gstr3b",
  cash_transfer: (id) => `/cash-transfers/${id}`,
};

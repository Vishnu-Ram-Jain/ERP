import { Suspense, lazy, type ComponentType } from "react";
import { Navigate, Route, Routes } from "react-router-dom";
import { AppLayout } from "@/components/AppLayout";
import { ProtectedRoute } from "@/components/ProtectedRoute";
import { LoginPage } from "@/features/auth/LoginPage";
import { InvoiceRenderPage } from "@/features/whatsapp/InvoiceRenderPage";
import { DashboardPage } from "@/features/dashboard/DashboardPage";
import { ComingSoonPage } from "@/components/ComingSoonPage";
import { PageLoading } from "@/components/PageLoading";

// Pages load on first visit (ERP-DEV-063): the first screen no longer downloads every page.
// Login, the layout and the Dashboard (the landing page) stay in the main bundle.
const page = <K extends string>(load: () => Promise<Record<K, ComponentType>>, name: K) =>
  lazy(() => load().then((m) => ({ default: m[name] })));
const RateEntryPage = page(() => import("@/features/metal-rates/RateEntryPage"), "RateEntryPage");
const EmployeeListPage = page(() => import("@/features/employees/EmployeeListPage"), "EmployeeListPage");
const EmployeeFormPage = page(() => import("@/features/employees/EmployeeFormPage"), "EmployeeFormPage");
const EmployeeProfilePage = page(() => import("@/features/employees/EmployeeProfilePage"), "EmployeeProfilePage");
const CustomerListPage = page(() => import("@/features/customers/CustomerListPage"), "CustomerListPage");
const CustomerFormPage = page(() => import("@/features/customers/CustomerFormPage"), "CustomerFormPage");
const CustomerProfilePage = page(() => import("@/features/customers/CustomerProfilePage"), "CustomerProfilePage");
const DealerListPage = page(() => import("@/features/dealers/DealerListPage"), "DealerListPage");
const DealerFormPage = page(() => import("@/features/dealers/DealerFormPage"), "DealerFormPage");
const DealerProfilePage = page(() => import("@/features/dealers/DealerProfilePage"), "DealerProfilePage");
const OrdersListPage = page(() => import("@/features/orders/OrdersListPage"), "OrdersListPage");
const OrderFormPage = page(() => import("@/features/orders/OrderFormPage"), "OrderFormPage");
const OrderViewPage = page(() => import("@/features/orders/OrderViewPage"), "OrderViewPage");
const OrderReceiptPage = page(() => import("@/features/orders/OrderReceiptPage"), "OrderReceiptPage");
const ChitsListPage = page(() => import("@/features/schemes/ChitsPages"), "ChitsListPage");
const EnrolPage = page(() => import("@/features/schemes/ChitsPages"), "EnrolPage");
const ChitViewPage = page(() => import("@/features/schemes/ChitViewPage"), "ChitViewPage");
const SchemeTypesPage = page(() => import("@/features/schemes/SchemeTypesPage"), "SchemeTypesPage");
const SchemeReceiptPage = page(() => import("@/features/schemes/SchemePrintPages"), "SchemeReceiptPage");
const PassbookPage = page(() => import("@/features/schemes/SchemePrintPages"), "PassbookPage");
const DisbursementVoucherPage = page(() => import("@/features/schemes/SchemePrintPages"), "DisbursementVoucherPage");
const SchemeCollectionsPage = page(() => import("@/features/schemes/SchemeReportsPages"), "SchemeCollectionsPage");
const ActiveSchemesPage = page(() => import("@/features/schemes/SchemeReportsPages"), "ActiveSchemesPage");
const PendingInstalmentsPage = page(() => import("@/features/schemes/SchemeReportsPages"), "PendingInstalmentsPage");
const MaturityDuePage = page(() => import("@/features/schemes/SchemeReportsPages"), "MaturityDuePage");
const SchemeClosuresPage = page(() => import("@/features/schemes/SchemeReportsPages"), "SchemeClosuresPage");
const DisbursementRegisterPage = page(() => import("@/features/schemes/SchemeReportsPages"), "DisbursementRegisterPage");
const UnusedDisbursementsPage = page(() => import("@/features/schemes/SchemeReportsPages"), "UnusedDisbursementsPage");
const GiftRegisterPage = page(() => import("@/features/schemes/SchemeReportsPages"), "GiftRegisterPage");
const SchemeEmployeePage = page(() => import("@/features/schemes/SchemeReportsPages"), "SchemeEmployeePage");
const SchemeLiabilityPage = page(() => import("@/features/schemes/SchemeReportsPages"), "SchemeLiabilityPage");
const ProductTypePage = page(() => import("@/features/products/MetaDataPages"), "ProductTypePage");
const MetalStandardsPage = page(() => import("@/features/products/MetaDataPages"), "MetalStandardsPage");
const PurityPage = page(() => import("@/features/products/MetaDataPages"), "PurityPage");
const CategoryPage = page(() => import("@/features/products/MetaDataPages"), "CategoryPage");
const SubcategoryPage = page(() => import("@/features/products/MetaDataPages"), "SubcategoryPage");
const SpecificationsPage = page(() => import("@/features/products/MetaDataPages"), "SpecificationsPage");
const SectionPage = page(() => import("@/features/products/MetaDataPages"), "SectionPage");
const HsnPage = page(() => import("@/features/products/MetaDataPages"), "HsnPage");
const SubcategoryFormPage = page(() => import("@/features/products/MetaFormPages"), "SubcategoryFormPage");
const SpecificationFormPage = page(() => import("@/features/products/MetaFormPages"), "SpecificationFormPage");
const InventoryListPage = page(() => import("@/features/inventory/InventoryListPage"), "InventoryListPage");
const InventoryEditRoute = page(() => import("@/features/inventory/InventoryFormPage"), "InventoryEditRoute");
const InventoryFormPage = page(() => import("@/features/inventory/InventoryFormPage"), "InventoryFormPage");
const ReceiptTaggingPage = page(() => import("@/features/inventory/ReceiptTaggingPage"), "ReceiptTaggingPage");
const AssetDetailPage = page(() => import("@/features/inventory/AssetDetailPage"), "AssetDetailPage");
const FindAssetPage = page(() => import("@/features/inventory/FindAssetPage"), "FindAssetPage");
const PurchaseListPage = page(() => import("@/features/purchases/PurchaseListPage"), "PurchaseListPage");
const PurchaseFormPage = page(() => import("@/features/purchases/PurchaseFormPage"), "PurchaseFormPage");
const DealerTransactionListPage = page(() => import("@/features/dealerTransactions/DealerTransactionListPage"), "DealerTransactionListPage");
const DealerTransactionFormPage = page(() => import("@/features/dealerTransactions/DealerTransactionFormPage"), "DealerTransactionFormPage");
const SalesListPage = page(() => import("@/features/sales/SalesListPage"), "SalesListPage");
const AddSalePage = page(() => import("@/features/sales/AddSalePage"), "AddSalePage");
const SaleViewPage = page(() => import("@/features/sales/SaleViewPage"), "SaleViewPage");
const SoldItemsPage = page(() => import("@/features/sales/SoldItemsPage"), "SoldItemsPage");
const PendingPaymentsPage = page(() => import("@/features/sales/PendingPaymentsPage"), "PendingPaymentsPage");
const SalePrintPage = page(() => import("@/features/sales/SalePrintPage"), "SalePrintPage");
const PaymentReceiptPage = page(() => import("@/features/sales/PaymentReceiptPage"), "PaymentReceiptPage");
const DealerVoucherPage = page(() => import("@/features/dealerTransactions/DealerVoucherPage"), "DealerVoucherPage");
const DocumentPrintPage = page(() => import("@/features/gst/DocumentPrintPage"), "DocumentPrintPage");
const GstOverviewPage = page(() => import("@/features/gst/GstOverviewPage"), "GstOverviewPage");
const GstRegistersPage = page(() => import("@/features/gst/GstRegistersPage"), "GstRegistersPage");
const GstReturnsPage = page(() => import("@/features/gst/GstReturnsPage"), "GstReturnsPage");
const GstReconciliationPage = page(() => import("@/features/gst/GstReconciliationPage"), "GstReconciliationPage");
const GstPeriodsPage = page(() => import("@/features/gst/GstPeriodsPage"), "GstPeriodsPage");
const BranchesPage = page(() => import("@/features/branches/BranchesPage"), "BranchesPage");
const GstSettingsPage = page(() => import("@/features/gst/GstSettingsPage"), "GstSettingsPage");
const BillPrintSettingsPage = page(() => import("@/features/sales/BillPrintSettingsPage"), "BillPrintSettingsPage");
const SalesConfigPage = page(() => import("@/features/sales/SalesConfigPage"), "SalesConfigPage");
const OldSilverProcessPage = page(() => import("@/features/oldSilver/OldSilverProcessPage"), "OldSilverProcessPage");
const OldSilverReceiptPage = page(() => import("@/features/oldSilver/OldSilverReceiptPage"), "OldSilverReceiptPage");
const ShopMetalStockPage = page(() => import("@/features/oldSilver/ShopMetalStockPage"), "ShopMetalStockPage");
const ExpensesPage = page(() => import("@/features/expenses/ExpensesPage"), "ExpensesPage");
const ExpenseConfigPage = page(() => import("@/features/expenses/ExpenseConfigPage"), "ExpenseConfigPage");
const SalesReportPage = page(() => import("@/features/reports/ReportsPages"), "SalesReportPage");
const PurchaseReportPage = page(() => import("@/features/reports/ReportsPages"), "PurchaseReportPage");
const DealerLedgerReportPage = page(() => import("@/features/reports/ReportsPages"), "DealerLedgerReportPage");
const DealerLedgerAccountPage = page(() => import("@/features/reports/DealerLedgerAccountPage"), "DealerLedgerAccountPage");
const ExpenseReportPage = page(() => import("@/features/reports/ReportsPages"), "ExpenseReportPage");
const ProfitLossPage = page(() => import("@/features/reports/ReportsPages"), "ProfitLossPage");
const DayBookPage = page(() => import("@/features/reports/ReportsPhase2Pages"), "DayBookPage");
const AcrossBranchesPage = page(() => import("@/features/reports/ReportsPhase2Pages"), "AcrossBranchesPage");
const CustomerOutstandingPage = page(() => import("@/features/reports/ReportsPhase2Pages"), "CustomerOutstandingPage");
const DealerOutstandingPage = page(() => import("@/features/reports/ReportsPhase2Pages"), "DealerOutstandingPage");
const StockReportPage = page(() => import("@/features/reports/ReportsPhase2Pages"), "StockReportPage");
const StockAgeingPage = page(() => import("@/features/reports/ReportsPhase2Pages"), "StockAgeingPage");
const OldSilverRegisterPage = page(() => import("@/features/reports/ReportsPhase2Pages"), "OldSilverRegisterPage");
const ShopMetalReportPage = page(() => import("@/features/reports/ReportsPhase2Pages"), "ShopMetalReportPage");
const EmployeeSalesPage = page(() => import("@/features/reports/ReportsPhase2Pages"), "EmployeeSalesPage");
const PurchaseReturnListPage = page(() => import("@/features/purchaseReturns/PurchaseReturnListPage"), "PurchaseReturnListPage");
const PurchaseReturnFormPage = page(() => import("@/features/purchaseReturns/PurchaseReturnFormPage"), "PurchaseReturnFormPage");
const PurchaseReturnViewPage = page(() => import("@/features/purchaseReturns/PurchaseReturnViewPage"), "PurchaseReturnViewPage");
const PurchaseReturnPrintPage = page(() => import("@/features/purchaseReturns/PurchaseReturnPrintPage"), "PurchaseReturnPrintPage");
const ReturnPrintSettingsPage = page(() => import("@/features/purchaseReturns/ReturnPrintSettingsPage"), "ReturnPrintSettingsPage");
const CashBookPage = page(() => import("@/features/cashbook/CashBookPage"), "CashBookPage");
const CashTransferListPage = page(() => import("@/features/cashbook/CashTransferPages"), "CashTransferListPage");
const CashTransferViewPage = page(() => import("@/features/cashbook/CashTransferPages"), "CashTransferViewPage");
const TransferListPage = page(() => import("@/features/transfers/TransferListPage"), "TransferListPage");
const TransferFormPage = page(() => import("@/features/transfers/TransferFormPage"), "TransferFormPage");
const TransferViewPage = page(() => import("@/features/transfers/TransferViewPage"), "TransferViewPage");
const ChallanPage = page(() => import("@/features/transfers/ChallanPage"), "ChallanPage");
const TagPrintPreviewPage = page(() => import("@/features/tagPrint/TagPrintPreviewPage"), "TagPrintPreviewPage");
const TagPrintApprovalPage = page(() => import("@/features/tagPrint/TagPrintApprovalPage"), "TagPrintApprovalPage");
const TagPrintConfigPage = page(() => import("@/features/tagPrint/TagPrintConfigPage"), "TagPrintConfigPage");
const CouponLotsPage = page(() => import("@/features/coupons/CouponLotsPage"), "CouponLotsPage");
const CouponLotPage = page(() => import("@/features/coupons/CouponLotPage"), "CouponLotPage");
const FindCouponPage = page(() => import("@/features/coupons/CouponReportPages"), "FindCouponPage");
const CouponReportPage = page(() => import("@/features/coupons/CouponReportPages"), "CouponReportPage");
const CouponRedemptionsPage = page(() => import("@/features/coupons/CouponReportPages"), "CouponRedemptionsPage");
const CouponPrintPage = page(() => import("@/features/coupons/CouponPrintPage"), "CouponPrintPage");
const CouponSettingsPage = page(() => import("@/features/coupons/CouponSettingsPage"), "CouponSettingsPage");
const WhatsAppSettingsPage = page(() => import("@/features/whatsapp/WhatsAppSettingsPage"), "WhatsAppSettingsPage");
const MyLoginPage = page(() => import("@/features/auth/MyLoginPage"), "MyLoginPage");
const LoginsPage = page(() => import("@/features/auth/LoginsPage"), "LoginsPage");
const WhatsAppHistoryPage = page(() => import("@/features/whatsapp/WhatsAppHistoryPage"), "WhatsAppHistoryPage");

export default function App() {
  return (
    <Suspense fallback={<PageLoading />}>
    <Routes>
      <Route path="/login" element={<LoginPage />} />
      {/* WhatsApp: printed to a PDF by the server (ticket only, no sign-in). */}
      <Route path="/render/invoice" element={<InvoiceRenderPage />} />
      <Route element={<ProtectedRoute />}>
        {/* The printable invoice: no menu, sized for A4 / A5. */}
        <Route path="/sales/:id/print" element={<SalePrintPage />} />
        <Route path="/gst/documents/:id/print" element={<DocumentPrintPage />} />
        <Route path="/sales/:id/receipt/:event" element={<PaymentReceiptPage />} />
        <Route path="/dealers-transaction/:id/print" element={<DealerVoucherPage />} />
        <Route path="/products/orders/:id/print" element={<OrderReceiptPage />} />
        <Route path="/schemes/receipts/:id/print" element={<SchemeReceiptPage />} />
        <Route path="/schemes/:id/passbook" element={<PassbookPage />} />
        <Route path="/schemes/disbursements/:id/print" element={<DisbursementVoucherPage />} />
        <Route path="/stock-transfers/:id/print" element={<ChallanPage />} />
        <Route path="/purchase-returns/:id/print" element={<PurchaseReturnPrintPage />} />
        <Route path="/purchase-returns/batches/:batchId/print" element={<PurchaseReturnPrintPage />} />
        {/* The Tag Print Preview (P5): the same pattern, sized to the physical tag. */}
        <Route path="/tag-print/preview" element={<TagPrintPreviewPage />} />
        {/* Coupons: a preview of the next ones, then the saved print request. */}
        <Route path="/utility/coupons/lots/:lotId/print" element={<CouponPrintPage />} />
        <Route path="/utility/coupons/print/:requestId" element={<CouponPrintPage />} />
        <Route element={<AppLayout />}>
          <Route path="/" element={<DashboardPage />} />
          <Route path="/metal-rates" element={<RateEntryPage />} />
          <Route path="/employees" element={<EmployeeListPage />} />
          <Route path="/employees/new" element={<EmployeeFormPage />} />
          <Route path="/employees/:id" element={<EmployeeProfilePage />} />
          <Route path="/employees/:id/edit" element={<EmployeeFormPage />} />
          <Route path="/customers" element={<CustomerListPage />} />
          <Route path="/customers/new" element={<CustomerFormPage />} />
          <Route path="/customers/:id" element={<CustomerProfilePage />} />
          <Route path="/customers/:id/edit" element={<CustomerFormPage />} />
          <Route path="/dealers" element={<DealerListPage />} />
          <Route path="/dealers/new" element={<DealerFormPage />} />
          <Route path="/dealers/:id" element={<DealerProfilePage />} />
          <Route path="/dealers/:id/edit" element={<DealerFormPage />} />
          <Route path="/dealers-purchase-invoice" element={<ComingSoonPage title="Purchase Invoice" />} />
          <Route path="/dealers-purchase" element={<PurchaseListPage />} />
          <Route path="/dealers-purchase/add" element={<PurchaseFormPage />} />
          <Route path="/dealers-purchase/:id/edit" element={<PurchaseFormPage />} />
          <Route path="/dealers-approved-list" element={<ComingSoonPage title="Dealer Approved List" />} />
          <Route path="/dealers-transaction" element={<DealerTransactionListPage />} />
          <Route path="/dealers-transaction/add" element={<DealerTransactionFormPage />} />
          <Route path="/dealers-transaction/:id" element={<DealerTransactionFormPage />} />
          <Route path="/dealers-transaction/:id/edit" element={<DealerTransactionFormPage />} />
          <Route path="/stock-transfers" element={<TransferListPage />} />
          <Route path="/stock-transfers/new" element={<TransferFormPage />} />
          <Route path="/stock-transfers/:id" element={<TransferViewPage />} />
          <Route path="/stock-transfers/:id/edit" element={<TransferFormPage />} />
          <Route path="/purchase-returns" element={<PurchaseReturnListPage />} />
          <Route path="/purchase-returns/add" element={<PurchaseReturnFormPage />} />
          <Route path="/purchase-returns/:id" element={<PurchaseReturnViewPage />} />
          <Route path="/purchase-returns/:id/edit" element={<PurchaseReturnFormPage />} />

          {/* Sales (Stages 3 and 4) */}
          <Route path="/sales" element={<SalesListPage />} />
          <Route path="/sales/add" element={<AddSalePage />} />
          <Route path="/sales/sold-items" element={<SoldItemsPage />} />
          <Route path="/sales/pending-payments" element={<PendingPaymentsPage />} />
          <Route path="/sales/old-silver-process" element={<OldSilverProcessPage />} />
          <Route path="/sales/old-silver-process/receipts/:id" element={<OldSilverReceiptPage />} />
          <Route path="/sales/shop-metal-stock" element={<ShopMetalStockPage />} />
          <Route path="/expenses" element={<ExpensesPage />} />
          <Route path="/expenses/categories" element={<ExpenseConfigPage />} />
          <Route path="/reports/sales" element={<SalesReportPage />} />
          <Route path="/reports/purchases" element={<PurchaseReportPage />} />
          <Route path="/reports/dealer-ledger" element={<DealerLedgerReportPage />} />
          <Route path="/reports/dealer-ledger-account" element={<DealerLedgerAccountPage />} />
          <Route path="/reports/expenses" element={<ExpenseReportPage />} />
          <Route path="/reports/profit-loss" element={<ProfitLossPage />} />
          <Route path="/reports/scheme/collections" element={<SchemeCollectionsPage />} />
          <Route path="/reports/scheme/active" element={<ActiveSchemesPage />} />
          <Route path="/reports/scheme/pending" element={<PendingInstalmentsPage />} />
          <Route path="/reports/scheme/maturity" element={<MaturityDuePage />} />
          <Route path="/reports/scheme/closures" element={<SchemeClosuresPage />} />
          <Route path="/reports/scheme/disbursements" element={<DisbursementRegisterPage />} />
          <Route path="/reports/scheme/unused" element={<UnusedDisbursementsPage />} />
          <Route path="/reports/scheme/gifts" element={<GiftRegisterPage />} />
          <Route path="/reports/scheme/employees" element={<SchemeEmployeePage />} />
          <Route path="/reports/scheme/liability" element={<SchemeLiabilityPage />} />
          <Route path="/cash-book" element={<CashBookPage />} />
          <Route path="/cash-transfers" element={<CashTransferListPage />} />
          <Route path="/cash-transfers/:id" element={<CashTransferViewPage />} />
          <Route path="/reports/day-book" element={<DayBookPage />} />
          <Route path="/reports/across-branches" element={<AcrossBranchesPage />} />
          <Route path="/reports/customer-outstanding" element={<CustomerOutstandingPage />} />
          <Route path="/reports/dealer-outstanding" element={<DealerOutstandingPage />} />
          <Route path="/reports/stock" element={<StockReportPage />} />
          <Route path="/reports/stock-ageing" element={<StockAgeingPage />} />
          <Route path="/reports/old-silver" element={<OldSilverRegisterPage />} />
          <Route path="/reports/shop-metal" element={<ShopMetalReportPage />} />
          <Route path="/reports/employee-sales" element={<EmployeeSalesPage />} />
          <Route path="/sales/whatsapp-history" element={<WhatsAppHistoryPage />} />
          <Route path="/sales/:id" element={<SaleViewPage />} />
          <Route path="/utility/coupons" element={<CouponLotsPage />} />
          <Route path="/utility/coupons/lots/:id" element={<CouponLotPage />} />
          <Route path="/utility/coupons/find" element={<FindCouponPage />} />
          <Route path="/utility/coupons/report" element={<CouponReportPage />} />
          <Route path="/utility/coupons/redemptions" element={<CouponRedemptionsPage />} />
          <Route path="/settings/coupon-code" element={<CouponSettingsPage />} />
          <Route path="/settings/whatsapp" element={<WhatsAppSettingsPage />} />
          <Route path="/settings/bill-print" element={<BillPrintSettingsPage />} />
          <Route path="/gst" element={<GstOverviewPage />} />
          <Route path="/gst/registers" element={<GstRegistersPage />} />
          <Route path="/gst/returns" element={<GstReturnsPage />} />
          <Route path="/gst/reconciliation" element={<GstReconciliationPage />} />
          <Route path="/gst/periods" element={<GstPeriodsPage />} />
          <Route path="/settings/branches" element={<BranchesPage />} />
          <Route path="/settings/logins" element={<LoginsPage />} />
          <Route path="/my-login" element={<MyLoginPage />} />
          <Route path="/settings/gst" element={<GstSettingsPage />} />
          <Route path="/settings/sales-config" element={<SalesConfigPage />} />
          <Route path="/settings/return-print" element={<ReturnPrintSettingsPage />} />
          <Route path="/settings/tag-print" element={<TagPrintConfigPage />} />
          <Route path="/settings/tag-print-approval" element={<TagPrintApprovalPage />} />

          {/* Products / Meta Data */}
          <Route path="/products/meta/product-type" element={<ProductTypePage />} />
          <Route path="/products/meta/product-rate" element={<RateEntryPage />} />
          <Route path="/products/meta/metal-standards" element={<MetalStandardsPage />} />
          <Route path="/products/meta/purity" element={<PurityPage />} />
          <Route path="/products/meta/category" element={<CategoryPage />} />
          <Route path="/products/meta/subcategory" element={<SubcategoryPage />} />
          <Route path="/products/meta/subcategory/add" element={<SubcategoryFormPage />} />
          <Route path="/products/meta/subcategory/:id/edit" element={<SubcategoryFormPage />} />
          <Route path="/products/meta/specifications" element={<SpecificationsPage />} />
          <Route path="/products/meta/specifications/add" element={<SpecificationFormPage />} />
          <Route path="/products/meta/specifications/:id/edit" element={<SpecificationFormPage />} />
          <Route path="/products/meta/section" element={<SectionPage />} />
          <Route path="/products/meta/hsn" element={<HsnPage />} />

          {/* Products / Products (Inventory) */}
          <Route path="/products/products/inventory" element={<InventoryListPage />} />
          <Route path="/products/products/inventory/add" element={<ReceiptTaggingPage />} />
          <Route path="/products/products/inventory/:id/view" element={<AssetDetailPage />} />
          {/* Editing an asset in stock (ERP-DEV-033): the Non-Tag Entry form in edit mode. */}
          <Route path="/products/products/inventory/:id/edit" element={<InventoryEditRoute />} />
          <Route path="/products/find-asset" element={<FindAssetPage />} />
          <Route path="/products/products/add" element={<ReceiptTaggingPage />} />
          <Route path="/products/products/non-tag-entry" element={<InventoryFormPage />} />
          <Route path="/products/products/import" element={<ComingSoonPage title="Product Import" />} />
          <Route path="/products/non-sale" element={<ComingSoonPage title="Non Sale" />} />
          <Route path="/products/orders" element={<OrdersListPage />} />
          <Route path="/reports/product-orders" element={<OrdersListPage />} />
          <Route path="/products/orders/add" element={<OrderFormPage />} />
          <Route path="/products/orders/:id" element={<OrderViewPage />} />
          <Route path="/products/orders/:id/edit" element={<OrderFormPage />} />
          <Route path="/schemes" element={<ChitsListPage />} />
          <Route path="/schemes/enrol" element={<EnrolPage />} />
          <Route path="/schemes/types" element={<SchemeTypesPage />} />
          <Route path="/schemes/:id" element={<ChitViewPage />} />
          <Route path="/products/repair" element={<ComingSoonPage title="Repair Details" />} />
          <Route path="/products/section-transfer" element={<ComingSoonPage title="Section Transfer" />} />
        </Route>
      </Route>
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
    </Suspense>
  );
}

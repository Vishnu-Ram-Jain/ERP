import { Navigate, Route, Routes } from "react-router-dom";
import { AppLayout } from "@/components/AppLayout";
import { ProtectedRoute } from "@/components/ProtectedRoute";
import { LoginPage } from "@/features/auth/LoginPage";
import { DashboardPage } from "@/features/dashboard/DashboardPage";
import { RateEntryPage } from "@/features/metal-rates/RateEntryPage";
import { EmployeeListPage } from "@/features/employees/EmployeeListPage";
import { EmployeeFormPage } from "@/features/employees/EmployeeFormPage";
import { EmployeeProfilePage } from "@/features/employees/EmployeeProfilePage";
import { CustomerListPage } from "@/features/customers/CustomerListPage";
import { CustomerFormPage } from "@/features/customers/CustomerFormPage";
import { CustomerProfilePage } from "@/features/customers/CustomerProfilePage";
import { DealerListPage } from "@/features/dealers/DealerListPage";
import { DealerFormPage } from "@/features/dealers/DealerFormPage";
import { DealerProfilePage } from "@/features/dealers/DealerProfilePage";
import { ComingSoonPage } from "@/components/ComingSoonPage";
import {
  ProductTypePage,
  MetalStandardsPage,
  PurityPage,
  CategoryPage,
  SubcategoryPage,
  SpecificationsPage,
  SectionPage,
  HsnPage,
} from "@/features/products/MetaDataPages";
import {
  SubcategoryFormPage,
  SpecificationFormPage,
} from "@/features/products/MetaFormPages";
import { InventoryListPage } from "@/features/inventory/InventoryListPage";
import { InventoryEditRoute, InventoryFormPage } from "@/features/inventory/InventoryFormPage";
import { ReceiptTaggingPage } from "@/features/inventory/ReceiptTaggingPage";
import { AssetDetailPage } from "@/features/inventory/AssetDetailPage";
import { FindAssetPage } from "@/features/inventory/FindAssetPage";
import { PurchaseListPage } from "@/features/purchases/PurchaseListPage";
import { PurchaseFormPage } from "@/features/purchases/PurchaseFormPage";
import { DealerTransactionListPage } from "@/features/dealerTransactions/DealerTransactionListPage";
import { DealerTransactionFormPage } from "@/features/dealerTransactions/DealerTransactionFormPage";
import { SalesListPage } from "@/features/sales/SalesListPage";
import { AddSalePage } from "@/features/sales/AddSalePage";
import { SaleViewPage } from "@/features/sales/SaleViewPage";
import { SoldItemsPage } from "@/features/sales/SoldItemsPage";
import { PendingPaymentsPage } from "@/features/sales/PendingPaymentsPage";
import { SalePrintPage } from "@/features/sales/SalePrintPage";
import { BillPrintSettingsPage } from "@/features/sales/BillPrintSettingsPage";

export default function App() {
  return (
    <Routes>
      <Route path="/login" element={<LoginPage />} />
      <Route element={<ProtectedRoute />}>
        {/* The printable invoice: no menu, sized for A4 / A5. */}
        <Route path="/sales/:id/print" element={<SalePrintPage />} />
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

          {/* Sales (Stages 3 and 4) */}
          <Route path="/sales" element={<SalesListPage />} />
          <Route path="/sales/add" element={<AddSalePage />} />
          <Route path="/sales/sold-items" element={<SoldItemsPage />} />
          <Route path="/sales/pending-payments" element={<PendingPaymentsPage />} />
          <Route path="/sales/old-silver-process" element={<ComingSoonPage title="Old Silver Process" />} />
          <Route path="/sales/:id" element={<SaleViewPage />} />
          <Route path="/settings/bill-print" element={<BillPrintSettingsPage />} />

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
          <Route path="/products/orders" element={<ComingSoonPage title="Product Orders" />} />
          <Route path="/products/repair" element={<ComingSoonPage title="Repair Details" />} />
          <Route path="/products/section-transfer" element={<ComingSoonPage title="Section Transfer" />} />
          <Route path="/products/non-sale-section-transfer" element={<ComingSoonPage title="Non Sale Section Transfer" />} />
        </Route>
      </Route>
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  );
}

"""Central catalog of permission codes.

Each module contributes its ``resource:action`` codes here. The seed routine
upserts this catalog so new permissions appear automatically on deploy, and the
Admin UI can list them to grant to employee-users.
"""

# (code, module, description)
PERMISSION_CATALOG: list[tuple[str, str, str]] = [
    # Metal rates
    ("metal_rate:read", "metal_rates", "View silver rates"),
    ("metal_rate:manage", "metal_rates", "Set / edit daily silver rates"),
    # Branches
    ("branch:read", "branches", "View branches"),
    # Employees / HR
    ("employee:read", "employees", "View employees"),
    ("employee:create", "employees", "Add employees"),
    ("employee:update", "employees", "Edit employees"),
    ("employee:delete", "employees", "Delete employees"),
    ("employee.salary:read", "employees", "View employee salary (sensitive)"),
    ("employee.bank:read", "employees", "View employee bank details (sensitive)"),
    # Customers
    ("customer:read", "customers", "View customers"),
    ("customer:create", "customers", "Add customers"),
    ("customer:update", "customers", "Edit customers"),
    ("customer:delete", "customers", "Delete customers"),
    # Dealers
    ("dealer:read", "dealers", "View dealers"),
    ("dealer:create", "dealers", "Add dealers"),
    ("dealer:update", "dealers", "Edit dealers"),
    ("dealer:delete", "dealers", "Delete dealers"),
    # Products — meta data
    ("product_meta:read", "products", "View product meta-data (types, categories, etc.)"),
    ("product_meta:manage", "products", "Add / edit product meta-data"),
    # Products — inventory
    ("inventory:read", "products", "View inventory / products"),
    ("inventory:create", "products", "Add inventory / products"),
    ("inventory:update", "products", "Edit inventory / products"),
    ("inventory:delete", "products", "Delete inventory / products"),
    # Dealer — purchases
    ("purchase:read", "dealers", "View dealer purchases"),
    ("purchase:create", "dealers", "Add dealer purchases (as draft)"),
    ("purchase:update", "dealers", "Edit draft dealer purchases"),
    ("purchase:delete", "dealers", "Delete draft dealer purchases (posted ones are cancelled)"),
    ("purchase:post", "dealers", "Post a draft purchase (generates the Purchase ID and locks it)"),
    ("purchase:amend", "dealers", "Amend a posted (locked) purchase — controlled & audited"),
    ("purchase:cancel", "dealers", "Cancel a posted purchase (reverses its tagged inventory)"),
    # Dealer — transactions (settlements, ERP-DEV-034)
    ("dealer_transaction:read", "dealers", "View dealer transactions (settlements)"),
    ("dealer_transaction:create", "dealers", "Add dealer transactions (settle balances)"),
    ("dealer_transaction:update", "dealers", "Edit dealer transactions (reason required)"),
    ("dealer_transaction:cancel", "dealers", "Cancel dealer transactions (reason required)"),
    # Dealer — Purchase Return (owner 2026-12-16; its users see the returned goods' cost)
    ("purchase_return:read", "dealers", "View and print Purchase Return Notes"),
    ("purchase_return:create", "dealers", "Return goods to dealers (Purchase Return)"),
    ("purchase_return:update", "dealers", "Edit Purchase Returns (reason required)"),
    ("purchase_return:cancel", "dealers", "Cancel Purchase Returns (reason required)"),
    # Old Silver Process and Shop Metal Stock (ERP-DEV-087, owner 2026-12-17; Admin only by default)
    ("old_silver:read", "sales", "View exchange old silver, Melting entries and Old Silver Receipts"),
    ("old_silver:process", "sales", "Melt or retag exchange old silver (Old Silver Process)"),
    ("shop_metal:read", "sales", "View the Shop Metal Stock and its movements"),
    ("shop_metal:adjust", "sales", "Set the opening Shop Metal Stock and record adjustments (reason required)"),
    # Sales (owner 2026-12-11): internal cost information (Purchase Value, later Markup)
    ("sale:view_cost", "sales", "View purchase cost (Purchase Value) and markup"),
    # Sales Stage 3 (owner 2026-12-11)
    ("sale:read", "sales", "View sales bills and print them"),
    ("sale:create", "sales", "Create sales bills"),
    ("sale:collect", "sales", "Collect payments and mark sold items delivered"),
    ("sale:cancel", "sales", "Cancel sales bills (reason required; also after delivery)"),
    # Owner 2026-12-12: remove items, re-set the discount, Due Date and Remark of a saved bill
    ("sale:edit", "sales", "Edit sales bills: remove items, discount, due date, remark (reason required)"),
    # Product Orders (owner 2026-12-21; Admin only by default). Tagging an order also needs
    # inventory:create, delivering it sale:create.
    ("order:read", "orders", "View product orders and print their receipts"),
    ("order:create", "orders", "Add product orders (with their advance)"),
    ("order:update", "orders", "Work on product orders: progress, advances, tagging, reservations, edits"),
    ("order:cancel", "orders", "Cancel product orders (reason required; the advance is refunded or kept as credit)"),
    ("print_settings:manage", "sales", "Change the Bill Print Configuration"),
    # Expenses and Reports (owner 2026-12-18; Admin only by default)
    ("expense:read", "reports", "View expenses and the Expense report"),
    ("expense:create", "reports", "Add expenses (fully paid; receipt attachment)"),
    ("expense:edit", "reports", "Edit expenses (reason required; audited)"),
    ("expense:cancel", "reports", "Cancel expenses (reason required; audited)"),
    ("expense_meta:manage", "reports", "Add / edit expense categories and subcategories"),
    ("report:profit_loss", "reports", "View the Profit & Loss report (includes purchase cost)"),
    # Tag Printing P3 (Design v5): independent of the Bill Print Configuration
    ("tag_print_settings:manage", "tag_printing", "Change the Tag Print Configuration"),
    # Tag Printing P4 (Design v5 section 5.4): print requests and their history
    ("tag_print:print", "tag_printing", "Request the first print of an item's tag, and test labels"),
    ("tag_print:reprint", "tag_printing", "Request a reprint of an item's tag"),
    ("tag_print_log:read", "tag_printing", "View the tag print and reprint history"),
    # Tag Printing P5 (P0 V2 design D5): physical readiness. Exactly two codes; no third (F-8).
    ("tag_print_physical:confirm", "tag_printing",
     "Confirm the measured physical tag layout (P0) and revoke that confirmation"),
    ("tag_print_physical:accept", "tag_printing",
     "Record P6 test runs, record or revoke the physical printing acceptance (P6) that enables real tag printing"),
    # Coupon Code (ERP-DEV-094, owner 2026-12-21; Admin only by default).
    ("coupon:read", "coupons", "View coupon lots and coupons (codes partly hidden)"),
    ("coupon:generate", "coupons", "Generate coupon lots"),
    ("coupon:print", "coupons", "Print and reprint coupons and confirm what came out (shows full codes)"),
    ("coupon:edit", "coupons", "Change the terms of unprinted coupons and the office note (audited)"),
    ("coupon:cancel", "coupons", "Cancel the remaining unprinted coupons of a lot (reason required)"),
    ("coupon:cancel_printed", "coupons", "Cancel a printed coupon (reason required)"),
    ("coupon:redeem", "coupons", "Use a coupon on a new sales bill (also needs sale:create)"),
    ("coupon_history:read", "coupons", "View the history of a coupon: its bills, customers and refused attempts"),
    ("coupon_settings:manage", "coupons", "Change the coupon code format"),
    # WhatsApp invoice sending (owner decision D10, 2026-12-22): Admin only by default, granted per user
    ("whatsapp:send", "whatsapp", "Send a saved customer bill's invoice on WhatsApp and retry a failed or "
                                  "not-confirmed attempt (also needs sale:read)"),
    ("whatsapp:resend", "whatsapp", "Send a bill's invoice on WhatsApp again after WhatsApp accepted it"),
    ("whatsapp_history:read", "whatsapp", "View WhatsApp History and the invoice PDFs that were sent"),
    ("whatsapp_settings:manage", "whatsapp", "Change Settings → WhatsApp Integration and test the connection"),
    # Master data
    ("lookup:manage", "masterdata", "Add / edit dropdown master data"),
    # User & access management
    ("user:manage", "access", "Create and manage user logins & permissions"),
]

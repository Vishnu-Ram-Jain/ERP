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
    ("branch:manage", "branches", "Add, edit, pause and close branches, and assign employees to them"),
    ("branch:all", "branches", "Work and see in every branch"),
    ("report:all_branches", "branches", "See all branches together in the dashboard and reports"),
    ("stock:other_branches", "branches", "Search the stock of other branches (without cost)"),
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
    ("stock:other_branches", "products", "Look up what other branches have in stock (without cost)"),
    # Stock Transfer between branches
    ("stock_transfer:read", "stock_transfers", "View stock transfers and print their challans"),
    ("stock_transfer:request", "stock_transfers", "Ask another branch for goods"),
    ("stock_transfer:dispatch", "stock_transfers", "Prepare and send goods to another branch"),
    ("stock_transfer:receive", "stock_transfers", "Receive goods from another branch"),
    ("stock_transfer:call_back", "stock_transfers", "Call sent goods back and confirm their return"),
    ("stock_transfer:settle", "stock_transfers", "Settle differences: accept, write off as lost, take back, settle a customer's item"),
    # Cash Book of a branch, and cash between branches
    ("cash_book:read", "cash_book", "View the Cash Book"),
    ("cash_book:count", "cash_book", "Count the drawer; enter bank deposits, withdrawals and the owner's money"),
    ("cash_book:settle", "cash_book", "Enter or correct the opening cash and accept a counted difference"),
    ("cash_transfer:read", "cash_transfers", "View money sent between branches"),
    ("cash_transfer:send", "cash_transfers", "Send money to another branch"),
    ("cash_transfer:receive", "cash_transfers", "Confirm money received from another branch"),
    ("cash_transfer:call_back", "cash_transfers", "Call sent money back and confirm its return"),
    ("cash_transfer:settle", "cash_transfers", "Close money that was never found, or take that back"),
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
    # GST Phase 1A (owner 2026-12-25): Admin only by default
    ("gst:read", "gst", "View Settings → GST and the lists of missing GST details"),
    ("gst:correct", "gst", "Correct the tax type, buyer GSTIN or code of an issued invoice"),
    ("gst:export", "gst", "Download the GST registers, returns and the Accountant pack"),
    ("gst:close", "gst", "Review a GST month, record filed returns, note open points and enter a missed sale"),
    ("gst:settings", "gst", "Change the GST registration, GST codes and rates, tax rows, HSN codes and import status"),
    # GST Phase 2 (owner 2026-12-26): Admin; the Accountant role gets only the upload
    ("gst:itc", "gst", "Decide on input credit: match with GSTR-2B, confirm, block, reverse and claim again"),
    ("gst:import_2b", "gst", "Upload the GSTR-2B file of a month"),
    # WhatsApp invoice sending (owner decision D10, 2026-12-22): Admin only by default, granted per user
    ("whatsapp:send", "whatsapp", "Send a saved customer bill's invoice on WhatsApp and retry a failed or "
                                  "not-confirmed attempt (also needs sale:read)"),
    ("whatsapp:resend", "whatsapp", "Send a bill's invoice on WhatsApp again after WhatsApp accepted it"),
    ("whatsapp_history:read", "whatsapp", "View WhatsApp History and the invoice PDFs that were sent"),
    ("whatsapp_settings:manage", "whatsapp", "Change Settings → WhatsApp Integration and test the connection"),
    # Savings Scheme (owner 2026-12-23). None is given to the Employee role automatically.
    ("scheme:read", "schemes", "View scheme types, chits, payments, receipts and passbooks"),
    ("scheme_type:manage", "schemes", "Create and change scheme types (terms lock once a chit exists)"),
    ("scheme:enrol", "schemes", "Enrol customers in a savings scheme"),
    ("scheme:update", "schemes", "Edit a chit's details (employee, collection type, remarks) and credibility"),
    ("scheme:due_update", "schemes", "Update Due No: dues an existing chit settled before its records here (reason)"),
    ("scheme:cancel", "schemes", "Cancel an enrolment made by mistake (no payments; reason)"),
    ("scheme:collect", "schemes", "Take scheme payments and print receipts"),
    ("scheme:backdate", "schemes", "Enter a payment received on an earlier date (late entry)"),
    ("scheme:import", "schemes", "Enter chits and payment history from the old system (earlier enrolment dates)"),
    ("scheme:rate_override", "schemes", "Use a rate other than the day's 99.9 rate on a Weight payment"),
    ("scheme:payment_edit", "schemes", "Correct a scheme payment (new version; reason)"),
    ("scheme:payment_cancel", "schemes", "Void a scheme payment entered by mistake (reason)"),
    ("scheme_gift:issue", "schemes", "Record gifts given to scheme members"),
    ("scheme_gift:cancel", "schemes", "Cancel a gift issue (reason)"),
    ("scheme:close", "schemes", "Close a chit (maturity or early) and create its disbursement"),
    ("scheme:offer", "schemes", "Add an offer (₹, reason) to a maturity closure"),
    ("scheme:close_cancel", "schemes", "Cancel an unused closure (reason): the chit becomes active again"),
    ("scheme:refund", "schemes", "Refund the unused principal of a disbursement (exception; the scheme must allow it)"),
    ("report:scheme", "schemes", "View the Savings Scheme reports, including the Scheme Liability report"),
    # Master data
    ("lookup:manage", "masterdata", "Add / edit dropdown master data"),
    # User & access management
    ("user:manage", "access", "Create and manage user logins & permissions"),
]

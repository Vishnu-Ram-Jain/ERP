CUSTOMER MODULE — REQUIREMENTS

1. CUSTOMER DETAILS PAGE

The Customer module should contain a "Customer Details" page.

The page should have an "+ Add Customer" button.

The page should display a customer listing/table with the following fields:

1. S.No
   - Serial number of the customer record.

2. Name*
   - Customer name.
   - This must be displayed as a clickable hyperlink.
   - When the user clicks the customer name, the complete detail/profile of that customer should open.
   - All information related to that customer available across the ERP should be populated in the customer detail view.

3. Email
   - Customer email address.

4. Mobile*
   - Customer primary mobile number.

6. No of Sales
   - Number of sales associated with the customer.

7. Sales Value
   - Total sales value associated with the customer.

8. Last Purchase Date
   - Date of the customer's most recent purchase.

9. Last Visit Date
   - Date of the customer's most recent recorded visit.

10. Txn Value
    - Transaction value associated with the customer.

11. Credit Value
    - Credit value associated with the customer.

12. Debit Value
    - Debit value associated with the customer.

13. Address*
    - Customer address.

14. Pincode*
    - Customer postal/pincode.

15. ID Proof
    - Customer identification/proof information.

16. DOB
    - Customer date of birth.

17. Anniversary Date
    - Customer anniversary date.

18. CRM Status
    - Current CRM/customer relationship status.

19. Active Status
    - Whether the customer is active or inactive.

20. Enquiry Source
    - Source through which the customer enquiry/customer relationship originated.

21. Referred By
    - Referral source/person associated with the customer.

22. Referrer Name
    - Name of the person who referred the customer.

23. Referrer Mobile
    - Mobile number of the referrer.

24. Referral Count
    - Number of referrals associated with the customer.

25. Referral Points
    - Referral points associated with the customer.

26. Referral Value
    - Value associated with the customer's referrals.

27. Religion
    - Customer religion.

28. Unique ID
    - Unique identifier of the customer in the ERP.

29. Enroll Date
    - Date on which the customer was enrolled/registered.

30. Created By
    - User who created the customer record.


2. MANDATORY CUSTOMER FIELDS

The following fields are mandatory when adding a customer:

- Name*
- Mobile*
- Address*
- Pincode*

All other customer fields listed above are optional unless specified by another requirement later.


3. CUSTOMER LIST UI FEATURES

The Customer Details listing should provide the following UI functionality:

- Add Customer button
- Search customers
- Individual row selection checkbox
- Select-all checkbox
- Row Action dropdown/menu
- Column filtering
- Filtering on any available customer column
- Multiple column filters
- Display the number of applied column filters
- Ability to remove individual filters
- Ability to clear filters
- Sorting
- Select sorting column
- Ascending sorting
- Descending sorting
- Print
- Download/export
- Export to PDF
- Export to Excel
- Pagination
- Rows-per-page selection
- First page
- Previous page
- Next page
- Last page
- Horizontal scrolling for the table because there are many columns


4. CUSTOMER NAME HYPERLINK

The customer Name must be clickable.

When a customer name is clicked:

- Open the customer's detailed/profile view.
- Populate the selected customer's complete information.
- Display all information related to that customer that exists across the ERP.
- The customer should be treated as the same customer throughout all ERP modules.

The customer detail view should eventually be able to show information related to modules such as:

- Sales
- Estimation
- Exchange
- Advance Payment
- Receipts/Payments
- Refund
- Savings Scheme
- Orders
- Repairs
- Referrals
- Visits
- Enquiries
- KYC
- Other customer-related information available in the ERP

The exact details shown from each module will be defined when those modules are documented.


5. CUSTOMER ROW ACTIONS

Each customer row should have an Action button/dropdown.

The Action menu should contain:

- Edit
- Referral Details
- Delete
- Advance
- Visit Assignment
- Enquiry
- View KYC



6. EDIT

The Edit action should allow the user to modify the customer's information.


7. REFERRAL DETAILS

The Referral Details action should open the customer's referral-related information, including the referral information represented by:

- Referred By
- Referrer Name
- Referrer Mobile
- Referral Count
- Referral Points
- Referral Value


9. DELETE

The Delete action should be available from the customer row Action menu.

The exact deletion behaviour will be defined by the overall ERP design.


10. ADVANCE

The Advance action should open the customer's advance-payment-related information.


11. USER ACCOUNT

The User Account action should open the customer's user-account/login-related information.


12. VISIT ASSIGNMENT

The Visit Assignment action should open the customer's visit/assignment-related information.


13. ENQUIRY

The Enquiry action should open the customer's enquiry-related information.


14. VIEW KYC

The View KYC action should open the customer's KYC/identification-related information.


15. CUSTOMER SEARCH

The customer list should support search functionality.

Search should be available for relevant customer information, including:

- Name
- Mobile
- Email
- Unique ID

The implementation may also support searching other customer fields where appropriate.


16. CUSTOMER COLUMN FILTER

The customer table should allow filtering by any available column.

Users should be able to:

- Select a column
- Enter/select filter criteria
- Apply the filter
- Apply filters on multiple columns
- See the number of active filters
- Remove individual filters
- Clear all filters


17. CUSTOMER SORTING

The customer table should support sorting.

The UI should provide:

- Sorting field/column selection
- Ascending
- Descending

The reference UI includes Enrollment Date as a sorting option.


18. CUSTOMER EXPORT

The customer table should support:

- Print
- Download
- PDF export
- Excel export

Exports should reflect the applicable customer dataset and filters.


19. CUSTOMER PAGINATION

The customer table should support pagination.

The UI should display:

- Rows per page
- Current page/range
- Total customer count
- First page
- Previous page
- Next page
- Last page

Example reference:

Rows per page: 20
1–20 of 617


20. CUSTOMER TABLE UI

The table should support horizontal scrolling because all customer fields may not fit within the screen at the same time.

All specified fields should remain available to the user.


21. ADD CUSTOMER FORM

The "+ Add Customer" button should open a customer creation form.

The form should contain all customer fields listed in this Customer Module requirement.

Mandatory fields:

- Name
- Mobile
- Address
- Pincode

Optional fields:

- Email
- ID Proof
- DOB
- Anniversary Date
- CRM Status
- Active Status
- Enquiry Source
- Referred By
- Referrer Name
- Referrer Mobile
- Referral Count
- Referral Points
- Referral Value
- Religion
- Unique ID
- Enroll Date
- Created By

Fields such as No of Sales, Sales Value, Last Purchase Date, Last Visit Date, Txn Value, Credit Value and Debit Value are displayed in the customer listing but are customer-related information rather than manually entered customer information.


22. CUSTOMER MODULE NAVIGATION

Customer module:

Customer
|
|-- Customer Details
|    |
|    |-- Add Customer
|    |-- Customer List
|    |-- Customer Detail/Profile
|    |-- Search
|    |-- Column Filter
|    |-- Sorting
|    |-- Print
|    |-- Download
|    |-- PDF Export
|    |-- Excel Export
|    |-- Pagination
|    |
|    |-- Row Actions
|         |-- Edit
|         |-- Referral Details
|         |-- Delete
|         |-- Advance
|         |-- User Account
|         |-- Visit Assignment
|         |-- Enquiry
|         |-- View KYC
|
|-- Refund List




23. IMPORTANT

This document describes the required Customer module UI, visible fields, field meanings, and visible functionality.

Do not assume any database schema, API design, backend architecture, table relationships, field data types, or implementation approach from this document.

Those design decisions should be determined separately based on these requirements.
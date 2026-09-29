DEALER MODULE — REQUIREMENTS

1. DEALER DETAILS PAGE

The Dealer module should contain a "Dealer Details" page.

The page should display a "View Dealer Details" section/tab and a "View Dealer" listing area.

There should be an "+ Add Dealer" button at the top-right.

The page should contain a search/filter section above the dealer listing.


2. DEALER FIELDS / COLUMNS

The Dealer Details listing should contain the following fields/columns:

1. S.No
   - Serial number of the dealer record.

2. Unique ID
   - Unique identifier assigned to the dealer by the system.

3. Dealer Name*
   - Name of the dealer.
   - This must be displayed as a clickable hyperlink.
   - Clicking the Dealer Name should open the complete details/profile of that dealer and populate all information related to that dealer.

4. Short Code*
   - Short code used to identify the dealer.

5. Type*
   - Type/category of dealer.
   - Example visible in the UI includes values such as Dealer and Smith.

6. Metal/Product Type*
   - Indicates the type of metal/product handled by the dealer.

7. Contact Number*
   - Dealer's primary contact/mobile number.

8. Enrolement Date*
   - Date on which the dealer was enrolled/registered in the system.

9. Address
   - Dealer's address.

10. ID Proof
    - Dealer identification/proof information.

11. Credit Value
    - Credit value associated with the dealer.

12. Debit Value
    - Debit value associated with the dealer.

13. Max Credit Value
    - Maximum permitted/defined credit value for the dealer.

14. Min Credit Value
    - Minimum permitted/defined credit value for the dealer.

15. Max Debit Value
    - Maximum permitted/defined debit value for the dealer.

16. Min Debit Value
    - Minimum permitted/defined debit value for the dealer.

17. Landline No
    - Dealer's landline telephone number.

18. Credit Metal
    - Metal-related credit value/amount associated with the dealer.

19. Debit Metal
    - Metal-related debit value/amount associated with the dealer.

20. State Name
    - Dealer's state.

21. District Name
    - Dealer's district.

22. Taluk Name
    - Dealer's taluk.

23. Dealer Tax
    - Tax applicable to dealer transactions.

24. Smith Tax
    - Tax applicable to transactions involving a Smith-type dealer.

25. Bill Adjustment Type
    - Type of adjustment applied while preparing/processing the dealer bill.


3. MANDATORY DEALER FIELDS

The following fields are mandatory when adding a dealer:

- Dealer Name*
- Short Code*
- Type*
- Metal/Product Type*
- Contact Number*
- Enrolement Date*

All other listed dealer fields are optional unless specified by another requirement later.


4. DEALER NAME HYPERLINK

The Dealer Name must be displayed as a clickable hyperlink.

When the user clicks the dealer name:

- Open the selected dealer's detailed/profile view.
- Populate the dealer's complete information.
- Display all information related to that dealer available in the ERP.

The dealer detail view should eventually be able to show information related to other dealer-related modules such as:

- Purchase Invoice
- Lot Details
- Dealer Approved List
- Dealer Transaction
- Dealer-related accounting/transactions
- Other dealer-related information available in the ERP

The exact additional information will be documented when those modules are provided.


5. DEALER LIST UI

The dealer listing should support:

- Row selection checkbox
- Row Action button/dropdown
- S.No
- All dealer fields listed above
- Horizontal scrolling for the wide table
- Expand/arrow control visible at the beginning of each row where applicable


6. DEALER ROW ACTION

Each dealer row should contain an Action button/dropdown similar to the previously documented Customer module.

The same general UI/action pattern should be maintained.

The action options specific to Dealer should be documented when their exact action menu is provided.


7. DEALER SEARCH / FILTER SECTION

The Dealer Details page should have a filter/search section above the table.

The visible UI contains the following search/filter fields:

### Dealer Name
- Text field for filtering by dealer name.

### Contact Number
- Text field for filtering by dealer mobile/contact number.

### Type
- Dropdown for selecting dealer type.

### Metal Type
- Dropdown for selecting metal/product type.

### Enrollment Date From
- Date field.
- Used as the starting date when filtering dealers by enrollment date.

### Enrollment Date To
- Date field.
- Used as the ending date when filtering dealers by enrollment date.

### Short Code
- Text field for filtering by dealer short code.

### Address
- Text field for filtering by dealer address.

### State
- Dropdown for filtering by state.

### District
- Dropdown for filtering by district.

### Taluk
- Dropdown for filtering by taluk.


8. SEARCH BUTTON

The filter section should provide a Search button.

Clicking Search should apply the entered/selected filter criteria to the dealer listing.


9. RESET BUTTON

The filter section should provide a reset/refresh button.

Clicking it should clear/reset the currently applied search/filter values and refresh the dealer listing.


10. COLUMN FILTER

The dealer listing should support column filtering.

Users should be able to:

- Select a column to filter.
- Apply filtering criteria.
- Filter using available dealer columns.
- Apply multiple column filters.
- Remove applied filters.
- Clear filters.


11. SORTING

The dealer table should support sorting of applicable columns.

Sorting should provide:

- Column/field selection where applicable.
- Ascending order.
- Descending order.


12. EXPORT / DOWNLOAD

The dealer page should provide the same export/utility functionality visible in the reference UI and already required for the Customer module.

This includes:

- Print
- Download/export
- Excel/export
- Other visible export options

The export functionality should work with the dealer listing.


13. PAGINATION

The dealer list should support pagination.

The UI should provide:

- Rows per page
- Current page/range
- Total dealer count
- First page
- Previous page
- Next page
- Last page


14. DEALER ADD FORM

The "+ Add Dealer" button should open a dealer creation form.

The form should contain all dealer fields listed in the Dealer Module requirements.

Mandatory fields:

- Dealer Name
- Short Code
- Type
- Metal/Product Type
- Contact Number
- Enrolement Date

Optional fields:

- Unique ID
- Address
- ID Proof
- Credit Value
- Debit Value
- Max Credit Value
- Min Credit Value
- Max Debit Value
- Min Debit Value
- Landline No
- Credit Metal
- Debit Metal
- State Name
- District Name
- Taluk Name
- Dealer Tax
- Smith Tax
- Bill Adjustment Type


15. DEALER TABLE FEATURES

The dealer table should support:

- Individual row selection
- Select-all checkbox where applicable
- Row Action dropdown
- Dealer Name hyperlink
- Column filtering
- Multiple column filtering
- Sorting
- Ascending/descending sorting
- Print
- Download/export
- Excel export
- Pagination
- Horizontal scrolling
- Expandable row indicator/control where applicable


16. DEALER DETAIL VIEW

When the Dealer Name hyperlink is clicked, the system should open the selected dealer's complete detail/profile view.

The dealer detail view should populate:

- Dealer master information
- Contact information
- Address information
- Tax information
- Credit/debit information
- Metal-related information
- Enrollment information
- Identification information
- Other dealer-related information maintained by the ERP

It should also eventually provide access to information coming from other Dealer-related modules.


17. DEALER MODULE NAVIGATION

Dealer
|
|-- Dealer Details
|    |
|    |-- Add Dealer
|    |-- Dealer Search/Filter
|    |-- Dealer List
|    |-- Dealer Detail/Profile
|    |-- Column Filter
|    |-- Sorting
|    |-- Print
|    |-- Download/Export
|    |-- Excel Export
|    |-- Pagination
|    |
|    |-- Row Actions
|
|-- Purchase Invoice
|
|-- Lot Details
|
|-- Dealer Approved List
|
|-- Dealer Transaction


18. IMPORTANT

The above specification describes the Dealer module based on the provided UI and the dealer fields supplied.

It specifies:

- What fields must exist visibly in the UI.
- What each field represents.
- Which fields are mandatory.
- What search/filter controls are visible.
- What table functionality must be available.
- That Dealer Name must be a hyperlink.
- That the dealer detail page should populate information related to the selected dealer.

Do not derive or assume database architecture, backend architecture, API design, relationships, normalization, data types, or implementation details from this document. Those decisions should be made separately based on these requirements.
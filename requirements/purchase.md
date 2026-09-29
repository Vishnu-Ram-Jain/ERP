DEALER MODULE → PURCHASE SUBMODULE → ADD PURCHASE — REQUIREMENTS

1. ADD PURCHASE PAGE

The Dealer → Purchase module should contain an "+ Add Purchase" page/form.

The page header should display:

The Purchase List button should take the user back to the Purchase List page.


2. PURCHASE HEADER / BASIC INFORMATION

The Add Purchase page should contain the following fields:

1. Dealer Short Code*
   - Search/select the dealer using the dealer short code.
   - Mandatory.

2. Dealer Name*
   - Search/select the dealer by dealer name.
   - Mandatory.

3. Product Type*
   - Select the type of product/material being purchased.
   - Mandatory.

4. Received Type*
   - Select how the material/product was received.
   - Mandatory.
   - Available values:
     - Direct Purchase
     - Wornout
     - Approval
     - Job Work

5. Purchase Invoice No*
   - Purchase invoice number/reference.
   - Mandatory.

6. Txn Type
   - Value or Metal
   - Toggle/control for the transaction type.

7. Txn Adjust Type
   - depends on txn type selection
   - Determines how the purchase transaction is adjusted/calculated
   - Available values for Txn type-"Value":
     - Bill Value
     - Bill Value With Tax
     - Direct Receipt In Value

   - Available values for Txn type-"Metal":
     - Pure Wt
     - Pure Wt With Mc(Value)
     - Pure Wt With Mc&Tax
     - Pure Wt With Charges As Wt
     - Pure Wt Mc Add.ch & Tax

8. Business Model*
   - Defines the purchase business/payment model.
   - Mandatory.
   - Available values:
     - Cash and Carry
     - Credit

9. Cr.Days*
   - Credit period in days.
   - Mandatory.
   - The UI displays a numeric field.

10. Credit Date*
    - Credit-related date for the transaction.
    - Mandatory.

11. Transaction Date*
    - Date of the purchase transaction.
    - Mandatory.

12. Create Lot for this Metal Entry
    - Checkbox.
    - Allows the user to indicate whether a lot should be created for the metal entry.


3. RECEIVED METAL DETAILS

The Add Purchase page contains a "Received Metal Details" section.

This is a tabular entry area where one or more purchase line items can be entered.

Each row should contain the following fields:

1. HSN
   - HSN associated with the purchased item/material.
   - Selection field.

2. Category
   - Product category.
   - Selection field.

3. Subcategory
   - Product subcategory.
   - Selection field.

4. Section
   - Section/location associated with the received item.
   - Selection field.

5. Pcs*
   - Number of pieces/items received.
   - Mandatory at line level.

6. Gross Wt*
   - Gross weight of the received item/material.
   - Mandatory at line level.

7. Net Wt
   - Net weight of the received item/material.

8. Purity(%)* 
   - Purity percentage of the received metal/material.
   - Mandatory.

9. Misc Cost
   - Miscellaneous cost associated with the line item.

10. Calc Type
    - Determines how wastage/touch-related calculation is applied.
    - Available values:
      - Wastage
      - Touch in %
      - Both

11. Wastage
    - Wastage value used for the purchase item.
    - Its editability depends on the selected Calc Type.

12. Wst Type
    - Unit/type in which wastage is represented.
    - Available values:
      - /gm
      - flat
      - %
      - /pcs

13. Tot Wst
    - Total wastage calculated/generated for the line item.

14. Touch%
    - Touch/purity-related percentage used in the calculation.
    - Its editability depends on the selected Calc Type.

15. Pure Wt
    - Pure/fine metal weight resulting from the applicable weight/purity calculation.

16. MC Value
    - Making-charge value associated with the line item.

17. MC Units
    - Unit used for making charge.
    - Available values:
      - flat
      - gm

18. MC/Grm
    - Making charge per gram.

19. MC Amt
    - Total making-charge amount.

20. Piece Rate
    - Rate assigned per piece.

21. Piece Rate Units
    - Unit used for the piece rate.
    - The visible UI provides a selection control.

22. Tot Piece Rate
    - Total piece-rate amount.

23. Rate/Grm
    - Rate per gram.

24. Sub Total
    - Subtotal for the purchase line before applicable tax.

25. Tax
    - Tax applicable to the purchase line.
    - Selection/input area.
    	- IGST-3
    	- SGST-1.5
    	- CGST-1.5
26. Tax Val 

27. Total + Tax
    - Tax applicable to the purchase line.
    - Selection/input area.
    	- IGST-3
    	- SGST-1.5
    	- CGST-1.5

26. Actions
    - Row-level controls for managing the purchase line.
    - The UI includes controls for line-item actions, including adding/removing/managing rows.


4. CALC TYPE DEPENDENT BEHAVIOUR

The Calc Type field controls which calculation inputs are editable.

Available Calc Type values:

- Wastage
- Touch in %
- Both

Required UI behaviour:

### When Calc Type = Wastage
The wastage-related fields should be editable.

### When Calc Type = Touch in %
The Touch% field should be editable.

### When Calc Type = Both
Both wastage-related and Touch% fields should be editable.

Fields that are not applicable for the selected Calc Type should be non-editable/disabled in the UI.

The system should update the relevant calculated fields based on the selected Calc Type.


5. WASTAGE TYPE

The Wst Type dropdown contains:

- /gm
- flat
- %
- /pcs

The selected wastage type determines how the entered Wastage value is represented.


6. MC UNITS

The MC Units dropdown contains:

- flat
- gm

This determines how the making charge is represented/calculated.


7. RECEIVED METAL DETAILS — ROW MANAGEMENT

The table should support multiple purchase-item rows.

The UI should provide controls to:

- Add a new row
- Remove a row
- Manage/edit the current row
- Enter/select values independently for each row

The line-item table should support horizontal scrolling because many fields exist in a single row.


8. PURCHASE SUMMARY

Below the Received Metal Details table, the page contains a Summary section.

The summary should display:

1. Pieces
   - Total number of pieces across purchase lines.

2. G.Wt
   - Total gross weight.

3. N.Wt
   - Total net weight.

4. Pure Wt
   - Total pure/fine weight.

5. MC Amt
   - Total making-charge amount.

6. Piece Rate
   - Total piece-rate amount.

7. Stone Cost
   - Total stone-related cost.

8. Misc Cost
   - Total miscellaneous cost.


9. BILL VALUE BY

The page contains a "Bill Value By" selection.

The available options visible are:

- Pure Weight
- Net Weight
- MC & Other Charge
- Net Weight & Value
- Pure Weight & Value
- Cash For Purchase
- NIL

The selected option determines the basis used for bill-value calculation.


10. PURCHASE BILL / CHARGE DETAILS

The page contains the following fields:

1. Hallmark Charge
   - Hallmark-related charge.

2. H/M Tax (%)
   - Tax percentage applied to the hallmark charge.

3. H/M Tax Value
   - Calculated tax value for hallmark.

4. H/M Tax With Charge
   - Hallmark amount including applicable tax/charge.

5. Current Rate
   - Current applicable metal rate.

6. Bill Value
   - Purchase bill value calculated from the transaction.


11. TAX DETAILS

The page contains a "Tax Details" section.

Fields:

1. Tax Details
   - Selection field for applicable tax details/configuration.

2. Tax
   - Tax amount.

3. Total With Tax
   - Total transaction value including tax.

4. Round Off
   - Round-off adjustment applied to the final amount.

5. TCS Collected
   - TCS amount collected for the transaction.


12. PAYMENT / REMARKS / IMAGE

The page contains:

1. Payment Mode
   - Selection field for the payment method.

2. Remark
   - Free-text area for purchase-related remarks/notes.

3. Images
   - Upload Image button.
   - Allows images/documents related to the purchase to be uploaded.


13. TDS DETAILS

The page contains a "TDS Details" section.

Fields:

1. TDS Applicable Amt*
   - Amount on which TDS is applicable.
   - Mandatory.

2. Slab in %
   - TDS slab/percentage selection.

3. TDS Amount
   - Calculated TDS amount.

The section also displays:

- TDS: Rs [amount]
- Pay Amt: Rs [amount]


14. DEALER CR/DR DETAILS

The page contains a "Dealer CR/DR Details" section.

The visible information includes:

1. Credit Value
   - Dealer credit value.

2. Debit Value
   - Dealer debit value.

3. Credit Metal
   - Dealer credit metal balance/value.

4. Debit Metal
   - Dealer debit metal balance/value.

5. Curr. Txn Value
   - Current transaction value.

6. Curr. Txn Metal
   - Current transaction metal value/quantity.

7. Bal Value
   - Dealer balance value after considering the applicable transaction.


15. PAGE ACTIONS

At the bottom of the page, provide:

- Save
- Cancel

The page should allow the user to save the purchase transaction or cancel the entry.


16. PURCHASE LIST NAVIGATION

The Add Purchase page should provide a "Purchase List" button so that the user can navigate back to the Purchase List.


17. FIELD GROUPING

The Add Purchase page should be organized into the following logical UI sections:

Purchase Header
|
|-- Dealer Short Code
|-- Dealer Name
|-- Product Type
|-- Received Type
|-- Purchase Invoice No
|-- Txn Type
|-- Txn Adjust Type
|-- Business Model
|-- Cr.Days
|-- Credit Date
|-- Transaction Date
|-- Create Lot for this Metal Entry

Received Metal Details
|
|-- HSN
|-- Category
|-- Subcategory
|-- Section
|-- Pcs
|-- Gross Wt
|-- Net Wt
|-- Purity
|-- Misc Cost
|-- Calc Type
|-- Wastage
|-- Wst Type
|-- Tot Wst
|-- Touch%
|-- Pure Wt
|-- MC Value
|-- MC Units
|-- MC/Grm
|-- MC Amt
|-- Piece Rate
|-- Piece Rate Units
|-- Tot Piece Rate
|-- Rate/Grm
|-- Sub Total
|-- Tax
|-- Tax Value
|-- Total + Tax
|-- Remarks
|-- Actions

Summary
|
|-- Pieces
|-- G.Wt
|-- N.Wt
|-- Pure Wt
|-- MC Amt
|-- Piece Rate
|-- Stone Cost
|-- Misc Cost

Bill Value / Charges
|
|-- Bill Value By
|-- Hallmark Charge
|-- H/M Tax (%)
|-- H/M Tax Value
|-- H/M Tax With Charge
|-- Current Rate
|-- Bill Value

Tax / Payment
|
|-- Tax Details
|-- Tax
|-- Total With Tax
|-- Round Off
|-- TCS Collected
|-- Payment Mode
|-- Remark
|-- Images

TDS Details
|
|-- TDS Applicable Amt
|-- Slab in %
|-- TDS Amount
|-- TDS
|-- Pay Amt

Dealer CR/DR Details
|
|-- Credit Value
|-- Debit Value
|-- Credit Metal
|-- Debit Metal
|-- Curr. Txn Value
|-- Curr. Txn Metal
|-- Bal Value


18. MANDATORY FIELDS

Based on the provided UI and the mandatory indicators shown:

Purchase Header mandatory fields:

- Dealer Short Code*
- Dealer Name*
- Product Type*
- Received Type*
- Purchase Invoice No*
- Business Model*
- Cr.Days*
- Credit Date*
- Transaction Date*

Received Metal Details mandatory fields:

- Pcs*
- Gross Wt*
- Purity(%)*

TDS Details:

- TDS Applicable Amt*

The remaining fields shown in the screenshots are not marked mandatory.


19. IMPORTANT

This specification is based only on the provided Add Purchase UI screenshots and the dropdown values explicitly provided.

It documents:

- Fields visible on the page
- Meaning/purpose of each field based on its UI label/context
- Dropdown values explicitly provided or visible
- Calc Type-dependent UI behaviour
- Summary information
- Visible sections
- Page actions

Database architecture, table structure, relationships, API design, business logic implementation, calculations, validation implementation, and backend architecture are not prescribed here.
EMPLOYEE / HR MODULE — REQUIREMENTS

1. EMPLOYEE DETAILS PAGE

The HR module should contain an "Employee Details" page.

The page should display an "Active Employee Details" section with a list of employees.

There should be an "+ Add Employee Details" button at the top-right.

The Employee Details listing should display employee records in a table.


2. EMPLOYEE LIST FIELDS / COLUMNS

The employee listing should contain the following visible columns:

1. S.No
   - Serial number of the employee record.

2. Action
   - Action button/dropdown for the selected employee.

3. Name
   - Employee's name.
   - This must be displayed as a clickable hyperlink.
   - When clicked, it should open the individual Employee Profile Details page and populate the selected employee's personal/individual information.

4. Mobile
   - Employee's primary mobile/contact number.

5. Employee Code
   - Employee's unique code/identifier used within the organization.

6. Branch
   - Branch to which the employee belongs.
   - The current branch shown in the UI is Manikonda.

7. Address
   - Employee's address.

8. Designation
   - Employee's job designation/position.

9. DOJ
   - Date of joining of the employee.


3. EMPLOYEE LIST UI FEATURES

The Employee Details listing should provide:

- Add Employee Details button
- Row selection/action functionality
- Column Filter
- Print
- Download/export
- Export functionality
- Active Employees ON/OFF toggle
- Pagination
- Rows per page
- Total employee count
- Sorting
- Horizontal/vertical scrolling where required


4. ACTIVE EMPLOYEES TOGGLE

The page contains an "Active Employees" toggle.

This allows the user to switch the employee listing between the active-employee view and the corresponding inactive/non-active employee view.


5. COLUMN FILTER

The Employee Details table should provide a Column Filter feature.

The user should be able to filter the employee list using available employee columns.


6. EMPLOYEE NAME HYPERLINK

The employee Name must be a clickable hyperlink.

When the user clicks an employee name:

- Open the individual Employee Profile Details page.
- Populate the selected employee's complete available information.
- Show the employee's personal information.
- Show the employee's residential information.
- Show salary-related information.
- Show document-related information.
- Show other employee-related information available in the ERP.


7. EMPLOYEE PROFILE DETAILS PAGE

Clicking an employee name should open a page titled "View Employee Profile Details".

The page should contain:

- Back button
- Employee profile image
- Employee name
- Employee code
- Employee active status
- Designation
- Date of joining
- Reports To information

The profile page should contain the following tabs:

- Personal Information
- Residential Information
- Salary Details
- Document Details

There should also be an "Edit Employee" button.


8. EMPLOYEE PROFILE HEADER

The employee profile header should visibly display:

- Employee profile/photo
- Employee name
- Employee code
- Active/Inactive status
- Designation
- Date of joining

The profile image area should also provide an option to change/upload the employee image.


9. REPORTS TO

The Employee Profile page contains a "Reports To" section.

It should display the employee's reporting person/supervisor information.

The UI can show the count of reporting relationships and the corresponding reporting employee information.


10. ADD EMPLOYEE DETAILS

The "+ Add Employee Details" button should open the employee creation form.

The Add Employee page contains expandable sections:

- Personal Details
- Image Uploader
- Bank Details
- Employee Salary Details
- Support Documents Details


11. PERSONAL DETAILS SECTION

The Personal Details section contains:

### Personal Information

1. Name*
   - Employee's full name.
   - Mandatory.

2. Employee Code
   - Employee code/identifier.

3. Father/Husband Name
   - Father or husband name of the employee.

4. Gender
   - Employee gender.
   - Displayed as a selection/dropdown field.

5. Date Of Birth*
   - Employee date of birth.
   - Mandatory.

6. Contact Number*
   - Primary contact/mobile number.
   - Mandatory.
   - Country code is displayed separately in the UI.

7. Alter Mobile Number
   - Alternate mobile number.

8. Email Id
   - Primary email address.

9. Secondary Email Id
   - Secondary/alternate email address.

10. Blood Group
    - Employee blood group.
    - Displayed as a selection/dropdown.
    - The UI also provides a plus button to add/configure blood-group information.

11. Emergency Contact Number
    - Emergency contact number for the employee.
    - Country code is displayed separately.

12. Is Department Head
    - Checkbox.
    - Indicates whether the employee is a department head.


12. COMPANY INFORMATION

The Add Employee page contains a "Company Information" section.

The following fields are visible:

1. Reports To*
   - Employee's reporting manager/supervisor.
   - Mandatory.
   - Displayed as a selection/dropdown.

2. Branch*
   - Branch to which the employee belongs.
   - Mandatory.
   - Displayed as a selection/dropdown.

3. Default Branch*
   - Employee's default branch.
   - Mandatory.
   - Displayed as a selection/dropdown.

4. Department*
   - Employee's department.
   - Mandatory.
   - Displayed as a selection/dropdown.
   - The UI provides a plus button next to the field.

5. Designation*
   - Employee's designation/job position.
   - Mandatory.
   - Displayed as a selection/dropdown.
   - The UI provides a plus button next to the field.

6. Work Shift*
   - Employee's assigned work shift.
   - Mandatory.
   - Displayed as a selection/dropdown.
   - The UI provides a plus button next to the field.

7. PF UAN No
   - Employee's PF Universal Account Number.

8. ESI Ref No
   - Employee's ESI reference number.

9. Date of Joining*
   - Employee's joining date.
   - Mandatory.
   - Displayed as a date field.


13. RESIDENTIAL INFORMATION

The Add Employee page contains a "Residential Address" section.

The following fields are visible:

1. Address 1*
   - Primary residential address.
   - Mandatory.

2. Address 2
   - Additional/secondary address information.

3. Pincode*
   - Employee residential pincode.
   - Mandatory.
   - The UI provides a "Search Pincode" field/control.

4. Country*
   - Employee's residential country.
   - Mandatory.
   - Displayed as a selection/dropdown.

5. State*
   - Employee's residential state.
   - Mandatory.
   - Displayed as a selection/dropdown.

6. District*
   - Employee's residential district.
   - Mandatory.
   - Displayed as a selection/dropdown.

8. Latitude
   - Residential location latitude.

9. Longitude
   - Residential location longitude.

10. Digipin
    - Digital PIN/location identifier shown in the employee residential information.

11. Is Travel Trackable
    - Toggle switch.
    - Used to indicate whether travel/location tracking is enabled for the employee.
    - The screenshot shows the toggle in OFF state.


14. EMPLOYEE FORM ACTION BUTTONS

The Add/Edit Employee page contains:

- Save
- Cancel
- View Employee Details


15. IMAGE UPLOADER

The Add Employee page contains an expandable "Image Uploader" section.

This section is used for uploading/managing the employee's profile image/photo.

The employee profile page should display the uploaded employee image.


16. BANK DETAILS

The Add Employee page contains an expandable "Bank Details" section.

The section should be available for entering/viewing employee bank-related information.

The exact individual bank fields are not visible in the provided screenshots and therefore are not specified here.


17. EMPLOYEE SALARY DETAILS

The Add Employee page contains an expandable "Employee Salary Details" section.

This section should be available for entering/viewing employee salary-related information.

The exact individual salary fields are not visible in the provided screenshots and therefore are not specified here.


18. SUPPORT DOCUMENTS DETAILS

The Add Employee page contains an expandable "Support Documents Details" section.

The UI currently displays:

"Support Documents Details (0)"

This section should be available for employee supporting/document uploads.

The exact individual document fields are not visible in the provided screenshots and therefore are not specified here.


19. EMPLOYEE PROFILE TABS

The employee profile page visibly contains:

- Personal Information
- Residential Information
- Salary Details
- Document Details

Each tab should display the corresponding information for the selected employee.


20. MANDATORY EMPLOYEE FIELDS

Based on the `*` indicators visible on the Add Employee screen, the following fields are mandatory:

- Name*
- Date of Birth*
- Contact Number*
- Reports To*
- Branch*
- Default Branch*
- Department*
- Designation*
- Work Shift*
- Date of Joining*
- Address 1*
- Pincode*
- Country*
- State*
- District*

All other fields visible in the provided screenshots are not marked mandatory.


21. EMPLOYEE MODULE NAVIGATION

HR
|
|-- HR
|
|-- Employee Details
|    |
|    |-- Active Employee Details
|    |-- Add Employee Details
|    |-- Employee List
|    |-- Employee Profile Details
|    |-- Personal Information
|    |-- Residential Information
|    |-- Salary Details
|    |-- Document Details
|    |-- Image Uploader
|    |-- Bank Details
|    |-- Employee Salary Details
|    |-- Support Documents Details
|    |-- Column Filter
|    |-- Print
|    |-- Download/Export
|    |-- Active Employees Toggle
|    |-- Pagination
|    |
|    |-- Employee Actions
|
|-- Work Shift


22. EMPLOYEE LIST ACTIONS / UI PATTERN

The Employee Details list contains an Action button for each employee row.

The same general action/dropdown style used elsewhere in the ERP should be maintained.

The exact options available inside the Employee Action dropdown are not visible in the provided screenshots, so no additional actions should be assumed here.


23. IMPORTANT

This specification describes only the employee information, fields, screens, controls, and UI behaviour visible in the provided screenshots.

It does not define:

- Database architecture
- Database tables
- API architecture
- Backend implementation
- Relationships
- Data types
- Business logic

Those design decisions should be made separately.

Fields that are not visible in the provided screenshots have intentionally not been invented or added.
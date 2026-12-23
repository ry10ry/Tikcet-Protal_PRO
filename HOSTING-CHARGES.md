# MOMCC GCC hosting charges in PROD

## Deploy

Use the existing PROD Compose directory, project name, volumes and environment file.
Back up the database first. Update the checkout and run
`docker compose -f compose.yaml -f compose.override.yaml -f compose.ssl.yaml up -d --build --no-deps web` with the existing database running.
The web service creates hosting tables (including hosting_delete_grants and hosting_billing_actions) at startup through SQLAlchemy.
No seed bills or access grants are installed. Include these tables in database backups.
Older images ignore deletion markers and may display deleted bills. Avoid a downgrade after using Delete.

## Grant access

Open **Admin → Hosting Service Charges Permissions**. Search by email or name,
check the required boxes and save each row. Refresh the user's portal menu after
a change. API permissions are checked on every request, including for admins.

- **View charges** opens the dashboard for all six environments and allows adding
  remarks attributed to the logged-in user.
- **Upload CSV** allows previewing and confirming uploads, including replacements.
  On its own it grants no dashboard, stored amount or remark access.

- **Delete / Restore** requires View and defaults to off, even for admins.
  Upload is optional. Only these users can open the billing audit log.

In **Monthly Upload Status**, choose Delete for one environment and month.
Verify the total and enter a reason before confirming. The dashboard excludes the
bill and its remarks. Cumulative uploads skip deleted months, even when changed.
Use **Deleted bills** to restore the original values and remarks before uploading
corrections. This panel remains available when no active months remain.
Each action adds an immutable revision and an audit entry in the same transaction.
Source CSVs remain intact. Billing audit times appear in Singapore time.

There is no user count limit. Clear all boxes to revoke access. Delete grants
are stored in `hosting_delete_grants`. View and Upload changes are
logged in `hosting_access_events`. Revocation cannot erase already displayed data.

## Import

Under **MOMCC GCC Hosting → Upload Charges**, select one to six UTF-8 CSVs
(up to 1 MB each). Use `costs_<environment>.csv` for PRD_EZ, PRD_IZ, UAT_EZ,
UAT_IZ, SIT_EZ and SIT_IZ. The filename determines the environment. Verify it
before confirming. Excel workbooks must first be exported to CSV.

The first two columns are Service and Service total. Following columns use the
first day of each month in D/M/YYYY format, May 2026 through December 2035.
The last row is Total costs($). Transposed CSVs with months in the first column
are also accepted. Earlier placeholder months are skipped only if their total
is exactly zero and every service cell is blank or a dash. Use a single currency across all environments.
Amounts use a decimal point, optional quoted thousands separators and optional
scientific notation. The original CSV retains full precision. Monthly totals
and service amounts are rounded independently to cents (half up). Blank and dash cells are missing. Zero is a recorded amount.

Preview lists new, unchanged and replacement months. Check differences between
the line sum and the source total. Confirming writes the batch together.
A replacement is a full month snapshot, so include all services for that month.
Omitted months are preserved. Changed uploads retain their source CSV, uploader,
timestamp and previous revisions in the database. The dashboard reads only the
latest revision. A stale preview must be repeated.

## Review

Select an environment or All Environments. The default is the latest available
month. Select multiple months for comparison. Change uses the last two selected
months, share uses the latest, and average excludes missing values. The trend
shows up to six months through a single selection or the selected months.
The upload matrix counts actual environment-month records. Check missing bills
before interpreting aggregate changes. Totals use the supplied Total costs row.
Remarks are keyed by environment, billing month and service, with time shown in SGT.

## Historical billing changes

Preview opens **Historical Billing Changes Detected** when any previously
imported month would change, including service changes with the same total.
Users with View and Upload can compare amounts and expand each month for
added, removed and adjusted services. A dash means absent. Differences use
new minus previous, with absent lines treated as zero for the difference.
The CSV line reconciliation column is independent of the historical change.

Upload-only accounts receive the warning and incoming totals without previous
amounts or service details. **Cancel** or Escape leaves the whole batch unsaved.
Use **Review changes** to reopen the dialog. **Confirm Update** commits both
new and revised months together. Re-preview after changing files, permissions
or affected revisions. Batches containing only new and unchanged months
continue to use the normal upload flow.

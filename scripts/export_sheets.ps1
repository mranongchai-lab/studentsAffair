# Re-export all 11 Google Sheets into gitignored scripts\data_export\
$ErrorActionPreference = "Stop"
New-Item -ItemType Directory -Force -Path "scripts\data_export" | Out-Null

Write-Output "Exporting Master Students..."
gsheets readonly export 1zuzAuALlVtkINKDlRnFXhy8GkTV3-5BrF805W1IxiAo "scripts\data_export\master_students.csv" --format csv --sheet "Students"

$rooms = @(
  @{ slug="m1_1"; id="12buRCJbziZ9tKOswbNopfqlHvD-85Q9r2rCzPR8-58A" },
  @{ slug="m1_2"; id="1ytHGDIgxSFkRJBPn6t8l81VUZsrKqU9LOX1q7VZemko" },
  @{ slug="m2_1"; id="1dls-nICtHXjVoGffxKv6yE2HQ9nXnlgMBg6a94kv4do" },
  @{ slug="m2_2"; id="17nuWzSmONPcnqw3HWksGh6L_ZwvrCMp2u1eHe39f0-k" },
  @{ slug="m3_1"; id="1sp2C6zyUEQmP8A8a6DO0k7HHAWPof-gk8sEbCXrGf2E" },
  @{ slug="m3_2"; id="13ljstmxNzYeY2G8CO-YNC61uhaqFKjOlBcIaQpelw3o" },
  @{ slug="m4_1"; id="15QAy4UiR9weM7rxlk05LbYvq068VIjgbeA9Mbi2MljA" },
  @{ slug="m4_2"; id="17Lvybw1tRPeksUu7lVrpQ2IfX_8SijDCjDywn4PJCu8" },
  @{ slug="m5_1"; id="1-DmjUQ7vWELHUuO9eVluaZW_x4mCD-DscGmZSyH6SK8" },
  @{ slug="m6_1"; id="1PWEGovbnAPhNCNR334tuweldItKx46i-9OEPfqE9Fts" }
)

foreach ($r in $rooms) {
  $slug = $r.slug; $id = $r.id
  Write-Output "Exporting $slug ..."
  gsheets readonly export $id "scripts\data_export\${slug}_attendance.csv" --format csv --sheet "Attendance"
  gsheets readonly export $id "scripts\data_export\${slug}_behavior.csv" --format csv --sheet "Behavior"
  gsheets readonly export $id "scripts\data_export\${slug}_students.csv" --format csv --sheet "Students"
}

Write-Output "Export complete -> scripts\data_export\"
